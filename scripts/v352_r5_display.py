#!/usr/bin/env python3
from __future__ import annotations
import json, math
from pathlib import Path
from typing import Any
RECEIPT, SCHEMA, OUTCOME = Path("config") / "serenity-r5-receipt-v1.json", "serenity-r5-receipt-v1", "EXC12M"; _num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
def oos_from_receipt(receipt: dict[str, Any]) -> list[Any] | None:
    if receipt.get("schema") != SCHEMA or not isinstance(receipt.get("kept"), list) or not receipt["kept"]: return None
    rules, spreads, quarters = (receipt.get("backtest") or {}).get("rules") or {}, [], []
    for rid in receipt["kept"]:
        b = rules.get(rid)
        if not isinstance(b, dict) or b.get("verdict") != "KEPT" or b.get("expect") != "higher": continue
        test = ((((b.get("outcomes") or {}).get(OUTCOME) or {}).get("PRIMARY") or {}).get("test")) or {}; q = test.get("quarters_with_spread")
        if test.get("enough") is True and _num(test.get("mean_spread")) and isinstance(q, int) and not isinstance(q, bool) and q >= 1: spreads.append(float(test["mean_spread"])); quarters.append(q)
    if not spreads: return None
    pct = sum(spreads) / len(spreads) * 100; return [round(pct, 1), min(quarters)] if abs(pct) < 10_000 else None
def display(root: Path, receipt: dict[str, Any] | None = None) -> dict[str, Any] | None:
    try:
        doc = receipt if receipt is not None else json.loads((Path(root) / RECEIPT).read_text(encoding="utf-8")); return {"oos": oos} if isinstance(doc, dict) and (oos := oos_from_receipt(doc)) else None
    except Exception: return None
