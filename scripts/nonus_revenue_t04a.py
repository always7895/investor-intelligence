#!/usr/bin/env python3
"""T04a Non-US 1 revenue collector: SEC 20-F/40-F/6-K (NO_SERIES_IFRS) and TWSE/TPEx OpenAPI monthly revenue."""
from __future__ import annotations

import calendar, html, json, math, re, time, urllib.error, urllib.parse, urllib.request
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping

import bottleneck_top20_v3 as rank
import core_primitives as cp
import revenue_trend
import sec_core_b32 as sec_b32
import sec_core_b33 as sec_b33

ROOT = Path(__file__).resolve().parents[1]
RIGHTS_PIN_PATH, ADR_MAP_PATH = ROOT / "config" / "nonus-revenue-rights-v1.json", ROOT / "config" / "option-adr-map-v1.json"
ALLOWED_HOSTS = frozenset(("data.sec.gov", "www.sec.gov", "openapi.twse.com.tw", "www.tpex.org.tw"))
TWSE_MONTHLY_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"
TPEX_MONTHLY_URL = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"
TW_ENDPOINTS = {"TW": ("TWSE", TWSE_MONTHLY_URL), "TWO": ("TPEX", TPEX_MONTHLY_URL)}
IFRS_REVENUE_TAGS = (("ifrs-full", "Revenue"), ("ifrs-full", "RevenueFromContractsWithCustomers"))
T04A_FPI_ISSUERS = {"ASX": 1122411, "CCJ": 1009001, "NBIS": 1513845, "POET": 1437424, "TSM": 1046179}
T04A_TW_ISSUERS = ("3006.TW", "3363.TWO", "3661.TW", "5351.TWO", "6451.TW")
FAIR_INTERVAL_S, MAX_BODY_BYTES, _LAST_FETCH = 0.22, 12_000_000, 0.0

_MONTH_MAP = {"jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5, "jun": 6,
              "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10,
              "nov": 11, "november": 11, "dec": 12, "december": 12}
_QUARTER_BOUNDS = {1: ("01-01", "03-31"), 2: ("04-01", "06-30"), 3: ("07-01", "09-30"), 4: ("10-01", "12-31")}
_QUARTER_MONTHS = {1: ("01", "02", "03"), 2: ("04", "05", "06"), 3: ("07", "08", "09"), 4: ("10", "11", "12")}

def tw_issuers(root: Path) -> tuple[str, ...]:
    import active_pool
    return tuple(active_pool.tw_symbols(root)) or (T04A_TW_ISSUERS if active_pool.load(root) is None else ())

def fpi_issuers(root: Path) -> dict[str, int]:
    import active_pool, pit_store
    if (pool := active_pool.load(root)) is None: return dict(T04A_FPI_ISSUERS)
    syms = set(active_pool.symbols(root))
    out = {t: c for t, c in T04A_FPI_ISSUERS.items() if t in syms}
    cbase = Path(root).resolve().parent / "Cache"
    ciks_dir, pit_dir = cbase / "sec_companyfacts" / "ciks", cbase / "sec_pit"
    for m in pool.get("members", []):
        sym, cik = str(m.get("symbol") or "").upper(), m.get("cik")
        if not sym or sym in out or cik is None: continue
        try: cik_int = int(cik)
        except (TypeError, ValueError): continue
        facts, bulk = None, ciks_dir / f"CIK{cik_int:010d}.json"
        if bulk.is_file():
            try: facts = json.loads(bulk.read_text(encoding="utf-8"))
            except (OSError, ValueError): facts = None
        if facts is None and pit_dir.is_dir() and (rec := pit_store.read(pit_dir, cik_int)) and isinstance(rec.get("facts"), dict):
            facts = {"cik": cik_int, "facts": rec["facts"]}
        if facts and sec_b33._is_ifrs_or_fpi(facts): out[sym] = cik_int
    return out

class NonUsSourceError(RuntimeError):
    def __init__(self, reason: str): self.reason = reason; super().__init__(reason)

def _sha256(data: bytes) -> str: return cp.sha256_hex(data)

def load_rights_pins(path: Path = RIGHTS_PIN_PATH) -> dict[str, dict[str, Any]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("schema") != "nonus-revenue-rights-v1" or not isinstance(doc.get("sources"), list):
        raise NonUsSourceError("RIGHTS_PIN_SCHEMA_INVALID")
    out: dict[str, dict[str, Any]] = {}
    for row in doc["sources"]:
        if row.get("module") not in (None, "t04a"): continue
        sid, hosts = row.get("source_id"), row.get("allowed_hosts")
        if not isinstance(sid, str) or not isinstance(hosts, list) or not set(hosts).issubset(ALLOWED_HOSTS):
            raise NonUsSourceError("RIGHTS_PIN_HOST_INVALID")
        if row.get("terms_review_status") != "approved": raise NonUsSourceError("RIGHTS_PIN_UNAPPROVED")
        out[sid] = row
    return out

def load_adr_identity_map(path: Path = ADR_MAP_PATH) -> dict[str, dict[str, Any]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for loc, row in (doc.get("listings") or {}).items():
        adr, ratio = str(row.get("adr", "")).strip().upper(), row.get("ratio")
        if not adr or not cp.pos_float(ratio): continue
        src = row.get("source") or {}
        rec = {"adr_symbol": adr, "local_symbol": loc.upper(), "adr_ratio": ratio, "shares_per_adr": ratio,
               "separate_identity": True, "price_converted": False, "source_form": src.get("form"), "source_filed": src.get("filed")}
        out[adr] = out[loc.upper()] = rec
    return out

def assert_allowed_url(url: str) -> None:
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or p.hostname not in ALLOWED_HOSTS or p.username or p.password or p.port not in (None, 443) or p.fragment:
        raise NonUsSourceError("NONUS_HOST_NOT_ALLOWED")

class _SameAllowedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        assert_allowed_url(newurl); return super().redirect_request(req, fp, code, msg, headers, newurl)

def fetch_public_bytes(url: str, *, timeout: int = 30) -> tuple[bytes, str]:
    global _LAST_FETCH
    assert_allowed_url(url)
    ua = sec_b32.declared_agent() if (urllib.parse.urlsplit(url).hostname or "").endswith("sec.gov") else "InvestorIntelligence-T04a/1.0 (public exchange OpenAPI)"
    if (delay := _LAST_FETCH + FAIR_INTERVAL_S - time.monotonic()) > 0: time.sleep(delay)
    _LAST_FETCH = time.monotonic()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SameAllowedRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json,text/html,*/*", "Accept-Encoding": "identity"}, method="GET")
    with opener.open(req, timeout=timeout) as resp:
        if resp.getcode() != 200: raise NonUsSourceError("NONUS_HTTP_UNEXPECTED_STATUS")
        raw = cp.read_bounded_stream(resp, MAX_BODY_BYTES, err="NONUS_BODY_TOO_LARGE", exc_cls=NonUsSourceError)
    return raw, _sha256(raw)

def _quarter_dates(year: int, quarter: int) -> tuple[str, str]:
    s, e = _QUARTER_BOUNDS[quarter]; return f"{year:04d}-{s}", f"{year:04d}-{e}"

def _parse_number(text: str) -> float | None:
    cl = text.replace(",", "").replace("$", "").replace("NT", "").replace("US", "").replace("CA", "").strip()
    if not cl or cl in ("-", "—", "–", "N/A", "n/a", "n/m"): return None
    if cl.startswith("(") and cl.endswith(")"): cl = "-" + cl[1:-1].strip()
    return cp.finite_float(cl, allow_str=True)

def _clean_html_text(raw_html: str) -> str:
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw_html)
    t = re.sub(r"(?i)</(tr|p|div|li|h[1-6]|br)[^>]*>", "\n", t)
    t = re.sub(r"(?i)</(td|th)[^>]*>", " | ", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t)).replace("\xa0", " ").replace("\u200b", " ")
    return "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in t.splitlines() if ln.strip())

def _extract_html_tables(raw_html: str) -> list[list[list[str]]]:
    tables: list[list[list[str]]] = []
    for tm in re.finditer(r"(?is)<table\b[^>]*>(.*?)</table>", raw_html):
        rows = [[txt for cm in re.finditer(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]>", rm.group(1))
                 if (txt := re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cm.group(1))).replace("\xa0", " ").replace("\u200b", " ")).strip())]
                for rm in re.finditer(r"(?is)<tr\b[^>]*>(.*?)</tr>", tm.group(1))]
        if rows := [r for r in rows if r]: tables.append(rows)
    return tables

def extract_ifrs_companyfacts(facts: dict[str, Any], source_sha256: str, *, report_day: date) -> dict[str, Any]:
    ifrs = (facts.get("facts", {}) if isinstance(facts, dict) else {}).get("ifrs-full") or {}
    annual_rows, currencies = [], []
    for _, tag in IFRS_REVENUE_TAGS:
        units = (ifrs.get(tag) or {}).get("units", {})
        if not isinstance(units, dict): continue
        for unit, rows in units.items():
            if not isinstance(unit, str) or not revenue_trend.CURRENCY.fullmatch(unit) or not isinstance(rows, list): continue
            if unit not in currencies: currencies.append(unit)
            for r in rank._latest_facts(rows, duration=True):
                s, e = r.get("start"), r.get("end")
                if cp.canonical_day(s) and cp.canonical_day(e) and 330 <= (date.fromisoformat(e) - date.fromisoformat(s)).days <= 385 and r["val"] > 0:
                    annual_rows.append({"tag": f"ifrs-full:{tag}", "start": s, "end": e, "filed": r["filed"], "val": float(r["val"]),
                                        "unit": unit, "form": r.get("form"), "accession": r.get("accn")})
    annual_rows.sort(key=lambda r: (r["end"], r["filed"]), reverse=True)
    q_direct = sec_b33.derive_quarterly_revenue({"cik": facts.get("cik"), "facts": {"ifrs-full": {t: ifrs[t] for _, t in IFRS_REVENUE_TAGS if t in ifrs}}},
                                                source_sha256, report_day=report_day)
    return {"primary_currency": next((c for c in currencies if c != "USD"), currencies[0] if currencies else None),
            "currencies": currencies, "annual_rows": annual_rows[:6], "direct_quarterly": q_direct}

def _parse_date_token(token: str) -> date | None:
    tok = token.strip().replace(",", "")
    if m := re.fullmatch(r"(\d{1,2})-([A-Za-z]{3,9})-(\d{2,4})", tok):
        if mon := _MONTH_MAP.get(m.group(2).lower()):
            try: return date(int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0), mon, int(m.group(1)))
            except ValueError: return None
    if m2 := re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})\s+(\d{4})", tok):
        if mon := _MONTH_MAP.get(m2.group(1).lower()):
            try: return date(int(m2.group(3)), mon, int(m2.group(2)))
            except ValueError: return None
    return None

def _quarter_start_for_end(end_dt: date) -> str:
    return next((f"{end_dt.year:04d}-{s}" for s, e in _QUARTER_BOUNDS.values() if end_dt.strftime("%m-%d") == e), (end_dt - timedelta(days=90)).isoformat())

def _scale_unit(header_flat: str, plain: str, default_ccy: str | None, *, mode: str = "p1") -> tuple[float, str]:
    scale = (1e6 if re.search(r"(?i)in\s+millions|\$M\b" if mode == "p2" else r"(?i)millions", header_flat)
             else 1e3 if re.search(r"(?i)in\s+thousands" if mode == "p2" else r"(?i)thousands", header_flat) else 1.0)
    usd = re.search(r"(?i)U\.?S\.?\s*dollars|USD|US\$", header_flat)
    twd = re.search(r"(?i)NT\$|New\s+Taiwan", header_flat)
    if mode == "p1":
        unit = "CAD" if re.search(r"(?i)canadian\s+dollars|CAD|C\$", plain[:8000]) else "TWD" if twd else "USD" if usd else (default_ccy or "USD")
    elif mode == "p2":
        unit = "USD" if usd else (default_ccy or "USD")
    else:
        unit = "USD" if usd else "TWD" if twd else "CAD" if re.search(r"(?i)CAD|Canadian", header_flat) else (default_ccy or "USD")
    return scale, unit

def _rev_row_nums(rows: list[list[str]], need: int) -> list[float] | None:
    for r in rows:
        if r and re.fullmatch(r"(?i)(?:total\s+|net\s+)?revenues?", r[0].strip()):
            if len(nums := [n for c in r[1:] if (n := _parse_number(c)) is not None]) >= need: return nums
    return None

def parse_sec_6k_exhibit(raw_bytes: bytes, *, filed: str, source_url: str, accession: str = "", default_currency: str | None = None) -> list[dict[str, Any]]:
    assert_allowed_url(source_url)
    if urllib.parse.urlsplit(source_url).hostname != "www.sec.gov": raise NonUsSourceError("SEC_6K_HOST_MUST_BE_WWW_SEC_GOV")
    sha, thtml = _sha256(raw_bytes), raw_bytes.decode("utf-8", errors="replace")
    plain, tables, results = _clean_html_text(thtml), _extract_html_tables(thtml), {}
    def record(start: str, end: str, val: float, unit: str) -> None:
        if (cp.pos_float(val) and revenue_trend.CURRENCY.fullmatch(unit) and all(cp.canonical_day(d) for d in (start, end, filed))
                and 80 <= (date.fromisoformat(end) - date.fromisoformat(start)).days <= 100 and filed >= end):
            results[end] = {"start": start, "end": end, "filed": filed, "val": float(val), "unit": unit, "accession": accession, "source_url": source_url, "source_sha256": sha}
    plain_one = re.sub(r"\s+", " ", plain)
    if m_tsm := re.search(r"(?i)consolidated\s+revenue\s+of\s+NT\$\s*([\d,]+(?:\.\d+)?)\s*(billion|million)", plain_one):
        amt, sc = _parse_number(m_tsm.group(1)), (1e9 if m_tsm.group(2).lower() == "billion" else 1e6)
        mq, my = re.search(r"(?i)\b(first|second|third|fourth)\s+quarter\b", plain_one[:1500]), re.search(r"\b(20\d{2})\b", plain_one[:1000])
        if amt and mq and my:
            qn, yr, fdt = {"first": 1, "second": 2, "third": 3, "fourth": 4}[mq.group(1).lower()], int(my.group(1)), date.fromisoformat(filed)
            if qn == 4 and yr == fdt.year and fdt.month <= 3: yr -= 1
            record(*_quarter_dates(yr, qn), round(amt * sc, 2), "TWD"); return sorted(results.values(), key=lambda r: r["end"])
    if m_asx := re.search(r"(?i)net\s+revenues\s+of\s+NT\$\s*([\d,]+(?:\.\d+)?)\s*(million|billion)\s+for\s+([1-4])Q(\d{2})", plain_one):
        if amt := _parse_number(m_asx.group(1)):
            record(*_quarter_dates(2000 + int(m_asx.group(4)), int(m_asx.group(3))), round(amt * (1e9 if m_asx.group(2).lower() == "billion" else 1e6), 2), "TWD")
            return sorted(results.values(), key=lambda r: r["end"])
    for rows in tables:
        if 3 <= len(rows) <= 35 and (qi := next((i for i, r in enumerate(rows[:4]) if len([c for c in r if re.fullmatch(r"Q[1-4]", c.strip(), re.I)]) >= 4), None)) is not None:
            q_toks = [c.upper() for c in rows[qi] if re.fullmatch(r"Q[1-4]", c.strip(), re.I)]
            years = [int(c) for r in rows[:qi + 1] for c in r if re.fullmatch(r"20\d{2}", c.strip())]
            if years:
                sc, unit = _scale_unit(" ".join(" ".join(r) for r in rows[:qi + 1]), plain, default_currency)
                cy, periods, pq = years[0], [], None
                for tok in q_toks:
                    qn = int(tok[1]); cy -= (1 if pq is not None and qn > pq else 0); periods.append((cy, qn)); pq = qn
                if nums := _rev_row_nums(rows[qi + 1:], len(periods)):
                    for (yr, qn), n in zip(periods, nums): record(*_quarter_dates(yr, qn), n * sc, unit)
                if results: return sorted(results.values(), key=lambda r: r["end"])
    for rows in tables:
        if 2 <= len(rows) <= 40 and (hit := next(((i, dts) for i, r in enumerate(rows[:5]) if len(dts := [d for c in r if (d := _parse_date_token(c))]) >= 4), None)):
            di, dts = hit
            sc, unit = _scale_unit(" ".join(" ".join(r) for r in rows[:di + 1]), "", default_currency, mode="p2")
            if nums := _rev_row_nums(rows[di + 1:], len(dts)):
                for dt, n in zip(dts, nums): record(_quarter_start_for_end(dt), dt.isoformat(), n * sc, unit)
            if results: return sorted(results.values(), key=lambda r: r["end"])
    for rows in tables:
        if 3 <= len(rows) <= 40:
            hf = " ".join(" ".join(r) for r in rows[:6])
            if (mp := re.search(r"(?i)three\s+months\s+ended\s+([A-Za-z]{3,9})\.?\s+(\d{1,2})", hf)) and (mon := _MONTH_MAP.get(mp.group(1).lower())):
                yrs = next((ry[:2] for r in rows[:6] if len(ry := [int(re.sub(r"\D", "", c)) for c in r if re.fullmatch(r"20\d{2}\*?", c.strip())]) >= 2), [])
                sc, unit = _scale_unit(hf, "", default_currency, mode="p3")
                if len(yrs) >= 2 and (nums := _rev_row_nums(rows, 2)):
                    for yr, n in zip(yrs, nums[:2]):
                        try: ed = date(yr, mon, int(mp.group(2))); record(_quarter_start_for_end(ed), ed.isoformat(), n * sc, unit)
                        except ValueError: continue
                if results: return sorted(results.values(), key=lambda r: r["end"])
    return []

def _unavail(reason: str, latest: str | None = None, unit: str | None = None, count: int = 0, adr: dict | None = None) -> dict[str, Any]:
    return {"status": "UNAVAILABLE", "reason": reason, "quarter_end": latest, "currency": unit, "quarter_count": count,
            "revenue_trend_basis": None, "revenue_trend": None, **({"adr_identity": adr} if adr else {})}

def build_basis_from_quarters(observations: Iterable[Mapping[str, Any]], *, report_day: date, source_label: str, source_url: str, adr_identity: dict[str, Any] | None = None) -> dict[str, Any]:
    by_end: dict[str, dict[str, Any]] = {}
    for r in observations:
        e, s, f, u, v, sha = r.get("end"), r.get("start"), r.get("filed"), r.get("unit"), r.get("val"), r.get("source_sha256")
        if (all(cp.canonical_day(d) for d in (e, s, f)) and cp.pos_float(v) and isinstance(u, str) and revenue_trend.CURRENCY.fullmatch(u)
                and isinstance(sha, str) and revenue_trend.SHA256_RE.fullmatch(sha) and (e not in by_end or f >= by_end[e]["filed"])):
            by_end[e] = {"start": s, "end": e, "filed": f, "val": float(v), "unit": u, "source_sha256": sha, "source_url": r.get("source_url") or source_url}
    if not by_end: return _unavail("NO_QUARTERLY_OBSERVATIONS", adr=adr_identity)
    latest = max(by_end); unit = by_end[latest]["unit"]
    su = {e: r for e, r in by_end.items() if r["unit"] == unit}
    qs = revenue_trend.quarters_of({e: r["val"] for e, r in su.items()}, latest)
    if not qs: return _unavail("TOO_FEW_QUARTERS" if len(su) < revenue_trend.QUARTERS else "GAP", latest, unit, len(su), adr_identity)
    cur, prev = su[latest], cp.near_period(su, latest, 91)
    yago, pyago = cp.near_period(su, latest, 364), cp.near_period(su, prev["end"], 364) if prev else None
    yoy = cp.yoy_ratio(cur["val"], yago["val"]) if yago else None
    yoy_prev = cp.yoy_ratio(prev["val"], pyago["val"]) if prev and pyago else None
    basis = {"quarter_end": latest, "yoy": yoy, "yoy_prev": yoy_prev, "revenue_quarters": qs,
             "operands": [[{"start": su[q["end"]]["start"], "end": q["end"], "filed": su[q["end"]]["filed"], "val": su[q["end"]]["val"], "unit": unit}] for q in qs],
             "source_sha256": cur["source_sha256"]}
    if (clean := revenue_trend.validate_basis(basis, report_day)) is None: return _unavail("BASIS_VALIDATION_FAILED", latest, unit, len(su), adr_identity)
    if not 0 <= (report_day - date.fromisoformat(latest)).days <= revenue_trend.MAX_ANCHOR_DAYS: return _unavail("STALE_ANCHOR", latest, unit, len(su), adr_identity)
    if (tr := revenue_trend.build({"source": source_label, "source_url": cur["source_url"], "revenue_trend_basis": clean}, report_day, basis=clean)) is None:
        return _unavail("TREND_BUILD_FAILED", latest, unit, len(su), adr_identity)
    return {"status": "OK", "reason": None, "quarter_end": latest, "currency": unit, "quarter_count": len(su), "source_sha256": cur["source_sha256"],
            "exhibit_sha256_by_quarter": {q["end"]: su[q["end"]]["source_sha256"] for q in qs}, "revenue_trend_basis": clean, "revenue_trend": tr,
            **({"adr_identity": adr_identity} if adr_identity else {})}

def _roc_ym_to_iso(roc: str) -> str | None:
    if not re.fullmatch(r"\d{4,5}", s := str(roc or "").strip()): return None
    y, m = int(s[:-2]) + 1911, int(s[-2:])
    return f"{y:04d}-{m:02d}" if 1990 <= y <= 2100 and 1 <= m <= 12 else None

def _roc_ymd_to_iso(roc: str) -> str | None:
    if not re.fullmatch(r"\d{6,7}", s := str(roc or "").strip()): return None
    try: return date(int(s[:-4]) + 1911, int(s[-4:-2]), int(s[-2:])).isoformat()
    except ValueError: return None

def _shift_ym(ym: str, delta: int) -> str:
    idx = int(ym[:4]) * 12 + int(ym[5:7]) - 1 + delta; return f"{idx // 12:04d}-{idx % 12 + 1:02d}"

def parse_tw_monthly_feed(raw_bytes: bytes, *, source_id: str, source_url: str, symbols: Iterable[str]) -> dict[str, dict[str, Any]]:
    assert_allowed_url(source_url); sha = _sha256(raw_bytes); rows = json.loads(raw_bytes.decode("utf-8-sig"))
    if not isinstance(rows, list): raise NonUsSourceError("TW_FEED_SHAPE_INVALID")
    code_map = {s.upper().partition(".")[0]: s.upper() for s in symbols if (source_id == "TWSE" and s.upper().endswith(".TW")) or (source_id == "TPEX" and s.upper().endswith(".TWO"))}
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        if not isinstance(r, dict) or not (sym := code_map.get(code := str(r.get("公司代號", "")).strip())): continue
        ym, filed = _roc_ym_to_iso(r.get("資料年月", "")), _roc_ymd_to_iso(r.get("出表日期", ""))
        cur_k = _parse_number(str(r.get("營業收入-當月營收", "")))
        yr, mo = (int(ym[:4]), int(ym[5:7])) if ym else (0, 0)
        if not ym or not filed or not cur_k or cur_k <= 0 or filed < f"{yr:04d}-{mo:02d}-{calendar.monthrange(yr, mo)[1]:02d}": continue
        prev_k, yago_k = _parse_number(str(r.get("營業收入-上月營收", ""))), _parse_number(str(r.get("營業收入-去年當月營收", "")))
        ytd_k, ytd_pk = _parse_number(str(r.get("累計營業收入-當月累計營收", ""))), _parse_number(str(r.get("累計營業收入-去年累計營收", "")))
        yoy_p, ytd_yp = _parse_number(str(r.get("營業收入-去年同月增減(%)", ""))), _parse_number(str(r.get("累計營業收入-前期比較增減(%)", "")))
        months = {m_k: {"ym": m_k, "revenue_twd": round(kv * 1000.0, 2), "filed": filed, "source_url": source_url, "source_sha256": sha}
                  for m_k, kv in ((ym, cur_k), (_shift_ym(ym, -1), prev_k), (_shift_ym(ym, -12), yago_k)) if kv is not None and kv > 0}
        out[sym] = {"symbol": sym, "code": code, "source_id": source_id, "source_url": source_url, "source_sha256": sha, "currency": "TWD",
                    "latest_month": ym, "filed": filed, "monthly_revenue_twd": round(cur_k * 1000.0, 2),
                    "monthly_yoy": round(yoy_p / 100.0, 6) if yoy_p is not None else None,
                    "ytd_revenue_twd": round(ytd_k * 1000.0, 2) if ytd_k and ytd_k > 0 else None,
                    "ytd_prior_revenue_twd": round(ytd_pk * 1000.0, 2) if ytd_pk and ytd_pk > 0 else None,
                    "ytd_yoy": round(ytd_yp / 100.0, 6) if ytd_yp is not None else None, "months": months}
    return out

def merge_monthly_history(existing: Mapping[str, Mapping[str, Any]] | None, fresh_months: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    merged = {ym: dict(row) for ym, row in (existing or {}).items()}
    for ym, row in fresh_months.items():
        if re.fullmatch(r"\d{4}-\d{2}", ym) and (ym not in merged or str(row.get("filed", "")) >= str(merged[ym].get("filed", ""))):
            merged[ym] = dict(row)
    return dict(sorted(merged.items()))

def aggregate_tw_monthly_to_trend_basis(symbol: str, monthly_rows: Mapping[str, Mapping[str, Any]], *, report_day: date, source_id: str, source_url: str, adr_identity: dict[str, Any] | None = None) -> dict[str, Any]:
    by_ym = {ym: dict(r) for ym, r in monthly_rows.items() if re.fullmatch(r"\d{4}-\d{2}", ym) and cp.pos_float(r.get("revenue_twd"))
             and cp.canonical_day(r.get("filed")) and isinstance(r.get("source_sha256"), str) and revenue_trend.SHA256_RE.fullmatch(r["source_sha256"])}
    q_obs = []
    for yr in sorted({int(ym[:4]) for ym in by_ym}):
        for qn, ms in _QUARTER_MONTHS.items():
            ks = [f"{yr:04d}-{m}" for m in ms]
            if not all(k in by_ym for k in ks): continue
            qs, qe = _quarter_dates(yr, qn); filed = max(str(by_ym[k]["filed"]) for k in ks)
            if filed >= qe:
                q_obs.append({"start": qs, "end": qe, "filed": filed, "val": round(sum(float(by_ym[k]["revenue_twd"]) for k in ks), 2),
                              "unit": "TWD", "source_sha256": by_ym[ks[-1]]["source_sha256"], "source_url": by_ym[ks[-1]].get("source_url") or source_url})
    lm = max(by_ym) if by_ym else None
    extra = {"symbol": symbol.upper(), "latest_month": lm, "months_observed": len(by_ym), "complete_quarters": len(q_obs)}
    if len(q_obs) < revenue_trend.QUARTERS:
        return {**_unavail("MONTHLY_HISTORY_INSUFFICIENT", q_obs[-1]["end"] if q_obs else None, "TWD", 0, adr_identity), **extra}
    return {**build_basis_from_quarters(q_obs, report_day=report_day, source_label=f"{source_id} OpenAPI monthly revenue", source_url=source_url, adr_identity=adr_identity), **extra}

def summarize_t04a_coverage(results_by_symbol: Mapping[str, Mapping[str, Any]], target_symbols: Iterable[str]) -> dict[str, Any]:
    ordered = sorted(set(target_symbols)); q_ok, m_only, miss = [], [], {}
    for sym in ordered:
        rec = results_by_symbol.get(sym)
        if isinstance(rec, Mapping) and rec.get("status") == "OK" and rec.get("revenue_trend_basis") is not None: q_ok.append(sym)
        else:
            miss[sym] = str(rec.get("reason") if isinstance(rec, Mapping) and rec.get("reason") else "NO_DATA")
            if isinstance(rec, Mapping) and rec.get("latest_month"): m_only.append(sym)
    n, qn = len(ordered), len(q_ok); any_n = qn + len(m_only)
    return {"quarterly_covered": qn, "monthly_only_covered": len(m_only), "any_revenue_covered": any_n, "total": n,
            "quarterly_ratio": f"{qn}/{n}", "any_revenue_ratio": f"{any_n}/{n}", "missing_reasons": miss}
