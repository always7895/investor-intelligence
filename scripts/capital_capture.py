#!/usr/bin/env python3
"""v4.0 Owner Workbench capital capture: buybacks, SBC, ATM, convertibles and warrants from US SEC filings and free official non-US sources.

Pure parsers over already-fetched rows (TW MOPS, JP EDINET / TDnet, KR OpenDART, HK HKEXnews); the caller fetches. One CapitalCaptureSummary carries the
Serenity rule #5 grade. Workbench data only: written under %LOCALAPPDATA%/InvestorIntelligence/workbench (or a caller out_dir), never inside this
repository (state/v213-snapshots, data/cache, config, the public KV views).
"""
from __future__ import annotations

import os, re, sys
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path: sys.path.insert(0, str(SCRIPT_DIR))
import core_primitives as cp  # noqa: E402

ROOT = SCRIPT_DIR.parent
POLICY, POOL = ROOT / "config" / "thesis-phase-policy-v1.json", ROOT / "config" / "dynamic-pool-v1.json"
GRADES = ("NONE", "NET_BUYBACK_TAILWIND", "MATERIAL_OVERHANG", "STRUCTURAL_DISQUALIFIER", "BROKEN")
DEFAULT_LIMITS = {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0, "dilution_overhang_pct": 5.0, "atm_overhang_pct_of_market_cap": 5.0,
                  "atm_quarterly_sales_block_pct": 25.0, "atm_quarterly_sales_overhang_pct": 3.0, "buyback_tailwind_yield_pct": 3.0}
_NAME, _BAD_SEG = re.compile(r"[A-Za-z0-9_.-]{1,120}"), re.compile(r"[/\\:\x00]")


# ------------------------------------------------------------------------------------------------ dual-track isolation
def workbench_dir(out_dir: str | Path | None = None, *sub: str) -> Path:
    """Owner Workbench folder: the caller's out_dir, else %LOCALAPPDATA%/InvestorIntelligence/workbench. Sub-folder segments must be plain names
    (no '', '.', '..', separators, drive colons or NUL); the lexical path is checked for reparse points before resolving, so nothing inside this
    repository, under a v213-snapshots folder or behind a reparse point (symlink / junction) is accepted."""
    if any(not isinstance(s, str) or s in ("", ".", "..") or _BAD_SEG.search(s) for s in sub): raise ValueError("WORKBENCH_BAD_SUBDIR")
    if out_dir is None:
        if not (base := os.environ.get("LOCALAPPDATA")): raise ValueError("WORKBENCH_LOCALAPPDATA_MISSING")
        out_dir = Path(base) / "InvestorIntelligence" / "workbench"
    raw_base = Path(os.path.abspath(Path(out_dir).expanduser()))
    raw = raw_base.joinpath(*sub)
    cp.assert_no_reparse(raw, check_file=False, err="WORKBENCH_UNSAFE_PATH")
    base_res, path, root = raw_base.resolve(), raw.resolve(), ROOT.resolve()
    if "v213-snapshots" in path.parts or path == root or root in path.parents: raise ValueError("WORKBENCH_PATH_ON_PUBLIC_TRACK")
    if sub: cp.assert_inside(base_res, path, err="WORKBENCH_UNSAFE_PATH")
    return path


def save_json(doc: Any, name: str, out_dir: str | Path | None = None, *sub: str) -> Path:
    if not _NAME.fullmatch(name) or set(name) == {"."}: raise ValueError("WORKBENCH_BAD_NAME")
    if name == "v213-snapshots": raise ValueError("WORKBENCH_PATH_ON_PUBLIC_TRACK")
    target_dir = workbench_dir(out_dir, *sub)
    path = target_dir / name
    cp.assert_no_reparse(path, check_file=True, err="WORKBENCH_UNSAFE_PATH")
    cp.atomic_write_json(path, doc, indent=2, newline=True)
    return path


# ------------------------------------------------------------------------------------------------ amounts and dates
_MULT = {"兆": 1e12, "조": 1e12, "億": 1e8, "亿": 1e8, "억": 1e8, "千萬": 1e7, "千万": 1e7, "仟萬": 1e7, "천만": 1e7, "百万": 1e6, "百萬": 1e6,
         "萬": 1e4, "万": 1e4, "만": 1e4, "千": 1e3, "仟": 1e3, "천": 1e3, "thousand": 1e3, "million": 1e6, "mn": 1e6, "billion": 1e9, "bn": 1e9}
_U = "(" + "|".join(sorted(map(re.escape, _MULT), key=len, reverse=True)) + ")?"   # longest first: 5千万 is 5e7, never 5e3 + 万
_AMT = re.compile(r"(-?\d[\d,]*(?:\.\d+)?)\s*" + _U, re.I)
_CCY_AMT = re.compile(r"(?:HK\$|NT\$|US\$|\$|¥|￥)\s?(\d[\d,]*(?:\.\d+)?)\s*" + _U + r"|(\d[\d,]*(?:\.\d+)?)\s*" + _U + r"\s*(?:円|元|圓|원|港元|港幣)", re.I)


def _scaled(num: str, unit: str | None) -> float:
    return float(num.replace(",", "")) * _MULT.get((unit or "").lower(), 1.0)


def money(val: Any) -> float | None:
    """A structured amount field (number, '3,000,000,000', 'HK$500 million', '100億') as a float in local units; None when it holds no number."""
    if (x := cp.finite_float(val)) is not None: return x
    m = _AMT.search(str(val or "").replace("，", ","))
    return _scaled(m[1], m[2]) if m else None


def text_amount(text: Any) -> float | None:
    """The first currency-marked amount of a filing title or sentence (a bare number such as a year or a series number is never taken)."""
    m = _CCY_AMT.search(str(text or ""))
    return None if not m else (_scaled(m[1], m[2]) if m[1] else _scaled(m[3], m[4]))


def _day(val: Any) -> str | None:
    s = str(val or "").strip()
    try:
        if m := re.match(r"^(\d{2})/(\d{2})/(\d{4})(?:\s|$)", s): return date(int(m[3]), int(m[2]), int(m[1])).isoformat()      # HKEX DD/MM/YYYY [hh:mm]
        if m := re.match(r"^(\d{2,3})/(\d{1,2})/(\d{1,2})(?!\d)", s) or re.match(r"^(\d{3})(\d{2})(\d{2})$", s):              # ROC (MOPS / TWSE 1151120)
            return date(int(m[1]) + 1911, int(m[2]), int(m[3])).isoformat()
        if m := re.match(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})", s): return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError: return None
    return None


# ------------------------------------------------------------------------------------------------ non-US official parsers
_CB = r"(?<![A-Za-z])CB(?![A-Za-z])"
KINDS: dict[str, tuple[tuple[str, str], ...]] = {
    "TW": (("BUYBACK", r"庫藏股|買回(?:本公司)?股份"), ("CONVERTIBLE", r"可轉換公司債|可轉債|轉換公司債|" + _CB), ("EQUITY_RAISE", r"現金增資|私募|增資發行新股")),
    "JP": (("BUYBACK", r"自己株式(?:の)?取得|自社株買い"), ("TOXIC_WARRANT", r"MSワラント|行使価額修正条項付"), ("WARRANT", r"新株予約権"), ("EQUITY_RAISE", r"第三者割当|公募増資|募集株式")),
    "KR": (("BUYBACK", r"자기주식\s*취득"), ("CONVERTIBLE", r"전환사채|" + _CB), ("EQUITY_RAISE", r"유상증자")),
    "HK": (("BUYBACK", r"(?i)repurchase|buy-?back"), ("CONVERTIBLE", r"(?i)convertible"), ("EQUITY_RAISE", r"(?i)placing|subscription|issue of new shares|rights issue")),
}
CCY = {"TW": "TWD", "JP": "JPY", "KR": "KRW", "HK": "HKD"}
_CCY_HINT = (("USD", r"US\$|(?<![A-Za-z])USD(?![A-Za-z])"), ("HKD", r"HK\$|(?<![A-Za-z])HKD(?![A-Za-z])"), ("TWD", r"NT\$|(?<![A-Za-z])TWD(?![A-Za-z])"),
             ("EUR", r"€|(?<![A-Za-z])EUR(?![A-Za-z])"))
FIELDS = {   # (title, date, amount, shares) keys of each official source; the first present key wins
    "TW": (("主旨", "說明", "subject"), ("發言日期", "日期", "date"), ("買回總金額", "預定買回總金額", "發行總額", "增資金額", "amount"), ("買回股數", "預定買回股數", "發行股數", "shares")),
    "JP": (("docDescription", "title", "表題"), ("submitDateTime", "date", "開示日"), ("取得価額の総額", "amount"), ("取得株式数", "shares")),
    "KR": (("report_nm", "title"), ("rcept_dt", "date"), ("aqpln_prc_ostk", "bd_fta", "amount"), ("aqpln_stk_ostk", "nstk_ostk_cnt", "shares")),
    "HK": (("title", "TITLE"), ("date", "DATE_TIME"), ("consideration", "amount"), ("shares", "number_of_shares")),
}


def parse_official(market: str, rows: Iterable[Mapping[str, Any]], source: str = "") -> list[dict[str, Any]]:
    """[{market, kind, date, amount_local, shares, currency, title, source}] of the capital events in fetched official rows; a row of no known kind is skipped."""
    tk, dk, ak, sk = FIELDS[market]
    pick = lambda row, keys: next((row[k] for k in keys if row.get(k) not in (None, "")), None)   # noqa: E731
    out = []
    for row in rows:
        if not isinstance(row, Mapping): continue
        title = " ".join(str(row.get(k) or "") for k in (*tk, "body", "text")).strip()
        if (kind := next((k for k, rx in KINDS[market] if re.search(rx, title)), None)) is None: continue
        raw_amt = pick(row, ak)
        ccy = next((c for t in (raw_amt, title) for c, rx in _CCY_HINT if re.search(rx, str(t or ""), re.I)), CCY[market])   # an explicit currency wins
        out.append({"market": market, "kind": kind, "date": _day(pick(row, dk)), "amount_local": money(raw_amt) if raw_amt is not None else text_amount(title),
                    "shares": money(pick(row, sk)), "currency": ccy, "title": title[:160], "source": source or str(row.get("url") or "")})
    return out


parse_tw_mops = lambda rows, source="MOPS": parse_official("TW", rows, source)            # noqa: E731
parse_jp_edinet = lambda rows, source="EDINET/TDnet": parse_official("JP", rows, source)   # noqa: E731
parse_kr_dart = lambda rows, source="OpenDART": parse_official("KR", rows, source)         # noqa: E731
parse_hk_hkex = lambda rows, source="HKEXnews": parse_official("HK", rows, source)         # noqa: E731


# ------------------------------------------------------------------------------------------------ summary and grade
@dataclass
class CapitalCaptureSummary:
    buyback_ttm_usd: float | None = None
    buyback_yield_pct: float | None = None
    buyback_remaining_auth_usd: float | None = None
    sbc_ttm_usd: float | None = None
    sbc_pct_of_rev: float | None = None
    sbc_offset_ratio: float | None = None
    atm_remaining_pct_mcap: float | None = None
    atm_qtr_sales_pct_mcap: float | None = None
    net_share_change_yoy_pct: float | None = None
    dilution_grade: str = "NONE"
    reasons: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]: return asdict(self)


def limits() -> dict[str, float]:
    """Project thresholds (config/thesis-phase-policy-v1.json, config/dynamic-pool-v1.json gates) over the defaults above."""
    pol, gates = (cp.safe_read_json(POLICY, {}) or {}).get("thresholds") or {}, (cp.safe_read_json(POOL, {}) or {}).get("gates") or {}
    return {k: float(v) if (v := cp.finite_float((gates if k.startswith("atm_quarterly") else pol).get(k))) is not None else d for k, d in DEFAULT_LIMITS.items()}


def dilution_grade(nsc: float | None, atm_left_pct: float | None, atm_q_pct: float | None, buyback_yield: float | None, fcf_positive: bool,
                   toxic: bool = False, lim: Mapping[str, float] | None = None) -> tuple[str, list[str]]:
    """Serenity rule #5: net shares >= 20 % yoy or ATM remaining >= 50 % of market cap is BROKEN, whatever else is true; a buyback yield >= 3 % with
    falling shares and positive FCF is NET_BUYBACK_TAILWIND. Toxic terms / quarterly ATM sales >= 25 % / dilution plus ATM >= 15 % each disqualify."""
    lim, r = {**DEFAULT_LIMITS, **(lim or limits())}, []
    ge = lambda v, k: v is not None and v >= lim[k]   # noqa: E731
    r += ["NET_SHARES_YOY_BROKEN"] * ge(nsc, "dilution_broken_pct") + ["ATM_REMAINING_BLOCK"] * ge(atm_left_pct, "atm_block_pct_of_market_cap")
    if r: return "BROKEN", r
    r += ["TOXIC_FINANCING"] * bool(toxic) + ["ATM_SALES_BLOCK"] * ge(atm_q_pct, "atm_quarterly_sales_block_pct")
    r += ["DILUTION_PLUS_ATM"] * (nsc is not None and atm_left_pct is not None and nsc >= 15.0 and atm_left_pct >= 15.0)
    if r: return "STRUCTURAL_DISQUALIFIER", r
    r += ["NET_SHARES_OVERHANG"] * ge(nsc, "dilution_overhang_pct") + ["ATM_OVERHANG"] * ge(atm_left_pct, "atm_overhang_pct_of_market_cap")
    r += ["ATM_SALES_OVERHANG"] * ge(atm_q_pct, "atm_quarterly_sales_overhang_pct")
    if r: return "MATERIAL_OVERHANG", r
    if ge(buyback_yield, "buyback_tailwind_yield_pct") and nsc is not None and nsc < 0 and fcf_positive: return "NET_BUYBACK_TAILWIND", ["NET_BUYBACK_FCF_FUNDED"]
    return "NONE", []


def sec_inputs(capital: Mapping[str, list[Any]] | None, texts: Mapping[str, list[Any]] | None = None) -> dict[str, float | None]:
    """summarize() inputs from sec_filings_t12.capital_facts (XBRL) and buyback_filings (text); the XBRL remaining authorisation wins over the text."""
    c, t = capital or {}, texts or {}
    first = lambda d, k, i=0: cp.finite_float((list(d.get(k) or []) + [None] * 4)[i])   # noqa: E731
    left = first(c, "auth_remaining_usd")
    return {"buyback_ttm_usd": first(c, "buyback_usd"), "sbc_ttm_usd": first(c, "sbc_usd"), "remaining_auth_usd": left if left is not None else first(t, "remaining_usd", 1)}


def us_inputs(facts: Any, recent: Any, cik: int, today: date, get: Any, prev: dict[str, Any] | None = None) -> dict[str, Any]:
    """US inputs: XBRL buyback / SBC, 10-K / 10-Q / 8-K authorisation text, and the existing S-3 / 424B5 ATM capacity plus quarterly ATM sales."""
    import sec_filings_t12 as t12
    atm = t12.shelf_and_prospectus(recent, cik, today, get, prev)
    if q := t12.quarterly_atm_sales(recent, cik, today, facts, get, prev): atm["q"] = q
    return {**sec_inputs(t12.capital_facts(facts), t12.buyback_filings(recent, cik, today, get)), "atm": atm}


def summarize(*, mcap_usd: float | None, revenue_ttm_usd: float | None = None, fcf_ttm_usd: float | None = None, buyback_ttm_usd: float | None = None,
              sbc_ttm_usd: float | None = None, remaining_auth_usd: float | None = None, atm: Mapping[str, Any] | None = None,
              nonus_events: Iterable[Mapping[str, Any]] = (), fx: Mapping[str, float] | None = None, shares_now: float | None = None,
              shares_year_ago: float | None = None, net_share_change_yoy_pct: float | None = None, toxic: bool = False, today: date | None = None,
              lim: Mapping[str, float] | None = None) -> CapitalCaptureSummary:
    """One CapitalCaptureSummary. atm = {"p": [filed, path, atm 0/1, program size], "q": [filed, sentence, sold USD, ...], "tx": [...]} of sec_filings_t12;
    nonus_events = parse_official rows of the last 365 days converted with fx (USD per unit): buybacks add to the buyback, any issuance to the overhang."""
    pct = lambda a, b: None if a is None or not cp.pos_float(b) else round(float(a) / float(b) * 100.0, 2)   # noqa: E731
    today, rates, notes = today or date.today(), {"USD": 1.0, **(fx or {})}, []
    nonneg = lambda v, tag: (v if v is not None and v >= 0 else (notes.append(f"NEGATIVE_{tag}_IGNORED") or None)) if (v := cp.finite_float(v)) is not None else None   # noqa: E731
    floor, bb, issued = (today - timedelta(days=365)).isoformat(), nonneg(buyback_ttm_usd, "BUYBACK"), 0.0
    for e in nonus_events:
        if not (e.get("date") and floor <= e["date"] <= today.isoformat()): continue
        toxic = toxic or e.get("kind") == "TOXIC_WARRANT"
        rate, amt = cp.pos_float(rates.get(e.get("currency"))), cp.pos_float(e.get("amount_local"))
        if rate is None or amt is None: notes.append(f"NO_FX_OR_AMOUNT:{e.get('market')}:{e.get('kind')}"); continue
        if e["kind"] == "BUYBACK": bb = (bb or 0.0) + amt * rate
        else: issued += amt * rate
    p, q, a = (atm or {}).get("p"), (atm or {}).get("q"), atm or {}
    cap = cp.pos_float(p[3]) if isinstance(p, (list, tuple)) and len(p) >= 4 and p[2] else None
    sold = nonneg(q[2], "ATM_SOLD") if isinstance(q, (list, tuple)) and len(q) >= 3 else None
    atm_left = max(cap - (sold or 0.0), 0.0) if cap is not None else None   # program size less the last disclosed quarter: an upper bound, stated
    if cap is not None: notes.append("ATM_REMAINING_IS_PROGRAM_LESS_LAST_QUARTER")
    overhang = None if atm_left is None and not issued else (atm_left or 0.0) + issued
    nsc = cp.finite_float(net_share_change_yoy_pct)
    if nsc is None and cp.pos_float(shares_now) and cp.pos_float(shares_year_ago): nsc = round((float(shares_now) / float(shares_year_ago) - 1.0) * 100.0, 2)
    sbc, fcf = nonneg(sbc_ttm_usd, "SBC"), cp.finite_float(fcf_ttm_usd)
    rem_auth = nonneg(remaining_auth_usd, "AUTH")
    s = CapitalCaptureSummary(buyback_ttm_usd=bb, buyback_yield_pct=pct(bb, mcap_usd), buyback_remaining_auth_usd=rem_auth,
                              sbc_ttm_usd=sbc, sbc_pct_of_rev=pct(sbc, revenue_ttm_usd), sbc_offset_ratio=round(bb / sbc, 2) if bb is not None and cp.pos_float(sbc) else None,
                              atm_remaining_pct_mcap=pct(overhang, mcap_usd), atm_qtr_sales_pct_mcap=pct(sold, mcap_usd), net_share_change_yoy_pct=nsc, notes=notes)
    s.dilution_grade, s.reasons = dilution_grade(nsc, s.atm_remaining_pct_mcap, s.atm_qtr_sales_pct_mcap, s.buyback_yield_pct, fcf is not None and fcf > 0,
                                                 toxic or bool(a.get("tx")), lim)
    return s


def summarize_candidate(c: Mapping[str, Any], fx: Mapping[str, float], events: Mapping[str, list[dict[str, Any]]],
                        as_of: date, lim: Mapping[str, float] | None = None) -> dict[str, Any]:
    """Build serialized capital-capture dict + Rule #5 dilution_grade for one runtime_facts / Spotlight item."""
    fin_fx = cp.pos_float(c.get("fin_fx"))
    usd = lambda v: None if (x := cp.finite_float(v)) is None or not fin_fx else x * fin_fx   # noqa: E731
    sym, mkt = str(c["symbol"]).upper(), str(c.get("market") or "")
    ev = parse_official(mkt, events.get(sym, ()), "public_events") if mkt in FIELDS else []
    s = summarize(mcap_usd=c.get("mcap_usd"), revenue_ttm_usd=usd(c.get("revenue_ttm")), fcf_ttm_usd=usd(c.get("fcf_ttm")), atm=c.get("atm"),
                  nonus_events=ev, fx=fx, shares_now=c.get("shares"), shares_year_ago=c.get("shares_year_ago"),
                  net_share_change_yoy_pct=c.get("net_share_change_yoy_pct"), today=as_of, lim=lim or limits())
    return {**s.to_dict(), "nonus_events": ev, "inputs": {"mcap_usd": c.get("mcap_usd"), "revenue_ttm_usd": usd(c.get("revenue_ttm")),
                                                         "revenue_basis": c.get("revenue_basis"), "fcf_ttm_usd": usd(c.get("fcf_ttm")),
                                                         "atm": c.get("atm"), "shares": c.get("shares")}}


def workbench_payload(root: Path, as_of: date, out_dir: Path | None = None) -> dict[str, Any]:
    """summarize() per --refresh candidate from the read-only runtime caches (prices market cap / shares, SEC deep-report dilution, sec_filings ATM,
    non-SEC share counts, official public_events rows). A figure absent from every cache stays None (no buyback / SBC is ever inferred)."""
    import global_universe as gu
    facts, lim = gu.runtime_facts(Path(root), as_of), limits()
    events: dict[str, list[dict[str, Any]]] = {}
    for e in gu.cache_doc(Path(root), "cache/public_events/latest.json").get("events") or ():
        if isinstance(e, Mapping) and e.get("symbol") and str(e.get("published_on") or "") <= as_of.isoformat():
            h, d = e.get("headline_zh") or e.get("headline") or "", e.get("published_on")
            events.setdefault(str(e["symbol"]).upper(), []).append({"subject": h, "title": h, "report_nm": h, "date": d, "rcept_dt": d, "url": e.get("source_url")})
    by_symbol: dict[str, Any] = {c["symbol"]: summarize_candidate(c, facts["fx"], events, as_of, lim) for c in facts["candidates"]}
    return {"available": True, "by_symbol": by_symbol, "limits": lim, "as_of": as_of.isoformat(), "events": events}
