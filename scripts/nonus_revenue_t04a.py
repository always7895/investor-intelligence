#!/usr/bin/env python3
"""T04a Non-US 1 revenue collector: SEC 20-F/40-F/6-K (NO_SERIES_IFRS) and TWSE/TPEx OpenAPI monthly revenue.

Scope:
- T03 NO_SERIES_IFRS bucket: ASX, CCJ, NBIS, POET, TSM (SEC companyfacts ifrs-full + www.sec.gov 6-K exhibits only).
- Taiwan NO_SEC_IDENTITY bucket: 3006.TW, 3363.TWO, 3661.TW, 5351.TWO, 6451.TW (TWSE/TPEx official OpenAPI monthly
  revenue aggregated to complete calendar quarters; never interpolates missing months).
- ADR identity map (config/option-adr-map-v1.json): TSM <-> 2330.TW (5:1), ASX <-> 3711.TW (2:1) kept as separate
  identities with ADR ratio recorded for T08; prices are never converted here.

Host allowlist (openapi.twse.com.tw, www.tpex.org.tw, data.sec.gov, www.sec.gov) lives ONLY in this module and its
rights pin config (config/nonus-revenue-rights-v1.json); scripts/sec_core_b32.py ALLOWED_HOSTS stays SEC-only.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
import hashlib
import html
import json
import math
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Iterable, Mapping

import bottleneck_top20_v3 as rank
import revenue_trend
import sec_core_b32 as sec_b32
import sec_core_b33 as sec_b33

ROOT = Path(__file__).resolve().parents[1]
RIGHTS_PIN_PATH = ROOT / "config" / "nonus-revenue-rights-v1.json"
ADR_MAP_PATH = ROOT / "config" / "option-adr-map-v1.json"

ALLOWED_HOSTS = frozenset(("data.sec.gov", "www.sec.gov", "openapi.twse.com.tw", "www.tpex.org.tw"))
TWSE_MONTHLY_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"
TPEX_MONTHLY_URL = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"
TW_ENDPOINTS = {"TW": ("TWSE", TWSE_MONTHLY_URL), "TWO": ("TPEX", TPEX_MONTHLY_URL)}
IFRS_REVENUE_TAGS = (("ifrs-full", "Revenue"), ("ifrs-full", "RevenueFromContractsWithCustomers"))
T04A_FPI_ISSUERS = {"ASX": 1122411, "CCJ": 1009001, "NBIS": 1513845, "POET": 1437424, "TSM": 1046179}
T04A_TW_ISSUERS = ("3006.TW", "3363.TWO", "3661.TW", "5351.TWO", "6451.TW")   # the static list of v3.5.8: the fallback before the first pool


def tw_issuers(root: Path) -> tuple[str, ...]:
    """v3.5.9: Taiwan issuers the collector follows: the pool's Taiwan members and waiting candidates, the static five without a pool."""
    import active_pool
    return tuple(active_pool.tw_symbols(root)) or (T04A_TW_ISSUERS if active_pool.load(root) is None else ())


def fpi_issuers(root: Path) -> dict[str, int]:
    """v3.8.0: the 6-K filers whose quarters are collected: static FPI pool members plus any dynamically detected IFRS/FPI pool member with cached companyfacts/PIT facts; all five static defaults without a pool."""
    import active_pool
    import pit_store
    pool = active_pool.load(root)
    if pool is None:
        return dict(T04A_FPI_ISSUERS)
    syms = set(active_pool.symbols(root))
    out: dict[str, int] = {t: c for t, c in T04A_FPI_ISSUERS.items() if t in syms}
    cache_base = Path(root).resolve().parent / "Cache"
    ciks_dir, pit_dir = cache_base / "sec_companyfacts" / "ciks", cache_base / "sec_pit"
    for member in pool.get("members", []):
        sym = str(member.get("symbol") or "").upper()
        cik = member.get("cik")
        if not sym or sym in out or cik is None:
            continue
        try:
            cik_int = int(cik)
        except (TypeError, ValueError):
            continue
        facts = None
        bulk = ciks_dir / f"CIK{cik_int:010d}.json"
        if bulk.is_file():
            try:
                facts = json.loads(bulk.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                facts = None
        if facts is None and pit_dir.is_dir():
            rec = pit_store.read(pit_dir, cik_int)
            if rec and isinstance(rec.get("facts"), dict):
                facts = {"cik": cik_int, "facts": rec["facts"]}
        if facts and sec_b33._is_ifrs_or_fpi(facts):
            out[sym] = cik_int
    return out

FAIR_INTERVAL_S = 0.22  # <= 4.5 req/s (well below SEC 8 req/s cap)
MAX_BODY_BYTES = 12_000_000
_LAST_FETCH = 0.0

_MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_QUARTER_BOUNDS = {
    1: ("01-01", "03-31"),
    2: ("04-01", "06-30"),
    3: ("07-01", "09-30"),
    4: ("10-01", "12-31"),
}
_QUARTER_MONTHS = {
    1: ("01", "02", "03"),
    2: ("04", "05", "06"),
    3: ("07", "08", "09"),
    4: ("10", "11", "12"),
}


class NonUsSourceError(RuntimeError):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_rights_pins(path: Path = RIGHTS_PIN_PATH) -> dict[str, dict[str, Any]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("schema") != "nonus-revenue-rights-v1" or not isinstance(doc.get("sources"), list):
        raise NonUsSourceError("RIGHTS_PIN_SCHEMA_INVALID")
    out: dict[str, dict[str, Any]] = {}
    for row in doc["sources"]:
        if row.get("module") not in (None, "t04a"):
            continue
        sid = row.get("source_id")
        hosts = row.get("allowed_hosts")
        if not isinstance(sid, str) or not isinstance(hosts, list) or not set(hosts).issubset(ALLOWED_HOSTS):
            raise NonUsSourceError("RIGHTS_PIN_HOST_INVALID")
        if row.get("terms_review_status") != "approved":
            raise NonUsSourceError("RIGHTS_PIN_UNAPPROVED")
        out[sid] = row
    return out


def load_adr_identity_map(path: Path = ADR_MAP_PATH) -> dict[str, dict[str, Any]]:
    """Map both ADR and local Taiwan symbols to separate-identity ADR ratio records for T08 (no price conversion)."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for local_symbol, row in (doc.get("listings") or {}).items():
        adr = str(row.get("adr", "")).strip().upper()
        ratio = row.get("ratio")
        if not adr or not isinstance(ratio, (int, float)) or isinstance(ratio, bool) or ratio <= 0:
            continue
        src = row.get("source") or {}
        rec = {
            "adr_symbol": adr,
            "local_symbol": local_symbol.upper(),
            "adr_ratio": ratio,
            "shares_per_adr": ratio,
            "separate_identity": True,
            "price_converted": False,
            "source_form": src.get("form"),
            "source_filed": src.get("filed"),
        }
        out[adr] = rec
        out[local_symbol.upper()] = rec
    return out


def assert_allowed_url(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if (parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS
            or parts.username or parts.password or parts.port not in (None, 443) or parts.fragment):
        raise NonUsSourceError("NONUS_HOST_NOT_ALLOWED")


class _SameAllowedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        assert_allowed_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_public_bytes(url: str, *, timeout: int = 30) -> tuple[bytes, str]:
    """Rate-limited HTTPS GET restricted strictly to ALLOWED_HOSTS; returns (raw_bytes, sha256)."""
    global _LAST_FETCH
    assert_allowed_url(url)
    host = urllib.parse.urlsplit(url).hostname or ""
    if host.endswith("sec.gov"):
        ua = sec_b32.declared_agent()  # never printed or persisted
    else:
        ua = "InvestorIntelligence-T04a/1.0 (public exchange OpenAPI)"
    delay = _LAST_FETCH + FAIR_INTERVAL_S - time.monotonic()
    if delay > 0:
        time.sleep(delay)
    _LAST_FETCH = time.monotonic()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SameAllowedRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json,text/html,*/*",
                                               "Accept-Encoding": "identity"}, method="GET")
    with opener.open(req, timeout=timeout) as resp:
        if resp.getcode() != 200:
            raise NonUsSourceError("NONUS_HTTP_UNEXPECTED_STATUS")
        raw = resp.read(MAX_BODY_BYTES + 1)
        if len(raw) > MAX_BODY_BYTES:
            raise NonUsSourceError("NONUS_BODY_TOO_LARGE")
    return raw, _sha256(raw)


def _quarter_dates(year: int, quarter: int) -> tuple[str, str]:
    s_md, e_md = _QUARTER_BOUNDS[quarter]
    return f"{year:04d}-{s_md}", f"{year:04d}-{e_md}"


def _parse_number(text: str) -> float | None:
    cleaned = text.replace(",", "").replace("$", "").replace("NT", "").replace("US", "").replace("CA", "").strip()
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


def _extract_html_tables(raw_html: str) -> list[list[list[str]]]:
    tables: list[list[list[str]]] = []
    for tm in re.finditer(r"(?is)<table\b[^>]*>(.*?)</table>", raw_html):
        rows: list[list[str]] = []
        for rm in re.finditer(r"(?is)<tr\b[^>]*>(.*?)</tr>", tm.group(1)):
            cells: list[str] = []
            for cm in re.finditer(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]>", rm.group(1)):
                txt = re.sub(r"<[^>]+>", " ", cm.group(1))
                txt = html.unescape(txt).replace("\xa0", " ").replace("\u200b", " ")
                txt = re.sub(r"\s+", " ", txt).strip()
                if txt:
                    cells.append(txt)
            if cells:
                rows.append(cells)
        if rows:
            tables.append(rows)
    return tables


# ---------------------------------------------------------------- 1. SEC ifrs-full companyfacts
def extract_ifrs_companyfacts(facts: dict[str, Any], source_sha256: str, *, report_day: date) -> dict[str, Any]:
    """Extract annual and any quarterly ifrs-full revenue facts (Revenue, RevenueFromContractsWithCustomers)."""
    fact_root = facts.get("facts", {}) if isinstance(facts, dict) else {}
    ifrs = fact_root.get("ifrs-full") or {}
    annual_rows: list[dict[str, Any]] = []
    currencies: list[str] = []
    for _, tag in IFRS_REVENUE_TAGS:
        units = (ifrs.get(tag) or {}).get("units", {})
        if not isinstance(units, dict):
            continue
        for unit, rows in units.items():
            if not isinstance(unit, str) or not revenue_trend.CURRENCY.fullmatch(unit) or not isinstance(rows, list):
                continue
            if unit not in currencies:
                currencies.append(unit)
            for row in rank._latest_facts(rows, duration=True):
                start, end = row.get("start"), row.get("end")
                if not (rank._canonical_day(start) and rank._canonical_day(end)):
                    continue
                days = (date.fromisoformat(end) - date.fromisoformat(start)).days
                if 330 <= days <= 385 and row["val"] > 0:
                    annual_rows.append({
                        "tag": f"ifrs-full:{tag}", "start": start, "end": end,
                        "filed": row["filed"], "val": float(row["val"]), "unit": unit,
                        "form": row.get("form"), "accession": row.get("accn"),
                    })
    annual_rows.sort(key=lambda r: (r["end"], r["filed"]), reverse=True)
    # Try building a quarterly series directly from ifrs-full if quarterly rows exist.
    ifrs_only = {"cik": facts.get("cik"), "facts": {"ifrs-full": {t: ifrs[t] for _, t in IFRS_REVENUE_TAGS if t in ifrs}}}
    q_direct = sec_b33.derive_quarterly_revenue(ifrs_only, source_sha256, report_day=report_day)
    # Prefer non-USD reporting currency if listed alongside USD (e.g. TWD for TSM/ASX, CAD for CCJ).
    primary_currency = next((c for c in currencies if c != "USD"), currencies[0] if currencies else None)
    return {
        "primary_currency": primary_currency,
        "currencies": currencies,
        "annual_rows": annual_rows[:6],
        "direct_quarterly": q_direct,
    }


# ---------------------------------------------------------------- 2. SEC 6-K exhibit parsers (www.sec.gov only)
def _parse_date_token(token: str) -> date | None:
    token = token.strip().replace(",", "")
    # e.g. "30-Sep-26" or "31-Dec-25"
    m = re.fullmatch(r"(\d{1,2})-([A-Za-z]{3,9})-(\d{2,4})", token)
    if m:
        day_n, mon_s, yr_s = int(m.group(1)), m.group(2).lower(), m.group(3)
        mon = _MONTH_MAP.get(mon_s)
        yr = int(yr_s) + (2000 if len(yr_s) == 2 else 0)
        if mon:
            try:
                return date(yr, mon, day_n)
            except ValueError:
                return None
    # e.g. "September 30 2026" or "Sep 30 2026"
    m2 = re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})\s+(\d{4})", token)
    if m2:
        mon = _MONTH_MAP.get(m2.group(1).lower())
        if mon:
            try:
                return date(int(m2.group(3)), mon, int(m2.group(2)))
            except ValueError:
                return None
    return None


def _quarter_start_for_end(end_dt: date) -> str:
    # Standard calendar quarter end -> exact quarter start; else end - 90d
    for q, (s_md, e_md) in _QUARTER_BOUNDS.items():
        if end_dt.strftime("%m-%d") == e_md:
            return f"{end_dt.year:04d}-{s_md}"
    return (end_dt - timedelta(days=90)).isoformat()


def parse_sec_6k_exhibit(
    raw_bytes: bytes,
    *,
    filed: str,
    source_url: str,
    accession: str = "",
    default_currency: str | None = None,
) -> list[dict[str, Any]]:
    """Parse quarterly revenue observations from an official www.sec.gov 6-K exhibit HTML.

    Supports four primary FPI disclosure patterns without guessing:
      1. Multi-quarter summary table with Year + Q1..Q4 headers (e.g. CCJ MD&A Highlights, CAD millions).
      2. Multi-quarter table with explicit quarter-end dates (e.g. POET 5-quarter table, USD).
      3. Comparative 'Three months ended <Month Day>' table (e.g. NBIS quarterly results, USD millions).
      4. Headline consolidated quarterly revenue press release (e.g. TSM NT$ billion, ASX NT$ million).
    """
    assert_allowed_url(source_url)
    if urllib.parse.urlsplit(source_url).hostname != "www.sec.gov":
        raise NonUsSourceError("SEC_6K_HOST_MUST_BE_WWW_SEC_GOV")
    sha = _sha256(raw_bytes)
    text_html = raw_bytes.decode("utf-8", errors="replace")
    plain = _clean_html_text(text_html)
    tables = _extract_html_tables(text_html)
    results: dict[str, dict[str, Any]] = {}

    def record(start: str, end: str, val: float, unit: str) -> None:
        if not (math.isfinite(val) and val > 0 and revenue_trend.CURRENCY.fullmatch(unit)):
            return
        if not (rank._canonical_day(start) and rank._canonical_day(end) and rank._canonical_day(filed)):
            return
        span = (date.fromisoformat(end) - date.fromisoformat(start)).days
        if not 80 <= span <= 100 or filed < end:
            return
        results[end] = {
            "start": start, "end": end, "filed": filed, "val": float(val),
            "unit": unit, "accession": accession, "source_url": source_url, "source_sha256": sha,
        }

    # Pattern 0: Explicit consolidated quarterly press-release headlines (TSM & ASX) take precedence over sub-segment tables.
    plain_one = re.sub(r"\s+", " ", plain)
    m_tsm = re.search(r"(?i)consolidated\s+revenue\s+of\s+NT\$\s*([\d,]+(?:\.\d+)?)\s*(billion|million)", plain_one)
    if m_tsm:
        amt = _parse_number(m_tsm.group(1))
        scale = 1e9 if m_tsm.group(2).lower() == "billion" else 1e6
        m_q = re.search(r"(?i)\b(first|second|third|fourth)\s+quarter\b", plain_one[:1500])
        m_yr = re.search(r"\b(20\d{2})\b", plain_one[:1000])
        q_word = {"first": 1, "second": 2, "third": 3, "fourth": 4}
        if amt and m_q and m_yr:
            qn = q_word[m_q.group(1).lower()]
            yr = int(m_yr.group(1))
            f_dt = date.fromisoformat(filed)
            if qn == 4 and yr == f_dt.year and f_dt.month <= 3:
                yr -= 1
            q_s, q_e = _quarter_dates(yr, qn)
            record(q_s, q_e, round(amt * scale, 2), "TWD")
            return sorted(results.values(), key=lambda r: r["end"])

    m_asx = re.search(r"(?i)net\s+revenues\s+of\s+NT\$\s*([\d,]+(?:\.\d+)?)\s*(million|billion)\s+for\s+([1-4])Q(\d{2})", plain_one)
    if m_asx:
        amt = _parse_number(m_asx.group(1))
        scale = 1e9 if m_asx.group(2).lower() == "billion" else 1e6
        qn = int(m_asx.group(3))
        yr = 2000 + int(m_asx.group(4))
        if amt:
            q_s, q_e = _quarter_dates(yr, qn)
            record(q_s, q_e, round(amt * scale, 2), "TWD")
            return sorted(results.values(), key=lambda r: r["end"])

    # Pattern 1: CCJ-style multi-quarter Highlights table (Year row + Q3/Q2/Q1/Q4 row + Revenue row)
    for rows in tables:
        if len(rows) < 3 or len(rows) > 35:
            continue
        q_row_idx = None
        for idx, row in enumerate(rows[:4]):
            q_tokens = [c.upper() for c in row if re.fullmatch(r"Q[1-4]", c.strip(), re.I)]
            if len(q_tokens) >= 4:
                q_row_idx = idx
                break
        if q_row_idx is None:
            continue
        q_tokens = [c.upper() for c in rows[q_row_idx] if re.fullmatch(r"Q[1-4]", c.strip(), re.I)]
        years = [int(c) for r in rows[: q_row_idx + 1] for c in r if re.fullmatch(r"20\d{2}", c.strip())]
        if not years:
            continue
        # Infer decreasing year sequence from first year across Q3, Q2, Q1, Q4, ...
        header_flat = " ".join(" ".join(r) for r in rows[: q_row_idx + 1])
        scale = 1e6 if re.search(r"(?i)millions", header_flat) else (1e3 if re.search(r"(?i)thousands", header_flat) else 1.0)
        if re.search(r"(?i)canadian\s+dollars|CAD|C\$", plain[:8000]):
            unit = "CAD"
        elif re.search(r"(?i)NT\$|New\s+Taiwan", header_flat):
            unit = "TWD"
        elif re.search(r"(?i)U\.?S\.?\s*dollars|USD|US\$", header_flat):
            unit = "USD"
        else:
            unit = default_currency or "USD"
        cur_year = years[0]
        periods: list[tuple[int, int]] = []
        prev_q: int | None = None
        for tok in q_tokens:
            qn = int(tok[1])
            if prev_q is not None and qn > prev_q:
                cur_year -= 1
            periods.append((cur_year, qn))
            prev_q = qn
        for row in rows[q_row_idx + 1:]:
            if not row or not re.fullmatch(r"(?i)(?:total\s+|net\s+)?revenues?", row[0].strip()):
                continue
            nums = [_parse_number(c) for c in row[1:]]
            nums = [n for n in nums if n is not None]
            if len(nums) >= len(periods):
                for (yr, qn), num in zip(periods, nums):
                    q_s, q_e = _quarter_dates(yr, qn)
                    record(q_s, q_e, num * scale, unit)
                break
        if results:
            return sorted(results.values(), key=lambda r: r["end"])

    # Pattern 2: POET-style multi-quarter table with explicit quarter-end date cells
    for rows in tables:
        if len(rows) < 2 or len(rows) > 40:
            continue
        date_row_idx = None
        parsed_dates: list[date] = []
        for idx, row in enumerate(rows[:5]):
            dts = [d for c in row if (d := _parse_date_token(c)) is not None]
            if len(dts) >= 4:
                date_row_idx = idx
                parsed_dates = dts
                break
        if date_row_idx is None:
            continue
        header_flat = " ".join(" ".join(r) for r in rows[: date_row_idx + 1])
        scale = 1e6 if re.search(r"(?i)in\s+millions|\$M\b", header_flat) else (1e3 if re.search(r"(?i)in\s+thousands", header_flat) else 1.0)
        unit = "USD" if re.search(r"(?i)U\.?S\.?\s*dollars|USD|US\$", header_flat) else (default_currency or "USD")
        for row in rows[date_row_idx + 1:]:
            if not row or not re.fullmatch(r"(?i)(?:total\s+|net\s+)?revenues?", row[0].strip()):
                continue
            nums = [n for c in row[1:] if (n := _parse_number(c)) is not None]
            if len(nums) >= len(parsed_dates):
                for dt, num in zip(parsed_dates, nums):
                    record(_quarter_start_for_end(dt), dt.isoformat(), num * scale, unit)
                break
        if results:
            return sorted(results.values(), key=lambda r: r["end"])

    # Pattern 3: Comparative "Three months ended <Month Day>" table (e.g. NBIS)
    for rows in tables:
        if len(rows) < 3 or len(rows) > 40:
            continue
        header_rows = rows[:6]
        header_flat = " ".join(" ".join(r) for r in header_rows)
        m_period = re.search(r"(?i)three\s+months\s+ended\s+([A-Za-z]{3,9})\.?\s+(\d{1,2})", header_flat)
        if not m_period:
            continue
        mon = _MONTH_MAP.get(m_period.group(1).lower())
        day_n = int(m_period.group(2))
        if not mon:
            continue
        # Extract the first two distinct years belonging to the "Three months ended" section
        years_found: list[int] = []
        for r in header_rows:
            row_yrs = [int(re.sub(r"\D", "", c)) for c in r if re.fullmatch(r"20\d{2}\*?", c.strip())]
            if len(row_yrs) >= 2:
                years_found = row_yrs[:2]
                break
        if len(years_found) < 2:
            continue
        scale = 1e6 if re.search(r"(?i)millions", header_flat) else (1e3 if re.search(r"(?i)thousands", header_flat) else 1.0)
        if re.search(r"(?i)U\.?S\.?\s*dollars|USD|US\$", header_flat):
            unit = "USD"
        elif re.search(r"(?i)NT\$|New\s+Taiwan", header_flat):
            unit = "TWD"
        elif re.search(r"(?i)CAD|Canadian", header_flat):
            unit = "CAD"
        else:
            unit = default_currency or "USD"
        for row in rows:
            if not row or not re.fullmatch(r"(?i)(?:total\s+|net\s+)?revenues?", row[0].strip()):
                continue
            nums = [n for c in row[1:] if (n := _parse_number(c)) is not None]
            if len(nums) >= 2:
                for yr, num in zip(years_found, nums[:2]):
                    try:
                        end_dt = date(yr, mon, day_n)
                    except ValueError:
                        continue
                    record(_quarter_start_for_end(end_dt), end_dt.isoformat(), num * scale, unit)
                break
        if results:
            return sorted(results.values(), key=lambda r: r["end"])

    return []


def build_basis_from_quarters(
    observations: Iterable[Mapping[str, Any]],
    *,
    report_day: date,
    source_label: str,
    source_url: str,
    adr_identity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble a T03-identical `revenue_trend_basis` + `revenue_trend` from verified quarterly observations."""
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
        prev = by_end.get(end)
        if prev is None or filed >= prev["filed"]:
            by_end[end] = {
                "start": start, "end": end, "filed": filed, "val": float(val),
                "unit": unit, "source_sha256": sha, "source_url": row.get("source_url") or source_url,
            }
    if not by_end:
        return {
            "status": "UNAVAILABLE", "reason": "NO_QUARTERLY_OBSERVATIONS",
            "quarter_end": None, "currency": None, "quarter_count": 0,
            "revenue_trend_basis": None, "revenue_trend": None,
            **({"adr_identity": adr_identity} if adr_identity else {}),
        }
    latest = max(by_end)
    unit = by_end[latest]["unit"]
    same_unit = {e: r for e, r in by_end.items() if r["unit"] == unit}
    quarters = revenue_trend.quarters_of({e: r["val"] for e, r in same_unit.items()}, latest)
    if not quarters:
        reason = "TOO_FEW_QUARTERS" if len(same_unit) < revenue_trend.QUARTERS else "GAP"
        return {
            "status": "UNAVAILABLE", "reason": reason,
            "quarter_end": latest, "currency": unit, "quarter_count": len(same_unit),
            "revenue_trend_basis": None, "revenue_trend": None,
            **({"adr_identity": adr_identity} if adr_identity else {}),
        }
    current = same_unit[latest]
    year_ago = rank._near(same_unit, latest, 364)
    yoy = (current["val"] / year_ago["val"] - 1) if (year_ago and year_ago["val"] > 0) else None
    previous = rank._near(same_unit, latest, 91)
    prev_year_ago = rank._near(same_unit, previous["end"], 364) if previous else None
    yoy_prev = (previous["val"] / prev_year_ago["val"] - 1) if (previous and prev_year_ago and prev_year_ago["val"] > 0) else None

    operands = [
        [{"start": same_unit[q["end"]]["start"], "end": q["end"],
          "filed": same_unit[q["end"]]["filed"], "val": same_unit[q["end"]]["val"], "unit": unit}]
        for q in quarters
    ]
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
            "status": "UNAVAILABLE", "reason": "BASIS_VALIDATION_FAILED",
            "quarter_end": latest, "currency": unit, "quarter_count": len(same_unit),
            "revenue_trend_basis": None, "revenue_trend": None,
            **({"adr_identity": adr_identity} if adr_identity else {}),
        }
    age = (report_day - date.fromisoformat(latest)).days
    if age < 0 or age > revenue_trend.MAX_ANCHOR_DAYS:
        return {
            "status": "UNAVAILABLE", "reason": "STALE_ANCHOR",
            "quarter_end": latest, "currency": unit, "quarter_count": len(same_unit),
            "revenue_trend_basis": None, "revenue_trend": None,
            **({"adr_identity": adr_identity} if adr_identity else {}),
        }
    fund_stub = {"source": source_label, "source_url": current["source_url"], "revenue_trend_basis": clean_basis}
    tr = revenue_trend.build(fund_stub, report_day, basis=clean_basis)
    if tr is None:
        return {
            "status": "UNAVAILABLE", "reason": "TREND_BUILD_FAILED",
            "quarter_end": latest, "currency": unit, "quarter_count": len(same_unit),
            "revenue_trend_basis": None, "revenue_trend": None,
            **({"adr_identity": adr_identity} if adr_identity else {}),
        }
    return {
        "status": "OK",
        "reason": None,
        "quarter_end": latest,
        "currency": unit,
        "quarter_count": len(same_unit),
        "source_sha256": current["source_sha256"],
        "exhibit_sha256_by_quarter": {q["end"]: same_unit[q["end"]]["source_sha256"] for q in quarters},
        "revenue_trend_basis": clean_basis,
        "revenue_trend": tr,
        **({"adr_identity": adr_identity} if adr_identity else {}),
    }


# ---------------------------------------------------------------- 3. TWSE / TPEx monthly revenue -> calendar quarters
def _roc_ym_to_iso(roc: str) -> str | None:
    roc = str(roc or "").strip()
    if not re.fullmatch(r"\d{4,5}", roc):
        return None
    year = int(roc[:-2]) + 1911
    month = int(roc[-2:])
    if not (1990 <= year <= 2100 and 1 <= month <= 12):
        return None
    return f"{year:04d}-{month:02d}"


def _roc_ymd_to_iso(roc: str) -> str | None:
    roc = str(roc or "").strip()
    if not re.fullmatch(r"\d{6,7}", roc):
        return None
    year = int(roc[:-4]) + 1911
    month = int(roc[-4:-2])
    day_n = int(roc[-2:])
    try:
        return date(year, month, day_n).isoformat()
    except ValueError:
        return None


def _shift_ym(ym: str, delta_months: int) -> str:
    yr, mo = int(ym[:4]), int(ym[5:7])
    idx = yr * 12 + (mo - 1) + delta_months
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def _month_end_day(ym: str) -> str:
    yr, mo = int(ym[:4]), int(ym[5:7])
    return f"{yr:04d}-{mo:02d}-{calendar.monthrange(yr, mo)[1]:02d}"


def parse_tw_monthly_feed(
    raw_bytes: bytes,
    *,
    source_id: str,
    source_url: str,
    symbols: Iterable[str],
) -> dict[str, dict[str, Any]]:
    """Parse TWSE (t187ap05_L) or TPEx (mopsfin_t187ap05_O) OpenAPI JSON into verified monthly TWD observations.

    Amounts in TWSE/TPEx t187ap05 are reported in TWD thousands; multiplied by 1,000 into TWD.
    Records `source_sha256` of the exact fetched body and never invents missing months.
    """
    assert_allowed_url(source_url)
    sha = _sha256(raw_bytes)
    rows = json.loads(raw_bytes.decode("utf-8-sig"))
    if not isinstance(rows, list):
        raise NonUsSourceError("TW_FEED_SHAPE_INVALID")
    code_to_symbol: dict[str, str] = {}
    for sym in symbols:
        code, _, suffix = sym.upper().partition(".")
        if (source_id == "TWSE" and suffix == "TW") or (source_id == "TPEX" and suffix == "TWO"):
            code_to_symbol[code] = sym.upper()
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get("公司代號", "")).strip()
        symbol = code_to_symbol.get(code)
        if not symbol:
            continue
        ym = _roc_ym_to_iso(row.get("資料年月", ""))
        filed = _roc_ymd_to_iso(row.get("出表日期", ""))
        cur_k = _parse_number(str(row.get("營業收入-當月營收", "")))
        prev_k = _parse_number(str(row.get("營業收入-上月營收", "")))
        yago_k = _parse_number(str(row.get("營業收入-去年當月營收", "")))
        ytd_k = _parse_number(str(row.get("累計營業收入-當月累計營收", "")))
        ytd_prev_k = _parse_number(str(row.get("累計營業收入-去年累計營收", "")))
        yoy_pct = _parse_number(str(row.get("營業收入-去年同月增減(%)", "")))
        ytd_yoy_pct = _parse_number(str(row.get("累計營業收入-前期比較增減(%)", "")))
        if not ym or not filed or cur_k is None or cur_k <= 0:
            continue
        # Ensure filed >= month end (exchange table publish date is always after month close, typically ~10th-17th).
        if filed < _month_end_day(ym):
            continue
        months: dict[str, dict[str, Any]] = {
            ym: {"ym": ym, "revenue_twd": round(cur_k * 1000.0, 2), "filed": filed, "source_url": source_url, "source_sha256": sha}
        }
        if prev_k is not None and prev_k > 0:
            prev_ym = _shift_ym(ym, -1)
            months[prev_ym] = {"ym": prev_ym, "revenue_twd": round(prev_k * 1000.0, 2), "filed": filed, "source_url": source_url, "source_sha256": sha}
        if yago_k is not None and yago_k > 0:
            yago_ym = _shift_ym(ym, -12)
            months[yago_ym] = {"ym": yago_ym, "revenue_twd": round(yago_k * 1000.0, 2), "filed": filed, "source_url": source_url, "source_sha256": sha}
        out[symbol] = {
            "symbol": symbol,
            "code": code,
            "source_id": source_id,
            "source_url": source_url,
            "source_sha256": sha,
            "currency": "TWD",
            "latest_month": ym,
            "filed": filed,
            "monthly_revenue_twd": round(cur_k * 1000.0, 2),
            "monthly_yoy": round(yoy_pct / 100.0, 6) if yoy_pct is not None else None,
            "ytd_revenue_twd": round(ytd_k * 1000.0, 2) if ytd_k is not None and ytd_k > 0 else None,
            "ytd_prior_revenue_twd": round(ytd_prev_k * 1000.0, 2) if ytd_prev_k is not None and ytd_prev_k > 0 else None,
            "ytd_yoy": round(ytd_yoy_pct / 100.0, 6) if ytd_yoy_pct is not None else None,
            "months": months,
        }
    return out


def merge_monthly_history(
    existing: Mapping[str, Mapping[str, Any]] | None,
    fresh_months: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Merge verified monthly observations (latest `filed` wins per YYYY-MM)."""
    merged: dict[str, dict[str, Any]] = {ym: dict(row) for ym, row in (existing or {}).items()}
    for ym, row in fresh_months.items():
        if not re.fullmatch(r"\d{4}-\d{2}", ym):
            continue
        prev = merged.get(ym)
        if prev is None or str(row.get("filed", "")) >= str(prev.get("filed", "")):
            merged[ym] = dict(row)
    return dict(sorted(merged.items()))


def aggregate_tw_monthly_to_trend_basis(
    symbol: str,
    monthly_rows: Mapping[str, Mapping[str, Any]],
    *,
    report_day: date,
    source_id: str,
    source_url: str,
    adr_identity: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Aggregate complete 3-month calendar quarters from TWSE/TPEx monthly rows into T03 `revenue_trend_basis`.

    Fail-closed: incomplete quarters are never extrapolated. When fewer than 4 complete calendar quarters exist
    (e.g. cold-cache single-month OpenAPI fetch), returns explicit reason `MONTHLY_HISTORY_INSUFFICIENT`.
    """
    by_ym: dict[str, dict[str, Any]] = {}
    for ym, row in monthly_rows.items():
        if not re.fullmatch(r"\d{4}-\d{2}", ym):
            continue
        val = row.get("revenue_twd")
        filed = row.get("filed")
        sha = row.get("source_sha256")
        if (isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and val > 0
                and rank._canonical_day(filed) and isinstance(sha, str) and revenue_trend.SHA256_RE.fullmatch(sha)):
            by_ym[ym] = dict(row)

    years = sorted({int(ym[:4]) for ym in by_ym})
    quarter_obs: list[dict[str, Any]] = []
    for yr in years:
        for qn, months in _QUARTER_MONTHS.items():
            keys = [f"{yr:04d}-{m}" for m in months]
            if not all(k in by_ym for k in keys):
                continue
            q_s, q_e = _quarter_dates(yr, qn)
            total_twd = round(sum(float(by_ym[k]["revenue_twd"]) for k in keys), 2)
            filed = max(str(by_ym[k]["filed"]) for k in keys)
            if filed < q_e:
                continue
            latest_m = by_ym[keys[-1]]
            quarter_obs.append({
                "start": q_s,
                "end": q_e,
                "filed": filed,
                "val": total_twd,
                "unit": "TWD",
                "source_sha256": latest_m["source_sha256"],
                "source_url": latest_m.get("source_url") or source_url,
            })

    latest_month = max(by_ym) if by_ym else None
    if len(quarter_obs) < revenue_trend.QUARTERS:
        return {
            "status": "UNAVAILABLE",
            "reason": "MONTHLY_HISTORY_INSUFFICIENT",
            "symbol": symbol.upper(),
            "currency": "TWD",
            "latest_month": latest_month,
            "months_observed": len(by_ym),
            "complete_quarters": len(quarter_obs),
            "quarter_end": quarter_obs[-1]["end"] if quarter_obs else None,
            "revenue_trend_basis": None,
            "revenue_trend": None,
            **({"adr_identity": adr_identity} if adr_identity else {}),
        }

    built = build_basis_from_quarters(
        quarter_obs,
        report_day=report_day,
        source_label=f"{source_id} OpenAPI monthly revenue",
        source_url=source_url,
        adr_identity=adr_identity,
    )
    built["symbol"] = symbol.upper()
    built["latest_month"] = latest_month
    built["months_observed"] = len(by_ym)
    built["complete_quarters"] = len(quarter_obs)
    return built


def summarize_t04a_coverage(results_by_symbol: Mapping[str, Mapping[str, Any]], target_symbols: Iterable[str]) -> dict[str, Any]:
    """Coverage n/N table with a named reason per issuer missing a quarterly `revenue_trend_basis`."""
    ordered = sorted(set(target_symbols))
    quarterly_ok: list[str] = []
    monthly_only: list[str] = []
    missing_reasons: dict[str, str] = {}
    for sym in ordered:
        rec = results_by_symbol.get(sym)
        if isinstance(rec, Mapping) and rec.get("status") == "OK" and rec.get("revenue_trend_basis") is not None:
            quarterly_ok.append(sym)
        else:
            reason = (rec.get("reason") if isinstance(rec, Mapping) and rec.get("reason") else "NO_DATA")
            missing_reasons[sym] = str(reason)
            if isinstance(rec, Mapping) and rec.get("latest_month"):
                monthly_only.append(sym)
    n = len(ordered)
    q_n = len(quarterly_ok)
    any_n = q_n + len(monthly_only)
    return {
        "quarterly_covered": q_n,
        "monthly_only_covered": len(monthly_only),
        "any_revenue_covered": any_n,
        "total": n,
        "quarterly_ratio": f"{q_n}/{n}",
        "any_revenue_ratio": f"{any_n}/{n}",
        "missing_reasons": missing_reasons,
    }
