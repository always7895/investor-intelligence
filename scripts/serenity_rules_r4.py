#!/usr/bin/env python3
from __future__ import annotations
import hashlib, json, operator
from datetime import date, timedelta
from pathlib import Path
from typing import Any
ROOT = Path(__file__).resolve().parents[1]; CONFIG = ROOT / "config" / "serenity-rules-r4-v1.json"; RPO_MAX_STALE_DAYS, OPS = 200, {">=": operator.ge, "<=": operator.le, ">": operator.gt}; FACT_TAXONOMIES = {("us-gaap", "Revenues"), ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"), ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"), ("us-gaap", "SalesRevenueNet"), ("ifrs-full", "Revenue"), ("us-gaap", "GrossProfit"), ("ifrs-full", "GrossProfit"), ("us-gaap", "CostOfRevenue"), ("us-gaap", "CostOfGoodsAndServicesSold"), ("ifrs-full", "CostOfSales"), ("us-gaap", "RevenueRemainingPerformanceObligation"), ("dei", "EntityCommonStockSharesOutstanding"), ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding")}; load_config = lambda path=CONFIG: json.loads(path.read_text(encoding="utf-8")); config_sha256 = lambda path=CONFIG: hashlib.sha256(path.read_bytes()).hexdigest()
def pit_facts(facts: dict[str, Any], asof: str) -> dict[str, Any]:
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for taxonomy, tag in FACT_TAXONOMIES:
        if not (node := facts.get("facts", {}).get(taxonomy, {}).get(tag)): continue
        if units := {u: rows for u, raw in node.get("units", {}).items() if (rows := [r for r in raw if str(r.get("filed", "9999")) <= asof])}: out.setdefault(taxonomy, {})[tag] = {"units": units}
    return {"cik": facts.get("cik"), "facts": out}
def features(facts: dict[str, Any], cik: int, asof: str, *, offerings_12m: int | None = None, late_notices_12m: int | None = None) -> dict[str, Any] | None:
    import bottleneck_top20_v3 as top20
    if (fund := top20.sec_fundamentals("", cik, pit_facts(facts, asof))) is None: return None
    prev, rpo = fund.get("revenue_yoy_prev"), fund["rpo_yoy"] if fund.get("rpo_end") and (date.fromisoformat(fund["quarter_end"]) - date.fromisoformat(fund["rpo_end"])).days <= RPO_MAX_STALE_DAYS else None; return {"asof": asof, "quarter_end": fund["quarter_end"], "filed": fund["filed"], "revenue_yoy": fund["revenue_yoy"], "revenue_yoy_prev": prev, "revenue_acceleration": None if prev is None else fund["revenue_yoy"] - prev, "gross_margin_change": fund["gross_margin_change"], "rpo_yoy": rpo, "shares_yoy": fund["shares_yoy"], "offerings_12m": offerings_12m, "late_notices_12m": late_notices_12m, "capture_score": round(top20.capture_score({**fund, "rpo_yoy": rpo})[0], 4)}
def evaluate(feats: dict[str, Any] | None, cfg: dict[str, Any] | None = None) -> dict[str, Any]: cfg = cfg or load_config(); rules = {r["id"]: "UNKNOWN" if (v := None if feats is None else feats.get(r["input"])) is None else ("PASS" if OPS[r["op"]](v, r["threshold"]) else "FAIL") for r in cfg["rules"] if r["status"] == "COMPUTABLE_SEC"}; return {"rules": rules, "capture_score": None if feats is None else feats["capture_score"], "killers": [] if feats is None or not feats.get("late_notices_12m") else ["LATE_FILING_NOTICE"]}
def run(sec_inputs: list[dict[str, Any]], cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]: cfg = cfg or load_config(); return [{"cik": row["cik"], "asof": row["asof"], **evaluate(row["features"], cfg)} for row in sec_inputs]
output_sha256 = lambda result: hashlib.sha256(json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
