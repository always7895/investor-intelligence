"""Prospective, *unvalidated* decision-rule screen — NOT a live score component."""
from __future__ import annotations
import math
from datetime import date
from typing import Any
from urllib.parse import urlsplit
import core_primitives as cp

RULESET_VERSION, RULES_KEPT = "r3-research-only-v1", 0
RULES = (
    ("R01_REV_GROWTH_20", "營收年增至少20%", "fundamentals", "revenue_yoy", 0.20, ">="),
    ("R02_REV_ACCEL_10PP", "營收年增加速至少10個百分點", "fundamentals", "revenue_acceleration", 0.10, ">="),
    ("R03_GM_EXPAND_2PP", "毛利率年增至少2個百分點", "fundamentals", "gross_margin_change", 0.02, ">="),
    ("R04_RPO_GROWTH_20", "剩餘履約義務年增至少20%", "fundamentals", "rpo_yoy", 0.20, ">="),
    ("R05_DILUTION_BELOW_5", "同季可比股數年增不超過5%", "fundamentals", "shares_yoy", 0.05, "<="),
    ("R06_REL_MOMENTUM_6M", "近6個月報酬高於QQQ", "market", "relative_qqq_6m", 0.0, ">"),
    ("R07_PRICE_2Y_POSITIVE", "近2年調整後價格報酬為正", "market", "cagr_2y", 0.0, ">"),
    ("R08_REL_MOMENTUM_SOXX_6M", "近6個月報酬高於SOXX", "market", "relative_soxx_6m", 0.0, ">"),
    ("R09_MAX_DRAWDOWN_12M", "近1年最大回撤不超過35%", "market", "max_drawdown_12m", -0.35, ">="),
    ("R10_ATM_MATERIAL_DILUTION", "已查證有效ATM及重大稀釋條款", "documents", "active_atm", 0.0, ">"),
    ("R13_INDEPENDENT_13F_POSITION_CHANGE", "已查證獨立機構13F持股變化", "documents", "independent_13f", 0.0, ">"),
)
MAX_FILING_AGE_DAYS, MAX_PERIOD_AGE_DAYS, MAX_QUOTE_AGE_DAYS = 180, 240, 7
_day, _finite = cp.parse_iso_day, cp.finite_float
_hash = lambda v: cp.sha256_hex(cp.canon_bytes(v, ensure_ascii=True, allow_nan=False))

def _source_url(value: Any, family: str) -> str | None:
    if not isinstance(value, str) or len(value) > 2048: return None
    try: p = urlsplit(value)
    except ValueError: return None
    doms = {"www.sec.gov", "data.sec.gov"} if family == "fundamentals" else {"finance.yahoo.com", "query1.finance.yahoo.com", "query2.finance.yahoo.com"}
    return value if p.scheme == "https" and p.hostname in doms and not p.username and not p.password and p.port in (None, 443) and not p.fragment and not p.query else None

def _feature(data: dict[str, Any], field: str) -> float | None:
    if field != "revenue_acceleration": return _finite(data.get(field))
    a, b = _finite(data.get("revenue_yoy")), _finite(data.get("revenue_yoy_prev"))
    return _finite(a - b) if a is not None and b is not None else None

def _observation(data: dict[str, Any], family: str, field: str, cutoff: date) -> dict[str, Any]:
    filed = _day(data.get("rpo_filed") if field == "rpo_yoy" else data.get("filed"))
    period = _day(data.get("rpo_end") if field == "rpo_yoy" else data.get("quarter_end"))
    quoted, url, reason, freshness = _day(data.get("asof")), _source_url(data.get("source_url"), family), None, "UNKNOWN"
    if family == "fundamentals":
        if data.get("source") != "SEC EDGAR XBRL companyfacts" or url is None: reason = "缺少可核對的公開原始財報來源，暫不判斷"
        elif filed is None or period is None: reason = "財報申報日或資料期間不明，暫不判斷"
        elif period > filed or filed > cutoff: reason = "財報日期不一致或尚未公開，暫不判斷"
        elif (cutoff - filed).days > MAX_FILING_AGE_DAYS or (cutoff - period).days > MAX_PERIOD_AGE_DAYS: freshness, reason = "STALE", "財報已逾研究資料時效，暫不判斷"
        else: freshness = "FRESH"
        if reason is None and field == "rpo_yoy":
            prior, p_filed = _day(data.get("rpo_prior_end")), _day(data.get("rpo_prior_filed"))
            if prior is None or p_filed is None or not 345 <= (period - prior).days <= 385 or not prior <= p_filed <= cutoff:
                reason = "缺少同期間可比且已公開的前期剩餘履約義務，暫不判斷"
        if reason is None and field == "shares_yoy" and data.get("shares_basis") not in {"DILUTED_WEIGHTED_AVERAGE", "OUTSTANDING"}:
            reason = "股數口徑或同季可比基礎不明，暫不判斷"
    else:
        if data.get("source") not in {"Yahoo Finance adjusted daily close (unofficial)", "Yahoo Finance chart (unofficial)"} or url is None:
            reason = "缺少可核對的調整後價格來源，暫不判斷"
        elif quoted is None: reason = "價格觀測日期不明，暫不判斷"
        elif quoted > cutoff: reason = "價格觀測日期在未來，暫不判斷"
        elif (cutoff - quoted).days > MAX_QUOTE_AGE_DAYS: freshness, reason = "STALE", "價格已逾研究資料時效，暫不判斷"
        else: freshness = "FRESH"
        if isinstance(reasons := data.get("return_reasons"), dict) and reasons.get("ret_6m" if field.startswith("relative_") else field):
            reason = "價格期間跨越尚未完整調整的公司行動，暫不判斷"
    return {"filed_at": filed.isoformat() if family == "fundamentals" and filed else None, "period_end": period.isoformat() if family == "fundamentals" and period else None,
            "quote_asof": quoted.isoformat() if family == "market" and quoted else None, "source_url": url, "freshness": freshness, "reason": reason}

def evaluate(fund: dict[str, Any] | None, market: dict[str, Any] | None, *, cutoff: date, symbol: str = "") -> dict[str, Any]:
    if type(cutoff) is not date: raise ValueError("SCREENER_CUTOFF_INVALID")
    fund, market, rows = fund if isinstance(fund, dict) else {}, market if isinstance(market, dict) else {}, []
    for rule_id, label_zh, family, field, threshold, direction in RULES:
        data = fund if family == "fundamentals" else market
        if family == "documents":
            r_msg = "缺少已查證的ATM原始條款、有效狀態與規模，暫不判斷" if field == "active_atm" else "缺少獨立機構逐季13F明細與證券身分核對，暫不判斷"
            obs, value, operands = {"filed_at": None, "period_end": None, "quote_asof": None, "source_url": None, "freshness": "UNKNOWN", "reason": r_msg}, None, {}
        else:
            obs, value = _observation(data, family, field, cutoff), _feature(data, field)
            operands = {n: _finite(data.get(n)) for n in (("revenue_yoy", "revenue_yoy_prev") if field == "revenue_acceleration" else (field,))}
            if field == "rpo_yoy": operands.update({n: (_day(data.get(n)).isoformat() if _day(data.get(n)) else None) for n in ("rpo_prior_end", "rpo_prior_filed")})
            if field == "shares_yoy": operands["shares_basis"] = data.get("shares_basis") if data.get("shares_basis") in {"DILUTED_WEIGHTED_AVERAGE", "OUTSTANDING"} else None
            if field.startswith("relative_"):
                name = "QQQ" if field == "relative_qqq_6m" else "SOXX"
                bm = market["benchmarks"].get(name) if isinstance(market.get("benchmarks"), dict) else None
                bm = bm if isinstance(bm, dict) else {}
                chk, stk, idx = _observation(bm, "market", "ret_6m", cutoff), _finite(market.get("ret_6m")), _finite(bm.get("ret_6m"))
                aligned = market.get("ret_6m_start") is not None and _day(market.get("ret_6m_start")) is not None and market.get("ret_6m_start") == bm.get("ret_6m_start") and chk["quote_asof"] == obs["quote_asof"]
                value = _finite(stk - idx) if stk is not None and idx is not None else None
                operands = {"ret_6m": stk, "benchmark_ret_6m": idx, "benchmark": name, "window_start": market.get("ret_6m_start") if aligned else None,
                            "benchmark_observation": {k: v for k, v in chk.items() if k not in {"freshness", "reason"}}}
                if chk["reason"] is not None or not aligned: obs["reason"] = "缺少同日期、同期間的調整後基準報酬，暫不判斷"
            if field == "max_drawdown_12m":
                dd_start = _day(market.get("drawdown_start"))
                if dd_start is None or not obs["quote_asof"]: obs["reason"] = "缺少完整近1年調整後價格回撤期間，暫不判斷"
                elif not 360 <= (_day(obs["quote_asof"]) - dd_start).days <= 370: obs["reason"] = "回撤價格期間不足1年，暫不判斷"
                elif value is not None and not -1.0 <= value <= 0.0: obs["reason"] = "回撤數值口徑不明，暫不判斷"
                operands["drawdown_start"] = dd_start.isoformat() if dd_start else None
        reason = obs.pop("reason") or ("缺少有限且可比的研究數值，暫不判斷" if value is None else None)
        if reason is not None: status, value = "UNKNOWN", None
        else:
            if math.isclose(value, threshold, rel_tol=0.0, abs_tol=1e-12): value = threshold
            passed = value > threshold if direction == ">" else value <= threshold if direction == "<=" else value >= threshold
            status, reason = ("PASS" if passed else "FAIL"), ("研究條件暫時符合；未經前瞻驗證" if passed else "研究條件暫時不符；未經前瞻驗證")
        ev = {"rule_id": rule_id, "ruleset": RULESET_VERSION, "symbol": symbol, "observation": {k: v for k, v in obs.items() if k != "freshness"}, "operands": operands}
        rows.append({"rule_id": rule_id, "label_zh": label_zh, "status": status, "value": round(value, 6) if value is not None else None,
                     "reason_zh": reason, **obs, "complete": status != "UNKNOWN", "provenance_hash": _hash(ev)})
    return {"state": "UNVERIFIED", "ruleset": RULESET_VERSION, "rules_kept": RULES_KEPT, "asof": cutoff.isoformat(), "rules": rows,
            "input_sha256": _hash({"ruleset": RULESET_VERSION, "symbol": symbol, "evidence": [r["provenance_hash"] for r in rows]})}

def display_projection(screen: dict[str, Any] | None) -> dict[str, Any]:
    rows = screen.get("rules", []) if isinstance(screen, dict) and screen.get("state") == "UNVERIFIED" and screen.get("ruleset") == RULESET_VERSION else []
    allowed = {rid: lbl for rid, lbl, *_ in RULES}
    safe = [{"rule_id": r["rule_id"], "label_zh": allowed[r["rule_id"]], "status": r["status"]}
            for r in (rows if isinstance(rows, list) else []) if isinstance(r, dict) and r.get("rule_id") in allowed and r.get("status") in ("PASS", "FAIL", "UNKNOWN")]
    if len(safe) != len(RULES) or len({r["rule_id"] for r in safe}) != len(RULES):
        return {"state": "UNVERIFIED", "rules": [{"rule_id": k, "label_zh": l, "status": "UNKNOWN"} for k, l, *_ in RULES]}
    return {"state": "UNVERIFIED", "rules": safe}
