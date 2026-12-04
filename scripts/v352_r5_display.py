#!/usr/bin/env python3
"""v3.5.2 phase B (B4): what the Top20 may show from the r5 receipt, and nothing before a real receipt with KEPT evidence exists.

The only input is the receipt scripts/serenity_backtest_r5.py writes (config/serenity-r5-receipt-v1.json, schema serenity-r5-receipt-v1): `kept` and, per rule,
backtest.rules[id] = {expect, verdict, outcomes: {EXC12M: {PRIMARY: {test: {quarters_with_spread, mean_spread, enough, ...}}}}}.
Cover figure 「規則組樣本外回測年化（n 期）」 = the equal-weight mean, over the KEPT rules that score "higher is better", of the PRIMARY test-period mean spread of the 12M outcome
EXC12M (PASS group minus FAIL group, 12-month return minus the equal-weight mean of the quarter bucket, failures at -100 %), in percent; a 12-month return is already annual, so
no scaling is applied. n = the smallest number of test quarters with a spread among those rules. Only a rule that is KEPT, has expect "higher" and `enough` test data counts; with
none, or without a valid receipt, nothing is shown (the Worker prints 「規則組回測進行中」). It is the spread of the rules, not a traded portfolio's return.
The per-name potential pill (成長潛力 高/中/低 + 加速/持平/減速) needs the per-name r5 score and the revenue trend of the pool (T4); the receipt carries none, so this module never
produces one (the sealed block and the Worker keep the `pot` field for T4). No number is ever invented, estimated or taken from a fixture here. Never raises.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

RECEIPT = Path("config") / "serenity-r5-receipt-v1.json"
SCHEMA = "serenity-r5-receipt-v1"
OUTCOME = "EXC12M"


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def oos_from_receipt(receipt: dict[str, Any]) -> list[Any] | None:
    """[pct (one decimal), n quarters] from a real r5 receipt, or None when no KEPT scored rule has enough test data."""
    if receipt.get("schema") != SCHEMA or not isinstance(receipt.get("kept"), list) or not receipt["kept"]:
        return None
    rules = (receipt.get("backtest") or {}).get("rules") or {}
    spreads: list[float] = []
    quarters: list[int] = []
    for rid in receipt["kept"]:
        block = rules.get(rid)
        if not isinstance(block, dict) or block.get("verdict") != "KEPT" or block.get("expect") != "higher":
            continue
        test = ((((block.get("outcomes") or {}).get(OUTCOME) or {}).get("PRIMARY") or {}).get("test")) or {}
        q = test.get("quarters_with_spread")
        if test.get("enough") is True and _num(test.get("mean_spread")) and isinstance(q, int) and not isinstance(q, bool) and q >= 1:
            spreads.append(float(test["mean_spread"]))
            quarters.append(q)
    if not spreads:
        return None
    pct = sum(spreads) / len(spreads) * 100
    return [round(pct, 1), min(quarters)] if abs(pct) < 10_000 else None


def display(root: Path, receipt: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """{"oos": [pct, n]} for the sealed Top20 `r5` block, or None (no receipt, an invalid one, or no KEPT evidence). Reads <root>/config/serenity-r5-receipt-v1.json unless a
    receipt is given. Never raises."""
    try:
        doc = receipt if receipt is not None else json.loads((Path(root) / RECEIPT).read_text(encoding="utf-8"))
        oos = oos_from_receipt(doc) if isinstance(doc, dict) else None
        return {"oos": oos} if oos else None
    except Exception:
        return None
