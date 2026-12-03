#!/usr/bin/env python3
"""v3.4.7 T09b: the frozen r4 Serenity screen (config/serenity-rules-r4-v1.json) evaluated from SEC filings only.

The engine takes SEC-derived features and nothing else. It never reads a Serenity post, a 13F position of Situational Awareness or any
other person's pick, so a person's error cannot change its output (tests/test_v347_serenity_rules.py proves it by mutation and by import
inspection). Point-in-time: `pit_facts` keeps only companyfacts rows filed on or before the as-of date.

Rules are the project's frozen hypotheses (R01-R13); the receipt (config/serenity-r4-receipt-v1.json) says which the walk-forward backtest KEPT.
"""
from __future__ import annotations

import hashlib
import json
import operator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "serenity-rules-r4-v1.json"
RPO_MAX_STALE_DAYS = 200
OPS = {">=": operator.ge, "<=": operator.le, ">": operator.gt}
FACT_TAXONOMIES = {("us-gaap", "Revenues"), ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
                   ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"), ("us-gaap", "SalesRevenueNet"), ("ifrs-full", "Revenue"),
                   ("us-gaap", "GrossProfit"), ("ifrs-full", "GrossProfit"), ("us-gaap", "CostOfRevenue"), ("us-gaap", "CostOfGoodsAndServicesSold"),
                   ("ifrs-full", "CostOfSales"), ("us-gaap", "RevenueRemainingPerformanceObligation"), ("dei", "EntityCommonStockSharesOutstanding"),
                   ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding")}


def load_config(path: Path = CONFIG) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def config_sha256(path: Path = CONFIG) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pit_facts(facts: dict[str, Any], asof: str) -> dict[str, Any]:
    """companyfacts reduced to the tags the screen reads and to rows filed on or before `asof` (a restated figure filed later is invisible)."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for taxonomy, tag in FACT_TAXONOMIES:
        node = facts.get("facts", {}).get(taxonomy, {}).get(tag)
        if not node:
            continue
        units = {unit: [row for row in rows if str(row.get("filed", "9999")) <= asof] for unit, rows in node.get("units", {}).items()}
        units = {unit: rows for unit, rows in units.items() if rows}
        if units:
            out.setdefault(taxonomy, {})[tag] = {"units": units}
    return {"cik": facts.get("cik"), "facts": out}


def features(facts: dict[str, Any], cik: int, asof: str, *, offerings_12m: int | None = None, late_notices_12m: int | None = None) -> dict[str, Any] | None:
    """SEC-only inputs of the screen as known on `asof`, or None when there is no revenue basis. Reuses the live Top20 v3 extraction (one definition of yoy/margin/RPO/shares)."""
    import bottleneck_top20_v3 as top20
    fund = top20.sec_fundamentals("", cik, pit_facts(facts, asof))
    if fund is None:
        return None
    prev = fund.get("revenue_yoy_prev")
    # an RPO series that stopped being reported (MU's ends in 2021) must not feed a 2024 screen
    rpo = fund["rpo_yoy"] if fund.get("rpo_end") and (date.fromisoformat(fund["quarter_end"]) - date.fromisoformat(fund["rpo_end"])).days <= RPO_MAX_STALE_DAYS else None
    return {"asof": asof, "quarter_end": fund["quarter_end"], "filed": fund["filed"], "revenue_yoy": fund["revenue_yoy"], "revenue_yoy_prev": prev,
            "revenue_acceleration": None if prev is None else fund["revenue_yoy"] - prev, "gross_margin_change": fund["gross_margin_change"],
            "rpo_yoy": rpo, "shares_yoy": fund["shares_yoy"], "offerings_12m": offerings_12m, "late_notices_12m": late_notices_12m,
            "capture_score": round(top20.capture_score({**fund, "rpo_yoy": rpo})[0], 4)}


def evaluate(feats: dict[str, Any] | None, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """PASS / FAIL / UNKNOWN per computable rule (a missing input is UNKNOWN, never zero), the capture score and the killer gate."""
    cfg = cfg or load_config()
    rules: dict[str, str] = {}
    for rule in cfg["rules"]:
        if rule["status"] != "COMPUTABLE_SEC":
            continue
        value = None if feats is None else feats.get(rule["input"])
        if value is None:
            rules[rule["id"]] = "UNKNOWN"
        else:
            rules[rule["id"]] = "PASS" if OPS[rule["op"]](value, rule["threshold"]) else "FAIL"
    killers = [] if feats is None or not feats.get("late_notices_12m") else ["LATE_FILING_NOTICE"]
    return {"rules": rules, "capture_score": None if feats is None else feats["capture_score"], "killers": killers}


def run(sec_inputs: list[dict[str, Any]], cfg: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Deterministic screen of SEC inputs [{cik, asof, features}]; the only inputs there are, by construction."""
    cfg = cfg or load_config()
    return [{"cik": row["cik"], "asof": row["asof"], **evaluate(row["features"], cfg)} for row in sec_inputs]


def output_sha256(result: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
