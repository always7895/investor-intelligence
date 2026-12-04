#!/usr/bin/env python3
"""Global equity discovery and 100x Serenity evaluation across all supported non-US markets."""
from __future__ import annotations

import math
import re
import statistics
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable, Sequence

import bottleneck_top20_v3 as top20
import core_primitives as cp
import global_pit_store as gps
import nonsec_fundamentals as nsf
import sec_universe_t11a as t11
import serenity_archetypes as sa
import yahoo_timeseries as yts

SUFFIX_TO_MARKET = {
    "": "US", ".TW": "TW", ".TWO": "TW", ".T": "JP", ".KS": "KR", ".KQ": "KR",
    ".ST": "SE", ".DE": "DE", ".PA": "EU", ".AS": "EU", ".BR": "EU", ".MI": "EU",
    ".TO": "CA", ".L": "UK", ".HK": "HK", ".LS": "EU", ".IR": "EU", ".AX": "AU", ".SW": "CH", ".NS": "IN", ".SI": "SG",
    ".HE": "FI", ".CO": "DK", ".OL": "NO", ".IC": "IS",
}
MARKET_ZH = {"US": "美國", "TW": "台灣", "JP": "日本", "KR": "韓國", "SE": "瑞典", "DE": "德國", "EU": "歐洲", "CA": "加拿大", "UK": "英國", "HK": "香港",
             "AU": "澳洲", "CH": "瑞士", "IN": "印度", "SG": "新加坡", "FI": "芬蘭", "DK": "丹麥", "NO": "挪威", "IS": "冰島"}
VENUE_TO_SUFFIX = {
    "TWSE": ".TW", "TPEX": ".TWO", "TSE": ".T", "KRX": ".KS", "KOSPI": ".KS", "KOSDAQ": ".KQ",
    "EURONEXT PARIS": ".PA", "EURONEXT AMSTERDAM": ".AS", "EURONEXT BRUSSELS": ".BR", "BORSA ITALIANA": ".MI",
    "NASDAQ STOCKHOLM": ".ST", "FIRST NORTH": ".ST", "FIRST NORTH SWEDEN": ".ST",
    "LSE": ".L", "MAINMARKET": ".L", "AIM": ".L", "XETRA": ".DE", "TSX": ".TO", "HKEX": ".HK",
    "JPX": ".T", "EURONEXT LISBON": ".LS", "EURONEXT DUBLIN": ".IR", "ASX": ".AX", "SIX": ".SW", "NSE": ".NS",
    "SGX": ".SI", "SINGAPORE EXCHANGE": ".SI", "NASDAQ HELSINKI": ".HE", "NASDAQ COPENHAGEN": ".CO",
    "OSLO BORS": ".OL", "EURONEXT OSLO": ".OL", "NASDAQ ICELAND": ".IC",
}
SEMI_ANNUAL_MARKETS = frozenset({"UK", "AU", "CH", "EU", "DE", "FI", "DK", "NO", "IS", "SG", "HK"})
MARKET_TO_CCY = {"US": "USD", "TW": "TWD", "JP": "JPY", "KR": "KRW", "SE": "SEK", "DE": "EUR", "EU": "EUR", "CA": "CAD", "UK": "GBP", "HK": "HKD",
                 "AU": "AUD", "CH": "CHF", "IN": "INR", "SG": "SGD", "FI": "EUR", "DK": "DKK", "NO": "NOK", "IS": "ISK"}
GLOBAL_SUFFIXES = tuple(dict.fromkeys((*yts.NON_SEC_SUFFIXES, ".LS", ".IR", ".AX", ".SW", ".NS", ".SI", ".HE", ".CO", ".OL", ".IC")))
ADVERSARIAL_RISK_FLAGS = frozenset((
    "GROSS_MARGIN_CONTRACTING", "INVENTORY_OUTPACING_REVENUE", "RECEIVABLES_OUTPACING_REVENUE",
    "CASH_CONVERSION_WEAK", "EQUITY_CAPTURE_OVERHANG", "ATM_CAPACITY_UNKNOWN",
    "ATM_SALES_OVERHANG", "AUDITOR_CHANGE_8K_401", "IMPAIRMENT_8K_206",
))
POSITIVE_SIGNAL_FLAGS = frozenset(("OPERATING_LEVERAGE_CONFIRMED", "FCF_POSITIVE_CONFIRMED", "PREPAYMENT_RPO_CONFIRMED"))
_AUDIT_FALSIFIERS = (
    ({"INVENTORY_OUTPACING_REVENUE"}, "庫存增速持續超前營收增速（瓶頸緩解或通路堆積）"),
    ({"RECEIVABLES_OUTPACING_REVENUE"}, "應收帳款增速持續大幅超前營收"),
    ({"CASH_CONVERSION_WEAK"}, "營業利益為正但營業現金流持續為負"),
    ({"EQUITY_CAPTURE_OVERHANG", "ATM_SALES_OVERHANG"}, "股權稀釋或 ATM 銷售比例擴大壓抑每股獲利"),
    ({"AUDITOR_CHANGE_8K_401"}, "更換簽證會計師後續申報異常"),
)
_WHY_FLAGS = (
    ("OPERATING_LEVERAGE_CONFIRMED", "營業槓桿擴張"),
    ("FCF_POSITIVE_CONFIRMED", "自由現金流為正"),
    ("EQUITY_CAPTURE_OVERHANG", "稀釋潛在壓抑"),
    ("GROSS_MARGIN_CONTRACTING", "毛利率收斂須觀察"),
    ("INVENTORY_OUTPACING_REVENUE", "庫存增速高於營收須觀察"),
    ("CASH_CONVERSION_WEAK", "現金轉換待驗證"),
)

MAX_ANNUAL_PROXY_AGE_DAYS = 550
MAX_ANNUAL_TO_QUARTER_LAG_DAYS = 460


def _pos_finite(v: Any) -> bool:
    return cp.pos_float(v) is not None

def _read_json(path: Path, encoding: str = "utf-8") -> Any:
    return cp.safe_read_json(path, encoding=encoding)

def market_code_of(symbol: str) -> str:
    up = str(symbol).strip().upper()
    return SUFFIX_TO_MARKET.get("." + up.rsplit(".", 1)[1], "GLOBAL") if "." in up else "US"

def identity_to_yahoo_symbol(raw_symbol: str, venue: str, market: str) -> str | None:
    sym, mkt, ven = str(raw_symbol or "").strip().upper(), str(market or "").strip().upper(), str(venue or "").strip().upper()
    if not sym: return None
    if mkt == "US": return sym if "." not in sym and " " not in sym else None
    if "." in sym: return sym if sym.endswith(GLOBAL_SUFFIXES) else None
    suffix = VENUE_TO_SUFFIX.get(ven)
    return f"{sym.replace(' ', '-')}{suffix}" if suffix else None

def load_global_identity_roster(identity_doc: Any) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    roster: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    shards = identity_doc.get("symbol_shards") if isinstance(identity_doc, dict) else None
    if not isinstance(shards, dict): return roster, counts
    for shard in shards.values():
        for row in (shard.get("rows") if isinstance(shard, dict) else None) or ():
            if not isinstance(row, list) or len(row) < 8 or str(row[6] or "").upper() != "COMMON_STOCK": continue
            yahoo_sym = identity_to_yahoo_symbol(str(row[0]), str(row[1]), str(row[2]))
            if not yahoo_sym: continue
            mkt = market_code_of(yahoo_sym)
            zh = row[9][0] if len(row) > 9 and isinstance(row[9], list) and row[9] and isinstance(row[9][0], str) else None
            name = zh or str(row[4] or row[5] or yahoo_sym).strip()
            if yahoo_sym not in roster: counts[mkt] = counts.get(mkt, 0) + 1
            roster[yahoo_sym] = {"symbol": yahoo_sym, "name": name[:40], "market": mkt, "venue": str(row[1]), "currency": str(row[7] or MARKET_TO_CCY.get(mkt, "USD")).upper()}
    return roster, counts

def _stage0_tier(runtime: Path, sym: str, meta: dict[str, Any], fx: dict[str, float], min_dv_hi: float, max_halt: int) -> tuple[int, str] | None:
    bp = runtime / "data" / "cache" / "universe_prices" / "bars" / f"{sym}.json"
    raw = _read_json(bp) if bp.is_file() else None
    if not isinstance(raw, list) or not raw: return (2, sym)
    if is_halted_5d(raw, max_bad_days=max_halt): return None
    valid = [b for b in raw if isinstance(b, list) and len(b) >= 4 and _pos_finite(b[1]) and cp.finite_float(b[3]) is not None]
    if len(valid) < 20: return (2, sym)
    q_ccy = meta.get("currency") or ("GBX" if meta["market"] == "UK" else MARKET_TO_CCY.get(meta["market"], "USD"))
    rate = _fx_for_ccy(q_ccy, fx)
    if rate is None: return (2, sym)
    dv_usd = statistics.median((cp.pos_float(b[2]) or float(b[1])) * float(b[3]) for b in valid[-20:]) * rate
    return (0, sym) if dv_usd >= min_dv_hi else ((1, sym) if dv_usd >= 500_000.0 else None)


def select_nonsec_batch(root: Path, *, cursor: int = 0, batch_size: int = 40, cfg: dict[str, Any] | None = None) -> tuple[list[str], int, int]:
    import active_pool
    runtime, cand_cfg, gates = Path(root), (cfg or {}).get("candidates") or {}, (cfg or {}).get("gates") or {}
    priority: list[str] = []
    seen: set[str] = set()
    def add(sym: str) -> None:
        up = str(sym or "").strip().upper()
        if up and up.endswith(yts.NON_SEC_SUFFIXES) and up not in seen: seen.add(up); priority.append(up)

    for sym in active_pool.global_symbols(runtime): add(sym)
    tw_dir = runtime / "data" / "cache" / "tw_monthly_feeds"
    if tw_dir.is_dir():
        min_ytd, min_yoy, tw_top, tw_hits = float(cand_cfg.get("tw_min_ytd_revenue_twd", 6_000_000_000.0)), float(cand_cfg.get("tw_min_yoy_pct", 20.0)), int(cand_cfg.get("tw_top", 25)), []
        for fname, suffix in (("twse.json", ".TW"), ("tpex.json", ".TWO")):
            rows = _read_json(tw_dir / fname, encoding="utf-8-sig")
            for r in rows if isinstance(rows, list) else ():
                try:
                    yoy, ytd_yoy, ytd_twd = (float(str(r[k]).replace(",", "")) for k in ("營業收入-去年同月增減(%)", "累計營業收入-前期比較增減(%)", "累計營業收入-當月累計營收"))
                    ytd_twd *= 1000.0
                    if all(math.isfinite(x) for x in (yoy, ytd_yoy, ytd_twd)) and ytd_twd >= min_ytd and yoy >= min_yoy and ytd_yoy >= min_yoy:
                        tw_hits.append((yoy, str(r["公司代號"]).strip() + suffix))
                except (KeyError, TypeError, ValueError): pass
        for _, sym in sorted(tw_hits, key=lambda item: (-item[0], item[1]))[:tw_top]: add(sym)

    for rel in ("config/bottleneck-layers-v3.json", "config/serenity-ticker-map-v1.json"):
        doc = _read_json(runtime / rel)
        if not isinstance(doc, dict): continue
        for lay in doc.get("layers") or ():
            for cap in lay.get("capturers") or (): add(str(cap.get("symbol") or ""))
        for item in (doc.get("cashtags") or {}).values() if isinstance(doc.get("cashtags"), dict) else ():
            if isinstance(item, dict): add(str(item.get("symbol") or ""))

    roster, _ = load_global_identity_roster(_read_json(runtime / "data" / "cache" / "identity_shards_latest.json"))
    pdoc = _read_json(runtime / "data" / "cache" / "prices" / "latest.json")
    fx = {"USD": 1.0} | ({str(c).upper(): float(v["usd_per_unit"]) for c, v in ((pdoc.get("fx") or {}).get("rates") or {}).items() if isinstance(v, dict) and _pos_finite(v.get("usd_per_unit"))} if isinstance(pdoc, dict) else {})
    min_dv_hi, max_halt = float(gates.get("min_median_dollar_volume_usd", 5_000_000.0)), int(gates.get("halt_max_days_5d", (cfg or {}).get("halt_max_days_5d", 2)))
    by_mkt: dict[str, list[tuple[int, str]]] = {}
    for sym, meta in roster.items():
        if meta["market"] != "US" and sym.endswith(yts.NON_SEC_SUFFIXES) and (tier := _stage0_tier(runtime, sym, meta, fx, min_dv_hi, max_halt)) is not None:
            by_mkt.setdefault(meta["market"], []).append(tier)
    queues = {m: [s for _, s in sorted(ts)] for m, ts in sorted(by_mkt.items())}
    max_w = max((math.sqrt(len(qs)) + 2.0 for qs in queues.values()), default=1.0)
    steps, deficits, schedule = {m: (math.sqrt(len(qs)) + 2.0) / max_w for m, qs in queues.items()}, {m: 0.5 for m in queues}, []
    while queues:
        for m in list(queues):
            deficits[m] += steps[m]
            if deficits[m] >= 1.0 and queues[m]: schedule.append(queues[m].pop(0)); deficits[m] -= 1.0
            if not queues[m]: del queues[m]
    total, next_cursor = len(schedule), 0
    if total > 0 and batch_size > 0:
        idx, taken, steps_n = cursor % total, 0, 0
        while taken < batch_size and steps_n < total:
            sym = schedule[idx]; idx = (idx + 1) % total; steps_n += 1
            if sym not in seen: add(sym); taken += 1
        next_cursor = idx
    return priority, next_cursor, total

def _fx_for_ccy(raw_ccy: Any, fx_rates: dict[str, float]) -> float | None:
    return gps.fx_usd(raw_ccy, fx_rates)

def archetype_of(symbol: str, industry: Any = "", metrics: dict[str, Any] | None = None, sic: Any = None) -> str:
    """Serenity archetype code (serenity_archetypes); additive evidence only, never a rank input."""
    return sa.classify_archetype(symbol, sic, str(industry or ""), metrics)["archetype"]

class _PitView:
    """Inputs proxy: bars and quote currencies fall back to the SQLite PIT store (trade_date <= asof) when the JSON caches have none."""
    def __init__(self, inp: Any, conn: Any, asof: str, ccys: dict[str, str]):
        self._inp, self._conn, self._asof, self._bars = inp, conn, asof, {}
        base = getattr(inp, "price_currencies", None)
        self.price_currencies = {**ccys, **(base if isinstance(base, dict) else {})}
    def __getattr__(self, key: str) -> Any:
        return getattr(self._inp, key)
    def bars(self, sym: str) -> list[list[Any]]:
        own = self._inp.bars(sym) if hasattr(self._inp, "bars") else []
        if own: return own
        if sym not in self._bars:
            self._bars[sym] = [[int(d.replace("-", "")), c, a if a is not None else c, v or 0.0] for d, c, a, v, _ in gps.prices_asof(self._conn, sym, self._asof, 400)]
        return self._bars[sym]

def _norm_ym(ym: Any) -> str | None:
    s = str(ym or "").strip()
    if not s: return None
    if "-" in s:
        p = s.split("-", 1)
        if p[0].isdigit() and p[1].isdigit():
            yr, mo = (int(p[0]) + 1911 if len(p[0]) <= 3 else int(p[0])), int(p[1])
            return f"{yr:04d}-{mo:02d}" if 1 <= mo <= 12 else None
    if len(s) == 6 and s.isdigit(): yr, mo = int(s[:4]), int(s[4:6])
    elif len(s) in (4, 5) and s.isdigit(): yr, mo = int(s[:-2]) + 1911, int(s[-2:])
    else: return None
    return f"{yr:04d}-{mo:02d}" if 1 <= mo <= 12 else None


def _tw_ym_pit_ok(ym: Any, day: date) -> bool:
    norm = _norm_ym(ym)
    return True if norm is None else (int(norm[:4]), int(norm[5:7])) < (day.year, day.month)


def statutory_freshness(period_ends: Sequence[str], market: str, asof: date, *, basis: str | None = None) -> tuple[float, str, int]:
    """(f_fresh, cadence_kind, overdue_days) under statutory SEC / non-SEC / semi-annual / TW reporting windows."""
    asof_d = cp.parse_iso_day(asof) if isinstance(asof, str) else asof
    dates = sorted({d for s in period_ends if (d := cp.parse_iso_day(str(s))) is not None})
    mkt = str(market or "").strip().upper()
    deltas = [(b - a).days for a, b in zip(dates, dates[1:])]
    is_semi = (basis == "SEMI_ANNUAL_2H_BASIS") or (mkt in SEMI_ANNUAL_MARKETS and bool(deltas) and 165 <= statistics.median(deltas) <= 200)
    cadence, win = (("SEMI_ANNUAL", 272) if is_semi else ("QUARTERLY_SEC", 136) if mkt == "US" else ("TW_MONTHLY_HYBRID" if (mkt == "TW" or basis == "TW_MONTHLY_HYBRID") else "QUARTERLY_NON_SEC", 151))
    if not dates or asof_d is None: return 0.0, cadence, 999
    overdue = max(0, (asof_d - dates[-1]).days - win)
    return math.exp(-0.015 * overdue), cadence, overdue


def _bar_day_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool): return None
    if isinstance(val, int): return val if 19000101 <= val <= 99991231 else None
    if hasattr(val, "strftime"): return int(val.strftime("%Y%m%d"))
    s = str(val).strip()
    if (d := cp.parse_iso_day(s)) is not None: return int(d.strftime("%Y%m%d"))
    return int(s) if len(s) == 8 and s.isdigit() else None


def is_halted_5d(bars: Sequence[Any], asof: Any = None, *, max_bad_days: int = 2) -> bool:
    """True when >= max_bad_days of last 5 bars <= asof have zero volume or flat-range volume collapse (< 10% of 20d median)."""
    asof_int, parsed = _bar_day_int(asof), []
    for b in bars or ():
        if isinstance(b, dict):
            d, c = _bar_day_int(b.get("date") or b.get("trade_date")), cp.pos_float(b.get("close")) or cp.pos_float(b.get("adj_close"))
            h, lo, v = cp.finite_float(b.get("high")), cp.finite_float(b.get("low")), cp.finite_float(b.get("volume"))
        elif isinstance(b, (list, tuple)) and len(b) >= 2:
            d = _bar_day_int(b[0])
            if len(b) >= 6: h, lo, c, v = cp.finite_float(b[2]), cp.finite_float(b[3]), cp.pos_float(b[4]) or cp.pos_float(b[1]), cp.finite_float(b[5])
            else: h, lo, c, v = None, None, cp.pos_float(b[1]) or (cp.pos_float(b[2]) if len(b) > 2 else None), cp.finite_float(b[3]) if len(b) > 3 else None
        else: continue
        if c is not None and (d is None or asof_int is None or d <= asof_int): parsed.append((d, h, lo, c, v))
    if not parsed: return False
    if all(x[0] is not None for x in parsed): parsed.sort(key=lambda x: x[0])
    vols20 = [x[4] for x in parsed[-20:] if x[4] is not None and x[4] >= 0]
    med_vol20 = statistics.median(vols20) if vols20 else 0.0
    bad = sum(1 for _, h, lo, _, v in parsed[-5:] if (v is not None and v <= 0) or (h is not None and lo is not None and h == lo and v is not None and med_vol20 > 0 and v < 0.1 * med_vol20))
    return bad >= max_bad_days

def _pit_rows(series: dict[str, Any], key: str, asof: str) -> list[tuple[str, float]]:
    return [(d, v) for d, v in nsf._rows(series, key) if d <= asof]

def _quarter_gap_ok(ends: list[str]) -> bool:
    return len(ends) >= 2 and all(75 <= (date.fromisoformat(b) - date.fromisoformat(a)).days <= 115 for a, b in zip(ends, ends[1:]))

def _semi_gap_ok(ends: list[str]) -> bool:
    if len(ends) < 4: return False
    ds = [date.fromisoformat(e) for e in ends]
    return all(165 <= (b - a).days <= 200 for a, b in zip(ds, ds[1:])) and 330 <= (ds[-1] - ds[-3]).days <= 400 and 330 <= (ds[-2] - ds[-4]).days <= 400

def _year_ago_val(rows: list[tuple[str, float]], end: str) -> float | None:
    end_dt = date.fromisoformat(end)
    hits = [v for d, v in rows if 330 <= (end_dt - date.fromisoformat(d)).days <= 400 and v > 0]
    return hits[-1] if hits else None

def _ttm_at(rows: list[tuple[str, float]], ends: list[str]) -> float | None:
    by_day = dict(rows)
    return sum(by_day[e] for e in ends) if ends and all(e in by_day for e in ends) else None

def _series_yoy(series: dict[str, Any] | None, q_key: str, asof: str, *, a_key: str | None = None, min_q: int = 1) -> float | None:
    if not series: return None
    rows = _pit_rows(series, q_key, asof)
    if a_key and len(rows) < min_q: rows = _pit_rows(series, a_key, asof)
    if not rows: return None
    d, v = rows[-1]
    ago = _year_ago_val(rows, d)
    return (v / ago - 1.0) if ago and ago > 0 and v > 0 else None

def build_serenity_audit(cand: dict[str, Any], metrics: dict[str, Any] | None, flags: list[str], cfg: dict[str, Any]) -> dict[str, Any]:
    flag_set = set(flags)
    gm_chg, gm = (metrics or {}).get("gross_margin_change"), (metrics or {}).get("gross_margin")
    op_signals = [f for f in flags if f in POSITIVE_SIGNAL_FLAGS]
    if gm_chg is not None and gm_chg >= 0.02 and "GROSS_MARGIN_EXPANDING" not in op_signals: op_signals.append("GROSS_MARGIN_EXPANDING")
    risk_flags = [f for f in flags if f in ADVERSARIAL_RISK_FLAGS or f in ("REVENUE_STEP_CHANGE", "ACQUISITION_UNQUANTIFIED")]
    verified_layer = cand.get("layer_evidence") == "VERIFIED_BOTTLENECK_LAYER"
    if verified_layer and any(f in op_signals for f in ("GROSS_MARGIN_EXPANDING", "OPERATING_LEVERAGE_CONFIRMED", "PREPAYMENT_RPO_CONFIRMED")):
        thesis_type = "BOTTLENECK_THESIS"
    elif verified_layer or ("OPERATING_LEVERAGE_CONFIRMED" in op_signals and gm is not None and gm >= 0.40 and (gm_chg or 0.0) >= 0):
        thesis_type = "HYBRID"
    else:
        thesis_type = "EXPANSION_THESIS"
    falsifiers = [
        "連續兩季營收年增低於 20%", "毛利率年減達 10 個百分點以上或毛利轉負",
        "股數年增達 20% 以上、ATM 達市值 50% 或出現有毒融資條款",
        *(msg for keys, msg in _AUDIT_FALSIFIERS if keys & flag_set),
    ]
    return {"standard": "serenity-100x-v1", "thesis_type": thesis_type, "phase": cand.get("phase"), "equity_capture": cand.get("equity_capture", "NONE"),
            "rules_basis": cand.get("basis", "PARTIAL"), "gates_passed": bool(cand.get("eligible")), "operating_signals": op_signals,
            "risk_flags": risk_flags, "falsifiers": falsifiers}

def _global_why_zh(market: str, currency: str, m: dict[str, Any], score: float, flags: list[str]) -> str:
    parts = [f"{MARKET_ZH.get(market, market)}（{currency}）"]
    for key, label, mul, dec in (("revenue_yoy", "營收年增", 100, 0), ("revenue_acceleration", "增速較前期", 100, 0), ("gross_margin_change", "毛利率變動", 100, 1)):
        if m.get(key) is not None:
            fmt = f"{{:+.{dec}f}}"
            unit = "%" if dec == 0 and key == "revenue_yoy" else " 個百分點"
            parts.append(f"{label} {fmt.format(m[key] * mul)}{unit}")
    flag_set = set(flags)
    parts.extend(msg for flag, msg in _WHY_FLAGS if flag in flag_set)
    return "；".join(parts) + f"（全球 Serenity 同標準 r4 指標值 {score:.1f}）"

_Q_END_SUFFIX = {"1": "03-31", "2": "06-30", "3": "09-30", "4": "12-31"}


def _cision_yoy(inp: Any, sym: str, asof: str) -> float | None:
    rec = (getattr(inp, "cision_revenue", None) or {}).get(sym) if isinstance(getattr(inp, "cision_revenue", None), dict) else None
    chk = rec.get("check") if isinstance(rec, dict) else None
    stamp = str(rec.get("first_seen_at") or rec.get("rss_read_at") or "")[:10] if isinstance(rec, dict) else ""
    if not (isinstance(chk, dict) and cp.parse_iso_day(stamp) is not None and stamp <= asof):
        return None
    pm = re.match(r"^(\d{4})-Q([1-4])$", str(chk.get("period") or "").strip())
    if not pm:
        return None
    q_end = f"{pm.group(1)}-{_Q_END_SUFFIX[pm.group(2)]}"
    return cp.finite_float(chk.get("revenue_yoy")) if q_end <= asof else None


def _tw_3m_bridge(sym: str, day: date, latest_end: str, rev_q: list[tuple[str, float]], tw_row: dict[str, Any] | None, inp: Any) -> float | None:
    """Compute YoY for the newest complete 3-month calendar quarter > latest_end when all 3 months pass _tw_ym_pit_ok."""
    months: dict[str, dict[str, Any]] = {}
    def _ingest(m_ym: Any, rec: dict[str, Any]) -> None:
        if (k := _norm_ym(m_ym)) and _tw_ym_pit_ok(k, day):
            months[k] = {**months.get(k, {}), **{fk: fv for fk, fv in rec.items() if fv is not None}}
    for r in [*(getattr(inp, "tw_rows", None) or ()), *([tw_row] if isinstance(tw_row, dict) else ())]:
        if isinstance(r, dict) and str(r.get("symbol") or sym).upper() == sym and r.get("ym"): _ingest(r["ym"], r)
    for src in (tw_row.get("months") if isinstance(tw_row, dict) else None, (getattr(inp, "tw_months", None) or {}).get(sym) if isinstance(getattr(inp, "tw_months", None), dict) else None):
        if isinstance(src, dict):
            for k, v in src.items(): _ingest(k, v if isinstance(v, dict) else {"yoy": v})
    q_ends = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}
    asof = day.isoformat()
    for yr in sorted({int(k[:4]) for k in months}, reverse=True):
        for qn in (4, 3, 2, 1):
            qe = f"{yr:04d}-{q_ends[qn]}"
            if qe <= latest_end or qe > asof: continue
            ks = [f"{yr:04d}-{3 * (qn - 1) + m:02d}" for m in (1, 2, 3)]
            if not all(k in months for k in ks): continue
            revs = [cp.pos_float(months[k].get("revenue_twd") or months[k].get("monthly_revenue_twd") or months[k].get("revenue") or months[k].get("val")) for k in ks]
            if all(r is not None for r in revs):
                ago_ks = [f"{yr - 1:04d}-{3 * (qn - 1) + m:02d}" for m in (1, 2, 3)]
                agos = [cp.pos_float(months[k].get("revenue_twd") or months[k].get("monthly_revenue_twd") or months[k].get("revenue") or months[k].get("val")) if k in months else None for k in ago_ks]
                if all(a is not None for a in agos): return sum(revs) / sum(agos) - 1.0  # type: ignore[arg-type]
                if (q_ago := _year_ago_val(rev_q, qe)): return sum(revs) / q_ago - 1.0  # type: ignore[arg-type]
            yoys = [cp.finite_float(months[k].get("monthly_yoy")) if months[k].get("monthly_yoy") is not None else (None if (v := cp.finite_float(months[k].get("yoy"))) is None else v / 100.0) for k in ks]
            if all(y is not None for y in yoys): return statistics.fmean(yoys)  # type: ignore[arg-type]
    return None


def _lse_scale_check(market: str, raw_q_ccy: str, quote_fx: float | None, bars: Sequence[Any], cut: int, end: str, rev_ttm: float, rev_ttm_usd: float, gp_ttm: float | None, ann_rev: list[tuple[str, float]], shares_latest: float | None, series: dict[str, Any] | None) -> tuple[float | None, str, bool]:
    """Normalize confirmed GBX->GBP 0.01 scale on .L and quarantine >= 50x cross-statement or bar jumps."""
    if market != "UK": return quote_fx, str(raw_q_ccy), False
    closes = [cp.pos_float(b[4] if len(b) >= 6 else b[1]) if isinstance(b, (list, tuple)) and len(b) >= 2 else (cp.pos_float(b.get("close")) if isinstance(b, dict) else None)
              for b in bars if (d := _bar_day_int(b[0] if isinstance(b, (list, tuple)) and b else (b.get("date") or b.get("trade_date") if isinstance(b, dict) else None))) is None or d <= cut]
    closes = [c for c in closes if c is not None]
    if any(b / a >= 50.0 or b / a <= 0.02 for a, b in zip(closes, closes[1:])): return quote_fx, str(raw_q_ccy), True
    ccys = {str(r.get("currencyCode") or "").strip() for rows in (series or {}).values() for r in (rows or ()) if isinstance(r, dict) and r.get("currencyCode")}
    if ("GBP" in ccys and bool(ccys & {"GBp", "GBX", "GBx"})) or (gp_ttm is not None and rev_ttm > 0 and abs(gp_ttm) / rev_ttm >= 50.0):
        return quote_fx, str(raw_q_ccy), True
    if ann_rev and rev_ttm > 0 and abs((date.fromisoformat(end) - date.fromisoformat(ann_rev[-1][0])).days) <= 400 and (ann_rev[-1][1] / rev_ttm >= 50.0 or rev_ttm / ann_rev[-1][1] >= 50.0):
        return quote_fx, str(raw_q_ccy), True
    q_ccy, q_fx = str(raw_q_ccy), quote_fx
    if closes and shares_latest and q_fx and rev_ttm_usd > 0:
        ps = (closes[-1] * shares_latest * q_fx) / rev_ttm_usd
        if q_ccy.upper() == "GBP" and ps >= 50.0 and 0.05 <= ps * 0.01 <= 50.0:
            q_fx, q_ccy, ps = q_fx * 0.01, "GBX", ps * 0.01
        if ps >= 200.0 or ps <= 0.02: return q_fx, q_ccy, True
    return q_fx, q_ccy, False


def evaluate_global_symbol(symbol: str, series: dict[str, Any] | None, day: date, inp: Any, *, tw_row: dict[str, Any] | None = None, nonus_basis: dict[str, Any] | None = None) -> dict[str, Any]:
    import dynamic_pool as dp
    cfg, q_cfg, asof, cut, sym = inp.cfg, inp.cfg["quality"], day.isoformat(), int(day.strftime("%Y%m%d")), str(symbol).upper()
    market = market_code_of(sym)
    roster_meta = (getattr(inp, "global_identity", None) if isinstance(getattr(inp, "global_identity", None), dict) else {}).get(sym) or {}
    layer_info = (getattr(inp, "static_layers", None) if isinstance(getattr(inp, "static_layers", None), dict) else {}).get(sym)
    layer, layer_ev = (layer_info[0] if layer_info else None), ("VERIFIED_BOTTLENECK_LAYER" if layer_info else "SIC_PROXY_CANDIDATE")
    fb = getattr(inp, "fallback_names", None) if isinstance(getattr(inp, "fallback_names", None), dict) else {}
    name = (tw_row or {}).get("name") or roster_meta.get("name") or fb.get(sym) or ""
    industry = layer_info[1] if layer_info else ((tw_row or {}).get("sector") or f"{MARKET_ZH.get(market, market)}市場標的")
    phase = (getattr(inp, "phases", None) if isinstance(getattr(inp, "phases", None), dict) else {}).get(sym)
    basis_ccy = None
    if isinstance(nonus_basis, dict):
        basis_ccy = nonus_basis.get("currency")
        if not basis_ccy and isinstance(ops := nonus_basis.get("operands"), list) and ops and isinstance(ops[0], list) and ops[0] and isinstance(ops[0][0], dict):
            basis_ccy = ops[0][0].get("unit")
    series_ccy = nsf.currency(series) if series else None
    report_ccy = series_ccy or basis_ccy or roster_meta.get("currency") or MARKET_TO_CCY.get(market, "USD")
    fx_rates = getattr(inp, "fx_rates", None) if isinstance(getattr(inp, "fx_rates", None), dict) else {"USD": 1.0}
    pit_conn = getattr(inp, "_conn", None) or (c if isinstance(c := getattr(inp, "global_pit", None), gps.sqlite3.Connection) else None)
    report_fx, _ = gps.spot_fx_usd(pit_conn, report_ccy, asof, fallback=fx_rates)
    price_ccys = getattr(inp, "price_currencies", None)
    raw_quote_ccy = (price_ccys.get(sym) if isinstance(price_ccys, dict) else None) or ("GBX" if market == "UK" and str(roster_meta.get("currency") or "").strip().upper() not in ("USD", "EUR") else MARKET_TO_CCY.get(market, str(report_ccy)))
    quote_fx, _ = gps.spot_fx_usd(pit_conn, raw_quote_ccy, asof, fallback=fx_rates)
    leads_attr = getattr(inp, "leads", None)
    sic = roster_meta.get("sic") or (tw_row or {}).get("sic")
    sic_group = str(sic)[:2] if sic else None
    base: dict[str, Any] = {
        "symbol": sym, "cik": None, "name": str(name).strip(), "market": market, "currency": str(report_ccy).upper(),
        "quote_currency": str(raw_quote_ccy), "fx_usd_per_unit": report_fx, "flow_fx_usd_per_unit": report_fx,
        "fx_basis": "FX_SPOT_FALLBACK", "sic": sic, "sic_group": sic_group,
        "layer": layer, "layer_evidence": layer_ev, "industry": industry, "score": 0.0, "basis": "NO_REVENUE_BASIS",
        "eligible": False, "exit_reason": None, "flags": [], "equity_capture": "NONE", "phase": phase, "yoy": None,
        "quarter": None, "ready": True, "wait_reason": None, "why_zh": "", "shares_yoy": None, "gross_margin": None,
        "lead": sym in (leads_attr if isinstance(leads_attr, (set, frozenset, list, tuple)) else ()),
    }
    if report_fx is None: return {**base, "exit_reason": "NO_FX_RATE"}
    bars = inp.bars(sym) if hasattr(inp, "bars") else []
    max_halt = int((cfg.get("gates") or {}).get("halt_max_days_5d", cfg.get("halt_max_days_5d", 2)))
    halted = is_halted_5d(bars, day, max_bad_days=max_halt)

    rev_map: dict[str, float] = {d: v for d, v in (_pit_rows(series, "quarterlyTotalRevenue", asof) if series else ()) if v > 0}
    if isinstance(nonus_basis, dict) and (not series_ccy or not basis_ccy or str(basis_ccy).upper() == str(series_ccy).upper()):
        for rq in nonus_basis.get("revenue_quarters") or ():
            end_s, val = str(rq.get("end") or ""), rq.get("revenue")
            if cp.parse_iso_day(end_s) and end_s <= asof and _pos_finite(val) and end_s not in rev_map: rev_map[end_s] = float(val)
    rev_q = sorted(rev_map.items())
    ann_rev = _pit_rows(series, "annualTotalRevenue", asof) if series else []
    cision_y = _cision_yoy(inp, sym, asof)
    if len(rev_q) < 2 and not ann_rev and cision_y is None:
        return {**base, "exit_reason": "INSUFFICIENT_QUARTER_HISTORY", "ready": False, "wait_reason": "COLD_START_NO_GLOBAL_HISTORY"}
    last4_ends = [d for d, _ in rev_q[-4:]] if len(rev_q) >= 4 else []
    q_ok = len(rev_q) >= 4 and _quarter_gap_ok(last4_ends)
    semi_ok = (not q_ok) and len(rev_q) >= 4 and _semi_gap_ok(last4_ends)
    if not q_ok and not semi_ok:
        end = rev_q[-1][0] if rev_q else (ann_rev[-1][0] if ann_rev else None)
        cur_v = rev_q[-1][1] if rev_q else None
        ago_v = _year_ago_val(rev_q, end) if rev_q and end else None
        yoy = (cur_v / ago_v - 1.0) if cur_v is not None and ago_v and ago_v > 0 else cision_y
        if yoy is None and len(ann_rev) >= 2 and (a_prev := _year_ago_val(ann_rev, ann_rev[-1][0])) and ann_rev[-1][1] > 0:
            yoy = ann_rev[-1][1] / a_prev - 1.0
        ann_d = cp.parse_iso_day(ann_rev[-1][0]) if ann_rev else None
        q_last_d = cp.parse_iso_day(rev_q[-1][0]) if rev_q else None
        ann_fresh = bool(ann_d is not None and (day - ann_d).days <= MAX_ANNUAL_PROXY_AGE_DAYS and (q_last_d is None or (q_last_d - ann_d).days <= MAX_ANNUAL_TO_QUARTER_LAG_DAYS))
        ann_stale = bool(ann_rev and not ann_fresh)
        rev_ttm = ann_rev[-1][1] if ann_fresh else None
        end_d = cp.parse_iso_day(end) or (cp.parse_iso_day(ann_rev[-1][0]) if ann_rev else None) or day
        p_flow_end = min(end_d, day).isoformat()
        p_flow_start = (date.fromisoformat(p_flow_end) - timedelta(days=364)).isoformat()
        flow_fx, fx_basis = gps.flow_avg_fx_usd(pit_conn, report_ccy, p_flow_start, p_flow_end, asof, fallback=fx_rates)
        eff_flow_fx = flow_fx if flow_fx is not None else report_fx
        rev_ttm_usd = rev_ttm * eff_flow_fx if rev_ttm is not None else None
        gp_q = _pit_rows(series, "quarterlyGrossProfit", asof) if series else []
        gp_a = _pit_rows(series, "annualGrossProfit", asof) if series else []
        gp_a_d = cp.parse_iso_day(gp_a[-1][0]) if gp_a else None
        gp_a_fresh = bool(gp_a_d is not None and (day - gp_a_d).days <= MAX_ANNUAL_PROXY_AGE_DAYS and (q_last_d is None or (q_last_d - gp_a_d).days <= MAX_ANNUAL_TO_QUARTER_LAG_DAYS))
        gp_latest = gp_q[-1][1] if gp_q and end and gp_q[-1][0] == end else (gp_a[-1][1] if gp_a_fresh else (gp_q[-1][1] if gp_q else None))
        rev_den = cur_v if gp_q and end and gp_q[-1][0] == end and cur_v else (rev_ttm if gp_a_fresh else cur_v)
        gm = (gp_latest / rev_den) if gp_latest is not None and rev_den and rev_den > 0 else None
        shares_yoy = _series_yoy(series, "quarterlyOrdinarySharesNumber", asof, a_key="annualOrdinarySharesNumber", min_q=2)
        metrics = {"revenue_yoy": yoy, "revenue_yoy_prev": None, "gross_margin": gm, "gross_margin_change": None, "shares_yoy": shares_yoy}
        eq_sev, eq_flags = dp.equity_capture_severity(metrics, None, False, inp.limits, cfg)
        dil_lim = float((getattr(inp, "limits", None) or {}).get(cfg["gates"]["dilution_pct_policy_key"], 20.0))
        blocker = ("DILUTION_BLOCK" if shares_yoy is not None and shares_yoy * 100 >= dil_lim else
                   "REVENUE_TTM_BELOW_MIN" if rev_ttm_usd is not None and rev_ttm_usd < q_cfg["revenue_ttm_min_usd"] else
                   "GROSS_PROFIT_NONPOSITIVE" if gp_latest is not None and gp_latest * eff_flow_fx <= float(q_cfg.get("gross_profit_min_usd", 0.0)) else
                   "YOY_NOT_CONFIRMED_2Q" if yoy is not None and yoy < q_cfg["yoy_confirm_min"] else
                   "INSUFFICIENT_QUARTER_HISTORY" if len(rev_q) < 4 else "PERIOD_LENGTH_MISMATCH")
        wait = "COLD_START_NO_GLOBAL_HISTORY" if blocker == "INSUFFICIENT_QUARTER_HISTORY" and len(rev_q) < 4 else None
        ann_flag = ("STALE_ANNUAL_PROXY",) if ann_stale else (("ANNUAL_REVENUE_PROXY",) if rev_ttm is not None else ())
        flags = [*eq_flags, *(("QUARTER_GAP_DETECTED",) if len(rev_q) >= 4 else ("PARTIAL_QUARTER_FEED",)), *ann_flag, "PARTIAL_BASIS"]
        base.update(basis="PARTIAL" if yoy is not None else "NO_REVENUE_BASIS", yoy=yoy, quarter=end, flags=flags, equity_capture=eq_sev,
                    exit_reason=blocker, ready=wait is None, wait_reason=wait, flow_fx_usd_per_unit=eff_flow_fx, fx_basis=fx_basis,
                    shares_yoy=None if shares_yoy is None else round(shares_yoy, 4), gross_margin=None if gm is None else round(gm, 4),
                    why_zh=_global_why_zh(market, str(report_ccy).upper(), metrics, 0.0, flags) if yoy is not None else f"{MARKET_ZH.get(market, market)}（{report_ccy}）季度財報缺漏，未能通過 Serenity 連續檢核")
        base["serenity_audit"] = build_serenity_audit(base, metrics, flags, cfg)
        base["archetype"] = archetype_of(sym, f"{industry} {layer or ''}", metrics)
        return base

    flags, tw_confirmed = (["SEMI_ANNUAL_2H_BASIS"] if semi_ok else []), False
    if semi_ok:
        ttm_ends, prev_ttm_ends = last4_ends[-2:], last4_ends[-4:-2]
        end, rev_ttm = ttm_ends[-1], rev_q[-1][1] + rev_q[-2][1]
        yoy = (rev_q[-1][1] / rev_q[-3][1] - 1.0) if rev_q[-3][1] > 0 else None
        yoy_prev = (rev_q[-2][1] / rev_q[-4][1] - 1.0) if rev_q[-4][1] > 0 else None
        ago_rev, rev_basis_tag = (rev_q[-3][1] if rev_q[-3][1] > 0 else None), "SEMI_ANNUAL_2H_BASIS"
    else:
        ttm_ends = last4_ends
        p4_cand = [d for d, _ in rev_q[-8:-4]] if len(rev_q) >= 8 else []
        prev_ttm_ends = p4_cand if len(p4_cand) == 4 and _quarter_gap_ok(p4_cand) else []
        end, rev_ttm = last4_ends[-1], sum(v for _, v in rev_q[-4:])
        ago_rev = _year_ago_val(rev_q, end)
        yoy = (rev_q[-1][1] / ago_rev - 1.0) if ago_rev and ago_rev > 0 else None
        prev_ago_rev = _year_ago_val(rev_q, rev_q[-2][0])
        yoy_prev = (rev_q[-2][1] / prev_ago_rev - 1.0) if prev_ago_rev and prev_ago_rev > 0 else None
        rev_basis_tag = "QUARTERLY"
    flow_end = min(date.fromisoformat(end), day).isoformat()
    flow_start = (date.fromisoformat(flow_end) - timedelta(days=364)).isoformat()
    flow_fx, fx_basis = gps.flow_avg_fx_usd(pit_conn, report_ccy, flow_start, flow_end, asof, fallback=fx_rates)
    eff_flow_fx = flow_fx if flow_fx is not None else report_fx
    stale, rev_ttm_usd, cur_rev, rev_q_equiv = (day - date.fromisoformat(end)).days > t11.FRESH_QUARTER_DAYS, rev_ttm * eff_flow_fx, rev_q[-1][1], rev_ttm / 4.0

    if market == "TW" and yoy is not None and (g_tw_3m := _tw_3m_bridge(sym, day, end, rev_q, tw_row, inp)) is not None:
        yoy_prev, yoy, tw_confirmed = yoy, 0.70 * g_tw_3m + 0.30 * yoy, True
        flags.extend(["TW_OFFICIAL_MONTHLY_CONFIRM", "TW_MONTHLY_3M_BRIDGE"]); rev_basis_tag = "TW_MONTHLY_HYBRID"
    f_fresh, cadence_kind, overdue_days = statutory_freshness([d for d, _ in rev_q], market, day, basis="SEMI_ANNUAL_2H_BASIS" if semi_ok else ("TW_MONTHLY_HYBRID" if tw_confirmed else None))

    gp_q = _pit_rows(series, "quarterlyGrossProfit", asof) if series else []
    gp_ttm = _ttm_at(gp_q, ttm_ends)
    gm = (gp_ttm / rev_ttm) if gp_ttm is not None and rev_ttm > 0 else None
    gp_cur, gp_ago = dict(gp_q).get(end), _year_ago_val(gp_q, end)
    gm_chg = (gp_cur / cur_rev - gp_ago / ago_rev) if gp_cur is not None and gp_ago is not None and cur_rev > 0 and ago_rev and ago_rev > 0 else None
    oi_q, ni_q, cfo_q, fcf_q = ([_pit_rows(series, k, asof) if series else [] for k in ("quarterlyOperatingIncome", "quarterlyNetIncome", "quarterlyOperatingCashFlow", "quarterlyFreeCashFlow")])
    oi_ttm, ni_ttm, cfo_ttm, fcf_ttm = _ttm_at(oi_q, ttm_ends), _ttm_at(ni_q, ttm_ends), _ttm_at(cfo_q, ttm_ends), _ttm_at(fcf_q, ttm_ends)
    if fcf_ttm is None and cfo_ttm is not None and series and (capex_ttm := _ttm_at(_pit_rows(series, "quarterlyCapitalExpenditure", asof), ttm_ends)) is not None:
        fcf_ttm = cfo_ttm - abs(capex_ttm)
    assets_rows = (_pit_rows(series, "quarterlyTotalAssets", asof) or _pit_rows(series, "annualTotalAssets", asof)) if series else []
    total_assets = assets_rows[-1][1] if assets_rows else None
    cash_rows = (_pit_rows(series, "quarterlyCashAndCashEquivalents", asof) or _pit_rows(series, "annualCashAndCashEquivalents", asof)) if series else []
    cash_val = cash_rows[-1][1] if cash_rows else None
    sh_rows = (_pit_rows(series, "quarterlyOrdinarySharesNumber", asof) or _pit_rows(series, "annualOrdinarySharesNumber", asof)) if series else []
    shares_latest = sh_rows[-1][1] if sh_rows else None
    shares_yoy = _series_yoy(series, "quarterlyOrdinarySharesNumber", asof, a_key="annualOrdinarySharesNumber", min_q=2)
    ar_yoy, inv_yoy = _series_yoy(series, "quarterlyAccountsReceivable", asof), _series_yoy(series, "quarterlyInventory", asof)
    quote_fx, adj_q_ccy, scale_quarantine = _lse_scale_check(market, raw_quote_ccy, quote_fx, bars, cut, end, rev_ttm, rev_ttm_usd, gp_ttm, ann_rev, shares_latest, series)
    if scale_quarantine: flags.append("CURRENCY_SCALE_QUARANTINE")
    elif str(adj_q_ccy) != str(raw_quote_ccy): flags.append("GBX_TO_GBP_NORMALIZED")
    raw_quote_ccy = adj_q_ccy

    p_rev = sum(v for k, v in rev_q if k in set(prev_ttm_ends)) if prev_ttm_ends else None
    p_oi = _ttm_at(oi_q, prev_ttm_ends) if prev_ttm_ends else None
    if any(a[1] > 0 and b[1] / a[1] - 1.0 >= q_cfg["step_change_qoq"] for a, b in zip(rev_q[-5:], rev_q[-4:])): flags.append("REVENUE_STEP_CHANGE")
    if gm_chg is not None and gm_chg <= float(q_cfg.get("gross_margin_contract_flag", -0.03)): flags.append("GROSS_MARGIN_CONTRACTING")
    if oi_ttm is not None and oi_ttm > 0 and rev_ttm > 0 and (yoy or 0.0) >= 0.20 and p_rev and p_oi is not None and (p_oi <= 0 or (oi_ttm / rev_ttm - p_oi / p_rev) >= 0.01):
        flags.append("OPERATING_LEVERAGE_CONFIRMED")
    if oi_ttm is not None and oi_ttm > 0 and cfo_ttm is not None and cfo_ttm < 0: flags.append("CASH_CONVERSION_WEAK")
    if fcf_ttm is not None and fcf_ttm > 0: flags.append("FCF_POSITIVE_CONFIRMED")
    if yoy is not None and ar_yoy is not None and ar_yoy > yoy + float(q_cfg.get("receivables_outpacing_gap", 0.25)): flags.append("RECEIVABLES_OUTPACING_REVENUE")
    if yoy is not None and inv_yoy is not None and inv_yoy > yoy + float(q_cfg.get("inventory_outpacing_gap", 0.25)): flags.append("INVENTORY_OUTPACING_REVENUE")

    quality = (
        "CURRENCY_SCALE_QUARANTINE" if scale_quarantine else
        "STALE_FILING_OVERDUE" if overdue_days > 90 else
        "REVENUE_TTM_BELOW_MIN" if rev_ttm_usd < q_cfg["revenue_ttm_min_usd"] else
        "YOY_NOT_CONFIRMED_2Q" if yoy is None or yoy_prev is None or yoy < q_cfg["yoy_confirm_min"] or yoy_prev < q_cfg["yoy_confirm_min"] else
        "REVENUE_CONCEPT_PARTIAL" if gp_ttm is not None and gp_ttm > q_cfg["gross_profit_to_revenue_max"] * rev_ttm else
        "GROSS_PROFIT_NONPOSITIVE" if gp_ttm is not None and gp_ttm * eff_flow_fx <= float(q_cfg.get("gross_profit_min_usd", 0.0)) else
        "SEVERE_MARGIN_COLLAPSE" if gm_chg is not None and gm_chg <= float(q_cfg.get("gross_margin_collapse_max", -0.10)) else
        "FUNDING_RUNWAY_CRITICAL" if oi_ttm is not None and oi_ttm < 0 and cfo_ttm is not None and cfo_ttm < 0 and cash_val is not None and cash_val >= 0 and 4.0 * cash_val / abs(cfo_ttm) < float(q_cfg.get("funding_runway_min_quarters", 4.0)) else
        None
    )

    rev_accel = None if yoy is None or yoy_prev is None else (yoy - yoy_prev)
    cs = top20.capture_score({"revenue_yoy": yoy, "revenue_yoy_prev": yoy_prev, "gross_margin_change": gm_chg, "rpo_yoy": None})[0] if yoy is not None else 0.0
    metrics = {"asof": asof, "quarter_end": end, "revenue_yoy": yoy, "revenue_yoy_prev": yoy_prev, "revenue_acceleration": rev_accel,
               "gross_margin": gm, "gross_margin_change": gm_chg, "rpo_yoy": None, "shares_yoy": shares_yoy, "offerings_12m": None,
               "late_notices_12m": None, "capture_score": round(cs, 4), "revenue_ttm": rev_ttm, "revenue_ttm_usd": rev_ttm_usd, "stale": stale,
               "rev_q_equiv": rev_q_equiv, "ebit": oi_ttm, "ebit_prior": p_oi, "revenue": rev_ttm, "revenue_prior": p_rev,
               "net_income": ni_ttm, "cfo": cfo_ttm, "cfo_ttm": cfo_ttm, "total_assets": total_assets,
               "fcf_margin": _div(fcf_ttm, rev_ttm), "cash": cash_val, "ar_yoy": ar_yoy, "inventory_yoy": inv_yoy, "flags": flags}
    lead_fn = getattr(inp, "lead_confidence_for", None)
    lead_conf = lead_fn(sym, day, metrics) if callable(lead_fn) else cp.finite_float((getattr(inp, "lead_confidences", None) or {}).get(sym))
    if yoy is None: score, basis = 0.0, "NO_REVENUE_BASIS"
    elif hasattr(t11, "score_v5"):
        score, basis, _ = t11.score_v5(metrics, sic=sic, text=f"{industry} {layer or ''}".strip(), symbol=sym, lead_confidence=lead_conf, freshness=f_fresh, tier1_eligible=(quality is None))
    elif hasattr(sa, "precision_score_v5"):
        _, basis, _ = t11.score(metrics)
        score = round(float(sa.precision_score_v5(sym, sic, f"{industry} {layer or ''}".strip(), metrics, lead_confidence=lead_conf, freshness=f_fresh, tier1_eligible=(quality is None))["score"]), 6)
    else:
        score, basis, _ = t11.score(metrics)
        score = round(float(score), 6)

    eq_sev, eq_flags = dp.equity_capture_severity(metrics, None, False, inp.limits, cfg)
    flags.extend(eq_flags)
    if basis not in ("FULL", "V5_CONTINUOUS"): flags.append("PARTIAL_BASIS")
    liq = dp.liquidity(bars, day, cfg, fx_rate=quote_fx)
    pending = inp.pending_for(day) if callable(getattr(inp, "pending_for", None)) else getattr(inp, "pending", {})
    reason = dp.gate_reason(metrics, sym in pending, phase, liq, None, inp.limits, cfg, quality, eq_severity=eq_sev)
    if overdue_days > 90 and reason in (None, "STALE_FACTS"): reason = "STALE_FILING_OVERDUE"
    if halted and reason in (None, "ILLIQUID", "NO_PRICE_DATA", "HALTED_5D"): reason = "HALTED_OR_ILLIQUID"
    base.update(score=score, basis=basis, yoy=yoy, quarter=end, flags=flags, equity_capture=eq_sev, liquidity=liq, eligible=reason is None,
                quote_currency=str(raw_quote_ccy), flow_fx_usd_per_unit=eff_flow_fx, fx_basis=fx_basis,
                freshness=round(f_fresh, 6), cadence=cadence_kind, overdue_days=overdue_days, revenue_basis=rev_basis_tag,
                shares_yoy=None if shares_yoy is None else round(shares_yoy, 4), gross_margin=None if gm is None else round(gm, 4),
                exit_reason=reason, why_zh=_global_why_zh(market, str(report_ccy).upper(), metrics, score, flags) if yoy is not None else "")
    if sum(1 for b in bars if b[0] <= cut) < cfg["cold_start"]["min_bars"]: base.update(ready=False, wait_reason="COLD_START_NO_BARS")
    elif cfg["cold_start"].get("require_name") and not base["name"]: base.update(ready=False, wait_reason="COLD_START_NO_NAME")
    elif not tw_confirmed and reason == "YOY_NOT_CONFIRMED_2Q" and len(rev_q) < 6: base.update(ready=False, wait_reason="COLD_START_NO_GLOBAL_HISTORY")
    base["serenity_audit"] = build_serenity_audit(base, metrics, flags, cfg)
    base["archetype"] = archetype_of(sym, f"{industry} {layer or ''}", metrics)
    return base

def evaluate_global(inp: Any, days: list[date], pinned_symbols: Iterable[str] = ()) -> dict[date, dict[str, dict[str, Any]]]:
    cfg = inp.cfg
    if not (cfg.get("candidates") or {}).get("global_enabled", True): return {d: {} for d in days}
    nonsec_syms = getattr(inp, "nonsec_symbols", None) if isinstance(getattr(inp, "nonsec_symbols", None), dict) else {}
    nonus_bases = getattr(inp, "nonus_bases_full", None) if isinstance(getattr(inp, "nonus_bases_full", None), dict) else {}
    tw_raw = getattr(inp, "tw_rows", None)
    tw_by_sym = {str(r["symbol"]).upper(): r for r in (tw_raw if isinstance(tw_raw, list) else ()) if isinstance(r, dict) and r.get("symbol")}
    cand_cfg = cfg.get("candidates") or {}
    borderless = bool(cand_cfg.get("borderless_global_mode"))
    cap = int(cand_cfg.get("borderless_prefilter_top", 0) if borderless else cand_cfg.get("global_prefilter_top", 300))
    conn = c if borderless and isinstance(c := getattr(inp, "global_pit", None), gps.sqlite3.Connection) else None
    fx = getattr(inp, "fx_rates", None) if isinstance(getattr(inp, "fx_rates", None), dict) else {"USD": 1.0}
    funnels = {d: gps.run_global_funnel(conn, d.isoformat(), cfg, fx) for d in days} if conn is not None else {}
    pit_series = {d: f["series"] for d, f in funnels.items()}
    all_syms = {str(s).upper() for s in (*nonsec_syms, *nonus_bases, *(s for f in funnels.values() for s in f["ranked"])) if market_code_of(s) != "US"}
    seq = lambda attr, typ: (v if isinstance(v := getattr(inp, attr, None), typ) else ())
    pinned_src = (*seq("static_layers", dict), *seq("leads", (set, frozenset, list, tuple)), *seq("active_nonus", (set, frozenset, list, tuple)), *nonus_bases, *tw_by_sym, *pinned_symbols)
    pinned = all_syms & {str(s).upper() for s in pinned_src if market_code_of(s) != "US"}
    max_asof = max(days).isoformat() if days else "9999-12-31"
    series_for = lambda s, d: (pit_series.get(d) or {}).get(s) or nonsec_syms.get(s)
    def _prefilter_key(sym: str) -> tuple[int, float, str]:
        rows = _pit_rows((series_for(sym, max(days)) if days else nonsec_syms.get(sym)) or {}, "quarterlyTotalRevenue", max_asof)
        if len(rows) >= 5:
            cur_end, cur_v = rows[-1]; ago_v = _year_ago_val(rows, cur_end)
            if cur_v > 0 and ago_v and ago_v > 0: return (0, -(cur_v / ago_v - 1.0), sym)
        return (1, 0.0, sym)
    rest = sorted(all_syms - pinned, key=_prefilter_key)
    targets = sorted(pinned | set(rest if borderless and cap <= 0 else rest[:max(0, cap - len(pinned))]))
    view = {d: _PitView(inp, conn, d.isoformat(), {s: v["ccy"] for s, v in funnels[d]["features"].items() if v.get("ccy")}) for d in days} if conn is not None else {}
    return {d: {s: evaluate_global_symbol(s, series_for(s, d), d, view.get(d, inp), tw_row=tw_by_sym.get(s), nonus_basis=nonus_bases.get(s)) for s in targets} for d in days}


# ------------------------------------------------------------------------------------------------ v4.0 Workbench --refresh (read-only runtime caches)
RUNTIME_FILES = ("cache/active_pool.json", "cache/company_deep_reports_latest.json", "cache/nonsec_fundamentals/latest.json", "cache/prices/latest.json",
                 "cache/sec_filings/latest.json", "v342-options/market_quotes_options.json", "cache/market_quotes_options.json",
                 "v342-options/options_carry_forward.json", "cache/options_carry_forward.json", "cache/tw_monthly_feeds/twse.json", "cache/tw_monthly_feeds/tpex.json")
_SYM_OK, _FACTS_MEMO = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,19}"), {}
_pct = lambda v: None if (x := cp.finite_float(v)) is None else x / 100.0   # noqa: E731
_div = lambda a, b: a / b if a is not None and b else None   # noqa: E731


def cache_doc(root: Path, rel: str) -> dict[str, Any]:
    """<root>/data/<rel> with a collector `payload` unwrapped; {} when absent or unreadable. Never writes."""
    doc = cp.safe_read_json(Path(root) / "data" / rel, {}, encoding="utf-8-sig")
    return (doc["payload"] if isinstance(doc.get("payload"), dict) else doc) if isinstance(doc, dict) else {}


def runtime_bars(root: Path, sym: str, as_of: date, n: int = 260) -> list[dict[str, Any]]:
    """[YYYYMMDD, close, adj_close, volume] bars (trade day <= as_of) -> [{date, close, high, low, volume}]; adj_close first (split-safe HV)."""
    if not _SYM_OK.fullmatch(sym): return []
    raw, cut, out = cp.safe_read_json(Path(root) / "data/cache/universe_prices/bars" / f"{sym}.json", []), int(as_of.strftime("%Y%m%d")), []
    for b in raw if isinstance(raw, list) else ():
        if isinstance(b, list) and len(b) >= 3 and isinstance(b[0], int) and b[0] <= cut and (c := cp.pos_float(b[2]) or cp.pos_float(b[1])):
            d = str(b[0]); out.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:8]}", "close": c, "high": c, "low": c, "volume": cp.finite_float(b[3]) if len(b) > 3 else None})
    return out[-n:]


def adapt_chain(cycle_maps: Iterable[Any], as_of: date) -> dict[str, Any] | None:
    """Public delayed option suggestions (market_quotes_options / options_carry_forward cycles) -> {spot, rows}; the newest quote wins per
    (type, strike, expiry), expired cycles are dropped, put deltas are signed; None when no unexpired row is left (the 4-way engine then shows HV bands)."""
    best: dict[tuple[str, float, str], tuple[str, dict[str, Any]]] = {}
    spot: tuple[float | None, str] = (None, "")
    for cycles in cycle_maps:
        for cyc in cycles.values() if isinstance(cycles, dict) else ():
            if not isinstance(cyc, dict) or (exp := cp.parse_iso_day(cyc.get("expiry"))) is None or exp < as_of: continue
            ts, st = str(cyc.get("timestamp") or ""), cyc.get("strategies") if isinstance(cyc.get("strategies"), dict) else {}
            col = st.get("collar") if isinstance(st.get("collar"), dict) else {}
            legs = [("C", s) for s in (*(cyc.get("suggestions") or ()), cyc.get("middle_suggestion"))] if cyc.get("strategy") == "COVERED_CALL" else []
            legs += [("P", s) for s in ((st.get("csp") or {}).get("suggestions") or ())] + [("P", col.get("put"))] + [("C", i.get("call")) for i in col.get("items") or () if isinstance(i, dict)]
            for typ, s in legs:
                if not isinstance(s, dict) or (k := cp.pos_float(s.get("strike"))) is None: continue
                d = cp.finite_float(s.get("delta"))
                row = {"type": typ, "strike": k, "expiry": exp.isoformat(), "bid": cp.finite_float(s.get("bid")), "ask": cp.finite_float(s.get("ask")),
                       "delta": None if d is None else (-abs(d) if typ == "P" else abs(d)), **{f: cp.finite_float(s.get(f)) for f in ("iv", "oi", "volume")}}
                if (key := (typ, k, row["expiry"])) not in best or ts >= best[key][0]: best[key] = (ts, row)
            if cp.pos_float(cyc.get("spot")) and ts >= spot[1]: spot = (float(cyc["spot"]), ts)
    rows = sorted((r for _, r in best.values()), key=lambda r: (r["expiry"], r["type"], r["strike"]))
    return {"spot": spot[0], "rows": rows, "basis": "PUBLIC_DELAYED_SUGGESTIONS"} if rows and spot[0] else None


def _pair(series: dict[str, Any], keys: tuple[str, ...], asof: str) -> tuple[float | None, float | None, str | None]:
    """(latest value, value ~1 year earlier, latest period end) of the first key with a year-ago point, else of the first key with any point."""
    first: tuple[float | None, float | None, str | None] = (None, None, None)
    for k in keys:
        if rows := _pit_rows(series, k, asof):
            cur = (rows[-1][1], _year_ago_val(rows, rows[-1][0]), rows[-1][0])
            if cur[1] is not None: return cur
            first = first if first[0] is not None else cur
    return first


def _nonus_fin(series: dict[str, Any], asof: str) -> dict[str, Any]:
    """Reporting-currency financials of one nonsec_fundamentals series (PIT period end <= asof): TTM from 4 contiguous quarters, YoY from the
    quarterly year-ago point else the prior fiscal year; nothing is filled when a source row is missing."""
    rev = [(d, v) for d, v in _pit_rows(series, "quarterlyTotalRevenue", asof) if v > 0]
    ends = [d for d, _ in rev[-4:]]
    ttm = (lambda k: _ttm_at(_pit_rows(series, k, asof), ends)) if len(ends) == 4 and _quarter_gap_ok(ends) else (lambda k: None)
    p = {k: _pair(series, keys, asof) for k, keys in (("rev", ("quarterlyTotalRevenue", "annualTotalRevenue")), ("ra", ("annualTotalRevenue",)),
         ("gp", ("annualGrossProfit",)), ("oi", ("annualOperatingIncome",)), ("inv", ("quarterlyInventory", "annualInventory")),
         ("ar", ("quarterlyAccountsReceivable", "annualAccountsReceivable")), ("sh", ("quarterlyOrdinarySharesNumber", "annualOrdinarySharesNumber")),
         ("cash", ("quarterlyCashAndCashEquivalents", "annualCashAndCashEquivalents")), ("debt", ("quarterlyTotalDebt", "annualTotalDebt")),
         ("fcf", ("annualFreeCashFlow",)), ("ni", ("annualNetIncome",)))}
    yoy = lambda k: (p[k][0] / p[k][1] - 1.0) if p[k][0] is not None and p[k][1] and p[k][1] > 0 else None   # noqa: E731
    (ra, ra0, _), (gp, gp0, _), (oi, oi0, _) = p["ra"], p["gp"], p["oi"]
    rev_ttm, gp_ttm, oi_ttm = (sum(v for _, v in rev[-4:]) if ttm("quarterlyTotalRevenue") else None), ttm("quarterlyGrossProfit"), ttm("quarterlyOperatingIncome")
    gm, ga, gm0 = _div(gp_ttm, rev_ttm) or _div(gp, ra), _div(gp, ra), _div(gp0, ra0)
    gchg = ga - gm0 if ga is not None and gm0 is not None else None   # fiscal-year gross margin change
    ni_ttm, cfo_ttm, fcf_ttm = ttm("quarterlyNetIncome") or p["ni"][0], ttm("quarterlyOperatingCashFlow"), ttm("quarterlyFreeCashFlow") or p["fcf"][0]
    debt, cash = p["debt"][0], p["cash"][0]
    return {"revenue_ttm": rev_ttm if rev_ttm is not None else ra, "revenue_basis": "TTM_4Q" if rev_ttm is not None else ("FISCAL_YEAR" if ra else None),
            "gross_profit_ttm": gp_ttm if gp_ttm is not None else gp, "operating_income_ttm": oi_ttm if oi_ttm is not None else oi, "net_income_ttm": ni_ttm,
            "fcf_ttm": fcf_ttm, "cash": cash, "net_debt": debt - cash if debt is not None and cash is not None else None, "shares": p["sh"][0], "shares_year_ago": p["sh"][1],
            "quarter_end": p["rev"][2], "revenue_source": "nonsec_fundamentals", "unit_economics": {"gross_margin_pct": None if gm is None else round(gm * 100, 2),
            "gross_margin_change_pp": None if gchg is None else round(gchg * 100, 2),
            "operating_margin_pct": None if (om := _div(oi_ttm, rev_ttm) or _div(oi, ra)) is None else round(om * 100, 2),
            "incremental_margin_pct": None if None in (oi, oi0, ra, ra0) or ra - ra0 <= 0 else round((oi - oi0) / (ra - ra0) * 100, 2), "source": "nonsec_fundamentals"},
            "metrics": {"revenue_yoy": yoy("rev"), "gross_margin": gm, "gross_margin_change": gchg,
                        "inventory_yoy": yoy("inv"), "ar_yoy": yoy("ar"), "shares_yoy": yoy("sh"), "net_income": ni_ttm, "cfo": cfo_ttm, "cfo_ttm": cfo_ttm, "cash": cash,
                        "ebit": oi, "ebit_prior": oi0, "revenue": ra, "revenue_prior": ra0, "fcf_margin": _div(fcf_ttm, rev_ttm)}}


def _us_fin(rep: dict[str, Any], member: dict[str, Any]) -> dict[str, Any]:
    """Financials of one SEC deep report (latest 10-Q / 10-K quarter). Flow TTMs are the 4x latest-quarter run rate, stated as revenue_basis."""
    m = rep.get("metrics") if isinstance(rep.get("metrics"), dict) else {}
    f = lambda k: cp.finite_float(m.get(k))   # noqa: E731
    run = lambda k: None if f(k) is None else 4.0 * f(k)   # noqa: E731
    rev, rev0, oi, oi0 = f("revenue"), f("revenue_prior"), f("operating_income"), f("operating_income_prior")
    inc = f("incremental_operating_margin_pct")
    if inc is None and None not in (rev, rev0, oi, oi0) and rev - rev0 > 0: inc = round((oi - oi0) / (rev - rev0) * 100, 2)
    yoy = _pct(m.get("revenue_yoy_pct")) if f("revenue_yoy_pct") is not None else cp.finite_float(member.get("yoy"))
    debt, cash = f("long_term_debt"), f("cash")
    return {"revenue_ttm": run("revenue"), "revenue_basis": "RUN_RATE_4X_LATEST_QUARTER" if rev else None, "gross_profit_ttm": run("gross_profit"),
            "operating_income_ttm": run("operating_income"), "net_income_ttm": run("net_income"), "fcf_ttm": None, "cash": cash,
            "net_debt": debt - cash if debt is not None and cash is not None else None, "shares": f("diluted_shares"), "shares_year_ago": None,
            "net_share_change_yoy_pct": f("dilution_yoy_pct"), "quarter_end": m.get("quarter_end"), "rpo_yoy": _pct(m.get("rpo_yoy_pct")),
            "revenue_source": "company_deep_reports (SEC XBRL)" if rev else "active_pool",
            "unit_economics": {"gross_margin_pct": f("gross_margin_pct"), "gross_margin_change_pp": f("gross_margin_change_pp"), "operating_margin_pct": f("operating_margin_pct"),
                               "incremental_margin_pct": inc, "source": "company_deep_reports (SEC XBRL)" if m else "active_pool"},
            "metrics": {"revenue_yoy": yoy, "gross_margin": _pct(m.get("gross_margin_pct")), "gross_margin_change": _pct(m.get("gross_margin_change_pp")),
                        "rpo_yoy": _pct(m.get("rpo_yoy_pct")), "inventory_yoy": _pct(m.get("inventory_yoy_pct")), "shares_yoy": _pct(m.get("dilution_yoy_pct")),
                        "net_income": f("net_income"), "cash": cash, "ebit": oi, "ebit_prior": oi0, "revenue": rev, "revenue_prior": rev0,
                        "capex_to_revenue": _pct(m.get("capex_share_of_revenue_pct"))}}


def _global_scores(root: Path, syms: list[str], series: dict[str, Any], day: date) -> dict[str, dict[str, Any]]:
    """Same-standard (r4) global evaluation of the non-US candidates through dynamic_pool.Inputs; {} when the runtime cannot be evaluated."""
    if not syms: return {}
    try:
        import dynamic_pool as dp
        tw_dir = Path(root) / "data/cache/tw_monthly_feeds"; inp = dp.Inputs(Path(root), tw_dir if tw_dir.is_dir() else None)
        tw_by_sym = {str(r["symbol"]).upper(): r for r in (getattr(inp, "tw_rows", None) or ()) if isinstance(r, dict) and r.get("symbol")}
        return {s: evaluate_global_symbol(s, series.get(s) or inp.nonsec_symbols.get(s), day, inp, tw_row=tw_by_sym.get(s), nonus_basis=inp.nonus_bases_full.get(s)) for s in syms}
    except Exception:   # an unreadable runtime only loses the global score, never the run
        return {}


def runtime_facts(root: Path, as_of: date) -> dict[str, Any]:
    """Shared read-only snapshot for every --refresh module (memoised per root / as_of / cache mtimes; callers must not mutate it):
    active pool (US SEC r4) + waiting_global and eligible non-US names (same r4 standard), ranked by score with min_us_sec_floor = 0."""
    mt = tuple(p.stat().st_mtime_ns if (p := Path(root) / "data" / r).is_file() else 0 for r in RUNTIME_FILES)
    key = (str(Path(root)), as_of.isoformat(), mt)
    if key not in _FACTS_MEMO:
        if len(_FACTS_MEMO) > 3: _FACTS_MEMO.clear()
        _FACTS_MEMO[key] = _build_facts(Path(root), as_of)
    return _FACTS_MEMO[key]


def _build_facts(root: Path, day: date) -> dict[str, Any]:
    asof, rd = day.isoformat(), lambda rel: cache_doc(root, rel)
    pool, deep, ns, px, sf = (rd(f"cache/{r}") for r in ("active_pool.json", "company_deep_reports_latest.json", "nonsec_fundamentals/latest.json", "prices/latest.json", "sec_filings/latest.json"))
    reports, filings = (d if isinstance(d, dict) else {} for d in (deep.get("reports"), sf.get("records")))
    series = {str(k).upper(): v for k, v in (ns.get("symbols") or {}).items() if isinstance(v, dict)} if isinstance(ns.get("symbols"), dict) else {}
    quotes = {str(k).upper(): v for k, v in (px.get("symbols") or {}).items() if isinstance(v, dict)} if isinstance(px.get("symbols"), dict) else {}
    fx = {"USD": 1.0} | {str(c).upper(): float(i["usd_per_unit"]) for c, i in ((px.get("fx") or {}).get("rates") or {}).items() if isinstance(i, dict) and _pos_finite(i.get("usd_per_unit"))}
    chains = (rd("v342-options/market_quotes_options.json").get("options"), rd("cache/market_quotes_options.json").get("options"),
              rd("v342-options/options_carry_forward.json").get("cycles"), rd("cache/options_carry_forward.json").get("cycles"))
    members = {str(m["symbol"]).upper(): m for m in (pool.get("members") or ()) if isinstance(m, dict) and m.get("symbol")}
    waiting = [s for s in (str(x).upper() for x in pool.get("waiting_global") or ()) if market_code_of(s) != "US" and s not in members]
    nonus = sorted({*(s for s in members if market_code_of(s) != "US"), *waiting, *(s for s in series if market_code_of(s) != "US")})
    tw_feed_syms = {str(r.get("公司代號", "")).strip() + suf for fn, suf in (("twse.json", ".TW"), ("tpex.json", ".TWO")) for r in (cp.safe_read_json(root / "data/cache/tw_monthly_feeds" / fn, [], encoding="utf-8-sig") or ()) if isinstance(r, dict) and r.get("公司代號") and _tw_ym_pit_ok(r.get("資料年月"), day)}
    glob = _global_scores(root, nonus, series, day)
    cands = []
    for sym in [*members, *(s for s in nonus if s not in members and (s in waiting or (glob.get(s) or {}).get("eligible")))]:
        m, g, rep, q = members.get(sym) or {}, glob.get(sym) or {}, reports.get(sym) if isinstance(reports.get(sym), dict) else {}, quotes.get(sym) or {}
        mkt, ser = market_code_of(sym), series.get(sym)
        fin = _us_fin(rep, m) if mkt == "US" or not ser else _nonus_fin(ser, asof)
        if mkt != "US":
            if g.get("yoy") is not None and ("TW_MONTHLY_3M_BRIDGE" in (g.get("flags") or ()) or fin["metrics"].get("revenue_yoy") is None):
                fin["metrics"]["revenue_yoy"], fin["revenue_source"] = g["yoy"], "nonsec_fundamentals + tw_monthly_feeds"
            elif fin["metrics"].get("revenue_yoy") is None and (myoy := cp.finite_float(m.get("yoy"))) is not None:
                fin["metrics"]["revenue_yoy"] = myoy
                fin["revenue_source"] = "nonsec_fundamentals + tw_monthly_feeds" if (mkt == "TW" and ser and sym in tw_feed_syms) else "nonsec_fundamentals + active_pool"
            elif mkt == "TW" and ser and sym in tw_feed_syms:
                fin["revenue_source"] = "nonsec_fundamentals + tw_monthly_feeds"
        rep_ccy = "USD" if mkt == "US" else ((nsf.currency(ser) if ser else None) or MARKET_TO_CCY.get(mkt, "USD"))
        q_ccy = str(q.get("currency") or ("USD" if mkt == "US" else "GBX" if mkt == "UK" else MARKET_TO_CCY.get(mkt, "USD")))
        bars = runtime_bars(root, sym, day)
        q_ok = bool(q) and (not cp.canonical_day(q.get("quote_date")) or str(q["quote_date"]) <= asof)
        q_px = cp.pos_float(q.get("price")) if q_ok else None
        price = q_px or (bars[-1]["close"] if bars else None)
        shares = cp.pos_float(q.get("shares")) or cp.pos_float(q.get("effective_shares")) or cp.pos_float(fin["shares"])
        px_fx, fin_fx = cp.pos_float(q.get("fx_usd_per_unit")) or gps.fx_usd(q_ccy, fx), gps.fx_usd(rep_ccy, fx)
        nsc = fin.get("net_share_change_yoy_pct")
        if nsc is None and fin["shares"] and fin["shares_year_ago"]: nsc = round((fin["shares"] / fin["shares_year_ago"] - 1.0) * 100, 2)
        sic, industry, layer = m.get("sic") or rep.get("sic"), m.get("industry") or g.get("industry") or "", m.get("layer") or g.get("layer")
        assess = sa.assess(sym, sic, f"{industry} {layer or ''}".strip(), fin["metrics"])
        ph = rep.get("phase") if isinstance(rep.get("phase"), dict) else {}
        phase = m.get("phase") or g.get("phase") or ph.get("operating_phase") or ph.get("phase") or assess.get("phase")
        audit = m.get("serenity_audit") or g.get("serenity_audit") or build_serenity_audit(m, fin["metrics"], list(m.get("reasons") or ()), {})
        qe, review = cp.parse_iso_day(fin.get("quarter_end")), cp.parse_iso_day(ph.get("next_review_at"))
        review = review or (qe + timedelta(days=136) if qe else None)   # next quarterly report due: quarter end + one quarter + 45 days
        rec = filings.get(sym) if isinstance(filings.get(sym), dict) else {}
        floor = (day - timedelta(days=365)).isoformat()
        vetoes = sorted({f"{k[0]}_8K_{k[2]}" for k in rec.get("kl") or () if isinstance(k, list) and len(k) >= 3 and floor <= str(k[1]) <= asof})
        cands.append({**{k: v for k, v in fin.items() if k not in ("metrics",)}, "symbol": sym, "name": str(m.get("name") or rep.get("name") or g.get("name") or q.get("display") or sym)[:60],
                      "market": mkt, "cik": m.get("cik") or rep.get("cik") or rec.get("cik"), "sic": sic, "industry": industry, "layer": layer,
                      "score": (cp.finite_float(m.get("score")) if m else cp.finite_float(g.get("score"))) or 0.0, "eligible": bool(m) or bool(g.get("eligible")),
                      "exit_reason": None if m else g.get("exit_reason"), "why_zh": m.get("why_zh") or g.get("why_zh") or "", "currency": rep_ccy, "quote_currency": q_ccy,
                      "price": price, "price_source": "prices/latest" if q_px else ("universe_prices bars" if price else None), "fx_rate": px_fx, "fin_fx": fin_fx,
                      "shares": shares, "net_share_change_yoy_pct": nsc, "revenue_yoy": fin["metrics"].get("revenue_yoy"),
                      "mcap_usd": (cp.pos_float(q.get("market_cap_usd")) if q_ok else None) or (price * shares * px_fx if price and shares and px_fx else None),
                      "atm": rec.get("atm") if isinstance(rec.get("atm"), dict) else None, "k8": (rec.get("k8") or [])[:5], "vetoes": vetoes,
                      "orders": rep.get("orders") if isinstance(rep.get("orders"), dict) else None, "metrics": fin["metrics"], "phase": phase,
                      "deep_report": {"as_of": rep.get("as_of"), "phase": {k: ph.get(k) for k in ("phase", "operating_phase", "constraint_families", "reasons", "next_review_at")},
                                      "signals": [s for s in rep.get("signals") or () if isinstance(s, dict)][:6]} if rep else None,
                      "industry_ctx": {"value_chain": " / ".join(x for x in (industry, layer) if x) or None, "constraint": "；".join([*(ph.get("reasons") or ()), *(ph.get("constraint_families") or ())][:4]) or None,
                                       "substitution_years": None, "source": "company_deep_reports.phase" if ph else "active_pool"},
                      "falsifiers": [{"date": review.isoformat() if review else None, "test": t, "threshold": audit.get("standard") or "serenity-100x-v1", "source": "serenity_audit"}
                                     for t in audit.get("falsifiers") or ()],
                      "bars": bars, "chain": adapt_chain((c.get(sym) if isinstance(c, dict) else None for c in chains), day),
                      "assessment": {k: assess.get(k) for k in ("archetype", "basis", "phase", "phase_reason", "forensic", "checks", "scorecard")}, "archetype": assess["archetype"]})
    cands.sort(key=lambda c: (not c["eligible"], -c["score"], c["symbol"]))   # eligible US / non-US compete on r4 score; waiting_global never displaces them
    return {"as_of": asof, "fx": fx, "candidates": cands, "min_us_sec_floor": 0, "tw_monthly": ns.get("tw") if isinstance(ns.get("tw"), dict) else {}}


def evaluate_workbench_symbol(root: Path, sym: str, day: date) -> dict[str, Any] | None:
    """Evaluate one arbitrary symbol (even evicted/ineligible) on read-only runtime caches for Workbench --tickers spotlight."""
    root, sym, asof = Path(root), str(sym).strip().upper(), day.isoformat()
    if not sym: return None
    rd = lambda rel: cache_doc(root, rel)
    pool, deep, ns, px, sf = (rd(f"cache/{r}") for r in ("active_pool.json", "company_deep_reports_latest.json", "nonsec_fundamentals/latest.json", "prices/latest.json", "sec_filings/latest.json"))
    reports, filings = (d if isinstance(d, dict) else {} for d in (deep.get("reports"), sf.get("records")))
    series = {str(k).upper(): v for k, v in (ns.get("symbols") or {}).items() if isinstance(v, dict)} if isinstance(ns.get("symbols"), dict) else {}
    quotes = {str(k).upper(): v for k, v in (px.get("symbols") or {}).items() if isinstance(v, dict)} if isinstance(px.get("symbols"), dict) else {}
    fx = {"USD": 1.0} | {str(c).upper(): float(i["usd_per_unit"]) for c, i in ((px.get("fx") or {}).get("rates") or {}).items() if isinstance(i, dict) and _pos_finite(i.get("usd_per_unit"))}
    chains = (rd("v342-options/market_quotes_options.json").get("options"), rd("cache/market_quotes_options.json").get("options"),
              rd("v342-options/options_carry_forward.json").get("cycles"), rd("cache/options_carry_forward.json").get("cycles"))
    members = {str(m["symbol"]).upper(): m for m in (pool.get("members") or ()) if isinstance(m, dict) and m.get("symbol")}
    evicted_map = {str(e["symbol"]).upper(): e for e in (pool.get("evicted") or ()) if isinstance(e, dict) and e.get("symbol")}
    m, ev, rep, q = members.get(sym) or {}, evicted_map.get(sym) or {}, reports.get(sym) if isinstance(reports.get(sym), dict) else {}, quotes.get(sym) or {}
    mkt, ser, g = market_code_of(sym), series.get(sym), {}
    try:
        import dynamic_pool as dp
        tw_dir = root / "data/cache/tw_monthly_feeds"; inp = dp.Inputs(root, tw_dir if tw_dir.is_dir() else None)
        if mkt == "US":
            ciks = [k for k, r in inp.records.items() if str(r.get("t") or "").upper() == sym]
            if ciks: g = (dp.evaluate_us(inp, ciks, [day]).get(day) or {}).get(sym) or {}
        else:
            tw_by = {str(r["symbol"]).upper(): r for r in (getattr(inp, "tw_rows", None) or ()) if isinstance(r, dict) and r.get("symbol")}
            g = evaluate_global_symbol(sym, series.get(sym) or inp.nonsec_symbols.get(sym), day, inp, tw_row=tw_by.get(sym), nonus_basis=inp.nonus_bases_full.get(sym))
    except Exception:
        g = {}
    if not m and not g and not ev and not rep and not ser and not q and not runtime_bars(root, sym, day): return None
    ev_fallback = {
        "name": ev.get("name"), "phase": ev.get("phase"), "archetype": ev.get("archetype"), "equity_capture": ev.get("equity_capture"),
        "exit_reason": ev.get("gate_reason") or ev.get("reason"), "yoy": ev.get("yoy"), "shares_yoy": ev.get("shares_yoy"),
        "gross_margin": ev.get("gross_margin"), "score": ev.get("last_score"), "falsifier": ev.get("falsifier"),
    } if ev else {}
    g_eff = {**ev_fallback, **{k: v for k, v in g.items() if v is not None}}
    fin = _us_fin(rep, m or g_eff) if mkt == "US" or not ser else _nonus_fin(ser, asof)
    fm = fin["metrics"]
    if fm.get("revenue_yoy") is None and g_eff.get("yoy") is not None: fm["revenue_yoy"] = g_eff["yoy"]
    if fm.get("shares_yoy") is None and g_eff.get("shares_yoy") is not None: fm["shares_yoy"] = g_eff["shares_yoy"]
    if fm.get("gross_margin") is None and g_eff.get("gross_margin") is not None: fm["gross_margin"] = g_eff["gross_margin"]
    if not fin.get("quarter_end") and g_eff.get("quarter"): fin["quarter_end"] = g_eff["quarter"]
    rep_ccy = "USD" if mkt == "US" else ((nsf.currency(ser) if ser else None) or g_eff.get("currency") or MARKET_TO_CCY.get(mkt, "USD"))
    q_ccy = str(q.get("currency") or g_eff.get("quote_currency") or ("USD" if mkt == "US" else "GBX" if mkt == "UK" else MARKET_TO_CCY.get(mkt, "USD")))
    bars = runtime_bars(root, sym, day)
    q_ok = bool(q) and (not cp.canonical_day(q.get("quote_date")) or str(q["quote_date"]) <= asof)
    q_px = cp.pos_float(q.get("price")) if q_ok else None
    price = q_px or (bars[-1]["close"] if bars else None)
    shares = cp.pos_float(q.get("shares")) or cp.pos_float(q.get("effective_shares")) or cp.pos_float(fin["shares"])
    px_fx, fin_fx = cp.pos_float(q.get("fx_usd_per_unit")) or gps.fx_usd(q_ccy, fx), gps.fx_usd(rep_ccy, fx)
    nsc = fin.get("net_share_change_yoy_pct")
    if nsc is None and fm.get("shares_yoy") is not None: nsc = round(float(fm["shares_yoy"]) * 100, 2)
    elif nsc is None and fin["shares"] and fin["shares_year_ago"]: nsc = round((fin["shares"] / fin["shares_year_ago"] - 1.0) * 100, 2)
    sic, industry, layer = m.get("sic") or g_eff.get("sic") or rep.get("sic"), m.get("industry") or g_eff.get("industry") or "", m.get("layer") or g_eff.get("layer")
    assess = sa.assess(sym, sic, f"{industry} {layer or ''}".strip(), fm)
    ph = rep.get("phase") if isinstance(rep.get("phase"), dict) else {}
    phase = m.get("phase") or g_eff.get("phase") or ph.get("operating_phase") or ph.get("phase") or assess.get("phase")
    fl_ev = [str(ev_fallback["falsifier"])] if ev_fallback.get("falsifier") else []
    audit = m.get("serenity_audit") or g.get("serenity_audit") or build_serenity_audit(g_eff or m, fm, list(g.get("flags") or m.get("reasons") or ()), {})
    if fl_ev and not any(x in (audit.get("falsifiers") or ()) for x in fl_ev): audit = {**audit, "falsifiers": [*fl_ev, *(audit.get("falsifiers") or ())]}
    qe, review = cp.parse_iso_day(fin.get("quarter_end")), cp.parse_iso_day(ph.get("next_review_at"))
    review = review or (qe + timedelta(days=136) if qe else None)
    rec = filings.get(sym) if isinstance(filings.get(sym), dict) else {}
    floor = (day - timedelta(days=365)).isoformat()
    vetoes = sorted({f"{k[0]}_8K_{k[2]}" for k in rec.get("kl") or () if isinstance(k, list) and len(k) >= 3 and floor <= str(k[1]) <= asof})
    return {**{k: v for k, v in fin.items() if k not in ("metrics",)}, "symbol": sym, "name": str(m.get("name") or g_eff.get("name") or rep.get("name") or q.get("display") or sym)[:60],
            "market": mkt, "cik": m.get("cik") or g_eff.get("cik") or rep.get("cik") or rec.get("cik"), "sic": sic, "industry": industry, "layer": layer,
            "score": (cp.finite_float(m.get("score")) if m else cp.finite_float(g_eff.get("score"))) or 0.0,
            "eligible": bool(m) or (bool(g.get("eligible")) and not bool(ev)),
            "exit_reason": None if m else g_eff.get("exit_reason"), "why_zh": m.get("why_zh") or g.get("why_zh") or "", "currency": rep_ccy, "quote_currency": q_ccy,
            "price": price, "price_source": "prices/latest" if q_px else ("universe_prices bars" if price else None), "fx_rate": px_fx, "fin_fx": fin_fx,
            "shares": shares, "net_share_change_yoy_pct": nsc, "revenue_yoy": fm.get("revenue_yoy"),
            "mcap_usd": (cp.pos_float(q.get("market_cap_usd")) if q_ok else None) or (price * shares * px_fx if price and shares and px_fx else None),
            "atm": rec.get("atm") if isinstance(rec.get("atm"), dict) else None, "k8": (rec.get("k8") or [])[:5], "vetoes": vetoes,
            "orders": rep.get("orders") if isinstance(rep.get("orders"), dict) else None, "metrics": fm, "phase": phase,
            "deep_report": {"as_of": rep.get("as_of"), "phase": {k: ph.get(k) for k in ("phase", "operating_phase", "constraint_families", "reasons", "next_review_at")},
                            "signals": [s for s in rep.get("signals") or () if isinstance(s, dict)][:6]} if rep else None,
            "industry_ctx": {"value_chain": " / ".join(x for x in (industry, layer) if x) or None, "constraint": "；".join([*(ph.get("reasons") or ()), *(ph.get("constraint_families") or ())][:4]) or None,
                             "substitution_years": None, "source": "company_deep_reports.phase" if ph else "active_pool"},
            "falsifiers": [{"date": review.isoformat() if review else None, "test": t, "threshold": audit.get("standard") or "serenity-100x-v1", "source": "serenity_audit"}
                           for t in audit.get("falsifiers") or ()],
            "bars": bars, "chain": adapt_chain((c.get(sym) if isinstance(c, dict) else None for c in chains), day),
            "assessment": {k: assess.get(k) for k in ("archetype", "basis", "phase", "phase_reason", "forensic", "checks", "scorecard")}, "archetype": assess["archetype"],
            "serenity_audit": audit}


def workbench_payload(root: Path, as_of: date, out_dir: Path | None = None, *, extra_tickers: Iterable[str] = ()) -> dict[str, Any]:
    """Read-only multi-market candidate list (active pool + non-US fundamentals, min_us_sec_floor = 0) with real bars, option chains,
    financials and the Serenity assessment for workbench_cli --refresh; extra_tickers produces isolated spotlight items without polluting top20."""
    facts = runtime_facts(Path(root), as_of)
    mk = lambda c, long_t20: {**c, "ctx": {"long_top20": long_t20, "vetoes": c["vetoes"], "fx_rate": c["fx_rate"], "flags": ["FALSIFIER"] if c["phase"] in ("BROKEN", "RELIEVING") else []}}  # noqa: E731
    top_key = lambda x: (not bool(x.get("eligible", True)), -float(x.get("score") or 0), str(x.get("symbol") or ""))   # noqa: E731
    sorted_cands = sorted(facts["candidates"], key=top_key)
    top20_syms = {c["symbol"] for c in sorted_cands[:20]}
    top = [mk(c, c["symbol"] in top20_syms) for c in sorted_cands]
    by_sym = {c["symbol"]: c for c in top}
    spotlight: list[dict[str, Any]] = []
    for raw in extra_tickers or ():
        s = str(raw or "").strip().upper()
        if not s: continue
        if s in by_sym: spotlight.append(by_sym[s])
        elif (ev := evaluate_workbench_symbol(Path(root), s, as_of)) is not None: spotlight.append(mk(ev, False))
    markets: dict[str, int] = {}
    for c in top: markets[c["market"]] = markets.get(c["market"], 0) + 1
    return {"available": bool(top), "top20": top, "spotlight": spotlight, "markets": markets, "min_us_sec_floor": 0, "as_of": as_of.isoformat(),
            "fx": facts["fx"], "tw_monthly": facts.get("tw_monthly") or {}}
