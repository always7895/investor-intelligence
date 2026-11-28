#!/usr/bin/env python3
"""T04b Non-US 2 revenue collector: Korea (FSS DART OpenAPI), Japan (FSA EDINET API v2), and EU/Nordic/CA issuer IR.

Scope (the 16 remaining non-SEC capturers in config/bottleneck-layers-v3.json after T03 + T04a):
- Korea (5, FSS DART OpenAPI `opendart.fss.or.kr`, KRW): 000660.KS, 005930.KS, 138080.KQ, 267260.KS, 298040.KS.
- Japan (5, FSA EDINET API v2 `api.edinet-fsa.go.jp`, JPY): 4062.T, 3110.T, 6501.T, 6976.T, 6268.T.
- EU / Nordic / Canada IR (6, official issuer IR releases/reports):
  ENR.DE (EUR), XFAB.PA (USD), SOI.PA (EUR), LPK.DE (EUR), SIVE.ST (SEK), HPS-A.TO (CAD).

Design invariants:
- Module-only `ALLOWED_HOSTS`; `sec_core_b32.ALLOWED_HOSTS` stays untouched.
- Rate limit `<= 2 req/s` per host (`PER_HOST_MIN_INTERVAL_S = 0.55`) with bounded retries (`MAX_RETRIES = 2`).
- API keys (`DART_API_KEY`, `EDINET_API_KEY`) are read ONLY from env vars, never printed, logged, or persisted;
  secret query params are stripped from all stored URLs and diagnostics. When unset, live fetchers fail closed with
  `KEY_MISSING`.
- Outputs the exact T03 `revenue_trend_basis` shape (native currency, `source_sha256`, period dates, 1- or 2-operand
  provenance with Q4 guard `[0.5x, 2.0x]`); never extrapolates partial quarters or splits semi-annual figures.
"""
from __future__ import annotations

import csv
from datetime import date, timedelta
import hashlib
import html
import io
import json
import math
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from typing import Any, Callable, Iterable, Mapping

import bottleneck_top20_v3 as rank
import revenue_trend

ROOT = Path(__file__).resolve().parents[1]
RIGHTS_PIN_PATH = ROOT / "config" / "nonus-revenue-rights-v1.json"
LAYERS_PATH = ROOT / "config" / "bottleneck-layers-v3.json"

ALLOWED_HOSTS = frozenset((
    "opendart.fss.or.kr",
    "api.edinet-fsa.go.jp",
    "www.siemens-energy.com",
    "www.omterra.com",
    "assets.omterra.com",
    "www.xfab.com",
    "www.soitec.com",
    "soitec.com",
    "www.lpkf.com",
    "news.cision.com",
    "mb.cision.com",
    "www.sivers-semiconductors.com",
    "www.hammondpowersolutions.com",
))

DART_FNLTT_ALL_URL = "https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json"
EDINET_LIST_URL = "https://api.edinet-fsa.go.jp/api/v2/documents.json"
EDINET_DOC_URL_TMPL = "https://api.edinet-fsa.go.jp/api/v2/documents/{doc_id}"

# Official DART 8-digit corp_code mapping for the 5 Korean capturers.
T04B_KR_ISSUERS: dict[str, dict[str, str]] = {
    "000660.KS": {"corp_code": "00164779", "stock_code": "000660", "name": "SK hynix Inc.", "currency": "KRW"},
    "005930.KS": {"corp_code": "00126380", "stock_code": "005930", "name": "Samsung Electronics Co., Ltd.", "currency": "KRW"},
    "138080.KQ": {"corp_code": "00571483", "stock_code": "138080", "name": "OE Solutions Co., Ltd.", "currency": "KRW"},
    "267260.KS": {"corp_code": "01205851", "stock_code": "267260", "name": "HD Hyundai Electric Co., Ltd.", "currency": "KRW"},
    "298040.KS": {"corp_code": "01316245", "stock_code": "298040", "name": "Hyosung Heavy Industries Corp.", "currency": "KRW"},
}

# Official FSA EDINET code mapping for the 5 Japanese capturers (FY end month noted).
T04B_JP_ISSUERS: dict[str, dict[str, Any]] = {
    "4062.T": {"edinet_code": "E00931", "sec_code": "40620", "name": "Ibiden Co., Ltd.", "currency": "JPY", "fy_end_month": 3},
    "3110.T": {"edinet_code": "E00542", "sec_code": "31100", "name": "Nitto Boseki Co., Ltd.", "currency": "JPY", "fy_end_month": 3},
    "6501.T": {"edinet_code": "E01737", "sec_code": "65010", "name": "Hitachi, Ltd.", "currency": "JPY", "fy_end_month": 3},
    "6976.T": {"edinet_code": "E03810", "sec_code": "69760", "name": "Taiyo Yuden Co., Ltd.", "currency": "JPY", "fy_end_month": 3},
    "6268.T": {"edinet_code": "E02213", "sec_code": "62680", "name": "Nabtesco Corporation", "currency": "JPY", "fy_end_month": 12},
}

# Remaining 6 EU / Nordic / Canada TSX non-SEC capturers covered via official issuer IR.
T04B_EU_CA_ISSUERS: dict[str, dict[str, str]] = {
    "ENR.DE": {"name": "Siemens Energy AG", "currency": "EUR", "source_id": "ir_siemens_energy", "region": "EU"},
    "XFAB.PA": {"name": "X-FAB Silicon Foundries SE", "currency": "USD", "source_id": "ir_xfab", "region": "EU"},
    "SOI.PA": {"name": "Soitec S.A.", "currency": "EUR", "source_id": "ir_soitec", "region": "EU"},
    "LPK.DE": {"name": "LPKF Laser & Electronics SE", "currency": "EUR", "source_id": "ir_lpkf", "region": "EU"},
    "SIVE.ST": {"name": "Sivers Semiconductors AB", "currency": "SEK", "source_id": "ir_sivers_cision", "region": "NORDIC"},
    "HPS-A.TO": {"name": "Hammond Power Solutions Inc.", "currency": "CAD", "source_id": "ir_hammond_power_solutions", "region": "CA"},
}

T04B_REMAINING_ISSUERS: tuple[str, ...] = tuple(sorted((
    *T04B_KR_ISSUERS,
    *T04B_JP_ISSUERS,
    *T04B_EU_CA_ISSUERS,
)))

T04A_TW_SYMBOLS = frozenset(("3006.TW", "3363.TWO", "3661.TW", "5351.TWO", "6451.TW"))

PER_HOST_MIN_INTERVAL_S = 0.55  # <= 1.82 req/s per host (strictly <= 2 req/s)
MAX_RETRIES = 2
RETRY_BACKOFF_S = (0.6, 1.2)
MAX_BODY_BYTES = 20_000_000
Q4_GUARD_BOUNDS = revenue_trend.Q4_NEIGHBOUR_BOUNDS  # (0.5, 2.0)
_LAST_FETCH_BY_HOST: dict[str, float] = {}
_SECRET_QUERY_KEYS = frozenset(("crtfc_key", "subscription-key", "api_key", "apikey", "key", "token"))

DART_REPRT_CODES = {
    "11013": ("Q1", "01-01", "03-31"),
    "11012": ("Q2", "04-01", "06-30"),
    "11014": ("Q3", "07-01", "09-30"),
    "11011": ("FY", "01-01", "12-31"),
}
DART_REVENUE_ACCOUNT_IDS = frozenset((
    "ifrs-full_Revenue",
    "ifrs-full_RevenueFromContractsWithCustomers",
    "dart_OperatingRevenue",
))
DART_REVENUE_ACCOUNT_NAMES = frozenset((
    "매출액",
    "수익(매출액)",
    "영업수익",
    "매출",
    "총매출액",
))

EDINET_DOC_TYPES_FINANCIAL = frozenset(("120", "140", "160"))
EDINET_REVENUE_ELEMENTS = frozenset((
    "jpigp_cor:RevenueIFRS",
    "ifrs-full:Revenue",
    "ifrs-full:RevenueFromContractsWithCustomers",
    "jppfs_cor:NetSales",
    "jppfs_cor:OperatingRevenue1",
    "jpcrp_cor:NetSalesSummaryOfBusinessResults",
    "jpcrp_cor:RevenueIFRSSummaryOfBusinessResults",
))
EDINET_CONSOLIDATED_CONTEXT_HINTS = ("CurrentYearDuration", "CurrentQuarterDuration", "CurrentYTDDuration", "InterimDuration")
EDINET_NONCONSOLIDATED_HINTS = ("NonConsolidatedMember",)

_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_CALENDAR_QUARTER_BOUNDS = {
    1: ("01-01", "03-31"),
    2: ("04-01", "06-30"),
    3: ("07-01", "09-30"),
    4: ("10-01", "12-31"),
}
# Siemens Energy fiscal year starts Oct 1 (Q1 = Oct-Dec of FY-1, Q4 = Jul-Sep of FY).
_SIEMENS_Q_BOUNDS = {
    1: (-1, "10-01", "12-31"),
    2: (0, "01-01", "03-31"),
    3: (0, "04-01", "06-30"),
    4: (0, "07-01", "09-30"),
}
# Soitec fiscal year starts Apr 1 (Q1 = Apr-Jun of FY-1, Q2 = Jul-Sep of FY-1, Q3 = Oct-Dec of FY-1, Q4 = Jan-Mar of FY).
_SOITEC_Q_BOUNDS = {
    1: (-1, "04-01", "06-30"),
    2: (-1, "07-01", "09-30"),
    3: (-1, "10-01", "12-31"),
    4: (0, "01-01", "03-31"),
}


class NonUsT04bError(RuntimeError):
    """Fail-closed domain error; message never includes secrets or raw query credentials."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse_number(text: str) -> float | None:
    cleaned = (
        str(text or "")
        .replace(",", "")
        .replace("€", "")
        .replace("$", "")
        .replace("SEK", "")
        .replace("EUR", "")
        .replace("USD", "")
        .replace("CAD", "")
        .replace("KRW", "")
        .replace("JPY", "")
        .strip()
    )
    if not cleaned or cleaned in ("-", "—", "–", "N/A", "n/a", "n/m"):
        return None
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1].strip()
    try:
        val = float(cleaned)
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _clean_html_text(raw_html: str) -> str:
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw_html)
    t = re.sub(r"(?i)</(tr|p|div|li|h[1-6]|br)[^>]*>", "\n", t)
    t = re.sub(r"(?i)</(td|th)[^>]*>", " | ", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t).replace("\xa0", " ").replace("\u200b", " ")
    return "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in t.splitlines() if ln.strip())


def remaining_nonsec_capturers(
    layers_path: Path = LAYERS_PATH,
    t04a_covered: Iterable[str] = T04A_TW_SYMBOLS,
) -> list[str]:
    """Return the exact non-SEC capturers from bottleneck-layers-v3.json minus those covered in T04a."""
    doc = json.loads(layers_path.read_text(encoding="utf-8"))
    t04a_set = {s.upper() for s in t04a_covered}
    nonsec = {
        str(c["symbol"]).upper()
        for layer in doc.get("layers", [])
        for c in layer.get("capturers", [])
        if "." in str(c.get("symbol", ""))
    }
    return sorted(nonsec - t04a_set)


def load_rights_pins(path: Path = RIGHTS_PIN_PATH) -> dict[str, dict[str, Any]]:
    """Load and validate all T04b rights-pin rows from config/nonus-revenue-rights-v1.json."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("schema") != "nonus-revenue-rights-v1" or not isinstance(doc.get("sources"), list):
        raise NonUsT04bError("RIGHTS_PIN_SCHEMA_INVALID")
    out: dict[str, dict[str, Any]] = {}
    for row in doc["sources"]:
        if row.get("module") != "t04b":
            continue
        sid = row.get("source_id")
        hosts = row.get("allowed_hosts")
        if not isinstance(sid, str) or not isinstance(hosts, list) or not hosts or not set(hosts).issubset(ALLOWED_HOSTS):
            raise NonUsT04bError("RIGHTS_PIN_HOST_INVALID")
        if row.get("terms_review_status") != "approved":
            raise NonUsT04bError("RIGHTS_PIN_UNAPPROVED")
        if row.get("runtime_enabled") is not True or row.get("line_display_eligible") is not True:
            raise NonUsT04bError("RIGHTS_PIN_DISABLED")
        out[sid] = row
    return out


def redact_url_secrets(url: str) -> str:
    """Remove any API key query parameter before persisting or displaying a source URL."""
    parts = urllib.parse.urlsplit(url)
    if not parts.query:
        return url
    pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    safe_pairs = [(k, v) for k, v in pairs if k.lower() not in _SECRET_QUERY_KEYS]
    safe_query = urllib.parse.urlencode(safe_pairs)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, safe_query, ""))


def assert_allowed_url(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if (
        parts.scheme != "https"
        or parts.hostname not in ALLOWED_HOSTS
        or parts.username
        or parts.password
        or parts.port not in (None, 443)
        or parts.fragment
    ):
        raise NonUsT04bError("NONUS_T04B_HOST_NOT_ALLOWED")


class _SameAllowedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        assert_allowed_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _throttle_host(host: str, *, monotonic_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep) -> None:
    now = monotonic_fn()
    last = _LAST_FETCH_BY_HOST.get(host, 0.0)
    wait = last + PER_HOST_MIN_INTERVAL_S - now
    if wait > 0:
        sleep_fn(wait)
        now = monotonic_fn()
    _LAST_FETCH_BY_HOST[host] = now


def fetch_public_bytes(
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    timeout: int = 30,
    max_retries: int = MAX_RETRIES,
    opener_factory: Callable[[], Any] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bytes, str]:
    """Rate-limited (<= 2 req/s per host) HTTPS GET restricted strictly to ALLOWED_HOSTS with bounded retries."""
    assert_allowed_url(url)
    host = urllib.parse.urlsplit(url).hostname or ""
    req_headers = {
        "User-Agent": "InvestorIntelligence-T04b/1.0 (official regulatory/IR reader)",
        "Accept": "application/json,text/html,application/pdf,*/*",
        "Accept-Encoding": "identity",
    }
    if headers:
        req_headers.update(headers)
    attempts = max(0, min(max_retries, MAX_RETRIES)) + 1
    opener = opener_factory() if opener_factory else urllib.request.build_opener(urllib.request.ProxyHandler({}), _SameAllowedRedirect)

    last_code = "NONUS_T04B_FETCH_FAILED"
    for attempt in range(attempts):
        _throttle_host(host, sleep_fn=sleep_fn)
        req = urllib.request.Request(url, headers=req_headers, method="GET")
        try:
            with opener.open(req, timeout=timeout) as resp:
                code = resp.getcode()
                if code != 200:
                    last_code = f"NONUS_T04B_HTTP_{code}"
                    if code in (429, 500, 502, 503, 504) and attempt + 1 < attempts:
                        sleep_fn(RETRY_BACKOFF_S[min(attempt, len(RETRY_BACKOFF_S) - 1)])
                        continue
                    raise NonUsT04bError(last_code)
                raw = resp.read(MAX_BODY_BYTES + 1)
                if len(raw) > MAX_BODY_BYTES:
                    raise NonUsT04bError("NONUS_T04B_BODY_TOO_LARGE")
                return raw, _sha256(raw)
        except NonUsT04bError:
            raise
        except urllib.error.HTTPError as exc:
            last_code = f"NONUS_T04B_HTTP_{exc.code}"
            if exc.code in (429, 500, 502, 503, 504) and attempt + 1 < attempts:
                sleep_fn(RETRY_BACKOFF_S[min(attempt, len(RETRY_BACKOFF_S) - 1)])
                continue
            raise NonUsT04bError(last_code) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            last_code = "NONUS_T04B_NETWORK_ERROR"
            if attempt + 1 < attempts:
                sleep_fn(RETRY_BACKOFF_S[min(attempt, len(RETRY_BACKOFF_S) - 1)])
                continue
            raise NonUsT04bError(last_code) from None
    raise NonUsT04bError(last_code)


def extract_pdf_text(raw_bytes: bytes, *, max_pages: int = 35) -> str:
    """Extract text from PDF bytes using pypdf; fail closed with IR_FORMAT_UNSUPPORTED when unreadable."""
    try:
        from pypdf import PdfReader  # type: ignore
    except Exception:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED") from None
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = reader.pages[:max_pages]
        text = "\n".join((p.extract_text() or "") for p in pages)
    except Exception:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED") from None
    if not text.strip():
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    return text


def _coerce_doc_text_and_sha(text_or_bytes: bytes | str, source_sha256: str | None) -> tuple[str, str]:
    if isinstance(text_or_bytes, bytes):
        sha = source_sha256 or _sha256(text_or_bytes)
        if text_or_bytes.startswith(b"%PDF-"):
            return extract_pdf_text(text_or_bytes), sha
        return text_or_bytes.decode("utf-8", errors="replace"), sha
    raw_utf8 = text_or_bytes.encode("utf-8")
    sha = source_sha256 or _sha256(raw_utf8)
    return text_or_bytes, sha


# ---------------------------------------------------------------- 1. Shared T03 basis builder (with Q4 guard)
def _quarter_dates(year: int, quarter: int) -> tuple[str, str]:
    s_md, e_md = _CALENDAR_QUARTER_BOUNDS[quarter]
    return f"{year:04d}-{s_md}", f"{year:04d}-{e_md}"


def _neighbour_row(series: Mapping[str, Mapping[str, Any]], target_end: str, direction: int) -> Mapping[str, Any] | None:
    t_date = date.fromisoformat(target_end)
    best = None
    best_dist = None
    for end, row in series.items():
        if row.get("derived") == "annual_minus_9m":
            continue
        delta = (date.fromisoformat(end) - t_date).days * direction
        if revenue_trend.QUARTER_GAP_DAYS[0] <= delta <= revenue_trend.QUARTER_GAP_DAYS[1]:
            dist = abs(delta - 91)
            if best is None or dist < best_dist:
                best, best_dist = row, dist
    return best


def derive_q4_from_annual_and_9m(
    direct_quarters: Mapping[str, Mapping[str, Any]],
    annual_rows: Iterable[Mapping[str, Any]],
    nine_month_rows: Iterable[Mapping[str, Any]],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Derive standalone Q4 = FY (350-380d) - 9M (260-285d) by END date, applying Q4 guard [0.5x, 2.0x]."""
    derived: dict[str, dict[str, Any]] = {}
    rejections: list[dict[str, Any]] = []
    ytd_by_start: dict[str, list[Mapping[str, Any]]] = {}
    for row in nine_month_rows:
        s, e, f, u, v = row.get("start"), row.get("end"), row.get("filed"), row.get("unit"), row.get("val")
        if not (rank._canonical_day(s) and rank._canonical_day(e) and rank._canonical_day(f)):
            continue
        if not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0):
            continue
        span = (date.fromisoformat(e) - date.fromisoformat(s)).days
        if 260 <= span <= 285:
            ytd_by_start.setdefault(s, []).append(row)

    lo, hi = Q4_GUARD_BOUNDS
    for fy in sorted(annual_rows, key=lambda r: (str(r.get("end", "")), str(r.get("filed", "")))):
        s, e, f, u, v, sha = fy.get("start"), fy.get("end"), fy.get("filed"), fy.get("unit"), fy.get("val"), fy.get("source_sha256")
        if not (rank._canonical_day(s) and rank._canonical_day(e) and rank._canonical_day(f)):
            continue
        if not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0):
            continue
        if not (isinstance(u, str) and revenue_trend.CURRENCY.fullmatch(u) and isinstance(sha, str) and revenue_trend.SHA256_RE.fullmatch(sha)):
            continue
        fy_span = (date.fromisoformat(e) - date.fromisoformat(s)).days
        if not 350 <= fy_span <= 380 or f < e or e in direct_quarters:
            continue
        cands = [
            y for y in ytd_by_start.get(s, [])
            if y.get("unit") == u and 80 <= (date.fromisoformat(e) - date.fromisoformat(y["end"])).days <= 100
        ]
        if not cands:
            continue
        ytd = max(cands, key=lambda r: str(r.get("filed", "")))
        q4_val = round(float(v) - float(ytd["val"]), 2)
        if not math.isfinite(q4_val) or q4_val <= 0:
            rejections.append({"end": e, "reason": "Q4_GUARD_NONPOSITIVE", "val": q4_val})
            continue
        prev_row = _neighbour_row(direct_quarters, e, -1)
        next_row = _neighbour_row(direct_quarters, e, 1)
        neighbours = [float(r["val"]) for r in (prev_row, next_row) if r is not None and r.get("unit") == u]
        if neighbours and all(not (lo * nb <= q4_val <= hi * nb) for nb in neighbours):
            rejections.append({"end": e, "reason": "Q4_GUARD_OUTLIER", "val": q4_val, "neighbours": neighbours})
            continue
        q4_start = (date.fromisoformat(ytd["end"]) + timedelta(days=1)).isoformat()
        derived[e] = {
            "start": q4_start,
            "end": e,
            "filed": max(f, ytd["filed"]),
            "val": q4_val,
            "unit": u,
            "derived": "annual_minus_9m",
            "source_sha256": sha,
            "source_url": fy.get("source_url") or ytd.get("source_url"),
            "operands": [
                {"start": s, "end": e, "filed": f, "val": float(v), "unit": u},
                {"start": ytd["start"], "end": ytd["end"], "filed": ytd["filed"], "val": float(ytd["val"]), "unit": u},
            ],
        }
    return derived, rejections


def build_basis_from_quarters(
    observations: Iterable[Mapping[str, Any]],
    *,
    report_day: date,
    source_label: str,
    source_url: str,
    symbol: str | None = None,
    annual_rows: Iterable[Mapping[str, Any]] = (),
    nine_month_rows: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Assemble exact T03 `revenue_trend_basis` + `revenue_trend` from verified quarterly observations."""
    by_end: dict[str, dict[str, Any]] = {}
    for row in observations:
        end, start, filed, unit = row.get("end"), row.get("start"), row.get("filed"), row.get("unit")
        val = row.get("val")
        sha = row.get("source_sha256")
        if not (rank._canonical_day(end) and rank._canonical_day(start) and rank._canonical_day(filed)):
            continue
        if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val) or val <= 0:
            continue
        if not isinstance(unit, str) or not revenue_trend.CURRENCY.fullmatch(unit):
            continue
        if not isinstance(sha, str) or not revenue_trend.SHA256_RE.fullmatch(sha):
            continue
        span = (date.fromisoformat(end) - date.fromisoformat(start)).days
        if not 80 <= span <= 100 or filed < end:
            continue
        prev = by_end.get(end)
        if prev is None or filed >= prev["filed"]:
            by_end[end] = {
                "start": start,
                "end": end,
                "filed": filed,
                "val": float(val),
                "unit": unit,
                "source_sha256": sha,
                "source_url": redact_url_secrets(str(row.get("source_url") or source_url)),
                **({"operands": row["operands"]} if isinstance(row.get("operands"), list) else {}),
                **({"derived": row["derived"]} if row.get("derived") else {}),
            }

    derived_q4, q4_rejections = derive_q4_from_annual_and_9m(by_end, annual_rows, nine_month_rows)
    for end, q4_row in derived_q4.items():
        if end not in by_end:
            by_end[end] = q4_row

    base_meta: dict[str, Any] = {
        **({"symbol": symbol.upper()} if symbol else {}),
        "q4_guard_rejections": q4_rejections,
    }
    if not by_end:
        return {
            **base_meta,
            "status": "UNAVAILABLE",
            "reason": "NO_PUBLIC_QUARTERLY",
            "quarter_end": None,
            "currency": None,
            "quarter_count": 0,
            "revenue_trend_basis": None,
            "revenue_trend": None,
        }

    latest = max(by_end)
    unit = by_end[latest]["unit"]
    same_unit = {e: r for e, r in by_end.items() if r["unit"] == unit}
    quarters = revenue_trend.quarters_of({e: r["val"] for e, r in same_unit.items()}, latest)
    if not quarters:
        reason = "TOO_FEW_QUARTERS" if len(same_unit) < revenue_trend.QUARTERS else "GAP"
        return {
            **base_meta,
            "status": "UNAVAILABLE",
            "reason": reason,
            "quarter_end": latest,
            "currency": unit,
            "quarter_count": len(same_unit),
            "revenue_trend_basis": None,
            "revenue_trend": None,
        }

    current = same_unit[latest]
    year_ago = rank._near(same_unit, latest, 364)
    yoy = (current["val"] / year_ago["val"] - 1) if (year_ago and year_ago["val"] > 0) else None
    previous = rank._near(same_unit, latest, 91)
    prev_year_ago = rank._near(same_unit, previous["end"], 364) if previous else None
    yoy_prev = (previous["val"] / prev_year_ago["val"] - 1) if (previous and prev_year_ago and prev_year_ago["val"] > 0) else None

    operands: list[list[dict[str, Any]]] = []
    for q in quarters:
        rec = same_unit[q["end"]]
        if isinstance(rec.get("operands"), list) and len(rec["operands"]) in (1, 2):
            operands.append([dict(op) for op in rec["operands"]])
        else:
            operands.append([{
                "start": rec["start"],
                "end": q["end"],
                "filed": rec["filed"],
                "val": rec["val"],
                "unit": unit,
            }])

    basis = {
        "quarter_end": latest,
        "yoy": float(yoy) if yoy is not None and math.isfinite(yoy) else None,
        "yoy_prev": float(yoy_prev) if yoy_prev is not None and math.isfinite(yoy_prev) else None,
        "revenue_quarters": quarters,
        "operands": operands,
        "source_sha256": current["source_sha256"],
    }
    clean_basis = revenue_trend.validate_basis(basis, report_day)
    if clean_basis is None:
        return {
            **base_meta,
            "status": "UNAVAILABLE",
            "reason": "BASIS_VALIDATION_FAILED",
            "quarter_end": latest,
            "currency": unit,
            "quarter_count": len(same_unit),
            "revenue_trend_basis": None,
            "revenue_trend": None,
        }

    age = (report_day - date.fromisoformat(latest)).days
    if age < 0 or age > revenue_trend.MAX_ANCHOR_DAYS:
        return {
            **base_meta,
            "status": "UNAVAILABLE",
            "reason": "STALE_ANCHOR",
            "quarter_end": latest,
            "currency": unit,
            "quarter_count": len(same_unit),
            "revenue_trend_basis": None,
            "revenue_trend": None,
        }

    safe_url = redact_url_secrets(current["source_url"])
    fund_stub = {"source": source_label, "source_url": safe_url, "revenue_trend_basis": clean_basis}
    tr = revenue_trend.build(fund_stub, report_day, basis=clean_basis)
    if tr is None:
        return {
            **base_meta,
            "status": "UNAVAILABLE",
            "reason": "TREND_BUILD_FAILED",
            "quarter_end": latest,
            "currency": unit,
            "quarter_count": len(same_unit),
            "revenue_trend_basis": None,
            "revenue_trend": None,
        }

    return {
        **base_meta,
        "status": "OK",
        "reason": None,
        "quarter_end": latest,
        "currency": unit,
        "quarter_count": len(same_unit),
        "source_sha256": current["source_sha256"],
        "source_url": safe_url,
        "document_sha256_by_quarter": {q["end"]: same_unit[q["end"]]["source_sha256"] for q in quarters},
        "revenue_trend_basis": clean_basis,
        "revenue_trend": tr,
    }


# ---------------------------------------------------------------- 2. Korea FSS DART OpenAPI (`opendart.fss.or.kr`)
def parse_dart_fnltt_all(
    raw_bytes: bytes,
    *,
    bsns_year: int,
    reprt_code: str,
    filed: str,
    source_url: str = DART_FNLTT_ALL_URL,
) -> dict[str, Any]:
    """Parse OpenDART `fnlttSinglAcntAll.json` response into quarterly and cumulative KRW observations.

    Prefers Consolidated Financial Statements (`fs_div == "CFS"`), falling back to Separate (`OFS`) only when CFS is
    absent. Never extrapolates partial periods.
    """
    safe_url = redact_url_secrets(source_url)
    assert_allowed_url(safe_url)
    if urllib.parse.urlsplit(safe_url).hostname != "opendart.fss.or.kr":
        raise NonUsT04bError("DART_HOST_MISMATCH")
    if reprt_code not in DART_REPRT_CODES or not rank._canonical_day(filed):
        raise NonUsT04bError("DART_INVALID_PARAMS")
    sha = _sha256(raw_bytes)
    try:
        doc = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise NonUsT04bError("DART_JSON_INVALID") from None
    if not isinstance(doc, dict):
        raise NonUsT04bError("DART_JSON_INVALID")
    status = str(doc.get("status", ""))
    if status == "013":  # DART "조회된 데이타가 없습니다" (no data for this period)
        return {"quarters": [], "annual": [], "nine_month": [], "source_sha256": sha, "dart_status": status}
    if status != "000" or not isinstance(doc.get("list"), list):
        raise NonUsT04bError(f"DART_API_STATUS_{status or 'UNKNOWN'}")

    rows = [r for r in doc["list"] if isinstance(r, dict) and str(r.get("sj_div", "")).upper() in ("IS", "CIS")]
    # Prefer CFS; fallback OFS only when no CFS IS/CIS rows exist.
    cfs_rows = [r for r in rows if str(r.get("fs_div", "")).upper() == "CFS"]
    target_rows = cfs_rows if cfs_rows else [r for r in rows if str(r.get("fs_div", "")).upper() == "OFS"]
    if not target_rows:
        return {"quarters": [], "annual": [], "nine_month": [], "source_sha256": sha, "dart_status": status}

    rev_row = None
    for row in target_rows:
        if str(row.get("account_id", "")).strip() in DART_REVENUE_ACCOUNT_IDS:
            rev_row = row
            break
    if rev_row is None:
        for row in target_rows:
            nm = re.sub(r"\s+", "", str(row.get("account_nm", "")))
            if nm in DART_REVENUE_ACCOUNT_NAMES:
                rev_row = row
                break
    if rev_row is None:
        return {"quarters": [], "annual": [], "nine_month": [], "source_sha256": sha, "dart_status": status}

    currency = str(rev_row.get("currency") or "KRW").strip().upper()
    if not revenue_trend.CURRENCY.fullmatch(currency):
        currency = "KRW"
    kind, s_md, e_md = DART_REPRT_CODES[reprt_code]
    cur_amt = _parse_number(str(rev_row.get("thstrm_amount", "")))
    cur_add = _parse_number(str(rev_row.get("thstrm_add_amount", "")))
    prev_amt = _parse_number(str(rev_row.get("frmtrm_q_amount") or rev_row.get("frmtrm_amount") or ""))
    prev_add = _parse_number(str(rev_row.get("frmtrm_add_amount", "")))

    quarters: list[dict[str, Any]] = []
    annual: list[dict[str, Any]] = []
    nine_month: list[dict[str, Any]] = []

    if kind in ("Q1", "Q2", "Q3"):
        q_start, q_end = f"{bsns_year:04d}-{s_md}", f"{bsns_year:04d}-{e_md}"
        if cur_amt is not None and cur_amt > 0 and filed >= q_end:
            quarters.append({
                "start": q_start, "end": q_end, "filed": filed,
                "val": float(cur_amt), "unit": currency,
                "source_sha256": sha, "source_url": safe_url,
            })
        if prev_amt is not None and prev_amt > 0:
            p_start, p_end = f"{bsns_year - 1:04d}-{s_md}", f"{bsns_year - 1:04d}-{e_md}"
            quarters.append({
                "start": p_start, "end": p_end, "filed": filed,
                "val": float(prev_amt), "unit": currency,
                "source_sha256": sha, "source_url": safe_url,
            })
        if kind == "Q3":
            if cur_add is not None and cur_add > 0:
                nine_month.append({
                    "start": f"{bsns_year:04d}-01-01", "end": f"{bsns_year:04d}-09-30",
                    "filed": filed, "val": float(cur_add), "unit": currency,
                    "source_sha256": sha, "source_url": safe_url,
                })
            if prev_add is not None and prev_add > 0:
                nine_month.append({
                    "start": f"{bsns_year - 1:04d}-01-01", "end": f"{bsns_year - 1:04d}-09-30",
                    "filed": filed, "val": float(prev_add), "unit": currency,
                    "source_sha256": sha, "source_url": safe_url,
                })
    elif kind == "FY":
        if cur_amt is not None and cur_amt > 0 and filed >= f"{bsns_year:04d}-12-31":
            annual.append({
                "start": f"{bsns_year:04d}-01-01", "end": f"{bsns_year:04d}-12-31",
                "filed": filed, "val": float(cur_amt), "unit": currency,
                "source_sha256": sha, "source_url": safe_url,
            })
        if prev_amt is not None and prev_amt > 0:
            annual.append({
                "start": f"{bsns_year - 1:04d}-01-01", "end": f"{bsns_year - 1:04d}-12-31",
                "filed": filed, "val": float(prev_amt), "unit": currency,
                "source_sha256": sha, "source_url": safe_url,
            })

    return {
        "quarters": quarters,
        "annual": annual,
        "nine_month": nine_month,
        "source_sha256": sha,
        "dart_status": status,
    }


def derive_dart_quarterly_basis(
    symbol: str,
    filings: Iterable[Mapping[str, Any]],
    *,
    report_day: date,
) -> dict[str, Any]:
    """Assemble T03 `revenue_trend_basis` for a Korean issuer from parsed or raw OpenDART filings."""
    quarters: list[dict[str, Any]] = []
    annual: list[dict[str, Any]] = []
    nine_month: list[dict[str, Any]] = []
    for item in filings:
        if "raw_bytes" in item or "payload" in item:
            raw = item["raw_bytes"] if "raw_bytes" in item else json.dumps(item["payload"], ensure_ascii=False).encode("utf-8")
            parsed = parse_dart_fnltt_all(
                raw,
                bsns_year=int(item["bsns_year"]),
                reprt_code=str(item["reprt_code"]),
                filed=str(item["filed"]),
                source_url=str(item.get("source_url") or DART_FNLTT_ALL_URL),
            )
        else:
            parsed = item
        quarters.extend(parsed.get("quarters", ()))
        annual.extend(parsed.get("annual", ()))
        nine_month.extend(parsed.get("nine_month", ()))
    return build_basis_from_quarters(
        quarters,
        report_day=report_day,
        source_label="Korea FSS DART OpenAPI",
        source_url=DART_FNLTT_ALL_URL,
        symbol=symbol,
        annual_rows=annual,
        nine_month_rows=nine_month,
    )


def fetch_dart_live(
    symbol: str,
    *,
    report_day: date,
    years: Iterable[int] | None = None,
    env: Mapping[str, str] | None = None,
    fetch_fn: Callable[[str], tuple[bytes, str]] | None = None,
) -> dict[str, Any]:
    """Live DART fetch for one Korean issuer; fails closed with `KEY_MISSING` when `DART_API_KEY` is unset."""
    sym = symbol.upper()
    if sym not in T04B_KR_ISSUERS:
        return {"symbol": sym, "status": "UNAVAILABLE", "reason": "UNKNOWN_DART_SYMBOL", "revenue_trend_basis": None, "revenue_trend": None}
    environ = os.environ if env is None else env
    api_key = str(environ.get("DART_API_KEY") or "").strip()
    if not api_key:
        return {
            "symbol": sym,
            "status": "UNAVAILABLE",
            "reason": "KEY_MISSING",
            "missing_env": "DART_API_KEY",
            "currency": T04B_KR_ISSUERS[sym]["currency"],
            "quarter_end": None,
            "revenue_trend_basis": None,
            "revenue_trend": None,
        }
    corp_code = T04B_KR_ISSUERS[sym]["corp_code"]
    target_years = list(years) if years is not None else [report_day.year - 1, report_day.year]
    getter = fetch_fn or (lambda u: fetch_public_bytes(u))
    parsed_filings: list[dict[str, Any]] = []
    for yr in target_years:
        for reprt_code, (_, _, e_md) in DART_REPRT_CODES.items():
            # Skip future reporting periods
            p_end = date.fromisoformat(f"{yr:04d}-{e_md}")
            if p_end >= report_day:
                continue
            qs = urllib.parse.urlencode({
                "crtfc_key": api_key,
                "corp_code": corp_code,
                "bsns_year": str(yr),
                "reprt_code": reprt_code,
                "fs_div": "CFS",
            })
            req_url = f"{DART_FNLTT_ALL_URL}?{qs}"
            safe_url = redact_url_secrets(req_url)
            raw, _ = getter(req_url)
            # Conservative filing day bound if DART list.json was not pre-queried: min(report_day, p_end + 45d or 90d for FY)
            lag_days = 90 if reprt_code == "11011" else 45
            filed_est = min(report_day, p_end + timedelta(days=lag_days)).isoformat()
            parsed_filings.append(
                parse_dart_fnltt_all(raw, bsns_year=yr, reprt_code=reprt_code, filed=filed_est, source_url=safe_url)
            )
    return derive_dart_quarterly_basis(sym, parsed_filings, report_day=report_day)


# ---------------------------------------------------------------- 3. Japan FSA EDINET API v2 (`api.edinet-fsa.go.jp`)
def parse_edinet_document_list(raw_bytes: bytes, *, edinet_code: str) -> list[dict[str, Any]]:
    """Filter EDINET v2 `documents.json` results for one issuer's financial reports (`120`, `140`, `160`)."""
    try:
        doc = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise NonUsT04bError("EDINET_JSON_INVALID") from None
    results = doc.get("results") if isinstance(doc, dict) else None
    if not isinstance(results, list):
        raise NonUsT04bError("EDINET_JSON_INVALID")
    out: list[dict[str, Any]] = []
    for row in results:
        if not isinstance(row, dict):
            continue
        if row.get("edinetCode") != edinet_code:
            continue
        if str(row.get("docTypeCode") or "") not in EDINET_DOC_TYPES_FINANCIAL:
            continue
        if str(row.get("withdrawalStatus") or "0") != "0" or str(row.get("disclosureStatus") or "0") != "0":
            continue
        if str(row.get("csvFlag") or "0") != "1":
            continue
        doc_id = str(row.get("docID") or "").strip()
        p_start = str(row.get("periodStart") or "")[:10]
        p_end = str(row.get("periodEnd") or "")[:10]
        filed = str(row.get("submitDateTime") or "")[:10]
        if doc_id and rank._canonical_day(p_start) and rank._canonical_day(p_end) and rank._canonical_day(filed):
            out.append({
                "doc_id": doc_id,
                "doc_type_code": str(row["docTypeCode"]),
                "period_start": p_start,
                "period_end": p_end,
                "filed": filed,
                "doc_description": str(row.get("docDescription") or ""),
            })
    return out


def parse_edinet_csv_zip(
    raw_bytes: bytes,
    *,
    doc_id: str,
    doc_type_code: str,
    filed: str,
    period_start: str,
    period_end: str,
    source_url: str | None = None,
) -> list[dict[str, Any]]:
    """Extract consolidated revenue rows (native JPY) from an EDINET API v2 `type=5` CSV ZIP (or raw TSV/CSV)."""
    safe_url = redact_url_secrets(source_url or EDINET_DOC_URL_TMPL.format(doc_id=doc_id))
    assert_allowed_url(safe_url)
    if urllib.parse.urlsplit(safe_url).hostname != "api.edinet-fsa.go.jp":
        raise NonUsT04bError("EDINET_HOST_MISMATCH")
    if not (rank._canonical_day(period_start) and rank._canonical_day(period_end) and rank._canonical_day(filed)):
        raise NonUsT04bError("EDINET_INVALID_DATES")
    sha = _sha256(raw_bytes)

    csv_texts: list[str] = []
    if raw_bytes[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                for name in zf.namelist():
                    if not name.lower().endswith(".csv"):
                        continue
                    content = zf.read(name)
                    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
                        csv_texts.append(content.decode("utf-16", errors="replace"))
                    else:
                        csv_texts.append(content.decode("utf-8-sig", errors="replace"))
        except zipfile.BadZipFile:
            raise NonUsT04bError("EDINET_ZIP_INVALID") from None
    else:
        if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
            csv_texts.append(raw_bytes.decode("utf-16", errors="replace"))
        else:
            csv_texts.append(raw_bytes.decode("utf-8-sig", errors="replace"))

    found: list[dict[str, Any]] = []
    for txt in csv_texts:
        delim = "\t" if "\t" in txt.splitlines()[0] else ","
        reader = csv.DictReader(io.StringIO(txt), delimiter=delim)
        for row in reader:
            elem = str(row.get("要素ID") or row.get("element_id") or "").strip()
            if elem not in EDINET_REVENUE_ELEMENTS:
                continue
            ctx = str(row.get("コンテキストID") or row.get("context_id") or "").strip()
            if any(h in ctx for h in EDINET_NONCONSOLIDATED_HINTS):
                continue
            if not any(h in ctx for h in EDINET_CONSOLIDATED_CONTEXT_HINTS):
                continue
            unit = str(row.get("単位ID") or row.get("unit_id") or "JPY").strip().upper()
            if not revenue_trend.CURRENCY.fullmatch(unit):
                unit = "JPY"
            val = _parse_number(str(row.get("値") or row.get("value") or ""))
            if val is None or val <= 0:
                continue
            p_s = str(row.get("period_start") or period_start)[:10]
            p_e = str(row.get("period_end") or period_end)[:10]
            if not (rank._canonical_day(p_s) and rank._canonical_day(p_e)):
                continue
            found.append({
                "doc_id": doc_id,
                "doc_type_code": doc_type_code,
                "element_id": elem,
                "context_id": ctx,
                "start": p_s,
                "end": p_e,
                "filed": filed,
                "val": float(val),
                "unit": unit,
                "source_sha256": sha,
                "source_url": safe_url,
            })
            break
    return found


def derive_edinet_quarterly_basis(
    symbol: str,
    period_rows: Iterable[Mapping[str, Any]],
    *,
    report_day: date,
) -> dict[str, Any]:
    """Derive T03 `revenue_trend_basis` from EDINET period rows (3M/6M/9M/12M).

    Fail-closed under Japan's post-2024 FIEA reform: if only semi-annual (6M) and/or annual (12M) periods exist
    without Q1/Q3 (3M/9M), NEVER divides 6M in half; returns `NO_PUBLIC_QUARTERLY` with detail
    `EDINET_SEMIANNUAL_ONLY_POST_2024_FIEA`.
    """
    direct_q: list[dict[str, Any]] = []
    by_start: dict[str, dict[str, list[dict[str, Any]]]] = {}
    saw_semiannual_or_annual = False

    for row in period_rows:
        s, e, f, u, v, sha = row.get("start"), row.get("end"), row.get("filed"), row.get("unit"), row.get("val"), row.get("source_sha256")
        if not (rank._canonical_day(s) and rank._canonical_day(e) and rank._canonical_day(f)):
            continue
        if not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0):
            continue
        if not (isinstance(u, str) and revenue_trend.CURRENCY.fullmatch(u) and isinstance(sha, str) and revenue_trend.SHA256_RE.fullmatch(sha)):
            continue
        span = (date.fromisoformat(e) - date.fromisoformat(s)).days
        rec = {
            "start": s, "end": e, "filed": f, "val": float(v), "unit": u,
            "source_sha256": sha, "source_url": redact_url_secrets(str(row.get("source_url") or EDINET_LIST_URL)),
        }
        if 80 <= span <= 100:
            direct_q.append(rec)
            by_start.setdefault(s, {}).setdefault("3M", []).append(rec)
        elif 170 <= span <= 195:
            saw_semiannual_or_annual = True
            by_start.setdefault(s, {}).setdefault("6M", []).append(rec)
        elif 260 <= span <= 285:
            by_start.setdefault(s, {}).setdefault("9M", []).append(rec)
        elif 350 <= span <= 380:
            saw_semiannual_or_annual = True
            by_start.setdefault(s, {}).setdefault("12M", []).append(rec)

    annual_rows: list[dict[str, Any]] = []
    nine_month_rows: list[dict[str, Any]] = []
    derived_q: list[dict[str, Any]] = []

    for fy_start, buckets in by_start.items():
        r3 = max(buckets["3M"], key=lambda r: r["filed"]) if buckets.get("3M") else None
        r6 = max(buckets["6M"], key=lambda r: r["filed"]) if buckets.get("6M") else None
        r9 = max(buckets["9M"], key=lambda r: r["filed"]) if buckets.get("9M") else None
        r12 = max(buckets["12M"], key=lambda r: r["filed"]) if buckets.get("12M") else None
        if r6 and r3 and r6["unit"] == r3["unit"]:
            q2_val = round(r6["val"] - r3["val"], 2)
            q2_start = (date.fromisoformat(r3["end"]) + timedelta(days=1)).isoformat()
            if q2_val > 0 and 80 <= (date.fromisoformat(r6["end"]) - date.fromisoformat(q2_start)).days <= 100:
                derived_q.append({
                    "start": q2_start, "end": r6["end"], "filed": max(r6["filed"], r3["filed"]),
                    "val": q2_val, "unit": r6["unit"], "source_sha256": r6["source_sha256"], "source_url": r6["source_url"],
                })
        if r9 and r6 and r9["unit"] == r6["unit"]:
            q3_val = round(r9["val"] - r6["val"], 2)
            q3_start = (date.fromisoformat(r6["end"]) + timedelta(days=1)).isoformat()
            if q3_val > 0 and 80 <= (date.fromisoformat(r9["end"]) - date.fromisoformat(q3_start)).days <= 100:
                derived_q.append({
                    "start": q3_start, "end": r9["end"], "filed": max(r9["filed"], r6["filed"]),
                    "val": q3_val, "unit": r9["unit"], "source_sha256": r9["source_sha256"], "source_url": r9["source_url"],
                })
        if r9:
            nine_month_rows.append(r9)
        if r12:
            annual_rows.append(r12)

    all_q = [*direct_q, *derived_q]
    if not all_q and saw_semiannual_or_annual:
        return {
            "symbol": symbol.upper(),
            "status": "UNAVAILABLE",
            "reason": "NO_PUBLIC_QUARTERLY",
            "detail": "EDINET_SEMIANNUAL_ONLY_POST_2024_FIEA",
            "quarter_end": None,
            "currency": T04B_JP_ISSUERS.get(symbol.upper(), {}).get("currency", "JPY"),
            "quarter_count": 0,
            "q4_guard_rejections": [],
            "revenue_trend_basis": None,
            "revenue_trend": None,
        }

    return build_basis_from_quarters(
        all_q,
        report_day=report_day,
        source_label="Japan FSA EDINET API v2",
        source_url=EDINET_LIST_URL,
        symbol=symbol,
        annual_rows=annual_rows,
        nine_month_rows=nine_month_rows,
    )


def fetch_edinet_live(
    symbol: str,
    *,
    report_day: date,
    filing_dates: Iterable[str] | None = None,
    env: Mapping[str, str] | None = None,
    fetch_fn: Callable[[str], tuple[bytes, str]] | None = None,
) -> dict[str, Any]:
    """Live EDINET v2 fetch for one Japanese issuer; fails closed with `KEY_MISSING` when `EDINET_API_KEY` is unset."""
    sym = symbol.upper()
    if sym not in T04B_JP_ISSUERS:
        return {"symbol": sym, "status": "UNAVAILABLE", "reason": "UNKNOWN_EDINET_SYMBOL", "revenue_trend_basis": None, "revenue_trend": None}
    environ = os.environ if env is None else env
    api_key = str(environ.get("EDINET_API_KEY") or "").strip()
    if not api_key:
        return {
            "symbol": sym,
            "status": "UNAVAILABLE",
            "reason": "KEY_MISSING",
            "missing_env": "EDINET_API_KEY",
            "currency": T04B_JP_ISSUERS[sym]["currency"],
            "quarter_end": None,
            "revenue_trend_basis": None,
            "revenue_trend": None,
        }
    edinet_code = T04B_JP_ISSUERS[sym]["edinet_code"]
    getter = fetch_fn or (lambda u: fetch_public_bytes(u))
    scan_dates = list(filing_dates or ())
    period_rows: list[dict[str, Any]] = []
    for day_str in scan_dates:
        qs = urllib.parse.urlencode({"date": day_str, "type": "2", "Subscription-Key": api_key})
        raw_list, _ = getter(f"{EDINET_LIST_URL}?{qs}")
        for meta in parse_edinet_document_list(raw_list, edinet_code=edinet_code):
            doc_qs = urllib.parse.urlencode({"type": "5", "Subscription-Key": api_key})
            doc_url = f"{EDINET_DOC_URL_TMPL.format(doc_id=meta['doc_id'])}?{doc_qs}"
            raw_zip, _ = getter(doc_url)
            period_rows.extend(
                parse_edinet_csv_zip(
                    raw_zip,
                    doc_id=meta["doc_id"],
                    doc_type_code=meta["doc_type_code"],
                    filed=meta["filed"],
                    period_start=meta["period_start"],
                    period_end=meta["period_end"],
                    source_url=redact_url_secrets(doc_url),
                )
            )
    return derive_edinet_quarterly_basis(sym, period_rows, report_day=report_day)


# ---------------------------------------------------------------- 4. EU / Nordic / Canada official IR parsers
def parse_siemens_energy_release(
    text_or_bytes: bytes | str,
    *,
    filed: str,
    source_url: str,
    source_sha256: str | None = None,
) -> list[dict[str, Any]]:
    """Parse Siemens Energy (ENR.DE) official Earnings Release Q1..Q4 table (EUR millions, Sep FY)."""
    safe_url = redact_url_secrets(source_url)
    assert_allowed_url(safe_url)
    if urllib.parse.urlsplit(safe_url).hostname not in ("www.siemens-energy.com", "www.omterra.com", "assets.omterra.com"):
        raise NonUsT04bError("IR_HOST_MISMATCH")
    text, sha = _coerce_doc_text_and_sha(text_or_bytes, source_sha256)
    m_hdr = re.search(
        r"Earnings\s+Release\s+Q([1-4])\s+FY\s*(20\d{2}).*?in\s+millions\s+of\s+€\)\s*FY\s*(20\d{2})\s+FY\s*(20\d{2}).*?Revenue\s+([\d,]+(?:\.\d+)?)\s+([\d,]+(?:\.\d+)?)",
        text,
        re.S | re.I,
    )
    if not m_hdr:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    qn = int(m_hdr.group(1))
    fy_cur, fy_prev = int(m_hdr.group(3)), int(m_hdr.group(4))
    rev_cur = _parse_number(m_hdr.group(5))
    rev_prev = _parse_number(m_hdr.group(6))
    if not rev_cur or rev_cur <= 0:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    yr_off, s_md, e_md = _SIEMENS_Q_BOUNDS[qn]
    out = [{
        "start": f"{fy_cur + yr_off:04d}-{s_md}",
        "end": f"{fy_cur + yr_off:04d}-{e_md}",
        "filed": filed,
        "val": round(rev_cur * 1e6, 2),
        "unit": "EUR",
        "source_sha256": sha,
        "source_url": safe_url,
    }]
    if rev_prev and rev_prev > 0 and fy_prev == fy_cur - 1:
        out.append({
            "start": f"{fy_prev + yr_off:04d}-{s_md}",
            "end": f"{fy_prev + yr_off:04d}-{e_md}",
            "filed": filed,
            "val": round(rev_prev * 1e6, 2),
            "unit": "EUR",
            "source_sha256": sha,
            "source_url": safe_url,
        })
    return sorted(out, key=lambda r: r["end"])


def parse_xfab_release(
    text_or_bytes: bytes | str,
    *,
    filed: str,
    source_url: str,
    source_sha256: str | None = None,
) -> list[dict[str, Any]]:
    """Parse X-FAB (XFAB.PA) official quarterly press release 8-quarter IFRS `Total revenue` table (USD millions)."""
    safe_url = redact_url_secrets(source_url)
    assert_allowed_url(safe_url)
    if urllib.parse.urlsplit(safe_url).hostname != "www.xfab.com":
        raise NonUsT04bError("IR_HOST_MISMATCH")
    text, sha = _coerce_doc_text_and_sha(text_or_bytes, source_sha256)
    m_hdr = re.search(
        r"in\s+millions\s+of\s+USD\s+((?:Q[1-4]\s+20\d{2}\s+){4,10}).*?Total\s+revenue\s+((?:[\d,]+\.\d+\s+){4,10})",
        text,
        re.S | re.I,
    )
    if not m_hdr:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    q_cols = re.findall(r"Q([1-4])\s+(20\d{2})", m_hdr.group(1))
    vals = [_parse_number(tok) for tok in re.findall(r"[\d,]+\.\d+", m_hdr.group(2))]
    if len(q_cols) < 4 or len(vals) < len(q_cols):
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    out: list[dict[str, Any]] = []
    for (q_s, yr_s), val in zip(q_cols, vals[: len(q_cols)]):
        if val is None or val <= 0:
            continue
        start, end = _quarter_dates(int(yr_s), int(q_s))
        out.append({
            "start": start,
            "end": end,
            "filed": filed,
            "val": round(val * 1e6, 2),
            "unit": "USD",
            "source_sha256": sha,
            "source_url": safe_url,
        })
    if not out:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    return sorted(out, key=lambda r: r["end"])


def parse_soitec_release(
    text_or_bytes: bytes | str,
    *,
    filed: str,
    source_url: str,
    source_sha256: str | None = None,
) -> list[dict[str, Any]]:
    """Parse Soitec (SOI.PA) official quarterly revenue press release (EUR millions, Mar FY)."""
    safe_url = redact_url_secrets(source_url)
    assert_allowed_url(safe_url)
    if urllib.parse.urlsplit(safe_url).hostname not in ("www.soitec.com", "soitec.com"):
        raise NonUsT04bError("IR_HOST_MISMATCH")
    text, sha = _coerce_doc_text_and_sha(text_or_bytes, source_sha256)
    norm = text.replace("’", "'").replace("‘", "'")

    # Find quarterly end-market table: e.g. Q2'27 Q2'26 ... Revenue 204 139  (or Q3'26 revenue by end market ... Revenue 160 226)
    m_tbl = re.search(
        r"Q([1-4])'(\d{2})\s+revenue\s+by\s+end[- ]market.*?\(Euros?\s+millions?\).*?Revenue\s+([\d,]+(?:\.\d+)?)\s+([\d,]+(?:\.\d+)?)",
        norm,
        re.S | re.I,
    )
    if not m_tbl:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    qn = int(m_tbl.group(1))
    fy_cur = 2000 + int(m_tbl.group(2))
    rev_cur = _parse_number(m_tbl.group(3))
    rev_prev = _parse_number(m_tbl.group(4))
    if not rev_cur or rev_cur <= 0:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")

    # Exact period-end date from text if stated (e.g. "ended on June 28th, 2026" or "ended September 30, 2026")
    yr_off, s_md, e_md = _SOITEC_Q_BOUNDS[qn]
    cal_yr = fy_cur + yr_off
    cur_end = f"{cal_yr:04d}-{e_md}"
    cur_start = f"{cal_yr:04d}-{s_md}"
    m_end = re.search(r"ended\s+(?:on\s+)?([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})", norm, re.I)
    if m_end:
        mon = _MONTH_MAP.get(m_end.group(1).lower())
        if mon:
            try:
                parsed_end = date(int(m_end.group(3)), mon, int(m_end.group(2)))
                if abs((parsed_end - date.fromisoformat(cur_end)).days) <= 7:
                    cur_end = parsed_end.isoformat()
            except ValueError:
                pass

    out = [{
        "start": cur_start,
        "end": cur_end,
        "filed": filed,
        "val": round(rev_cur * 1e6, 2),
        "unit": "EUR",
        "source_sha256": sha,
        "source_url": safe_url,
    }]
    if rev_prev and rev_prev > 0:
        prev_yr = cal_yr - 1
        out.append({
            "start": f"{prev_yr:04d}-{s_md}",
            "end": f"{prev_yr:04d}-{e_md}",
            "filed": filed,
            "val": round(rev_prev * 1e6, 2),
            "unit": "EUR",
            "source_sha256": sha,
            "source_url": safe_url,
        })
    return sorted(out, key=lambda r: r["end"])


def parse_lpkf_release(
    text_or_bytes: bytes | str,
    *,
    filed: str,
    source_url: str,
    source_sha256: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Parse LPKF Laser & Electronics (LPK.DE) official Q1/H1/Q3/9M/FY reports (EUR millions, Dec FY).

    Returns {"quarters": [...], "nine_month": [...], "annual": [...]} so Q4 is derived strictly via FY - 9M.
    """
    safe_url = redact_url_secrets(source_url)
    assert_allowed_url(safe_url)
    if urllib.parse.urlsplit(safe_url).hostname != "www.lpkf.com":
        raise NonUsT04bError("IR_HOST_MISMATCH")
    text, sha = _coerce_doc_text_and_sha(text_or_bytes, source_sha256)
    norm = re.sub(r"\s+", " ", text)
    quarters: list[dict[str, Any]] = []
    nine_month: list[dict[str, Any]] = []
    annual: list[dict[str, Any]] = []

    # Pattern A: Q1 report ("Key Group figures after 3 months YYYY ... Revenue (EUR million) <cur> <prev>")
    m_q1 = re.search(
        r"Key\s+Group\s+figures\s+after\s+3\s+months\s+(20\d{2}).*?Revenue\s*\((?:EUR\s+million|Mio\.\s*EUR)\)\s*([\d.]+)\s+([\d.]+)",
        norm,
        re.I,
    )
    if m_q1:
        yr = int(m_q1.group(1))
        cur, prev = _parse_number(m_q1.group(2)), _parse_number(m_q1.group(3))
        if cur and cur > 0:
            quarters.append({"start": f"{yr}-01-01", "end": f"{yr}-03-31", "filed": filed, "val": round(cur * 1e6, 2), "unit": "EUR", "source_sha256": sha, "source_url": safe_url})
        if prev and prev > 0:
            quarters.append({"start": f"{yr - 1}-01-01", "end": f"{yr - 1}-03-31", "filed": filed, "val": round(prev * 1e6, 2), "unit": "EUR", "source_sha256": sha, "source_url": safe_url})

    # Pattern B: H1 report standalone Q2 ("In the second quarter, revenue fell from EUR <prev> million to EUR <cur> million" or "rose from")
    m_h1_yr = re.search(r"Key\s+Group\s+figures\s+after\s+6\s+months\s+(20\d{2})", norm, re.I)
    if m_h1_yr:
        yr = int(m_h1_yr.group(1))
        m_q2 = re.search(
            r"In\s+the\s+second\s+quarter,\s+revenue\s+(?:fell|rose|increased|decreased)\s+from\s+EUR\s*([\d.]+)\s+million\s+to\s+EUR\s*([\d.]+)\s+million",
            norm,
            re.I,
        )
        if m_q2:
            prev, cur = _parse_number(m_q2.group(1)), _parse_number(m_q2.group(2))
            if cur and cur > 0:
                quarters.append({"start": f"{yr}-04-01", "end": f"{yr}-06-30", "filed": filed, "val": round(cur * 1e6, 2), "unit": "EUR", "source_sha256": sha, "source_url": safe_url})
            if prev and prev > 0:
                quarters.append({"start": f"{yr - 1}-04-01", "end": f"{yr - 1}-06-30", "filed": filed, "val": round(prev * 1e6, 2), "unit": "EUR", "source_sha256": sha, "source_url": safe_url})

    # Pattern C: 9M/Q3 report (both 9M cumulative and standalone Q3)
    m_9m = re.search(
        r"Key\s+Group\s+figures\s+after\s+9\s+months\s+(20\d{2}).*?Revenue\s*\((?:Mio\.\s*EUR|EUR\s+million)\)\s*([\d.]+)\s+([\d.]+)",
        norm,
        re.I,
    )
    if m_9m:
        yr = int(m_9m.group(1))
        cur9, prev9 = _parse_number(m_9m.group(2)), _parse_number(m_9m.group(3))
        if cur9 and cur9 > 0:
            nine_month.append({"start": f"{yr}-01-01", "end": f"{yr}-09-30", "filed": filed, "val": round(cur9 * 1e6, 2), "unit": "EUR", "source_sha256": sha, "source_url": safe_url})
        if prev9 and prev9 > 0:
            nine_month.append({"start": f"{yr - 1}-01-01", "end": f"{yr - 1}-09-30", "filed": filed, "val": round(prev9 * 1e6, 2), "unit": "EUR", "source_sha256": sha, "source_url": safe_url})
        m_q3 = re.search(
            r"In\s+the\s+third\s+quarter\s+of\s+(20\d{2}),\s+the\s+LPKF\s+Group\s+generated\s+consolidated\s+revenue\s+of\s+EUR\s*([\d.]+)\s+million.*?\(EUR\s*([\d.]+)\s+million\)",
            norm,
            re.I,
        )
        if m_q3:
            q3_yr = int(m_q3.group(1))
            cur3, prev3 = _parse_number(m_q3.group(2)), _parse_number(m_q3.group(3))
            if cur3 and cur3 > 0:
                quarters.append({"start": f"{q3_yr}-07-01", "end": f"{q3_yr}-09-30", "filed": filed, "val": round(cur3 * 1e6, 2), "unit": "EUR", "source_sha256": sha, "source_url": safe_url})
            if prev3 and prev3 > 0:
                quarters.append({"start": f"{q3_yr - 1}-07-01", "end": f"{q3_yr - 1}-09-30", "filed": filed, "val": round(prev3 * 1e6, 2), "unit": "EUR", "source_sha256": sha, "source_url": safe_url})

    # Pattern D: Annual Report Consolidated Revenue table ("CONSOLIDATED REVENUE AS OF 31 DECEMBER 2025 in EUR million 2021 2022 2023 2024 2025 Revenue ...")
    m_fy = re.search(
        r"CONSOLIDATED\s+REVENUE\s+AS\s+OF\s+31\s+DECEMBER\s+(20\d{2})\s+in\s+EUR\s+million\s+((?:20\d{2}\s+){2,6})Revenue\s+((?:[\d.]+\s+){2,6})",
        norm,
        re.I,
    )
    if m_fy:
        yrs = [int(y) for y in re.findall(r"20\d{2}", m_fy.group(2))]
        vals = [_parse_number(v) for v in re.findall(r"[\d.]+", m_fy.group(3))]
        for yr, val in zip(yrs, vals[: len(yrs)]):
            if val and val > 0:
                annual.append({"start": f"{yr}-01-01", "end": f"{yr}-12-31", "filed": filed, "val": round(val * 1e6, 2), "unit": "EUR", "source_sha256": sha, "source_url": safe_url})

    if not (quarters or nine_month or annual):
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    return {"quarters": quarters, "nine_month": nine_month, "annual": annual}


def parse_sivers_release(
    text_or_bytes: bytes | str,
    *,
    filed: str,
    source_url: str,
    source_sha256: str | None = None,
) -> list[dict[str, Any]]:
    """Parse Sivers Semiconductors (SIVE.ST) Cision HTML press release or Interim Report PDF (SEK millions)."""
    safe_url = redact_url_secrets(source_url)
    assert_allowed_url(safe_url)
    if urllib.parse.urlsplit(safe_url).hostname not in ("news.cision.com", "mb.cision.com", "www.sivers-semiconductors.com"):
        raise NonUsT04bError("IR_HOST_MISMATCH")
    text, sha = _coerce_doc_text_and_sha(text_or_bytes, source_sha256)
    if "<html" in text.lower() or "<body" in text.lower() or "<p>" in text.lower():
        text = _clean_html_text(text)
    norm = re.sub(r"\s+", " ", text)

    m_q = re.search(r"(?:Interim\s+Report\s+Q([1-4])\s+(20\d{2})|Reports\s+Q([1-4])\s+(20\d{2})\s+Results)", norm, re.I)
    if not m_q:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    qn = int(m_q.group(1) or m_q.group(3))
    yr = int(m_q.group(2) or m_q.group(4))

    m_sales = re.search(r"Net\s+sales\s+amounted\s+to\s+SEK\s*([\d,]+(?:\.\d+)?)\s*m\s*\(([\d,]+(?:\.\d+)?)\)", norm, re.I)
    if not m_sales:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    cur_m = _parse_number(m_sales.group(1))
    prev_m = _parse_number(m_sales.group(2))
    if not cur_m or cur_m <= 0:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")

    q_start, q_end = _quarter_dates(yr, qn)
    out = [{
        "start": q_start,
        "end": q_end,
        "filed": filed,
        "val": round(cur_m * 1e6, 2),
        "unit": "SEK",
        "source_sha256": sha,
        "source_url": safe_url,
    }]
    if prev_m and prev_m > 0:
        p_start, p_end = _quarter_dates(yr - 1, qn)
        out.append({
            "start": p_start,
            "end": p_end,
            "filed": filed,
            "val": round(prev_m * 1e6, 2),
            "unit": "SEK",
            "source_sha256": sha,
            "source_url": safe_url,
        })
    return sorted(out, key=lambda r: r["end"])


def _hps_quarter_bounds(year: int, qn: int) -> tuple[str, str]:
    """HPS uses 13-week fiscal quarters (last Saturday of Mar/Jun/Sep) and Dec 31 for Q4."""
    if qn == 4:
        # Q4 starts day after Q3 end (last Saturday of Sep) and ends Dec 31
        _, q3_end = _hps_quarter_bounds(year, 3)
        return (date.fromisoformat(q3_end) + timedelta(days=1)).isoformat(), f"{year:04d}-12-31"
    end_month = qn * 3
    # Last Saturday of end_month
    last_day = date(year, end_month, 31 if end_month == 3 else 30)
    offset = (last_day.weekday() - 5) % 7
    q_end = last_day - timedelta(days=offset)
    if qn == 1:
        q_start = date(year, 1, 1)
    else:
        _, prev_end = _hps_quarter_bounds(year, qn - 1)
        q_start = date.fromisoformat(prev_end) + timedelta(days=1)
    return q_start.isoformat(), q_end.isoformat()


def parse_hps_report(
    text_or_bytes: bytes | str,
    *,
    filed: str,
    source_url: str,
    source_sha256: str | None = None,
) -> list[dict[str, Any]]:
    """Parse Hammond Power Solutions (HPS-A.TO) official MD&A `Summary of quarterly financial information` (CAD thousands)."""
    safe_url = redact_url_secrets(source_url)
    assert_allowed_url(safe_url)
    if urllib.parse.urlsplit(safe_url).hostname != "www.hammondpowersolutions.com":
        raise NonUsT04bError("IR_HOST_MISMATCH")
    text, sha = _coerce_doc_text_and_sha(text_or_bytes, source_sha256)
    norm = re.sub(r"\s+", " ", text)

    m_sec = re.search(r"Summary\s+of\s+quarterly\s+financial\s+information\s*\(unaudited\)(.{0,900})", norm, re.I)
    if not m_sec:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    block = m_sec.group(1)

    out: list[dict[str, Any]] = []
    for m_yr in re.finditer(
        r"Fiscal\s+(20\d{2})\s+Quarters\s+((?:Q[1-4](?:,\s*20\d{2})?\s+){1,4})(?:YTD\s+)?(?:Total\s+)?Sales\s+((?:\$\s*[\d,]+\s*){1,5})",
        block,
        re.I,
    ):
        yr = int(m_yr.group(1))
        q_nums = [int(q) for q in re.findall(r"Q([1-4])", m_yr.group(2))]
        amounts = [_parse_number(a) for a in re.findall(r"\$\s*([\d,]+)", m_yr.group(3))]
        for qn, amt_k in zip(q_nums, amounts[: len(q_nums)]):
            if amt_k is None or amt_k <= 0:
                continue
            q_start, q_end = _hps_quarter_bounds(yr, qn)
            out.append({
                "start": q_start,
                "end": q_end,
                "filed": filed,
                "val": round(amt_k * 1000.0, 2),
                "unit": "CAD",
                "source_sha256": sha,
                "source_url": safe_url,
            })
    if not out:
        raise NonUsT04bError("IR_FORMAT_UNSUPPORTED")
    return sorted(out, key=lambda r: r["end"])


# ---------------------------------------------------------------- 5. Coverage summary
def summarize_t04b_coverage(
    results_by_symbol: Mapping[str, Mapping[str, Any]],
    target_symbols: Iterable[str] = T04B_REMAINING_ISSUERS,
) -> dict[str, Any]:
    """Coverage n/N table with a named reason per issuer missing a quarterly `revenue_trend_basis`."""
    ordered = sorted({s.upper() for s in target_symbols})
    ok_symbols: list[str] = []
    missing_reasons: dict[str, str] = {}
    by_reason: dict[str, int] = {}
    for sym in ordered:
        rec = results_by_symbol.get(sym)
        if isinstance(rec, Mapping) and rec.get("status") == "OK" and rec.get("revenue_trend_basis") is not None:
            ok_symbols.append(sym)
        else:
            reason = str(rec.get("reason")) if isinstance(rec, Mapping) and rec.get("reason") else "NO_PUBLIC_QUARTERLY"
            missing_reasons[sym] = reason
            by_reason[reason] = by_reason.get(reason, 0) + 1
    n = len(ordered)
    ok_n = len(ok_symbols)
    return {
        "schema": "t04b-nonus-coverage-v1",
        "target_count": n,
        "quarterly_ok_count": ok_n,
        "quarterly_ratio": f"{ok_n}/{n}",
        "ok_symbols": ok_symbols,
        "missing_reasons": missing_reasons,
        "by_reason": dict(sorted(by_reason.items())),
    }
