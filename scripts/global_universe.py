#!/usr/bin/env python3
"""Global equity discovery and 100x Serenity evaluation across all supported non-US markets.

Reads only local caches (identity_shards_latest.json, nonsec_fundamentals/latest.json,
nonus_revenue/latest.json, prices/latest.json FX rates, tw_monthly_feeds, universe_prices/bars).
Applies the exact same Serenity quality, solvency, dilution, liquidity, and r4 indicator rules
used for US SEC filers, converted to USD via ECB/T05 FX rates. Never uses price momentum,
AI models, or unapproved providers.
"""
from __future__ import annotations

import json
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

import bottleneck_top20_v3 as top20
import nonsec_fundamentals as nsf
import sec_universe_t11a as t11
import yahoo_timeseries as yts

SUFFIX_TO_MARKET: dict[str, str] = {
    "": "US",
    ".TW": "TW",
    ".TWO": "TW",
    ".T": "JP",
    ".KS": "KR",
    ".KQ": "KR",
    ".ST": "SE",
    ".DE": "DE",
    ".PA": "EU",
    ".AS": "EU",
    ".BR": "EU",
    ".MI": "EU",
    ".TO": "CA",
    ".L": "UK",
    ".HK": "HK",
}

MARKET_ZH: dict[str, str] = {
    "US": "美國",
    "TW": "台灣",
    "JP": "日本",
    "KR": "韓國",
    "SE": "瑞典",
    "DE": "德國",
    "EU": "歐洲",
    "CA": "加拿大",
    "UK": "英國",
    "HK": "香港",
}

VENUE_TO_SUFFIX: dict[str, str] = {
    "TWSE": ".TW",
    "TPEX": ".TWO",
    "TSE": ".T",
    "KRX": ".KS",
    "KOSPI": ".KS",
    "KOSDAQ": ".KQ",
    "EURONEXT PARIS": ".PA",
    "EURONEXT AMSTERDAM": ".AS",
    "EURONEXT BRUSSELS": ".BR",
    "BORSA ITALIANA": ".MI",
    "NASDAQ STOCKHOLM": ".ST",
    "FIRST NORTH": ".ST",
    "FIRST NORTH SWEDEN": ".ST",
    "LSE": ".L",
    "MAINMARKET": ".L",
    "AIM": ".L",
    "XETRA": ".DE",
    "TSX": ".TO",
    "HKEX": ".HK",
}

MARKET_TO_CCY: dict[str, str] = {
    "US": "USD",
    "TW": "TWD",
    "JP": "JPY",
    "KR": "KRW",
    "SE": "SEK",
    "DE": "EUR",
    "EU": "EUR",
    "CA": "CAD",
    "UK": "GBP",
    "HK": "HKD",
}

ADVERSARIAL_RISK_FLAGS = frozenset((
    "GROSS_MARGIN_CONTRACTING",
    "INVENTORY_OUTPACING_REVENUE",
    "RECEIVABLES_OUTPACING_REVENUE",
    "CASH_CONVERSION_WEAK",
    "EQUITY_CAPTURE_OVERHANG",
    "ATM_CAPACITY_UNKNOWN",
    "ATM_SALES_OVERHANG",
    "AUDITOR_CHANGE_8K_401",
    "IMPAIRMENT_8K_206",
))

POSITIVE_SIGNAL_FLAGS = frozenset((
    "OPERATING_LEVERAGE_CONFIRMED",
    "FCF_POSITIVE_CONFIRMED",
    "PREPAYMENT_RPO_CONFIRMED",
))


def market_code_of(symbol: str) -> str:
    up = str(symbol).strip().upper()
    if "." in up:
        return SUFFIX_TO_MARKET.get("." + up.rsplit(".", 1)[1], "GLOBAL")
    return "US"


def identity_to_yahoo_symbol(raw_symbol: str, venue: str, market: str) -> str | None:
    """Convert one identity_shards row into a canonical Yahoo/pool ticker, or None if unsupported."""
    sym = str(raw_symbol or "").strip().upper()
    if not sym:
        return None
    mkt = str(market or "").strip().upper()
    ven = str(venue or "").strip().upper()
    if mkt == "US":
        return sym if "." not in sym and " " not in sym else None
    if "." in sym:
        return sym if sym.endswith(yts.NON_SEC_SUFFIXES) else None
    suffix = VENUE_TO_SUFFIX.get(ven)
    if not suffix:
        return None
    clean = sym.replace(" ", "-")
    return f"{clean}{suffix}"


def load_global_identity_roster(identity_doc: Any) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    """Parse identity_shards_latest.json -> ({YAHOO_SYM: meta}, {market_code: common_stock_count})."""
    roster: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    if not isinstance(identity_doc, dict):
        return roster, counts
    shards = identity_doc.get("symbol_shards")
    if not isinstance(shards, dict):
        return roster, counts
    for shard in shards.values():
        rows = shard.get("rows") if isinstance(shard, dict) else None
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, list) or len(row) < 8:
                continue
            if str(row[6] or "").upper() != "COMMON_STOCK":
                continue
            yahoo_sym = identity_to_yahoo_symbol(str(row[0]), str(row[1]), str(row[2]))
            if not yahoo_sym:
                continue
            mkt = market_code_of(yahoo_sym)
            zh = row[9][0] if len(row) > 9 and isinstance(row[9], list) and row[9] and isinstance(row[9][0], str) else None
            name = zh or str(row[4] or row[5] or yahoo_sym).strip()
            if yahoo_sym not in roster:
                counts[mkt] = counts.get(mkt, 0) + 1
            roster[yahoo_sym] = {
                "symbol": yahoo_sym,
                "name": name[:40],
                "market": mkt,
                "venue": str(row[1]),
                "currency": str(row[7] or MARKET_TO_CCY.get(mkt, "USD")).upper(),
            }
    return roster, counts


def select_nonsec_batch(
    root: Path,
    *,
    cursor: int = 0,
    batch_size: int = 40,
    cfg: dict[str, Any] | None = None,
) -> tuple[list[str], int, int]:
    """Select priority + rotating global non-US targets for collect_nonsec_fundamentals.

    Priority: active pool non-US + waiting_global/waiting_tw -> top TW monthly growers ->
    static bottleneck/Serenity non-US -> rotating slice of ALL non-US common stocks in identity shards.
    """
    import active_pool

    runtime = Path(root)
    cand_cfg = (cfg or {}).get("candidates") or {}
    priority: list[str] = []
    seen: set[str] = set()

    def add(sym: str) -> None:
        up = str(sym or "").strip().upper()
        if up and up.endswith(yts.NON_SEC_SUFFIXES) and up not in seen:
            seen.add(up)
            priority.append(up)

    for sym in active_pool.global_symbols(runtime):
        add(sym)

    # Top Taiwan high-growth stocks from cached full-market TWSE/TPEx monthly feeds.
    tw_dir = runtime / "data" / "cache" / "tw_monthly_feeds"
    if tw_dir.is_dir():
        min_ytd = float(cand_cfg.get("tw_min_ytd_revenue_twd", 6_000_000_000.0))
        min_yoy = float(cand_cfg.get("tw_min_yoy_pct", 20.0))
        tw_top = int(cand_cfg.get("tw_top", 25))
        tw_hits: list[tuple[float, str]] = []
        for fname, suffix in (("twse.json", ".TW"), ("tpex.json", ".TWO")):
            try:
                rows = json.loads((tw_dir / fname).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            for r in rows if isinstance(rows, list) else ():
                try:
                    yoy = float(str(r["營業收入-去年同月增減(%)"]).replace(",", ""))
                    ytd_yoy = float(str(r["累計營業收入-前期比較增減(%)"]).replace(",", ""))
                    ytd_twd = float(str(r["累計營業收入-當月累計營收"]).replace(",", "")) * 1000.0
                    if all(math.isfinite(x) for x in (yoy, ytd_yoy, ytd_twd)) and ytd_twd >= min_ytd and yoy >= min_yoy and ytd_yoy >= min_yoy:
                        tw_hits.append((yoy, str(r["公司代號"]).strip() + suffix))
                except (KeyError, TypeError, ValueError):
                    continue
        for _, sym in sorted(tw_hits, key=lambda item: (-item[0], item[1]))[:tw_top]:
            add(sym)

    # Static bottleneck layers & Serenity ticker map non-US anchors.
    for rel in ("config/bottleneck-layers-v3.json", "config/serenity-ticker-map-v1.json"):
        try:
            doc = json.loads((runtime / rel).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for lay in doc.get("layers") or ():
            for cap in lay.get("capturers") or ():
                add(str(cap.get("symbol") or ""))
        for item in (doc.get("cashtags") or {}).values() if isinstance(doc.get("cashtags"), dict) else ():
            if isinstance(item, dict):
                add(str(item.get("symbol") or ""))

    # Rotating slice across ALL non-US common stocks in identity_shards_latest.json.
    universe_nonus: list[str] = []
    try:
        id_doc = json.loads((runtime / "data" / "cache" / "identity_shards_latest.json").read_text(encoding="utf-8"))
        roster, _ = load_global_identity_roster(id_doc)
        universe_nonus = sorted(s for s, m in roster.items() if m["market"] != "US" and s.endswith(yts.NON_SEC_SUFFIXES))
    except (OSError, ValueError):
        universe_nonus = []

    total = len(universe_nonus)
    next_cursor = 0
    if total > 0 and batch_size > 0:
        start = cursor % total
        taken = 0
        idx = start
        steps = 0
        while taken < batch_size and steps < total:
            sym = universe_nonus[idx]
            idx = (idx + 1) % total
            steps += 1
            if sym not in seen:
                add(sym)
                taken += 1
        next_cursor = idx
    return priority, next_cursor, total


def _pos_finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def _fx_for_ccy(raw_ccy: Any, fx_rates: dict[str, float]) -> float | None:
    """Resolve USD-per-unit FX rate, converting UK LSE pence (GBp/GBX) as 0.01 GBP."""
    s = str(raw_ccy or "").strip()
    if not s:
        return None
    if s in ("GBp", "GBX", "GBx"):
        gbp = fx_rates.get("GBP")
        return float(gbp) * 0.01 if _pos_finite(gbp) else None
    up = s.upper()
    if up == "USD":
        return 1.0
    rate = fx_rates.get(up)
    return float(rate) if _pos_finite(rate) else None


def _tw_ym_pit_ok(ym: Any, day: date) -> bool:
    """True when Taiwan monthly-revenue period `ym` (ROC YYYMM, AD YYYY-MM, or YYYYMM) ended before `day`'s month."""
    s = str(ym or "").strip()
    if not s:
        return True
    try:
        if "-" in s:
            y_s, m_s = s.split("-", 1)
            yr, mo = int(y_s), int(m_s)
        elif len(s) == 6 and s.isdigit():
            yr, mo = int(s[:4]), int(s[4:6])
        elif len(s) in (4, 5) and s.isdigit():
            yr, mo = int(s[:-2]) + 1911, int(s[-2:])
        else:
            return True
        if not 1 <= mo <= 12:
            return True
        return (yr, mo) < (day.year, day.month)
    except ValueError:
        return True


def _pit_rows(series: dict[str, Any], key: str, asof: str) -> list[tuple[str, float]]:
    return [(d, v) for d, v in nsf._rows(series, key) if d <= asof]


def _quarter_gap_ok(ends: list[str]) -> bool:
    if len(ends) < 2:
        return False
    return all(75 <= (date.fromisoformat(b) - date.fromisoformat(a)).days <= 115 for a, b in zip(ends, ends[1:]))


def _year_ago_val(rows: list[tuple[str, float]], end: str) -> float | None:
    end_dt = date.fromisoformat(end)
    hits = [v for d, v in rows if 330 <= (end_dt - date.fromisoformat(d)).days <= 400 and v > 0]
    return hits[-1] if hits else None


def _ttm_at(rows: list[tuple[str, float]], ends: list[str]) -> float | None:
    by_day = dict(rows)
    if len(ends) != 4 or any(e not in by_day for e in ends):
        return None
    return sum(by_day[e] for e in ends)


def build_serenity_audit(
    cand: dict[str, Any],
    metrics: dict[str, Any] | None,
    flags: list[str],
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """Deterministic Serenity 100x audit structure (Stages A-H). Denylist-clean, zero AI."""
    flag_set = set(flags)
    gm_chg = (metrics or {}).get("gross_margin_change")
    gm = (metrics or {}).get("gross_margin")
    op_signals = [f for f in flags if f in POSITIVE_SIGNAL_FLAGS]
    if gm_chg is not None and gm_chg >= 0.02 and "GROSS_MARGIN_EXPANDING" not in op_signals:
        op_signals.append("GROSS_MARGIN_EXPANDING")
    risk_flags = [f for f in flags if f in ADVERSARIAL_RISK_FLAGS or f in ("REVENUE_STEP_CHANGE", "ACQUISITION_UNQUANTIFIED")]

    verified_layer = cand.get("layer_evidence") == "VERIFIED_BOTTLENECK_LAYER"
    if verified_layer and (
        "GROSS_MARGIN_EXPANDING" in op_signals
        or "OPERATING_LEVERAGE_CONFIRMED" in op_signals
        or "PREPAYMENT_RPO_CONFIRMED" in op_signals
    ):
        thesis_type = "BOTTLENECK_THESIS"
    elif verified_layer or ("OPERATING_LEVERAGE_CONFIRMED" in op_signals and gm is not None and gm >= 0.40 and (gm_chg or 0.0) >= 0):
        thesis_type = "HYBRID"
    else:
        thesis_type = "EXPANSION_THESIS"

    falsifiers = [
        "連續兩季營收年增低於 20%",
        "毛利率年減達 10 個百分點以上或毛利轉負",
        "股數年增達 20% 以上、ATM 達市值 50% 或出現有毒融資條款",
    ]
    if "INVENTORY_OUTPACING_REVENUE" in flag_set:
        falsifiers.append("庫存增速持續超前營收增速（瓶頸緩解或通路堆積）")
    if "RECEIVABLES_OUTPACING_REVENUE" in flag_set:
        falsifiers.append("應收帳款增速持續大幅超前營收")
    if "CASH_CONVERSION_WEAK" in flag_set:
        falsifiers.append("營業利益為正但營業現金流持續為負")
    if "EQUITY_CAPTURE_OVERHANG" in flag_set or "ATM_SALES_OVERHANG" in flag_set:
        falsifiers.append("股權稀釋或 ATM 銷售比例擴大壓抑每股獲利")
    if "AUDITOR_CHANGE_8K_401" in flag_set:
        falsifiers.append("更換簽證會計師後續申報異常")
    return {
        "standard": "serenity-100x-v1",
        "thesis_type": thesis_type,
        "phase": cand.get("phase"),
        "equity_capture": cand.get("equity_capture", "NONE"),
        "rules_basis": cand.get("basis", "PARTIAL"),
        "gates_passed": bool(cand.get("eligible")),
        "operating_signals": op_signals,
        "risk_flags": risk_flags,
        "falsifiers": falsifiers,
    }


def _global_why_zh(market: str, currency: str, m: dict[str, Any], score: float, flags: list[str]) -> str:
    parts = [f"{MARKET_ZH.get(market, market)}（{currency}）"]
    if m.get("revenue_yoy") is not None:
        parts.append(f"營收年增 {m['revenue_yoy'] * 100:+.0f}%")
    if m.get("revenue_acceleration") is not None:
        parts.append(f"增速較前期 {m['revenue_acceleration'] * 100:+.0f} 個百分點")
    if m.get("gross_margin_change") is not None:
        parts.append(f"毛利率變動 {m['gross_margin_change'] * 100:+.1f} 個百分點")
    flag_set = set(flags)
    if "OPERATING_LEVERAGE_CONFIRMED" in flag_set:
        parts.append("營業槓桿擴張")
    if "FCF_POSITIVE_CONFIRMED" in flag_set:
        parts.append("自由現金流為正")
    if "EQUITY_CAPTURE_OVERHANG" in flag_set:
        parts.append("稀釋潛在壓抑")
    if "GROSS_MARGIN_CONTRACTING" in flag_set:
        parts.append("毛利率收斂須觀察")
    if "INVENTORY_OUTPACING_REVENUE" in flag_set:
        parts.append("庫存增速高於營收須觀察")
    if "CASH_CONVERSION_WEAK" in flag_set:
        parts.append("現金轉換待驗證")
    return "；".join(parts) + f"（全球 Serenity 同標準 r4 指標值 {score:.1f}）"


def evaluate_global_symbol(
    symbol: str,
    series: dict[str, Any] | None,
    day: date,
    inp: Any,
    *,
    tw_row: dict[str, Any] | None = None,
    nonus_basis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate one non-US global stock on `day` under the exact 100x Serenity standards."""
    import dynamic_pool as dp

    cfg = inp.cfg
    q_cfg = cfg["quality"]
    g_cfg = cfg["gates"]
    asof = day.isoformat()
    cut = int(day.strftime("%Y%m%d"))
    sym = str(symbol).upper()
    market = market_code_of(sym)
    g_id = getattr(inp, "global_identity", None)
    roster_meta = (g_id if isinstance(g_id, dict) else {}).get(sym) or {}
    sl = getattr(inp, "static_layers", None)
    static_layers = sl if isinstance(sl, dict) else {}
    layer_info = static_layers.get(sym)
    layer = layer_info[0] if layer_info else None
    layer_ev = "VERIFIED_BOTTLENECK_LAYER" if layer else "SIC_PROXY_CANDIDATE"
    fn = getattr(inp, "fallback_names", None)
    fb = fn if isinstance(fn, dict) else {}
    name = (
        (tw_row or {}).get("name")
        or roster_meta.get("name")
        or fb.get(sym)
        or ""
    )
    industry = (
        layer_info[1]
        if layer_info
        else ((tw_row or {}).get("sector") or f"{MARKET_ZH.get(market, market)}市場標的")
    )
    ph = getattr(inp, "phases", None)
    phases = ph if isinstance(ph, dict) else {}
    phase = phases.get(sym)
    basis_ccy = None
    if isinstance(nonus_basis, dict):
        basis_ccy = nonus_basis.get("currency")
        if not basis_ccy:
            ops = nonus_basis.get("operands")
            if isinstance(ops, list) and ops and isinstance(ops[0], list) and ops[0] and isinstance(ops[0][0], dict):
                basis_ccy = ops[0][0].get("unit")
    series_ccy = nsf.currency(series) if series else None
    report_ccy = series_ccy or basis_ccy or roster_meta.get("currency") or MARKET_TO_CCY.get(market, "USD")
    fx_raw = getattr(inp, "fx_rates", None)
    fx_rates = fx_raw if isinstance(fx_raw, dict) else {"USD": 1.0}
    report_fx = _fx_for_ccy(report_ccy, fx_rates)

    price_ccys = getattr(inp, "price_currencies", None)
    raw_quote_ccy = price_ccys.get(sym) if isinstance(price_ccys, dict) else None
    if not raw_quote_ccy:
        roster_raw_ccy = str(roster_meta.get("currency") or "").strip()
        if market == "UK" and roster_raw_ccy.upper() not in ("USD", "EUR"):
            raw_quote_ccy = "GBX"
        else:
            raw_quote_ccy = MARKET_TO_CCY.get(market, str(report_ccy))
    quote_fx = _fx_for_ccy(raw_quote_ccy, fx_rates)

    base: dict[str, Any] = {
        "symbol": sym,
        "cik": None,
        "name": str(name).strip(),
        "market": market,
        "currency": str(report_ccy).upper(),
        "quote_currency": str(raw_quote_ccy),
        "fx_usd_per_unit": report_fx,
        "sic": None,
        "sic_group": None,
        "layer": layer,
        "layer_evidence": layer_ev,
        "industry": industry,
        "score": 0.0,
        "basis": "NO_REVENUE_BASIS",
        "eligible": False,
        "exit_reason": None,
        "flags": [],
        "equity_capture": "NONE",
        "phase": phase,
        "yoy": None,
        "quarter": None,
        "ready": True,
        "wait_reason": None,
        "why_zh": "",
        "lead": sym in (getattr(inp, "leads", None) if isinstance(getattr(inp, "leads", None), (set, frozenset, list, tuple)) else ()),
    }

    if report_fx is None:
        base["exit_reason"] = "NO_FX_RATE"
        return base

    # Build PIT quarterly revenue series (Yahoo timeseries merged with T04a nonus_revenue quarters only if same currency).
    rev_map: dict[str, float] = {}
    if series:
        for d, v in _pit_rows(series, "quarterlyTotalRevenue", asof):
            if v > 0:
                rev_map[d] = v
    same_basis_ccy = not series_ccy or not basis_ccy or str(basis_ccy).upper() == str(series_ccy).upper()
    if isinstance(nonus_basis, dict) and same_basis_ccy:
        for rq in nonus_basis.get("revenue_quarters") or ():
            end_s = str(rq.get("end") or "")
            val = rq.get("revenue")
            try:
                date.fromisoformat(end_s)
            except ValueError:
                continue
            if end_s <= asof and _pos_finite(val) and end_s not in rev_map:
                rev_map[end_s] = float(val)
    rev_q = sorted(rev_map.items())
    if len(rev_q) < 4:
        base["exit_reason"] = "INSUFFICIENT_QUARTER_HISTORY"
        base["ready"] = False
        base["wait_reason"] = "COLD_START_NO_GLOBAL_HISTORY"
        return base

    last4_ends = [d for d, _ in rev_q[-4:]]
    if not _quarter_gap_ok(last4_ends):
        base["exit_reason"] = "PERIOD_LENGTH_MISMATCH"
        return base
    end = last4_ends[-1]
    rev_ttm = sum(v for _, v in rev_q[-4:])
    rev_ttm_usd = rev_ttm * report_fx
    stale = (day - date.fromisoformat(end)).days > t11.FRESH_QUARTER_DAYS

    # Revenue YoY & 2-quarter confirmation.
    cur_rev = rev_q[-1][1]
    ago_rev = _year_ago_val(rev_q, end)
    yoy = (cur_rev / ago_rev - 1.0) if (ago_rev and ago_rev > 0) else None
    prev_end = rev_q[-2][0]
    prev_ago_rev = _year_ago_val(rev_q, prev_end)
    yoy_prev = (rev_q[-2][1] / prev_ago_rev - 1.0) if (prev_ago_rev and prev_ago_rev > 0) else None

    flags: list[str] = []
    # Official TWSE/TPEx monthly feed corroboration when Yahoo only holds 4-5 quarters for a Taiwan listing.
    tw_confirmed = False
    if market == "TW" and tw_row and _tw_ym_pit_ok(tw_row.get("ym"), day):
        tw_m_yoy = float(tw_row["yoy"]) / 100.0
        tw_ytd_yoy = float(tw_row["ytd_yoy"]) / 100.0
        if yoy is None and tw_m_yoy >= q_cfg["yoy_confirm_min"] and tw_ytd_yoy >= q_cfg["yoy_confirm_min"]:
            yoy = tw_m_yoy
            yoy_prev = tw_ytd_yoy
            tw_confirmed = True
            flags.append("TW_OFFICIAL_MONTHLY_CONFIRM")
        elif yoy is not None and yoy_prev is None and yoy >= q_cfg["yoy_confirm_min"] and tw_ytd_yoy >= q_cfg["yoy_confirm_min"]:
            yoy_prev = tw_ytd_yoy
            tw_confirmed = True
            flags.append("TW_OFFICIAL_MONTHLY_CONFIRM")

    # Gross profit & gross margin YoY change.
    gp_q = _pit_rows(series, "quarterlyGrossProfit", asof) if series else []
    gp_ttm = _ttm_at(gp_q, last4_ends)
    gm = (gp_ttm / rev_ttm) if (gp_ttm is not None and rev_ttm > 0) else None
    gp_cur = dict(gp_q).get(end)
    gp_ago = _year_ago_val(gp_q, end)
    gm_chg = (gp_cur / cur_rev - gp_ago / ago_rev) if (gp_cur is not None and gp_ago is not None and cur_rev > 0 and ago_rev and ago_rev > 0) else None

    # Operating income, CFO, CapEx, FCF, Cash, AR, Inventory, Shares dilution.
    oi_q = _pit_rows(series, "quarterlyOperatingIncome", asof) if series else []
    oi_ttm = _ttm_at(oi_q, last4_ends)
    cfo_q = _pit_rows(series, "quarterlyOperatingCashFlow", asof) if series else []
    cfo_ttm = _ttm_at(cfo_q, last4_ends)
    fcf_q = _pit_rows(series, "quarterlyFreeCashFlow", asof) if series else []
    fcf_ttm = _ttm_at(fcf_q, last4_ends)
    if fcf_ttm is None and cfo_ttm is not None and series:
        capex_q = _pit_rows(series, "quarterlyCapitalExpenditure", asof)
        capex_ttm = _ttm_at(capex_q, last4_ends)
        if capex_ttm is not None:
            fcf_ttm = cfo_ttm - abs(capex_ttm)

    cash_rows = _pit_rows(series, "quarterlyCashAndCashEquivalents", asof) if series else []
    if not cash_rows and series:
        cash_rows = _pit_rows(series, "annualCashAndCashEquivalents", asof)
    cash_val = cash_rows[-1][1] if cash_rows else None

    sh_rows = _pit_rows(series, "quarterlyOrdinarySharesNumber", asof) if series else []
    if len(sh_rows) < 2 and series:
        sh_rows = _pit_rows(series, "annualOrdinarySharesNumber", asof)
    shares_yoy = None
    if sh_rows:
        sh_cur_d, sh_cur_v = sh_rows[-1]
        sh_ago = _year_ago_val(sh_rows, sh_cur_d)
        if sh_ago and sh_ago > 0 and sh_cur_v > 0:
            shares_yoy = sh_cur_v / sh_ago - 1.0

    ar_rows = _pit_rows(series, "quarterlyAccountsReceivable", asof) if series else []
    ar_yoy = None
    if ar_rows:
        ar_d, ar_v = ar_rows[-1]
        ar_ago = _year_ago_val(ar_rows, ar_d)
        if ar_ago and ar_ago > 0 and ar_v > 0:
            ar_yoy = ar_v / ar_ago - 1.0

    inv_rows = _pit_rows(series, "quarterlyInventory", asof) if series else []
    inv_yoy = None
    if inv_rows:
        inv_d, inv_v = inv_rows[-1]
        inv_ago = _year_ago_val(inv_rows, inv_d)
        if inv_ago and inv_ago > 0 and inv_v > 0:
            inv_yoy = inv_v / inv_ago - 1.0

    # Same r4 indicator computation (no price momentum, missing rules stay UNKNOWN).
    rev_accel = None if (yoy is None or yoy_prev is None) else (yoy - yoy_prev)
    cs = top20.capture_score({"revenue_yoy": yoy, "revenue_yoy_prev": yoy_prev, "gross_margin_change": gm_chg, "rpo_yoy": None})[0] if yoy is not None else 0.0
    metrics: dict[str, Any] = {
        "asof": asof,
        "quarter_end": end,
        "revenue_yoy": yoy,
        "revenue_yoy_prev": yoy_prev,
        "revenue_acceleration": rev_accel,
        "gross_margin": gm,
        "gross_margin_change": gm_chg,
        "rpo_yoy": None,
        "shares_yoy": shares_yoy,
        "offerings_12m": None,
        "late_notices_12m": None,
        "capture_score": round(cs, 4),
        "revenue_ttm": rev_ttm,
        "revenue_ttm_usd": rev_ttm_usd,
        "stale": stale,
    }
    score, basis, _ = t11.score(metrics) if yoy is not None else (0.0, "NO_REVENUE_BASIS", {})

    # Quality & solvency gates (100% parity with pool_quality.check).
    quality: str | None = None
    if rev_ttm_usd < q_cfg["revenue_ttm_min_usd"]:
        quality = "REVENUE_TTM_BELOW_MIN"
    elif yoy is None or yoy_prev is None or yoy < q_cfg["yoy_confirm_min"] or yoy_prev < q_cfg["yoy_confirm_min"]:
        quality = "YOY_NOT_CONFIRMED_2Q"
    elif gp_ttm is not None and gp_ttm > q_cfg["gross_profit_to_revenue_max"] * rev_ttm:
        quality = "REVENUE_CONCEPT_PARTIAL"
    elif gp_ttm is not None and gp_ttm * report_fx <= float(q_cfg.get("gross_profit_min_usd", 0.0)):
        quality = "GROSS_PROFIT_NONPOSITIVE"
    elif gm_chg is not None and gm_chg <= float(q_cfg.get("gross_margin_collapse_max", -0.10)):
        quality = "SEVERE_MARGIN_COLLAPSE"
    elif oi_ttm is not None and oi_ttm < 0 and cfo_ttm is not None and cfo_ttm < 0 and cash_val is not None and cash_val >= 0:
        if 4.0 * cash_val / abs(cfo_ttm) < float(q_cfg.get("funding_runway_min_quarters", 4.0)):
            quality = "FUNDING_RUNWAY_CRITICAL"

    # Quality & adversarial flags.
    last5_rev = rev_q[-5:]
    if any(a[1] > 0 and b[1] / a[1] - 1.0 >= q_cfg["step_change_qoq"] for a, b in zip(last5_rev, last5_rev[1:])):
        flags.append("REVENUE_STEP_CHANGE")
    if gm_chg is not None and gm_chg <= float(q_cfg.get("gross_margin_contract_flag", -0.03)):
        flags.append("GROSS_MARGIN_CONTRACTING")
    if oi_ttm is not None and oi_ttm > 0 and rev_ttm > 0 and (yoy or 0.0) >= 0.20:
        if len(rev_q) >= 8:
            prior4_ends = [d for d, _ in rev_q[-8:-4]]
            if _quarter_gap_ok(prior4_ends):
                prior_rev = sum(v for _, v in rev_q[-8:-4])
                prior_oi = _ttm_at(oi_q, prior4_ends)
                if prior_rev > 0 and prior_oi is not None and (prior_oi <= 0 or (oi_ttm / rev_ttm - prior_oi / prior_rev) >= 0.01):
                    flags.append("OPERATING_LEVERAGE_CONFIRMED")
        if cfo_ttm is not None and cfo_ttm < 0:
            flags.append("CASH_CONVERSION_WEAK")
    if fcf_ttm is not None and fcf_ttm > 0:
        flags.append("FCF_POSITIVE_CONFIRMED")
    if yoy is not None and ar_yoy is not None and ar_yoy > yoy + float(q_cfg.get("receivables_outpacing_gap", 0.25)):
        flags.append("RECEIVABLES_OUTPACING_REVENUE")
    if yoy is not None and inv_yoy is not None and inv_yoy > yoy + float(q_cfg.get("inventory_outpacing_gap", 0.25)):
        flags.append("INVENTORY_OUTPACING_REVENUE")

    eq_sev, eq_flags = dp.equity_capture_severity(metrics, None, False, inp.limits, cfg)
    flags.extend(eq_flags)
    if basis != "FULL":
        flags.append("PARTIAL_BASIS")

    bars = inp.bars(sym) if hasattr(inp, "bars") else []
    liq = dp.liquidity(bars, day, cfg, fx_rate=quote_fx)
    pending = inp.pending_for(day) if callable(getattr(inp, "pending_for", None)) else getattr(inp, "pending", {})
    reason = dp.gate_reason(metrics, sym in pending, phase, liq, None, inp.limits, cfg, quality, eq_severity=eq_sev)

    base.update(
        score=score,
        basis=basis,
        yoy=yoy,
        quarter=end,
        flags=flags,
        equity_capture=eq_sev,
        liquidity=liq,
        eligible=reason is None,
        exit_reason=reason,
        why_zh=_global_why_zh(market, str(report_ccy).upper(), metrics, score, flags) if yoy is not None else "",
    )
    if sum(1 for b in bars if b[0] <= cut) < cfg["cold_start"]["min_bars"]:
        base.update(ready=False, wait_reason="COLD_START_NO_BARS")
    elif cfg["cold_start"].get("require_name") and not base["name"]:
        base.update(ready=False, wait_reason="COLD_START_NO_NAME")
    elif not tw_confirmed and reason == "YOY_NOT_CONFIRMED_2Q" and len(rev_q) < 6:
        base.update(ready=False, wait_reason="COLD_START_NO_GLOBAL_HISTORY")
    base["serenity_audit"] = build_serenity_audit(base, metrics, flags, cfg)
    return base


def evaluate_global(
    inp: Any,
    days: list[date],
    pinned_symbols: Iterable[str] = (),
) -> dict[date, dict[str, dict[str, Any]]]:
    """{day: {SYMBOL: candidate}} for non-US global stocks; pins active members/anchors and pre-ranks remaining by PIT revenue YoY before capping."""
    cfg = inp.cfg
    if not (cfg.get("candidates") or {}).get("global_enabled", True):
        return {d: {} for d in days}
    ns_raw = getattr(inp, "nonsec_symbols", None)
    nonsec_syms = ns_raw if isinstance(ns_raw, dict) else {}
    nb_raw = getattr(inp, "nonus_bases_full", None)
    nonus_bases = nb_raw if isinstance(nb_raw, dict) else {}
    tw_raw = getattr(inp, "tw_rows", None)
    tw_by_sym = {str(r["symbol"]).upper(): r for r in (tw_raw if isinstance(tw_raw, list) else []) if isinstance(r, dict) and r.get("symbol")}
    cap = int((cfg.get("candidates") or {}).get("global_prefilter_top", 300))

    all_syms = (
        {str(s).upper() for s in nonsec_syms if market_code_of(s) != "US"}
        | {str(s).upper() for s in nonus_bases if market_code_of(s) != "US"}
    )
    sl_raw = getattr(inp, "static_layers", None)
    ld_raw = getattr(inp, "leads", None)
    act_raw = getattr(inp, "active_nonus", None)
    pinned = all_syms & (
        {str(s).upper() for s in (sl_raw if isinstance(sl_raw, dict) else ()) if market_code_of(s) != "US"}
        | {str(s).upper() for s in (ld_raw if isinstance(ld_raw, (set, frozenset, list, tuple)) else ()) if market_code_of(s) != "US"}
        | {str(s).upper() for s in nonus_bases if market_code_of(s) != "US"}
        | set(tw_by_sym)
        | {str(s).upper() for s in pinned_symbols if market_code_of(s) != "US"}
        | {str(s).upper() for s in (act_raw if isinstance(act_raw, (set, frozenset, list, tuple)) else ()) if market_code_of(s) != "US"}
    )

    max_asof = max(days).isoformat() if days else "9999-12-31"

    def _prefilter_key(sym: str) -> tuple[int, float, str]:
        rows = _pit_rows(nonsec_syms.get(sym) or {}, "quarterlyTotalRevenue", max_asof)
        if len(rows) >= 5:
            cur_end, cur_v = rows[-1]
            ago_v = _year_ago_val(rows, cur_end)
            if cur_v > 0 and ago_v and ago_v > 0:
                return (0, -(cur_v / ago_v - 1.0), sym)
        return (1, 0.0, sym)

    rest_budget = max(0, cap - len(pinned))
    rest_pick = sorted(all_syms - pinned, key=_prefilter_key)[:rest_budget]
    targets = sorted(pinned | set(rest_pick))

    out: dict[date, dict[str, dict[str, Any]]] = {d: {} for d in days}
    for d in days:
        for sym in targets:
            out[d][sym] = evaluate_global_symbol(
                sym,
                nonsec_syms.get(sym),
                d,
                inp,
                tw_row=tw_by_sym.get(sym),
                nonus_basis=nonus_bases.get(sym),
            )
    return out
