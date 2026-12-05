#!/usr/bin/env python3
"""Global equity discovery and 100x Serenity evaluation across all supported non-US markets."""
from __future__ import annotations

import math, re, statistics
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable, Sequence

import bottleneck_top20_v3 as top20, core_primitives as cp, global_pit_store as gps, nonsec_fundamentals as nsf, sec_universe_t11a as t11, serenity_archetypes as sa, yahoo_timeseries as yts

SUFFIX_TO_MARKET = {"": "US", ".TW": "TW", ".TWO": "TW", ".T": "JP", ".KS": "KR", ".KQ": "KR", ".ST": "SE", ".DE": "DE", ".PA": "EU", ".AS": "EU", ".BR": "EU", ".MI": "EU", ".TO": "CA", ".V": "CA", ".L": "UK", ".HK": "HK", ".LS": "EU", ".IR": "EU", ".AX": "AU", ".SW": "CH", ".NS": "IN", ".SI": "SG", ".HE": "FI", ".CO": "DK", ".OL": "NO", ".IC": "IS"}
MARKET_ZH = {"US": "美國", "TW": "台灣", "JP": "日本", "KR": "韓國", "SE": "瑞典", "DE": "德國", "EU": "歐洲", "CA": "加拿大", "UK": "英國", "HK": "香港", "AU": "澳洲", "CH": "瑞士", "IN": "印度", "SG": "新加坡", "FI": "芬蘭", "DK": "丹麥", "NO": "挪威", "IS": "冰島"}
VENUE_TO_SUFFIX = {"TWSE": ".TW", "TPEX": ".TWO", "TSE": ".T", "KRX": ".KS", "KOSPI": ".KS", "KOSDAQ": ".KQ", "EURONEXT PARIS": ".PA", "EURONEXT AMSTERDAM": ".AS", "EURONEXT BRUSSELS": ".BR", "BORSA ITALIANA": ".MI", "NASDAQ STOCKHOLM": ".ST", "FIRST NORTH": ".ST", "FIRST NORTH SWEDEN": ".ST", "LSE": ".L", "MAINMARKET": ".L", "AIM": ".L", "XETRA": ".DE", "TSX": ".TO", "TSXV": ".V", "TSX-V": ".V", "TSX VENTURE": ".V", "HKEX": ".HK", "JPX": ".T", "EURONEXT LISBON": ".LS", "EURONEXT DUBLIN": ".IR", "ASX": ".AX", "SIX": ".SW", "NSE": ".NS", "SGX": ".SI", "SINGAPORE EXCHANGE": ".SI", "NASDAQ HELSINKI": ".HE", "NASDAQ COPENHAGEN": ".CO", "OSLO BORS": ".OL", "EURONEXT OSLO": ".OL", "NASDAQ ICELAND": ".IC"}
SEMI_ANNUAL_MARKETS = frozenset({"UK", "AU", "CH", "EU", "DE", "FI", "DK", "NO", "IS", "SG", "HK"})
MARKET_TO_CCY = {"US": "USD", "TW": "TWD", "JP": "JPY", "KR": "KRW", "SE": "SEK", "DE": "EUR", "EU": "EUR", "CA": "CAD", "UK": "GBP", "HK": "HKD", "AU": "AUD", "CH": "CHF", "IN": "INR", "SG": "SGD", "FI": "EUR", "DK": "DKK", "NO": "NOK", "IS": "ISK"}
GLOBAL_SUFFIXES = tuple(dict.fromkeys((*yts.NON_SEC_SUFFIXES, ".LS", ".IR", ".AX", ".SW", ".NS", ".SI", ".HE", ".CO", ".OL", ".IC")))
ADVERSARIAL_RISK_FLAGS = frozenset(("GROSS_MARGIN_CONTRACTING", "INVENTORY_OUTPACING_REVENUE", "RECEIVABLES_OUTPACING_REVENUE", "CASH_CONVERSION_WEAK", "EQUITY_CAPTURE_OVERHANG", "ATM_CAPACITY_UNKNOWN", "ATM_SALES_OVERHANG", "AUDITOR_CHANGE_8K_401", "IMPAIRMENT_8K_206"))
POSITIVE_SIGNAL_FLAGS = frozenset(("OPERATING_LEVERAGE_CONFIRMED", "FCF_POSITIVE_CONFIRMED", "PREPAYMENT_RPO_CONFIRMED"))
_AUDIT_FALSIFIERS = (({"INVENTORY_OUTPACING_REVENUE"}, "庫存增速持續超前營收增速（瓶頸緩解或通路堆積）"), ({"RECEIVABLES_OUTPACING_REVENUE"}, "應收帳款增速持續大幅超前營收"), ({"CASH_CONVERSION_WEAK"}, "營業利益為正但營業現金流持續為負"), ({"EQUITY_CAPTURE_OVERHANG", "ATM_SALES_OVERHANG"}, "股權稀釋或 ATM 銷售比例擴大壓抑每股獲利"), ({"AUDITOR_CHANGE_8K_401"}, "更換簽證會計師後續申報異常"))
_WHY_FLAGS = (("OPERATING_LEVERAGE_CONFIRMED", "營業槓桿擴張"), ("FCF_POSITIVE_CONFIRMED", "自由現金流為正"), ("EQUITY_CAPTURE_OVERHANG", "稀釋潛在壓抑"), ("GROSS_MARGIN_CONTRACTING", "毛利率收斂須觀察"), ("INVENTORY_OUTPACING_REVENUE", "庫存增速高於營收須觀察"), ("CASH_CONVERSION_WEAK", "現金轉換待驗證"))
MAX_ANNUAL_PROXY_AGE_DAYS, MAX_ANNUAL_TO_QUARTER_LAG_DAYS = 550, 460
_JSON_MTIME_CACHE: dict[tuple[str, int, int], dict[str, Any]] = {}
_ROSTER_FILE_CACHE: dict[tuple[str, int, int], tuple[dict[str, dict[str, Any]], dict[str, int]]] = {}
_SYM_OK, _FACTS_MEMO, _Q_END_SUFFIX = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,19}"), {}, {"1": "03-31", "2": "06-30", "3": "09-30", "4": "12-31"}
RUNTIME_FILES = ("cache/active_pool.json", "cache/company_deep_reports_latest.json", "cache/nonsec_fundamentals/latest.json", "cache/prices/latest.json", "cache/sec_filings/latest.json", "v342-options/market_quotes_options.json", "cache/market_quotes_options.json", "v342-options/options_carry_forward.json", "cache/options_carry_forward.json", "cache/tw_monthly_feeds/twse.json", "cache/tw_monthly_feeds/tpex.json")
_pos_finite = lambda v: cp.pos_float(v) is not None  # noqa: E731
_read_json = lambda path, encoding="utf-8": cp.safe_read_json(path, encoding=encoding)  # noqa: E731
_fx_for_ccy = lambda raw_ccy, fx_rates: gps.fx_usd(raw_ccy, fx_rates)  # noqa: E731
_pct = lambda v: None if (x := cp.finite_float(v)) is None else x / 100.0  # noqa: E731
_div = lambda a, b: a / b if a is not None and b else None  # noqa: E731
_dattr = lambda o, a, d=None: v if isinstance(v := getattr(o, a, None), dict) else ({} if d is None else d)  # noqa: E731
market_code_of = lambda symbol: SUFFIX_TO_MARKET.get("." + up.rsplit(".", 1)[1], "GLOBAL") if "." in (up := str(symbol).strip().upper()) else "US"  # noqa: E731
def _stat_memo(path: Path, cache: dict[tuple[str, int, int], Any], cap: int, load: Any, default: Any) -> Any:
    try: st = path.stat(); key = (str(path), st.st_mtime_ns, st.st_size)
    except OSError: return default
    if (hit := cache.get(key)) is not None: return hit
    res = load(path)
    if len(cache) >= cap: cache.clear()
    cache[key] = res; return res
def identity_to_yahoo_symbol(raw_symbol: str, venue: str, market: str) -> str | None:
    sym, mkt, ven = str(raw_symbol or "").strip().upper(), str(market or "").strip().upper(), str(venue or "").strip().upper()
    if not sym: return None
    if mkt == "US": return sym if "." not in sym and " " not in sym else None
    if "." in sym: return sym if sym.endswith(GLOBAL_SUFFIXES) else None
    return f"{sym.replace(' ', '-')}{suffix}" if (suffix := VENUE_TO_SUFFIX.get(ven)) else None
def load_global_identity_roster(identity_doc: Any) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    roster: dict[str, dict[str, Any]] = {}; counts: dict[str, int] = {}
    if not isinstance(shards := (identity_doc.get("symbol_shards") if isinstance(identity_doc, dict) else None), dict): return roster, counts
    for shard in shards.values():
        for row in (shard.get("rows") if isinstance(shard, dict) else None) or ():
            if not isinstance(row, list) or len(row) < 8 or str(row[6] or "").upper() != "COMMON_STOCK" or not (yahoo_sym := identity_to_yahoo_symbol(str(row[0]), str(row[1]), str(row[2]))): continue
            mkt, zh = market_code_of(yahoo_sym), row[9][0] if len(row) > 9 and isinstance(row[9], list) and row[9] and isinstance(row[9][0], str) else None
            if yahoo_sym not in roster: counts[mkt] = counts.get(mkt, 0) + 1
            roster[yahoo_sym] = {"symbol": yahoo_sym, "name": (zh or str(row[4] or row[5] or yahoo_sym).strip())[:40], "market": mkt, "venue": str(row[1]), "currency": str(row[7] or MARKET_TO_CCY.get(mkt, "USD")).upper()}
    return roster, counts
def load_global_identity_roster_file(path: Path) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    return _stat_memo(path, _ROSTER_FILE_CACHE, 8, lambda p: load_global_identity_roster(raw.get("payload", raw) if isinstance(raw := cp.safe_read_json(p), dict) else {}), ({}, {}))
def cache_doc(root: Path, rel: str) -> dict[str, Any]:
    """<root>/data/<rel> with collector payload unwrapped; {} when absent/unreadable."""
    return _stat_memo(Path(root) / "data" / rel, _JSON_MTIME_CACHE, 24, lambda p: (doc["payload"] if isinstance(doc.get("payload"), dict) else doc) if isinstance(doc := cp.safe_read_json(p, {}, encoding="utf-8-sig"), dict) else {}, {})
def _stage0_tier(runtime: Path, sym: str, meta: dict[str, Any], fx: dict[str, float], min_dv_hi: float, max_halt: int) -> tuple[int, str] | None:
    bp = runtime / "data" / "cache" / "universe_prices" / "bars" / f"{sym}.json"
    if not isinstance(raw := (_read_json(bp) if bp.is_file() else None), list) or not raw: return (2, sym)
    if is_halted_5d(raw, max_bad_days=max_halt): return None
    valid = [b for b in raw if isinstance(b, list) and len(b) >= 4 and _pos_finite(b[1]) and cp.finite_float(b[3]) is not None]
    if len(valid) < 20 or (rate := _fx_for_ccy(meta.get("currency") or ("GBX" if meta["market"] == "UK" else MARKET_TO_CCY.get(meta["market"], "USD")), fx)) is None: return (2, sym)
    dv_usd = statistics.median((cp.pos_float(b[2]) or float(b[1])) * float(b[3]) for b in valid[-20:]) * rate
    return (0, sym) if dv_usd >= min_dv_hi else ((1, sym) if dv_usd >= 500_000.0 else None)
def select_nonsec_batch(root: Path, *, cursor: int = 0, batch_size: int = 40, cfg: dict[str, Any] | None = None) -> tuple[list[str], int, int]:
    import active_pool
    runtime, cand_cfg, gates, priority, seen = Path(root), (cfg or {}).get("candidates") or {}, (cfg or {}).get("gates") or {}, [], set()
    def add(sym: str) -> None:
        if (up := str(sym or "").strip().upper()) and up.endswith(yts.NON_SEC_SUFFIXES) and up not in seen: seen.add(up); priority.append(up)
    for sym in active_pool.global_symbols(runtime): add(sym)
    if (tw_dir := runtime / "data" / "cache" / "tw_monthly_feeds").is_dir():
        min_ytd, min_yoy, tw_top, tw_hits = float(cand_cfg.get("tw_min_ytd_revenue_twd", 6e9)), float(cand_cfg.get("tw_min_yoy_pct", 20.0)), int(cand_cfg.get("tw_top", 25)), []
        for fname, suffix in (("twse.json", ".TW"), ("tpex.json", ".TWO")):
            for r in rows if isinstance(rows := _read_json(tw_dir / fname, encoding="utf-8-sig"), list) else ():
                try:
                    yoy, ytd_yoy, ytd_k = (float(str(r[k]).replace(",", "")) for k in ("營業收入-去年同月增減(%)", "累計營業收入-前期比較增減(%)", "累計營業收入-當月累計營收")); ytd_twd = ytd_k * 1000.0
                    if all(math.isfinite(x) for x in (yoy, ytd_yoy, ytd_twd)) and ytd_twd >= min_ytd and yoy >= min_yoy and ytd_yoy >= min_yoy: tw_hits.append((yoy, str(r["公司代號"]).strip() + suffix))
                except (KeyError, TypeError, ValueError): pass
        for _, sym in sorted(tw_hits, key=lambda item: (-item[0], item[1]))[:tw_top]: add(sym)
    for rel in ("config/bottleneck-layers-v3.json", "config/serenity-ticker-map-v1.json"):
        if not isinstance(doc := _read_json(runtime / rel), dict): continue
        for cap in (c for lay in doc.get("layers") or () for c in lay.get("capturers") or ()): add(str(cap.get("symbol") or ""))
        for item in (v for v in (doc.get("cashtags").values() if isinstance(doc.get("cashtags"), dict) else ()) if isinstance(v, dict)): add(str(item.get("symbol") or ""))
    roster, _ = load_global_identity_roster(_read_json(runtime / "data" / "cache" / "identity_shards_latest.json")); pdoc = _read_json(runtime / "data" / "cache" / "prices" / "latest.json")
    if isinstance(adr_doc := _read_json(runtime / "config" / "option-adr-map-v1.json"), dict):
        for sec in ("listings", "workbench_liquid_adrs"):
            if isinstance(tbl := adr_doc.get(sec), dict):
                for loc in tbl: add(loc)
    if isinstance(tfx_doc := _read_json(runtime / "config" / "taifex-stock-option-underlyings-v1.json"), dict) and isinstance(sso := tfx_doc.get("single_stock_options"), dict):
        for code in sso:
            tw, two = f"{str(code).strip().upper()}.TW", f"{str(code).strip().upper()}.TWO"
            add(two if two in roster and tw not in roster else tw)
    fx = {"USD": 1.0} | ({str(c).upper(): float(v["usd_per_unit"]) for c, v in ((pdoc.get("fx") or {}).get("rates") or {}).items() if isinstance(v, dict) and _pos_finite(v.get("usd_per_unit"))} if isinstance(pdoc, dict) else {})
    min_dv_hi, max_halt, by_mkt = float(gates.get("min_median_dollar_volume_usd", 5e6)), int(gates.get("halt_max_days_5d", (cfg or {}).get("halt_max_days_5d", 2))), {}
    for sym, meta in roster.items():
        if meta["market"] != "US" and sym.endswith(yts.NON_SEC_SUFFIXES) and (tier := _stage0_tier(runtime, sym, meta, fx, min_dv_hi, max_halt)) is not None: by_mkt.setdefault(meta["market"], []).append(tier)
    queues = {m: [s for _, s in sorted(ts)] for m, ts in sorted(by_mkt.items())}
    max_w = max((math.sqrt(len(qs)) + 2.0 for qs in queues.values()), default=1.0)
    steps, deficits, schedule = {m: (math.sqrt(len(qs)) + 2.0) / max_w for m, qs in queues.items()}, {m: 0.5 for m in queues}, []
    while queues:
        for m in list(queues):
            deficits[m] += steps[m]
            if deficits[m] >= 1.0 and queues[m]: schedule.append(queues[m].pop(0)); deficits[m] -= 1.0
            if not queues[m]: del queues[m]
    if (total := len(schedule)) > 0 and batch_size > 0:
        idx, taken, steps_n = cursor % total, 0, 0
        while taken < batch_size and steps_n < total:
            sym = schedule[idx]; idx = (idx + 1) % total; steps_n += 1
            if sym not in seen: add(sym); taken += 1
        return priority, idx, total
    return priority, 0, total
archetype_of = lambda symbol, industry="", metrics=None, sic=None: sa.classify_archetype(symbol, sic, str(industry or ""), metrics)["archetype"]  # noqa: E731
class _PitView:
    def __init__(self, inp: Any, conn: Any, asof: str, ccys: dict[str, str]):
        self._inp, self._conn, self._asof, self._bars, self.fx_memo = inp, conn, asof, {}, {}; base = _dattr(inp, "price_currencies")
        self.price_currencies = {**ccys, **base}
    def __getattr__(self, key: str) -> Any: return getattr(self._inp, key)
    def bars(self, sym: str) -> list[list[Any]]:
        if own := (self._inp.bars(sym) if hasattr(self._inp, "bars") else []): return own
        if sym not in self._bars: self._bars[sym] = [[int(d.replace("-", "")), c, a if a is not None else c, v or 0.0] for d, c, a, v, _ in gps.prices_asof(self._conn, sym, self._asof, 400)]
        return self._bars[sym]
def _norm_ym(ym: Any) -> str | None:
    if not (s := str(ym or "").strip()): return None
    if "-" in s:
        p = s.split("-", 1)
        if not (p[0].isdigit() and p[1].isdigit()): return None
        yr, mo = (int(p[0]) + 1911 if len(p[0]) <= 3 else int(p[0])), int(p[1])
    elif len(s) == 6 and s.isdigit(): yr, mo = int(s[:4]), int(s[4:6])
    elif len(s) in (4, 5) and s.isdigit(): yr, mo = int(s[:-2]) + 1911, int(s[-2:])
    else: return None
    return f"{yr:04d}-{mo:02d}" if 1 <= mo <= 12 else None
_tw_ym_pit_ok = lambda ym, day: True if (norm := _norm_ym(ym)) is None else (int(norm[:4]), int(norm[5:7])) < (day.year, day.month)  # noqa: E731
def statutory_freshness(period_ends: Sequence[str], market: str, asof: date, *, basis: str | None = None) -> tuple[float, str, int]:
    """(f_fresh, cadence_kind, overdue_days) under statutory SEC / non-SEC / semi-annual / TW reporting windows."""
    asof_d, ords = (cp.parse_iso_day(asof) if isinstance(asof, str) else asof), sorted({cp._day_ord(str(s)) for s in period_ends if cp.parse_iso_day(str(s)) is not None})
    mkt, deltas = str(market or "").strip().upper(), [b - a for a, b in zip(ords, ords[1:])]
    is_semi = (basis == "SEMI_ANNUAL_2H_BASIS") or (mkt in SEMI_ANNUAL_MARKETS and bool(deltas) and 165 <= statistics.median(deltas) <= 200)
    cadence, win = ("SEMI_ANNUAL", 272) if is_semi else ("QUARTERLY_SEC", 136) if mkt == "US" else ("TW_MONTHLY_HYBRID" if (mkt == "TW" or basis == "TW_MONTHLY_HYBRID") else "QUARTERLY_NON_SEC", 151)
    if not ords or asof_d is None: return 0.0, cadence, 999
    overdue = max(0, (asof_d.toordinal() - ords[-1]) - win); return math.exp(-0.015 * overdue), cadence, overdue
def _bar_day_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool): return None
    if type(val) is int: return val if 19000101 <= val <= 99991231 else None
    if hasattr(val, "year"): return val.year * 10000 + val.month * 100 + val.day
    if (d := cp.parse_iso_day(s := str(val).strip())) is not None: return d.year * 10000 + d.month * 100 + d.day
    return int(s) if len(s) == 8 and s.isdigit() else None
def _fast_bisect_bars(bars: Sequence[Any], cut: int) -> int:
    lo, hi = 0, len(bars)
    while lo < hi:
        mid = (lo + hi) >> 1
        if bars[mid][0] <= cut: lo = mid + 1
        else: hi = mid
    return lo
def _bad_tail(tail: list[tuple[Any, Any, float | None]], max_bad_days: int) -> bool:
    if not tail: return False
    vols20 = sorted(v for _, _, v in tail if v is not None and v >= 0); n = len(vols20)
    med = (vols20[n >> 1] if n & 1 else 0.5 * (vols20[(n >> 1) - 1] + vols20[n >> 1])) if vols20 else 0.0
    bad = sum(1 for h, lo, v in tail[:5] if (v is not None and v <= 0) or (h is not None and lo is not None and h == lo and v is not None and med > 0 and v < 0.1 * med))
    return bad >= max_bad_days
def _is_halted_5d_generic(bars: Sequence[Any], asof_int: int | None, max_bad_days: int) -> bool:
    parsed = []
    for b in bars or ():
        if isinstance(b, dict): d, h, lo, c, v = _bar_day_int(b.get("date") or b.get("trade_date")), cp.finite_float(b.get("high")), cp.finite_float(b.get("low")), cp.pos_float(b.get("close")) or cp.pos_float(b.get("adj_close")), cp.finite_float(b.get("volume"))
        elif isinstance(b, (list, tuple)) and len(b) >= 2:
            d = _bar_day_int(b[0])
            h, lo, c, v = (cp.finite_float(b[2]), cp.finite_float(b[3]), cp.pos_float(b[4]) or cp.pos_float(b[1]), cp.finite_float(b[5])) if len(b) >= 6 else (None, None, cp.pos_float(b[1]) or (cp.pos_float(b[2]) if len(b) > 2 else None), cp.finite_float(b[3]) if len(b) > 3 else None)
        else: continue
        if c is not None and (d is None or asof_int is None or d <= asof_int): parsed.append((d, h, lo, c, v))
    if not parsed: return False
    if all(x[0] is not None for x in parsed): parsed.sort(key=lambda x: x[0])
    return _bad_tail([(h, lo, v) for _, h, lo, _, v in reversed(parsed[-20:])], max_bad_days)
def is_halted_5d(bars: Sequence[Any], asof: Any = None, *, max_bad_days: int = 2) -> bool:
    """True when >= max_bad_days of last 5 bars <= asof have zero volume or flat-range volume collapse."""
    if not bars: return False
    asof_int = _bar_day_int(asof)
    if getattr(bars, "_sorted_ok", False):
        if (hi := _fast_bisect_bars(bars, asof_int) if asof_int is not None else len(bars)) == 0: return False
        tail: list[tuple[Any, Any, float | None]] = []
        for i in range(hi - 1, -1, -1):
            b = bars[i]; lb = len(b)
            if lb >= 6:
                c = b[4]
                if type(c) not in (int, float) or c <= 0 or not math.isfinite(c): c = b[1]
                if type(c) not in (int, float) or c <= 0 or not math.isfinite(c): continue
                h, lo, v = b[2], b[3], b[5]
            elif lb >= 2:
                c = b[1]
                if type(c) not in (int, float) or c <= 0 or not math.isfinite(c): c = b[2] if lb > 2 else None
                if type(c) not in (int, float) or c <= 0 or not math.isfinite(c): continue
                h, lo, v = None, None, (b[3] if lb > 3 else None)
            else: continue
            if v is not None and (type(v) not in (int, float) or not math.isfinite(v)): v = cp.finite_float(v)
            if h is not None and type(h) not in (int, float): h = cp.finite_float(h)
            if lo is not None and type(lo) not in (int, float): lo = cp.finite_float(lo)
            tail.append((h, lo, v))
            if len(tail) == 20: break
        return _bad_tail(tail, max_bad_days)
    return _is_halted_5d_generic(bars, asof_int, max_bad_days)
_pit_rows = lambda series, key, asof: [(d, v) for d, v in nsf._rows(series, key) if d <= asof]  # noqa: E731
def _quarter_gap_ok(ends: list[str]) -> bool:
    if len(ends) < 2: return False
    ords = [cp._day_ord(e) for e in ends]; return all(75 <= b - a <= 115 for a, b in zip(ords, ords[1:]))
def _semi_gap_ok(ends: list[str]) -> bool:
    if len(ends) < 4: return False
    ds = [cp._day_ord(e) for e in ends]; return all(165 <= b - a <= 200 for a, b in zip(ds, ds[1:])) and 330 <= (ds[-1] - ds[-3]) <= 400 and 330 <= (ds[-2] - ds[-4]) <= 400
_year_ago_val = lambda rows, end: hits[-1] if (hits := [v for d, v in rows if v > 0 and 330 <= cp._day_ord(end) - cp._day_ord(d) <= 400]) else None  # noqa: E731
def _ttm_at(rows: list[tuple[str, float]], ends: list[str]) -> float | None:
    by_day = dict(rows); return sum(by_day[e] for e in ends) if ends and all(e in by_day for e in ends) else None
def _series_yoy(series: dict[str, Any] | None, q_key: str, asof: str, *, a_key: str | None = None, min_q: int = 1) -> float | None:
    if not series: return None
    rows = _pit_rows(series, q_key, asof)
    if a_key and len(rows) < min_q: rows = _pit_rows(series, a_key, asof)
    return (rows[-1][1] / ago - 1.0) if rows and (ago := _year_ago_val(rows, rows[-1][0])) and ago > 0 and rows[-1][1] > 0 else None
def build_serenity_audit(cand: dict[str, Any], metrics: dict[str, Any] | None, flags: list[str], cfg: dict[str, Any]) -> dict[str, Any]:
    flag_set, gm_chg, gm = set(flags), (metrics or {}).get("gross_margin_change"), (metrics or {}).get("gross_margin")
    op_signals = [f for f in flags if f in POSITIVE_SIGNAL_FLAGS]
    if gm_chg is not None and gm_chg >= 0.02 and "GROSS_MARGIN_EXPANDING" not in op_signals: op_signals.append("GROSS_MARGIN_EXPANDING")
    risk_flags, verified = [f for f in flags if f in ADVERSARIAL_RISK_FLAGS or f in ("REVENUE_STEP_CHANGE", "ACQUISITION_UNQUANTIFIED")], cand.get("layer_evidence") == "VERIFIED_BOTTLENECK_LAYER"
    thesis = "BOTTLENECK_THESIS" if verified and any(f in op_signals for f in ("GROSS_MARGIN_EXPANDING", "OPERATING_LEVERAGE_CONFIRMED", "PREPAYMENT_RPO_CONFIRMED")) else ("HYBRID" if verified or ("OPERATING_LEVERAGE_CONFIRMED" in op_signals and gm is not None and gm >= 0.40 and (gm_chg or 0.0) >= 0) else "EXPANSION_THESIS")
    falsifiers = ["連續兩季營收年增低於 20%", "毛利率年減達 10 個百分點以上或毛利轉負", "股數年增達 20% 以上、ATM 達市值 50% 或出現有毒融資條款", *(msg for keys, msg in _AUDIT_FALSIFIERS if keys & flag_set)]
    return {"standard": "serenity-100x-v1", "thesis_type": thesis, "phase": cand.get("phase"), "equity_capture": cand.get("equity_capture", "NONE"), "rules_basis": cand.get("basis", "PARTIAL"), "gates_passed": bool(cand.get("eligible")), "operating_signals": op_signals, "risk_flags": risk_flags, "falsifiers": falsifiers}
def _global_why_zh(market: str, currency: str, m: dict[str, Any], score: float, flags: list[str]) -> str:
    parts = [f"{MARKET_ZH.get(market, market)}（{currency}）"]
    for key, label, mul, dec in (("revenue_yoy", "營收年增", 100, 0), ("revenue_acceleration", "增速較前期", 100, 0), ("gross_margin_change", "毛利率變動", 100, 1)):
        if m.get(key) is not None: parts.append(f"{label} {f'{{:+.{dec}f}}'.format(m[key] * mul)}{'%' if dec == 0 and key == 'revenue_yoy' else ' 個百分點'}")
    flag_set = set(flags); parts.extend(msg for flag, msg in _WHY_FLAGS if flag in flag_set)
    return "；".join(parts) + f"（全球 Serenity v5 指標值 {score:.2f}）"
def _cision_yoy(inp: Any, sym: str, asof: str) -> float | None:
    rec = _dattr(inp, "cision_revenue").get(sym)
    chk, stamp = rec.get("check") if isinstance(rec, dict) else None, str(rec.get("first_seen_at") or rec.get("rss_read_at") or "")[:10] if isinstance(rec, dict) else ""
    if not (isinstance(chk, dict) and cp.parse_iso_day(stamp) is not None and stamp <= asof) or not (pm := re.match(r"^(\d{4})-Q([1-4])$", str(chk.get("period") or "").strip())): return None
    return cp.finite_float(chk.get("revenue_yoy")) if f"{pm.group(1)}-{_Q_END_SUFFIX[pm.group(2)]}" <= asof else None
def _tw_3m_bridge(sym: str, day: date, latest_end: str, rev_q: list[tuple[str, float]], tw_row: dict[str, Any] | None, inp: Any) -> float | None:
    months: dict[str, dict[str, Any]] = {}
    def _ingest(m_ym: Any, rec: dict[str, Any]) -> None:
        if (k := _norm_ym(m_ym)) and _tw_ym_pit_ok(k, day): months[k] = {**months.get(k, {}), **{fk: fv for fk, fv in rec.items() if fv is not None}}
    for r in [*(getattr(inp, "tw_rows", None) or ()), *([tw_row] if isinstance(tw_row, dict) else ())]:
        if isinstance(r, dict) and str(r.get("symbol") or sym).upper() == sym and r.get("ym"): _ingest(r["ym"], r)
    for src in (tw_row.get("months") if isinstance(tw_row, dict) else None, _dattr(inp, "tw_months").get(sym)):
        if isinstance(src, dict):
            for k, v in src.items(): _ingest(k, v if isinstance(v, dict) else {"yoy": v})
    q_ends, asof = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}, day.isoformat()
    rev_of = lambda m: cp.pos_float(m.get("revenue_twd") or m.get("monthly_revenue_twd") or m.get("revenue") or m.get("val"))
    for yr in sorted({int(k[:4]) for k in months}, reverse=True):
        for qn in (4, 3, 2, 1):
            qe, ks = f"{yr:04d}-{q_ends[qn]}", [f"{yr:04d}-{3 * (qn - 1) + m:02d}" for m in (1, 2, 3)]
            if qe <= latest_end or qe > asof or not all(k in months for k in ks): continue
            revs = [rev_of(months[k]) for k in ks]
            if all(r is not None for r in revs):
                agos = [rev_of(months[k]) if k in months else None for k in [f"{yr - 1:04d}-{3 * (qn - 1) + m:02d}" for m in (1, 2, 3)]]
                if all(a is not None for a in agos): return sum(revs) / sum(agos) - 1.0  # type: ignore[arg-type]
                if (q_ago := _year_ago_val(rev_q, qe)): return sum(revs) / q_ago - 1.0  # type: ignore[arg-type]
            yoys = [cp.finite_float(months[k].get("monthly_yoy")) if months[k].get("monthly_yoy") is not None else (None if (v := cp.finite_float(months[k].get("yoy"))) is None else v / 100.0) for k in ks]
            if all(y is not None for y in yoys): return statistics.fmean(yoys)  # type: ignore[arg-type]
    return None
def _lse_scale_check(market: str, raw_q_ccy: str, quote_fx: float | None, bars: Sequence[Any], cut: int, end: str, rev_ttm: float, rev_ttm_usd: float, gp_ttm: float | None, ann_rev: list[tuple[str, float]], shares_latest: float | None, series: dict[str, Any] | None) -> tuple[float | None, str, bool]:
    if market != "UK": return quote_fx, str(raw_q_ccy), False
    closes = [c for b in bars if ((d := _bar_day_int(b[0] if isinstance(b, (list, tuple)) and b else (b.get("date") or b.get("trade_date") if isinstance(b, dict) else None))) is None or d <= cut) and (c := cp.pos_float(b[4] if len(b) >= 6 else b[1]) if isinstance(b, (list, tuple)) and len(b) >= 2 else (cp.pos_float(b.get("close")) if isinstance(b, dict) else None)) is not None]
    if any(b / a >= 50.0 or b / a <= 0.02 for a, b in zip(closes, closes[1:])): return quote_fx, str(raw_q_ccy), True
    ccys = {str(r.get("currencyCode") or "").strip() for rows in (series or {}).values() for r in (rows or ()) if isinstance(r, dict) and r.get("currencyCode")}
    if ("GBP" in ccys and bool(ccys & {"GBp", "GBX", "GBx"})) or (gp_ttm is not None and rev_ttm > 0 and abs(gp_ttm) / rev_ttm >= 50.0) or (ann_rev and rev_ttm > 0 and abs((date.fromisoformat(end) - date.fromisoformat(ann_rev[-1][0])).days) <= 400 and (ann_rev[-1][1] / rev_ttm >= 50.0 or rev_ttm / ann_rev[-1][1] >= 50.0)): return quote_fx, str(raw_q_ccy), True
    q_ccy, q_fx = str(raw_q_ccy), quote_fx
    if closes and shares_latest and q_fx and rev_ttm_usd > 0:
        ps = (closes[-1] * shares_latest * q_fx) / rev_ttm_usd
        if q_ccy.upper() == "GBP" and ps >= 50.0 and 0.05 <= ps * 0.01 <= 50.0: q_fx, q_ccy, ps = q_fx * 0.01, "GBX", ps * 0.01
        if ps >= 200.0 or ps <= 0.02: return q_fx, q_ccy, True
    return q_fx, q_ccy, False
def _flow_fx(pit_conn: Any, report_ccy: Any, end_ord: int, day: date, asof: str, report_fx: float, fx_rates: dict[str, float]) -> tuple[float, str]:
    if pit_conn is None or str(report_ccy).upper() == "USD": return report_fx, ("FX_PERIOD_AVERAGE" if str(report_ccy).upper() == "USD" else "FX_SPOT_FALLBACK")
    p_end = date.fromordinal(min(end_ord, day.toordinal()))
    fx_v, basis = gps.flow_avg_fx_usd(pit_conn, report_ccy, date.fromordinal(p_end.toordinal() - 364).isoformat(), p_end.isoformat(), asof, fallback=fx_rates)
    return (fx_v if fx_v is not None else report_fx), basis
def _nonsec_ttm_pack(series: dict[str, Any] | None, asof: str, ttm_ends: list[str], prev_ends: Sequence[str] = (), rev_q: Sequence[tuple[str, float]] = ()) -> tuple[Any, ...]:
    gp_q, oi_q, ni_q, cfo_q, fcf_q, cap_q, ie_q, sbc_q = ([_pit_rows(series, k, asof) if series else [] for k in ("quarterlyGrossProfit", "quarterlyOperatingIncome", "quarterlyNetIncome", "quarterlyOperatingCashFlow", "quarterlyFreeCashFlow", "quarterlyCapitalExpenditure", "quarterlyInterestExpense", "quarterlyStockBasedCompensation")])
    gp_ttm, oi_ttm, ni_ttm, cfo_ttm, fcf_ttm, cap_ttm, ie_ttm, sbc_ttm = (_ttm_at(q, ttm_ends) if ttm_ends else None for q in (gp_q, oi_q, ni_q, cfo_q, fcf_q, cap_q, ie_q, sbc_q))
    if fcf_ttm is None and cfo_ttm is not None and cap_ttm is not None: fcf_ttm = cfo_ttm - abs(cap_ttm)
    assets_r, cash_r, std_r, ltd_r = ((_pit_rows(series, f"quarterly{k}", asof) or _pit_rows(series, f"annual{k}", asof)) if series else [] for k in ("TotalAssets", "CashAndCashEquivalents", "CurrentDebt", "LongTermDebt"))
    rev, cap0, rev_ttm = dict(rev_q), _ttm_at(cap_q, prev_ends), _ttm_at(rev_q, ttm_ends)
    extras = {"gross_profit": gp_ttm, "gross_profit_prior": _ttm_at(gp_q, prev_ends), "sbc_ttm": sbc_ttm, "sbc_to_revenue": _div(sbc_ttm, rev_ttm), "interest_expense": ie_ttm, "interest_coverage": None if oi_ttm is None or not ie_ttm else oi_ttm / abs(ie_ttm), "short_term_debt": std_r[-1][1] if std_r else None, "long_term_debt": ltd_r[-1][1] if ltd_r else None,
              "gm_history": [g / rev[d] for d, g in gp_q if rev.get(d, 0) > 0 and (not ttm_ends or d < ttm_ends[-1])][-20:], "capex_yoy": abs(cap_ttm) / abs(cap0) - 1.0 if cap_ttm is not None and cap0 else None, "capex_to_revenue": None if cap_ttm is None or not rev_ttm or rev_ttm <= 0 else abs(cap_ttm) / rev_ttm}
    return gp_q, gp_ttm, oi_q, oi_ttm, ni_ttm, cfo_ttm, fcf_ttm, (assets_r[-1][1] if assets_r else None), (cash_r[-1][1] if cash_r else None), _series_yoy(series, "quarterlyOrdinarySharesNumber", asof, a_key="annualOrdinarySharesNumber", min_q=2), _series_yoy(series, "quarterlyAccountsReceivable", asof), _series_yoy(series, "quarterlyInventory", asof), extras
def erosion_flags(m: dict[str, Any], flags: Sequence[str], q_cfg: dict[str, Any]) -> list[str]:
    """Flag-only forensic mirrors for the pool's exit discipline; missing data never flags (unknown is never zero: unknown debt included) and net-cash issuers (cash + short-term investments >= debt) skip coverage warnings."""
    gmc, cov, csh, sti, td, st, lt = (cp.finite_float(m.get(k)) for k in ("gross_margin_change", "interest_coverage", "cash", "short_term_investments", "total_debt", "short_term_debt", "long_term_debt"))
    debt = td if td is not None else (None if st is None and lt is None else (st or 0.0) + (lt or 0.0))
    cov_bad = cov is not None and debt is not None and cov < float(q_cfg.get("interest_coverage_weak_max", 2.0)) and (csh is None or debt > csh + (sti or 0.0))
    return [f for f, hit in (("MARGIN_ANOMALY", gmc is not None and gmc >= float(q_cfg.get("margin_anomaly_gm_jump", 0.10)) and bool({"INVENTORY_OUTPACING_REVENUE", "RECEIVABLES_OUTPACING_REVENUE"} & set(flags))), ("INTEREST_COVERAGE_WEAK", cov_bad)) if hit and f not in flags]
def _residual_1a(rev_q: list[tuple[str, float]], ann_rev: list[tuple[str, float]], min_yoy: float) -> tuple[float | None, float | None, str | None]:
    """4Q + 1A: FY minus its reported tail quarters is exactly the year-ago fiscal YTD, and each of the last two quarters' YoY is >= q / that YTD; only a confirmed pair returns (YTD growth twice: acceleration stays neutral)."""
    last4 = rev_q[-4:]
    if len(last4) < 4 or not _quarter_gap_ok([d for d, _ in last4]) or not (fy := [a for a in ann_rev if last4[0][0] <= a[0] < last4[-1][0] and a[1] > 0]): return None, None, None
    after, y_prior = [v for d, v in last4 if d > fy[-1][0]], fy[-1][1] - sum(v for d, v in last4 if d <= fy[-1][0])
    if y_prior <= 0 or len(after) < 2 or min(after[-2:]) / y_prior - 1.0 < min_yoy or abs(cp._day_ord(last4[-1][0]) - cp._day_ord(fy[-1][0]) - round(91.25 * len(after))) > 20: return None, None, None
    g = sum(after) / y_prior - 1.0; return g, g, None
def _audited_residual_bridge(rev_q: list[tuple[str, float]], ann_rev: list[tuple[str, float]], min_yoy: float) -> tuple[float | None, float | None, str | None]:
    """Theorem 20: 4Q + >=2A audited residual bridge with k=0/4 calendar, monotonicity, and k=1 guards; without an annual pair it falls back to the 4Q + 1A residual."""
    pairs = [i for i in range(1, len(ann_rev)) if 340 <= cp._day_ord(ann_rev[i][0]) - cp._day_ord(ann_rev[i - 1][0]) <= 390 and ann_rev[i][1] > 0 and ann_rev[i - 1][1] > 0]
    if not pairs: return _residual_1a(rev_q, ann_rev, min_yoy)
    if len(rev_q) < 4 or not _quarter_gap_ok([d for d, _ in rev_q[-4:]]): return None, None, "SEASONALITY_ALIENATION"
    last4 = rev_q[-4:]; idx = max((i for i in pairs if ann_rev[i][0] <= last4[-1][0]), default=pairs[-1]); a1_end, a1_val = ann_rev[idx]; a0_val = ann_rev[idx - 1][1]
    after, tail = [q for q in last4 if q[0] > a1_end], [q for q in last4 if q[0] <= a1_end]; k = len(after)
    if k == 0: return None, None, "TTM_OVERLAP_DOUBLE_COUNT"
    if k == 4 or abs((cp._day_ord(last4[-1][0]) - cp._day_ord(a1_end)) - round(91.25 * k)) > 20: return None, None, "FISCAL_CALENDAR_MISMATCH"
    r_tail, y_curr = sum(v for _, v in tail), sum(v for _, v in after); y_prior, ttm = a1_val - r_tail, y_curr + r_tail
    if y_prior <= 0 or y_curr <= 0: return None, None, "YTD_NON_MONOTONE_OR_RESTATED"
    g_prev = a1_val / a0_val - 1.0
    if k in (2, 3): return y_curr / y_prior - 1.0, g_prev, None
    if max(v for _, v in last4) / ttm > 0.55: return None, None, "SEASONALITY_ALIENATION"
    g_ytd, g_curr = y_curr / y_prior - 1.0, ttm / a1_val - 1.0
    return (g_curr, g_prev, None) if (ttm > a1_val > a0_val and g_ytd >= min_yoy and g_curr >= min_yoy and g_prev >= min_yoy) else (g_curr, g_prev, "YOY_NOT_CONFIRMED_2Q")

def evaluate_global_symbol(symbol: str, series: dict[str, Any] | None, day: date, inp: Any, *, tw_row: dict[str, Any] | None = None, nonus_basis: dict[str, Any] | None = None) -> dict[str, Any]:
    import dynamic_pool as dp
    cfg, q_cfg, asof, cut, sym = inp.cfg, inp.cfg["quality"], day.isoformat(), day.year * 10000 + day.month * 100 + day.day, str(symbol).upper()
    market, roster_meta, layer_info, fb = market_code_of(sym), _dattr(inp, "global_identity").get(sym) or {}, _dattr(inp, "static_layers").get(sym), _dattr(inp, "fallback_names")
    layer, layer_ev, name, industry, phase = (layer_info[0] if layer_info else None), ("VERIFIED_BOTTLENECK_LAYER" if layer_info else "SIC_PROXY_CANDIDATE"), (tw_row or {}).get("name") or roster_meta.get("name") or fb.get(sym) or "", layer_info[1] if layer_info else ((tw_row or {}).get("sector") or f"{MARKET_ZH.get(market, market)}市場標的"), _dattr(inp, "phases").get(sym)
    basis_ccy = nonus_basis.get("currency") if isinstance(nonus_basis, dict) else None
    if isinstance(nonus_basis, dict) and not basis_ccy and isinstance(ops := nonus_basis.get("operands"), list) and ops and isinstance(ops[0], list) and ops[0] and isinstance(ops[0][0], dict): basis_ccy = ops[0][0].get("unit")
    series_ccy = nsf.currency(series) if series else None; report_ccy = series_ccy or basis_ccy or roster_meta.get("currency") or MARKET_TO_CCY.get(market, "USD")
    fx_rates, pit_conn = _dattr(inp, "fx_rates", {"USD": 1.0}), getattr(inp, "_conn", None) or (c if isinstance(c := getattr(inp, "global_pit", None), gps.sqlite3.Connection) else None)
    memo = inp.fx_memo if isinstance(inp, _PitView) else {}  # per-day view: one SQLite FX read per currency / period end, not per symbol
    fx_get = lambda ccy: 1.0 if str(ccy).upper() == "USD" else memo[ccy] if ccy in memo else memo.setdefault(ccy, gps.spot_fx_usd(pit_conn, ccy, asof, fallback=fx_rates)[0] if pit_conn is not None else gps.fx_usd(ccy, fx_rates))
    flow_fx = lambda e_ord: memo[k] if (k := (report_ccy, e_ord)) in memo else memo.setdefault(k, _flow_fx(pit_conn, report_ccy, e_ord, day, asof, report_fx, fx_rates))
    report_fx, raw_quote_ccy = fx_get(report_ccy), _dattr(inp, "price_currencies").get(sym) or ("GBX" if market == "UK" and str(roster_meta.get("currency") or "").strip().upper() not in ("USD", "EUR") else MARKET_TO_CCY.get(market, str(report_ccy)))
    quote_fx, leads_attr, sic = fx_get(raw_quote_ccy), getattr(inp, "leads", None), roster_meta.get("sic") or (tw_row or {}).get("sic")
    base: dict[str, Any] = {"symbol": sym, "cik": None, "name": str(name).strip(), "market": market, "currency": str(report_ccy).upper(), "quote_currency": str(raw_quote_ccy), "fx_usd_per_unit": report_fx, "flow_fx_usd_per_unit": report_fx, "fx_basis": "FX_SPOT_FALLBACK", "sic": sic, "sic_group": str(sic)[:2] if sic else None, "layer": layer, "layer_evidence": layer_ev, "industry": industry, "score": 0.0, "basis": "NO_REVENUE_BASIS", "eligible": False, "exit_reason": None, "flags": [], "equity_capture": "NONE", "phase": phase, "yoy": None, "quarter": None, "ready": True, "wait_reason": None, "why_zh": "", "shares_yoy": None, "gross_margin": None, "lead": sym in (leads_attr if isinstance(leads_attr, (set, frozenset, list, tuple)) else ())}
    if report_fx is None: return {**base, "exit_reason": "NO_FX_RATE"}
    bars = inp.bars(sym) if hasattr(inp, "bars") else []
    halted = is_halted_5d(bars, day, max_bad_days=int((cfg.get("gates") or {}).get("halt_max_days_5d", cfg.get("halt_max_days_5d", 2))))
    rev_map: dict[str, float] = {d: v for d, v in (_pit_rows(series, "quarterlyTotalRevenue", asof) if series else ()) if v > 0}
    if isinstance(nonus_basis, dict) and (not series_ccy or not basis_ccy or str(basis_ccy).upper() == str(series_ccy).upper()):
        for rq in nonus_basis.get("revenue_quarters") or ():
            if cp.parse_iso_day(end_s := str(rq.get("end") or "")) and end_s <= asof and _pos_finite(val := rq.get("revenue")) and end_s not in rev_map: rev_map[end_s] = float(val)
    rev_q, ann_rev, cision_y = sorted(rev_map.items()), (_pit_rows(series, "annualTotalRevenue", asof) if series else []), _cision_yoy(inp, sym, asof)
    if len(rev_q) < 2 and not ann_rev and cision_y is None: return {**base, "exit_reason": "INSUFFICIENT_QUARTER_HISTORY", "ready": False, "wait_reason": "COLD_START_NO_GLOBAL_HISTORY"}
    last4_ends = [d for d, _ in rev_q[-4:]] if len(rev_q) >= 4 else []
    q_ok = len(rev_q) >= 4 and _quarter_gap_ok(last4_ends); semi_ok = (not q_ok) and len(rev_q) >= 4 and _semi_gap_ok(last4_ends)
    if not q_ok and not semi_ok:
        end, cur_v = (rev_q[-1][0] if rev_q else (ann_rev[-1][0] if ann_rev else None)), (rev_q[-1][1] if rev_q else None)
        ago_v = _year_ago_val(rev_q, end) if rev_q and end else None
        yoy = (cur_v / ago_v - 1.0) if cur_v is not None and ago_v and ago_v > 0 else cision_y
        if yoy is None and len(ann_rev) >= 2 and (a_prev := _year_ago_val(ann_rev, ann_rev[-1][0])) and ann_rev[-1][1] > 0: yoy = ann_rev[-1][1] / a_prev - 1.0
        q_last_d, afresh = (cp.parse_iso_day(rev_q[-1][0]) if rev_q else None), lambda r, qd: bool(r and (ad := cp.parse_iso_day(r[-1][0])) is not None and (day - ad).days <= MAX_ANNUAL_PROXY_AGE_DAYS and (qd is None or (qd - ad).days <= MAX_ANNUAL_TO_QUARTER_LAG_DAYS))
        ann_fresh = afresh(ann_rev, q_last_d); rev_ttm = ann_rev[-1][1] if ann_fresh else None
        end_d = cp.parse_iso_day(end) or (cp.parse_iso_day(ann_rev[-1][0]) if ann_rev else None) or day
        eff_flow_fx, fx_basis = flow_fx(end_d.toordinal()); rev_ttm_usd = rev_ttm * eff_flow_fx if rev_ttm is not None else None
        gp_q, gp_a = (_pit_rows(series, "quarterlyGrossProfit", asof) if series else []), (_pit_rows(series, "annualGrossProfit", asof) if series else [])
        gp_a_fresh = afresh(gp_a, q_last_d); same_gp = bool(gp_q and end and gp_q[-1][0] == end)
        gp_latest, rev_den = (gp_q[-1][1] if same_gp else (gp_a[-1][1] if gp_a_fresh else (gp_q[-1][1] if gp_q else None))), (cur_v if same_gp and cur_v else (rev_ttm if gp_a_fresh else cur_v))
        gm, shares_yoy = ((gp_latest / rev_den) if gp_latest is not None and rev_den and rev_den > 0 else None), _series_yoy(series, "quarterlyOrdinarySharesNumber", asof, a_key="annualOrdinarySharesNumber", min_q=2)
        metrics = {"revenue_yoy": yoy, "revenue_yoy_prev": None, "gross_margin": gm, "gross_margin_change": None, "shares_yoy": shares_yoy}
        eq_sev, eq_flags = dp.equity_capture_severity(metrics, None, False, inp.limits, cfg)
        dil_lim = float(_dattr(inp, "limits").get(cfg["gates"]["dilution_pct_policy_key"], 20.0))
        _, _, b_partial_err = _audited_residual_bridge(rev_q, ann_rev, q_cfg["yoy_confirm_min"])
        blocker = ("DILUTION_BLOCK" if shares_yoy is not None and shares_yoy * 100 >= dil_lim else "REVENUE_TTM_BELOW_MIN" if rev_ttm_usd is not None and rev_ttm_usd < q_cfg["revenue_ttm_min_usd"] else "GROSS_PROFIT_NONPOSITIVE" if gp_latest is not None and gp_latest * eff_flow_fx <= float(q_cfg.get("gross_profit_min_usd", 0.0)) else b_partial_err if b_partial_err and rev_q else "YOY_NOT_CONFIRMED_2Q" if yoy is not None and yoy < q_cfg["yoy_confirm_min"] else "INSUFFICIENT_QUARTER_HISTORY" if len(rev_q) < 4 else "PERIOD_LENGTH_MISMATCH")
        wait = "COLD_START_NO_GLOBAL_HISTORY" if blocker == "INSUFFICIENT_QUARTER_HISTORY" and len(rev_q) < 4 else None
        flags = [*eq_flags, *(("QUARTER_GAP_DETECTED",) if len(rev_q) >= 4 else ("PARTIAL_QUARTER_FEED",)), *(("STALE_ANNUAL_PROXY",) if (ann_rev and not ann_fresh) else (("ANNUAL_REVENUE_PROXY",) if rev_ttm is not None else ())), "PARTIAL_BASIS"]
        base.update(basis="PARTIAL" if yoy is not None else "NO_REVENUE_BASIS", yoy=yoy, quarter=end, flags=flags, equity_capture=eq_sev, exit_reason=blocker, ready=wait is None, wait_reason=wait, flow_fx_usd_per_unit=eff_flow_fx, fx_basis=fx_basis, shares_yoy=None if shares_yoy is None else round(shares_yoy, 4), gross_margin=None if gm is None else round(gm, 4), why_zh=_global_why_zh(market, str(report_ccy).upper(), metrics, 0.0, flags) if yoy is not None else f"{MARKET_ZH.get(market, market)}（{report_ccy}）季度財報缺漏，未能通過 Serenity 連續檢核")
        base["serenity_audit"], base["archetype"] = build_serenity_audit(base, metrics, flags, cfg), archetype_of(sym, f"{industry} {layer or ''}", metrics); return base
    flags, tw_confirmed = (["SEMI_ANNUAL_2H_BASIS"] if semi_ok else []), False
    if semi_ok:
        ttm_ends, prev_ttm_ends, end, rev_ttm = last4_ends[-2:], last4_ends[-4:-2], last4_ends[-1], rev_q[-1][1] + rev_q[-2][1]
        yoy, yoy_prev, ago_rev, rev_basis_tag = ((rev_q[-1][1] / rev_q[-3][1] - 1.0) if rev_q[-3][1] > 0 else None), ((rev_q[-2][1] / rev_q[-4][1] - 1.0) if rev_q[-4][1] > 0 else None), (rev_q[-3][1] if rev_q[-3][1] > 0 else None), "SEMI_ANNUAL_2H_BASIS"
    else:
        ttm_ends, p4_cand, end, rev_ttm = last4_ends, ([d for d, _ in rev_q[-8:-4]] if len(rev_q) >= 8 else []), last4_ends[-1], sum(v for _, v in rev_q[-4:])
        prev_ttm_ends, ago_rev, prev_ago_rev = (p4_cand if len(p4_cand) == 4 and _quarter_gap_ok(p4_cand) else []), _year_ago_val(rev_q, end), _year_ago_val(rev_q, rev_q[-2][0])
        yoy, yoy_prev, rev_basis_tag = ((rev_q[-1][1] / ago_rev - 1.0) if ago_rev and ago_rev > 0 else None), ((rev_q[-2][1] / prev_ago_rev - 1.0) if prev_ago_rev and prev_ago_rev > 0 else None), "QUARTERLY"
    end_dt_ord = cp._day_ord(end); eff_flow_fx, fx_basis = flow_fx(end_dt_ord)
    stale, rev_ttm_usd, cur_rev, rev_q_equiv = (day.toordinal() - end_dt_ord) > t11.FRESH_QUARTER_DAYS, rev_ttm * eff_flow_fx, rev_q[-1][1], rev_ttm / 4.0
    if market == "TW" and yoy is not None and (g_tw_3m := _tw_3m_bridge(sym, day, end, rev_q, tw_row, inp)) is not None:
        yoy_prev, yoy, tw_confirmed, rev_basis_tag = yoy, 0.70 * g_tw_3m + 0.30 * yoy, True, "TW_MONTHLY_HYBRID"; flags.extend(["TW_OFFICIAL_MONTHLY_CONFIRM", "TW_MONTHLY_3M_BRIDGE"])
    bridge_blocker = None
    if not semi_ok and (yoy is None or yoy_prev is None):
        bg, bg_prev, b_err = _audited_residual_bridge(rev_q, ann_rev, q_cfg["yoy_confirm_min"])
        if b_err in ("TTM_OVERLAP_DOUBLE_COUNT", "FISCAL_CALENDAR_MISMATCH", "YTD_NON_MONOTONE_OR_RESTATED", "SEASONALITY_ALIENATION"): bridge_blocker = b_err
        elif bg is not None and bg_prev is not None:
            yoy, yoy_prev, rev_basis_tag = bg, bg_prev, "AUDITED_RESIDUAL_BRIDGE"; flags.append("NONUS_AUDITED_RESIDUAL_BRIDGE")
            if b_err is not None: bridge_blocker = b_err
    f_fresh, cadence_kind, overdue_days = statutory_freshness([d for d, _ in rev_q], market, day, basis="SEMI_ANNUAL_2H_BASIS" if semi_ok else ("TW_MONTHLY_HYBRID" if tw_confirmed else None))
    gp_q, gp_ttm, oi_q, oi_ttm, ni_ttm, cfo_ttm, fcf_ttm, total_assets, cash_val, shares_yoy, ar_yoy, inv_yoy, extras = _nonsec_ttm_pack(series, asof, ttm_ends, prev_ttm_ends, rev_q)
    gm, gp_cur, gp_ago = ((gp_ttm / rev_ttm) if gp_ttm is not None and rev_ttm > 0 else None), dict(gp_q).get(end), _year_ago_val(gp_q, end)
    gm_chg = (gp_cur / cur_rev - gp_ago / ago_rev) if gp_cur is not None and gp_ago is not None and cur_rev > 0 and ago_rev and ago_rev > 0 else None
    sh_rows = (_pit_rows(series, "quarterlyOrdinarySharesNumber", asof) or _pit_rows(series, "annualOrdinarySharesNumber", asof)) if series else []
    quote_fx, adj_q_ccy, scale_quarantine = _lse_scale_check(market, raw_quote_ccy, quote_fx, bars, cut, end, rev_ttm, rev_ttm_usd, gp_ttm, ann_rev, sh_rows[-1][1] if sh_rows else None, series)
    p_rev, p_oi = (sum(v for k, v in rev_q if k in set(prev_ttm_ends)) if prev_ttm_ends else None), (_ttm_at(oi_q, prev_ttm_ends) if prev_ttm_ends else None)
    for cond, fl in ((scale_quarantine, "CURRENCY_SCALE_QUARANTINE"), (not scale_quarantine and str(adj_q_ccy) != str(raw_quote_ccy), "GBX_TO_GBP_NORMALIZED"), (any(a[1] > 0 and b[1] / a[1] - 1.0 >= q_cfg["step_change_qoq"] for a, b in zip(rev_q[-5:], rev_q[-4:])), "REVENUE_STEP_CHANGE"), (gm_chg is not None and gm_chg <= float(q_cfg.get("gross_margin_contract_flag", -0.03)), "GROSS_MARGIN_CONTRACTING"), (oi_ttm is not None and oi_ttm > 0 and rev_ttm > 0 and (yoy or 0.0) >= 0.20 and p_rev and p_oi is not None and (p_oi <= 0 or (oi_ttm / rev_ttm - p_oi / p_rev) >= 0.01), "OPERATING_LEVERAGE_CONFIRMED"), (oi_ttm is not None and oi_ttm > 0 and cfo_ttm is not None and cfo_ttm < 0, "CASH_CONVERSION_WEAK"), (fcf_ttm is not None and fcf_ttm > 0, "FCF_POSITIVE_CONFIRMED"), (yoy is not None and ar_yoy is not None and ar_yoy > yoy + float(q_cfg.get("receivables_outpacing_gap", 0.25)), "RECEIVABLES_OUTPACING_REVENUE"), (yoy is not None and inv_yoy is not None and inv_yoy > yoy + float(q_cfg.get("inventory_outpacing_gap", 0.25)), "INVENTORY_OUTPACING_REVENUE")):
        if cond: flags.append(fl)
    raw_quote_ccy = adj_q_ccy
    quality = ("CURRENCY_SCALE_QUARANTINE" if scale_quarantine else "STALE_FILING_OVERDUE" if overdue_days > 90 else "REVENUE_TTM_BELOW_MIN" if rev_ttm_usd < q_cfg["revenue_ttm_min_usd"] else bridge_blocker if bridge_blocker is not None else "YOY_NOT_CONFIRMED_2Q" if yoy is None or yoy_prev is None or yoy < q_cfg["yoy_confirm_min"] or yoy_prev < q_cfg["yoy_confirm_min"] else "REVENUE_CONCEPT_PARTIAL" if gp_ttm is not None and gp_ttm > q_cfg["gross_profit_to_revenue_max"] * rev_ttm else "GROSS_PROFIT_NONPOSITIVE" if gp_ttm is not None and gp_ttm * eff_flow_fx <= float(q_cfg.get("gross_profit_min_usd", 0.0)) else "SEVERE_MARGIN_COLLAPSE" if gm_chg is not None and gm_chg <= float(q_cfg.get("gross_margin_collapse_max", -0.10)) else "FUNDING_RUNWAY_CRITICAL" if oi_ttm is not None and oi_ttm < 0 and cfo_ttm is not None and cfo_ttm < 0 and cash_val is not None and cash_val >= 0 and 4.0 * cash_val / abs(cfo_ttm) < float(q_cfg.get("funding_runway_min_quarters", 4.0)) else None)
    cs = top20.capture_score({"revenue_yoy": yoy, "revenue_yoy_prev": yoy_prev, "gross_margin_change": gm_chg, "rpo_yoy": None})[0] if yoy is not None else 0.0
    metrics = {"asof": asof, "quarter_end": end, "revenue_yoy": yoy, "revenue_yoy_prev": yoy_prev, "revenue_acceleration": None if yoy is None or yoy_prev is None else (yoy - yoy_prev), "gross_margin": gm, "gross_margin_change": gm_chg, "rpo_yoy": None, "shares_yoy": shares_yoy, "offerings_12m": None, "late_notices_12m": None, "capture_score": round(cs, 4), "revenue_ttm": rev_ttm, "revenue_ttm_usd": rev_ttm_usd, "stale": stale, "rev_q_equiv": rev_q_equiv, "ebit": oi_ttm, "ebit_prior": p_oi, "revenue": rev_ttm, "revenue_prior": p_rev, "net_income": ni_ttm, "cfo": cfo_ttm, "cfo_ttm": cfo_ttm, "total_assets": total_assets, "fcf_margin": _div(fcf_ttm, rev_ttm), "cash": cash_val, "ar_yoy": ar_yoy, "inventory_yoy": inv_yoy, **extras, "disclosure_regime": "TW_MONTHLY_PIT" if market == "TW" else "NONUS_IFRS_OR_LOCAL", "flags": flags}
    eq_sev, eq_flags = dp.equity_capture_severity(metrics, None, False, inp.limits, cfg); flags.extend(eq_flags); metrics["equity_capture"] = eq_sev
    tier1_ok = (not stale) and (overdue_days <= 90) and (quality is None) and (eq_sev not in ("DESTROYED", "STRUCTURAL_DISQUALIFIER")) and (phase not in cfg["gates"]["phase_excluded"]) and (not halted)
    lead_conf = lead_fn(sym, day, metrics) if callable(lead_fn := getattr(inp, "lead_confidence_for", None)) else cp.finite_float(_dattr(inp, "lead_confidences").get(sym))
    if yoy is None: score, basis = 0.0, "NO_REVENUE_BASIS"
    elif hasattr(t11, "score_v5"): score, basis, _ = t11.score_v5(metrics, sic=sic, text=f"{industry} {layer or ''}".strip(), symbol=sym, lead_confidence=lead_conf, freshness=f_fresh, tier1_eligible=tier1_ok)
    elif hasattr(sa, "precision_score_v5"): _, basis, _ = t11.score(metrics); score = round(float(sa.precision_score_v5(sym, sic, f"{industry} {layer or ''}".strip(), metrics, lead_confidence=lead_conf, freshness=f_fresh, tier1_eligible=tier1_ok)["score"]), 6)
    else: score, basis, _ = t11.score(metrics); score = round(float(score), 6)
    flags.extend(erosion_flags(metrics, flags, q_cfg) + (["PARTIAL_BASIS"] if basis not in ("FULL", "V5_CONTINUOUS") else []))
    liq, pending = dp.liquidity(bars, day, cfg, fx_rate=quote_fx), (inp.pending_for(day) if callable(getattr(inp, "pending_for", None)) else getattr(inp, "pending", {}))
    reason = dp.gate_reason(metrics, sym in pending, phase, liq, None, inp.limits, cfg, quality, eq_severity=eq_sev, actions_corrupt=bool(isinstance(pending, dict) and pending.get("__CORPORATE_ACTIONS_CORRUPT__")))
    if overdue_days > 90 and reason in (None, "STALE_FACTS"): reason = "STALE_FILING_OVERDUE"
    if halted and reason in (None, "ILLIQUID", "NO_PRICE_DATA", "HALTED_5D"): reason = "HALTED_OR_ILLIQUID"
    base.update(score=score, basis=basis, yoy=yoy, quarter=end, flags=flags, equity_capture=eq_sev, liquidity=liq, eligible=reason is None, quote_currency=str(raw_quote_ccy), flow_fx_usd_per_unit=eff_flow_fx, fx_basis=fx_basis, freshness=round(f_fresh, 6), cadence=cadence_kind, overdue_days=overdue_days, revenue_basis=rev_basis_tag, shares_yoy=None if shares_yoy is None else round(shares_yoy, 4), gross_margin=None if gm is None else round(gm, 4), exit_reason=reason, why_zh=_global_why_zh(market, str(report_ccy).upper(), metrics, score, flags) if yoy is not None else "")
    if (_fast_bisect_bars(bars, cut) if getattr(bars, "_sorted_ok", False) else sum(1 for b in bars if b[0] <= cut)) < cfg["cold_start"]["min_bars"]: base.update(ready=False, wait_reason="COLD_START_NO_BARS")
    elif cfg["cold_start"].get("require_name") and not base["name"]: base.update(ready=False, wait_reason="COLD_START_NO_NAME")
    elif not tw_confirmed and reason == "YOY_NOT_CONFIRMED_2Q" and len(rev_q) < 6: base.update(ready=False, wait_reason="COLD_START_NO_GLOBAL_HISTORY")
    base["serenity_audit"], base["archetype"] = build_serenity_audit(base, metrics, flags, cfg), archetype_of(sym, f"{industry} {layer or ''}", metrics); return base
def evaluate_global(inp: Any, days: list[date], pinned_symbols: Iterable[str] = ()) -> dict[date, dict[str, dict[str, Any]]]:
    cfg, cand_cfg = inp.cfg, inp.cfg.get("candidates") or {}
    if not cand_cfg.get("global_enabled", True): return {d: {} for d in days}
    nonsec_syms, nonus_bases, tw_by_sym, borderless = _dattr(inp, "nonsec_symbols"), _dattr(inp, "nonus_bases_full"), _tw_by(inp), bool(cand_cfg.get("borderless_global_mode"))
    cap, conn, fx = int(cand_cfg.get("borderless_prefilter_top", 0) if borderless else cand_cfg.get("global_prefilter_top", 300)), (c if borderless and isinstance(c := getattr(inp, "global_pit", None), gps.sqlite3.Connection) else None), _dattr(inp, "fx_rates", {"USD": 1.0})
    funnels = {d: gps.run_global_funnel(conn, d.isoformat(), cfg, fx) for d in days} if conn is not None else {}
    pit_series, all_syms = {d: f["series"] for d, f in funnels.items()}, {str(s).upper() for s in (*nonsec_syms, *nonus_bases, *(s for f in funnels.values() for s in f["ranked"])) if market_code_of(s) != "US"}
    seq = lambda attr, typ: (v if isinstance(v := getattr(inp, attr, None), typ) else ())
    pinned = all_syms & {str(s).upper() for s in (*seq("static_layers", dict), *seq("leads", (set, frozenset, list, tuple)), *seq("active_nonus", (set, frozenset, list, tuple)), *nonus_bases, *tw_by_sym, *pinned_symbols) if market_code_of(s) != "US"}
    max_asof, series_for = (max(days).isoformat() if days else "9999-12-31"), (lambda s, d: (pit_series.get(d) or {}).get(s) or nonsec_syms.get(s))
    def _prefilter_key(sym: str) -> tuple[int, float, str]:
        rows = _pit_rows((series_for(sym, max(days)) if days else nonsec_syms.get(sym)) or {}, "quarterlyTotalRevenue", max_asof)
        return (0, -(rows[-1][1] / ago - 1.0), sym) if len(rows) >= 5 and rows[-1][1] > 0 and (ago := _year_ago_val(rows, rows[-1][0])) and ago > 0 else (1, 0.0, sym)
    targets = sorted(all_syms if borderless and cap <= 0 else pinned | set(sorted(all_syms - pinned, key=_prefilter_key)[:max(0, cap - len(pinned))]))
    view = {d: _PitView(inp, conn, d.isoformat(), {s: v["ccy"] for s, v in funnels[d]["features"].items() if v.get("ccy")}) for d in days} if conn is not None else {}
    return {d: {s: evaluate_global_symbol(s, series_for(s, d), d, view.get(d, inp), tw_row=tw_by_sym.get(s), nonus_basis=nonus_bases.get(s)) for s in targets} for d in days}
def runtime_bars(root: Path, sym: str, as_of: date, n: int = 260) -> list[dict[str, Any]]:
    if not _SYM_OK.fullmatch(sym) or not isinstance(raw := cp.safe_read_json(Path(root) / "data/cache/universe_prices/bars" / f"{sym}.json", []), list) or not raw: return []
    cut, out = as_of.year * 10000 + as_of.month * 100 + as_of.day, []
    for b in raw:
        if not (isinstance(b, list) and len(b) >= 3 and type(b[0]) is int and b[0] <= cut and (c := cp.pos_float(b[2]) or cp.pos_float(b[1]))): continue
        raw_c = cp.pos_float(b[1]); o, h, lo = ((cp.pos_float(b[k]) if len(b) >= 7 else None) for k in (4, 5, 6))
        if raw_c and o and h and lo and lo <= min(o, raw_c) and max(o, raw_c) <= h: sc = c / raw_c; rec = {"open": o * sc, "high": h * sc, "low": lo * sc, "ohlc_real": True}
        else: rec = {"open": c, "high": c, "low": c, "ohlc_real": False}
        out.append({"date": f"{b[0] // 10000:04d}-{b[0] // 100 % 100:02d}-{b[0] % 100:02d}", "close": c, **rec, "volume": cp.finite_float(b[3]) if len(b) > 3 else None})
    return out[-n:]
def adapt_chain(cycle_maps: Iterable[Any], as_of: date) -> dict[str, Any] | None:
    best: dict[tuple[str, float, str], tuple[str, dict[str, Any]]] = {}; spot: tuple[float | None, str] = (None, "")
    for cycles in cycle_maps:
        for cyc in cycles.values() if isinstance(cycles, dict) else ():
            if not isinstance(cyc, dict) or (exp := cp.parse_iso_day(cyc.get("expiry"))) is None or exp < as_of: continue
            ts, st = str(cyc.get("timestamp") or ""), cyc.get("strategies") if isinstance(cyc.get("strategies"), dict) else {}
            col = st.get("collar") if isinstance(st.get("collar"), dict) else {}
            legs = ([("C", s) for s in (*(cyc.get("suggestions") or ()), cyc.get("middle_suggestion"))] if cyc.get("strategy") == "COVERED_CALL" else []) + [("P", s) for s in ((st.get("csp") or {}).get("suggestions") or ())] + [("P", col.get("put"))] + [("C", i.get("call")) for i in col.get("items") or () if isinstance(i, dict)]
            for typ, s in legs:
                if not isinstance(s, dict) or (k := cp.pos_float(s.get("strike"))) is None: continue
                d = cp.finite_float(s.get("delta"))
                row = {"type": typ, "strike": k, "expiry": exp.isoformat(), "bid": cp.finite_float(s.get("bid")), "ask": cp.finite_float(s.get("ask")), "delta": None if d is None else (-abs(d) if typ == "P" else abs(d)), **{f: cp.finite_float(s.get(f)) for f in ("iv", "oi", "volume")}}
                if (key := (typ, k, row["expiry"])) not in best or ts >= best[key][0]: best[key] = (ts, row)
            if cp.pos_float(cyc.get("spot")) and ts >= spot[1]: spot = (float(cyc["spot"]), ts)
    rows = sorted((r for _, r in best.values()), key=lambda r: (r["expiry"], r["type"], r["strike"]))
    return {"spot": spot[0], "rows": rows, "basis": "PUBLIC_DELAYED_SUGGESTIONS"} if rows and spot[0] else None
def _pair(series: dict[str, Any], keys: tuple[str, ...], asof: str) -> tuple[float | None, float | None, str | None]:
    first: tuple[float | None, float | None, str | None] = (None, None, None)
    for k in keys:
        if rows := _pit_rows(series, k, asof):
            cur = (rows[-1][1], _year_ago_val(rows, rows[-1][0]), rows[-1][0])
            if cur[1] is not None: return cur
            first = first if first[0] is not None else cur
    return first
def _nonus_fin(series: dict[str, Any], asof: str) -> dict[str, Any]:
    rev = [(d, v) for d, v in _pit_rows(series, "quarterlyTotalRevenue", asof) if v > 0]; ends = [d for d, _ in rev[-4:]]
    ttm = (lambda k: _ttm_at(_pit_rows(series, k, asof), ends)) if len(ends) == 4 and _quarter_gap_ok(ends) else (lambda k: None)
    p = {k: _pair(series, keys, asof) for k, keys in (("rev", ("quarterlyTotalRevenue", "annualTotalRevenue")), ("ra", ("annualTotalRevenue",)), ("gp", ("annualGrossProfit",)), ("oi", ("annualOperatingIncome",)), ("inv", ("quarterlyInventory", "annualInventory")), ("ar", ("quarterlyAccountsReceivable", "annualAccountsReceivable")), ("sh", ("quarterlyOrdinarySharesNumber", "annualOrdinarySharesNumber")), ("sh_mkt", ("quarterlyActualShares", "quarterlyOrdinarySharesNumber", "annualOrdinarySharesNumber")), ("cash", ("quarterlyCashAndCashEquivalents", "annualCashAndCashEquivalents")), ("debt", ("quarterlyTotalDebt", "annualTotalDebt")), ("fcf", ("annualFreeCashFlow",)), ("ni", ("annualNetIncome",)))}
    yoy, (ra, ra0, _), (gp, gp0, _), (oi, oi0, _) = (lambda k: (p[k][0] / p[k][1] - 1.0) if p[k][0] is not None and p[k][1] and p[k][1] > 0 else None), p["ra"], p["gp"], p["oi"]
    rev_ttm, gp_ttm, oi_ttm = (sum(v for _, v in rev[-4:]) if ttm("quarterlyTotalRevenue") else None), ttm("quarterlyGrossProfit"), ttm("quarterlyOperatingIncome")
    gm, ga, gm0 = _div(gp_ttm, rev_ttm) or _div(gp, ra), _div(gp, ra), _div(gp0, ra0)
    ni_ttm, cfo_ttm, fcf_ttm, debt, cash = ttm("quarterlyNetIncome") or p["ni"][0], ttm("quarterlyOperatingCashFlow"), ttm("quarterlyFreeCashFlow") or p["fcf"][0], p["debt"][0], p["cash"][0]
    gchg = ga - gm0 if ga is not None and gm0 is not None else None
    return {"revenue_ttm": rev_ttm if rev_ttm is not None else ra, "revenue_basis": "TTM_4Q" if rev_ttm is not None else ("FISCAL_YEAR" if ra else None), "gross_profit_ttm": gp_ttm if gp_ttm is not None else gp, "operating_income_ttm": oi_ttm if oi_ttm is not None else oi, "net_income_ttm": ni_ttm, "fcf_ttm": fcf_ttm, "cash": cash, "net_debt": debt - cash if debt is not None and cash is not None else None, "shares": p["sh_mkt"][0], "shares_year_ago": p["sh"][1], "quarter_end": p["rev"][2], "revenue_source": "nonsec_fundamentals", "unit_economics": {"gross_margin_pct": None if gm is None else round(gm * 100, 2), "gross_margin_change_pp": None if gchg is None else round(gchg * 100, 2), "operating_margin_pct": None if (om := _div(oi_ttm, rev_ttm) or _div(oi, ra)) is None else round(om * 100, 2), "incremental_margin_pct": None if None in (oi, oi0, ra, ra0) or ra - ra0 <= 0 else round((oi - oi0) / (ra - ra0) * 100, 2), "source": "nonsec_fundamentals"}, "metrics": {"revenue_yoy": yoy("rev"), "gross_margin": gm, "gross_margin_change": gchg, "inventory_yoy": yoy("inv"), "ar_yoy": yoy("ar"), "shares_yoy": yoy("sh"), "net_income": ni_ttm, "cfo": cfo_ttm, "cfo_ttm": cfo_ttm, "cash": cash, "ebit": oi, "ebit_prior": oi0, "revenue": ra, "revenue_prior": ra0, "fcf_margin": _div(fcf_ttm, rev_ttm)}}
def _us_fin(rep: dict[str, Any], member: dict[str, Any]) -> dict[str, Any]:
    m = rep.get("metrics") if isinstance(rep.get("metrics"), dict) else {}; f = lambda k: cp.finite_float(m.get(k)); run = lambda k: None if f(k) is None else 4.0 * f(k)
    rev, rev0, oi, oi0, inc = f("revenue"), f("revenue_prior"), f("operating_income"), f("operating_income_prior"), f("incremental_operating_margin_pct")
    if inc is None and None not in (rev, rev0, oi, oi0) and rev - rev0 > 0: inc = round((oi - oi0) / (rev - rev0) * 100, 2)
    yoy, debt, cash = (_pct(m.get("revenue_yoy_pct")) if f("revenue_yoy_pct") is not None else cp.finite_float(member.get("yoy"))), f("long_term_debt"), f("cash")
    return {"revenue_ttm": run("revenue"), "revenue_basis": "RUN_RATE_4X_LATEST_QUARTER" if rev else None, "gross_profit_ttm": run("gross_profit"), "operating_income_ttm": run("operating_income"), "net_income_ttm": run("net_income"), "fcf_ttm": None, "cash": cash, "net_debt": debt - cash if debt is not None and cash is not None else None, "shares": f("diluted_shares"), "shares_year_ago": None, "net_share_change_yoy_pct": f("dilution_yoy_pct"), "quarter_end": m.get("quarter_end"), "rpo_yoy": _pct(m.get("rpo_yoy_pct")), "revenue_source": "company_deep_reports (SEC XBRL)" if rev else "active_pool", "unit_economics": {"gross_margin_pct": f("gross_margin_pct"), "gross_margin_change_pp": f("gross_margin_change_pp"), "operating_margin_pct": f("operating_margin_pct"), "incremental_margin_pct": inc, "source": "company_deep_reports (SEC XBRL)" if m else "active_pool"}, "metrics": {"revenue_yoy": yoy, "gross_margin": _pct(m.get("gross_margin_pct")), "gross_margin_change": _pct(m.get("gross_margin_change_pp")), "rpo_yoy": _pct(m.get("rpo_yoy_pct")), "inventory_yoy": _pct(m.get("inventory_yoy_pct")), "shares_yoy": _pct(m.get("dilution_yoy_pct")), "net_income": f("net_income"), "cash": cash, "ebit": oi, "ebit_prior": oi0, "revenue": rev, "revenue_prior": rev0, "capex_to_revenue": _pct(m.get("capex_share_of_revenue_pct"))}}
def _dp_inputs(root: Path) -> Any:
    import dynamic_pool as dp
    return dp.Inputs(root, tw_dir if (tw_dir := root / "data/cache/tw_monthly_feeds").is_dir() else None)
_seq_attr = lambda o, a: v if isinstance(v := getattr(o, a, None), (list, tuple)) else ()  # noqa: E731
_tw_by = lambda inp: {str(r["symbol"]).upper(): r for r in _seq_attr(inp, "tw_rows") if isinstance(r, dict) and r.get("symbol")}  # noqa: E731
def _global_scores(root: Path, syms: list[str], series: dict[str, Any], day: date, *, inp: Any = None) -> dict[str, dict[str, Any]]:
    if not syms: return {}
    try:
        inp = inp if inp is not None else _dp_inputs(Path(root)); tw_by_sym = _tw_by(inp)
        return {s: evaluate_global_symbol(s, series.get(s) or inp.nonsec_symbols.get(s), day, inp, tw_row=tw_by_sym.get(s), nonus_basis=inp.nonus_bases_full.get(s)) for s in syms}
    except Exception: return {}
def _rt_caches(root: Path) -> tuple[Any, ...]:
    import workbench_options_4way as w4
    rd = lambda rel: cache_doc(root, rel)
    pool, deep, ns, px, sf = (rd(f"cache/{r}") for r in ("active_pool.json", "company_deep_reports_latest.json", "nonsec_fundamentals/latest.json", "prices/latest.json", "sec_filings/latest.json"))
    reports, filings = (d if isinstance(d, dict) else {} for d in (deep.get("reports"), sf.get("records")))
    series = {str(k).upper(): v for k, v in (ns.get("symbols") or {}).items() if isinstance(v, dict)} if isinstance(ns.get("symbols"), dict) else {}
    quotes = {str(k).upper(): v for k, v in (px.get("symbols") or {}).items() if isinstance(v, dict)} if isinstance(px.get("symbols"), dict) else {}
    fx = {"USD": 1.0} | {str(c).upper(): float(i["usd_per_unit"]) for c, i in ((px.get("fx") or {}).get("rates") or {}).items() if isinstance(i, dict) and _pos_finite(i.get("usd_per_unit"))}
    chains = (rd("v342-options/market_quotes_options.json").get("options"), rd("cache/market_quotes_options.json").get("options"), rd("v342-options/options_carry_forward.json").get("cycles"), rd("cache/options_carry_forward.json").get("cycles"))
    return pool, ns, reports, filings, series, quotes, fx, chains, {str(m["symbol"]).upper(): m for m in (pool.get("members") or ()) if isinstance(m, dict) and m.get("symbol")}, w4.load_adr_map(root / "config/option-adr-map-v1.json") if (root / "config/option-adr-map-v1.json").is_file() else w4.load_adr_map()
def _assemble_cand(sym: str, mkt: str, day: date, asof: str, m: dict[str, Any], g: dict[str, Any], g_eff: dict[str, Any], ev: dict[str, Any], rep: dict[str, Any], q: dict[str, Any], ser: dict[str, Any] | None, fin: dict[str, Any], fx: dict[str, float], filings: dict[str, Any], chains: tuple[Any, ...], bars: list[dict[str, Any]], *, spotlight: bool, root: Path | None = None, adr_map: dict[str, Any] | None = None) -> dict[str, Any]:
    import workbench_options_4way as w4
    fm, rep_ccy = fin["metrics"], ("USD" if mkt == "US" else ((nsf.currency(ser) if ser else None) or (g_eff.get("currency") if spotlight else None) or MARKET_TO_CCY.get(mkt, "USD")))
    q_ccy = str(q.get("currency") or (g_eff.get("quote_currency") if spotlight else None) or ("USD" if mkt == "US" else "GBX" if mkt == "UK" else MARKET_TO_CCY.get(mkt, "USD")))
    q_ok = bool(q) and (not cp.canonical_day(q.get("quote_date")) or str(q["quote_date"]) <= asof)
    q_px = cp.pos_float(q.get("price")) if q_ok else None; price, shares = q_px or (bars[-1]["close"] if bars else None), cp.pos_float(q.get("shares")) or cp.pos_float(q.get("effective_shares")) or cp.pos_float(fin["shares"])
    px_fx, fin_fx, nsc = cp.pos_float(q.get("fx_usd_per_unit")) or gps.fx_usd(q_ccy, fx), gps.fx_usd(rep_ccy, fx), fin.get("net_share_change_yoy_pct")
    if nsc is None and fm.get("shares_yoy") is not None: nsc = round(float(fm["shares_yoy"]) * 100, 2)
    elif nsc is None and fin["shares"] and fin["shares_year_ago"]: nsc = round((fin["shares"] / fin["shares_year_ago"] - 1.0) * 100, 2)
    sic, industry, layer = m.get("sic") or (g_eff.get("sic") if spotlight else None) or rep.get("sic"), m.get("industry") or g_eff.get("industry") or "", m.get("layer") or g_eff.get("layer")
    assess, ph = sa.assess(sym, sic, f"{industry} {layer or ''}".strip(), fm), rep.get("phase") if isinstance(rep.get("phase"), dict) else {}
    phase, fl_ev = (m.get("phase") or g_eff.get("phase") or ph.get("operating_phase") or ph.get("phase") or assess.get("phase")), ([str(g_eff["falsifier"])] if spotlight and g_eff.get("falsifier") else [])
    audit = m.get("serenity_audit") or g.get("serenity_audit") or build_serenity_audit((g_eff or m) if spotlight else m, fm, list((g.get("flags") or m.get("reasons") or ()) if spotlight else (m.get("reasons") or ())), {})
    if fl_ev and not any(x in (audit.get("falsifiers") or ()) for x in fl_ev): audit = {**audit, "falsifiers": [*fl_ev, *(audit.get("falsifiers") or ())]}
    qe, review = cp.parse_iso_day(fin.get("quarter_end")), cp.parse_iso_day(ph.get("next_review_at"))
    review = review or (qe + timedelta(days=136) if qe else None); rec, floor = (filings.get(sym) if isinstance(filings.get(sym), dict) else {}), (day - timedelta(days=365)).isoformat()
    vetoes = sorted({f"{k[0]}_8K_{k[2]}" for k in rec.get("kl") or () if isinstance(k, list) and len(k) >= 3 and floor <= str(k[1]) <= asof})
    opt_chain = adapt_chain((c.get(sym) if isinstance(c, dict) else None for c in chains), day)
    if opt_chain is None and mkt == "TW" and root is not None: opt_chain = w4.load_taifex_local_chain(sym, root=root, as_of=day, spot=price)
    adr_sym = (adr_map or {}).get(sym, {}).get("adr")
    adr_chain = adapt_chain((c.get(adr_sym) if isinstance(c, dict) else None for c in chains), day) if adr_sym else None
    row = {**{k: v for k, v in fin.items() if k != "metrics"}, "symbol": sym, "name": str(m.get("name") or (g_eff.get("name") if spotlight else None) or rep.get("name") or (g.get("name") if not spotlight else None) or q.get("display") or sym)[:60], "market": mkt, "cik": m.get("cik") or (g_eff.get("cik") if spotlight else None) or rep.get("cik") or rec.get("cik"), "sic": sic, "industry": industry, "layer": layer, "score": (cp.finite_float(m.get("score")) if m else cp.finite_float(g_eff.get("score"))) or 0.0, "eligible": bool(m) or (bool(g.get("eligible")) and not bool(ev)), "exit_reason": None if m else g_eff.get("exit_reason"), "why_zh": m.get("why_zh") or g.get("why_zh") or "", "currency": rep_ccy, "quote_currency": q_ccy, "price": price, "price_source": "prices/latest" if q_px else ("universe_prices bars" if price else None), "fx_rate": px_fx, "fin_fx": fin_fx, "shares": shares, "net_share_change_yoy_pct": nsc, "revenue_yoy": fm.get("revenue_yoy"), "mcap_usd": (cp.pos_float(q.get("market_cap_usd")) if q_ok else None) or (price * shares * px_fx if price and shares and px_fx else None), "atm": rec.get("atm") if isinstance(rec.get("atm"), dict) else None, "k8": (rec.get("k8") or [])[:5], "vetoes": vetoes, "orders": rep.get("orders") if isinstance(rep.get("orders"), dict) else None, "metrics": fm, "phase": phase, "deep_report": {"as_of": rep.get("as_of"), "phase": {k: ph.get(k) for k in ("phase", "operating_phase", "constraint_families", "reasons", "next_review_at")}, "signals": [s for s in rep.get("signals") or () if isinstance(s, dict)][:6]} if rep else None, "industry_ctx": {"value_chain": " / ".join(x for x in (industry, layer) if x) or None, "constraint": "；".join([*(ph.get("reasons") or ()), *(ph.get("constraint_families") or ())][:4]) or None, "substitution_years": None, "source": "company_deep_reports.phase" if ph else "active_pool"}, "falsifiers": [{"date": review.isoformat() if review else None, "test": t, "threshold": audit.get("standard") or "serenity-100x-v1", "source": "serenity_audit"} for t in audit.get("falsifiers") or ()], "bars": bars, "chain": opt_chain, **({"adr_chain": adr_chain} if adr_chain else {}), "assessment": {k: assess.get(k) for k in ("archetype", "basis", "phase", "phase_reason", "forensic", "checks", "scorecard")}, "archetype": assess["archetype"]}
    if spotlight: row["serenity_audit"] = audit
    return row
def runtime_facts(root: Path, as_of: date) -> dict[str, Any]:
    mt = tuple(p.stat().st_mtime_ns if (p := Path(root) / "data" / r).is_file() else 0 for r in RUNTIME_FILES)
    key = (str(Path(root)), as_of.isoformat(), mt)
    if key not in _FACTS_MEMO:
        if len(_FACTS_MEMO) > 3: _FACTS_MEMO.clear()
        _FACTS_MEMO[key] = _build_facts(Path(root), as_of)
    return _FACTS_MEMO[key]
def _build_facts(root: Path, day: date) -> dict[str, Any]:
    asof = day.isoformat(); pool, ns, reports, filings, series, quotes, fx, chains, members, adr_map = _rt_caches(root)
    waiting = [s for s in (str(x).upper() for x in pool.get("waiting_global") or ()) if market_code_of(s) != "US" and s not in members]
    nonus = sorted({*(s for s in members if market_code_of(s) != "US"), *waiting, *(s for s in series if market_code_of(s) != "US")})
    tw_feed_syms = {str(r.get("公司代號", "")).strip() + suf for fn, suf in (("twse.json", ".TW"), ("tpex.json", ".TWO")) for r in (cp.safe_read_json(root / "data/cache/tw_monthly_feeds" / fn, [], encoding="utf-8-sig") or ()) if isinstance(r, dict) and r.get("公司代號") and _tw_ym_pit_ok(r.get("資料年月"), day)}
    glob, cands = _global_scores(root, nonus, series, day), []
    for sym in [*members, *(s for s in nonus if s not in members and (s in waiting or (glob.get(s) or {}).get("eligible")))]:
        m, g, rep, q = members.get(sym) or {}, glob.get(sym) or {}, reports.get(sym) if isinstance(reports.get(sym), dict) else {}, quotes.get(sym) or {}
        mkt, ser = market_code_of(sym), series.get(sym); fin = _us_fin(rep, m) if mkt == "US" or not ser else _nonus_fin(ser, asof)
        if mkt != "US":
            if g.get("yoy") is not None and ("TW_MONTHLY_3M_BRIDGE" in (g.get("flags") or ()) or fin["metrics"].get("revenue_yoy") is None): fin["metrics"]["revenue_yoy"], fin["revenue_source"] = g["yoy"], "nonsec_fundamentals + tw_monthly_feeds"
            elif fin["metrics"].get("revenue_yoy") is None and (myoy := cp.finite_float(m.get("yoy"))) is not None: fin["metrics"]["revenue_yoy"], fin["revenue_source"] = myoy, ("nonsec_fundamentals + tw_monthly_feeds" if (mkt == "TW" and ser and sym in tw_feed_syms) else "nonsec_fundamentals + active_pool")
            elif mkt == "TW" and ser and sym in tw_feed_syms: fin["revenue_source"] = "nonsec_fundamentals + tw_monthly_feeds"
        cands.append(_assemble_cand(sym, mkt, day, asof, m, g, g, {}, rep, q, ser, fin, fx, filings, chains, runtime_bars(root, sym, day), spotlight=False, root=root, adr_map=adr_map))
    cands.sort(key=lambda c: (not c["eligible"], -c["score"], c["symbol"]))
    return {"as_of": asof, "fx": fx, "candidates": cands, "min_us_sec_floor": 0, "tw_monthly": ns.get("tw") if isinstance(ns.get("tw"), dict) else {}}
def evaluate_workbench_symbol(root: Path, sym: str, day: date, *, inp: Any = None) -> dict[str, Any] | None:
    root, sym, asof = Path(root), str(sym).strip().upper(), day.isoformat()
    if not sym: return None
    pool, _ns, reports, filings, series, quotes, fx, chains, members, adr_map = _rt_caches(root)
    evicted_map = {str(e["symbol"]).upper(): e for e in (pool.get("evicted") or ()) if isinstance(e, dict) and e.get("symbol")}
    m, ev, rep, q = members.get(sym) or {}, evicted_map.get(sym) or {}, reports.get(sym) if isinstance(reports.get(sym), dict) else {}, quotes.get(sym) or {}
    mkt, ser, g = market_code_of(sym), series.get(sym), {}
    try:
        import dynamic_pool as dp
        inp = inp if inp is not None else _dp_inputs(root)
        if mkt == "US":
            if ciks := [k for k, r in inp.records.items() if str(r.get("t") or "").upper() == sym]: g = (dp.evaluate_us(inp, ciks, [day]).get(day) or {}).get(sym) or {}
        else: g = evaluate_global_symbol(sym, series.get(sym) or inp.nonsec_symbols.get(sym), day, inp, tw_row=_tw_by(inp).get(sym), nonus_basis=inp.nonus_bases_full.get(sym))
    except Exception: g = {}
    if not m and not g and not ev and not rep and not ser and not q and not runtime_bars(root, sym, day): return None
    ev_fallback = {"name": ev.get("name"), "phase": ev.get("phase"), "archetype": ev.get("archetype"), "equity_capture": ev.get("equity_capture"), "exit_reason": ev.get("gate_reason") or ev.get("reason"), "yoy": ev.get("yoy"), "shares_yoy": ev.get("shares_yoy"), "gross_margin": ev.get("gross_margin"), "score": ev.get("last_score"), "falsifier": ev.get("falsifier")} if ev else {}
    g_eff = {**ev_fallback, **{k: v for k, v in g.items() if v is not None}}
    fin = _us_fin(rep, m or g_eff) if mkt == "US" or not ser else _nonus_fin(ser, asof); fm = fin["metrics"]
    for fk, gk in (("revenue_yoy", "yoy"), ("shares_yoy", "shares_yoy"), ("gross_margin", "gross_margin")):
        if fm.get(fk) is None and g_eff.get(gk) is not None: fm[fk] = g_eff[gk]
    if not fin.get("quarter_end") and g_eff.get("quarter"): fin["quarter_end"] = g_eff["quarter"]
    return _assemble_cand(sym, mkt, day, asof, m, g, g_eff, ev, rep, q, ser, fin, fx, filings, chains, runtime_bars(root, sym, day), spotlight=True, root=root, adr_map=adr_map)
def workbench_payload(root: Path, as_of: date, out_dir: Path | None = None, *, extra_tickers: Iterable[str] = ()) -> dict[str, Any]:
    facts, mk = runtime_facts(Path(root), as_of), lambda c, long_t20: {**c, "ctx": {"long_top20": long_t20, "vetoes": c["vetoes"], "fx_rate": c["fx_rate"], "flags": ["FALSIFIER"] if c["phase"] in ("BROKEN", "RELIEVING") else []}}
    sorted_cands = sorted(facts["candidates"], key=lambda x: (not bool(x.get("eligible", True)), -float(x.get("score") or 0), str(x.get("symbol") or "")))
    top20_syms = {c["symbol"] for c in sorted_cands[:20]}; top = [mk(c, c["symbol"] in top20_syms) for c in sorted_cands]; by_sym = {c["symbol"]: c for c in top}
    spotlight, shared_inp, inp_ready = [], None, False
    for raw in extra_tickers or ():
        if not (s := str(raw or "").strip().upper()): continue
        if s in by_sym: spotlight.append(by_sym[s])
        else:
            if not inp_ready:
                inp_ready = True
                try: shared_inp = _dp_inputs(Path(root))
                except Exception: shared_inp = None
            if (ev := evaluate_workbench_symbol(Path(root), s, as_of, inp=shared_inp)) is not None: spotlight.append(mk(ev, False))
    markets: dict[str, int] = {}
    for c in top: markets[c["market"]] = markets.get(c["market"], 0) + 1
    return {"available": bool(top), "top20": top, "spotlight": spotlight, "markets": markets, "min_us_sec_floor": 0, "as_of": as_of.isoformat(), "fx": facts["fx"], "tw_monthly": facts.get("tw_monthly") or {}}
