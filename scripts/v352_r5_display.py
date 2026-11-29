#!/usr/bin/env python3
"""v3.5.2 phase B (B4): what the Top20 may show from the r5 receipt, and nothing before it exists.

The cover line 「規則組樣本外回測年化（n 期）」 and the per-name pill 「成長潛力 高/中/低・加速/持平/減速」 come only from `config/serenity-r5-receipt-v1.json`
(schema serenity-r5-receipt-v1) and only from its `top20_display` block, which the r5 + pool task (T4) writes next to the verdicts:
  {"oos": {"annualised_excess_pct": float, "periods": int >= 1}, "potential": {"TICKER": ["高"|"中"|"低", "加速"|"持平"|"減速"]}}
Either half may be absent. Without the file, without that block or with an invalid half the half is absent: the sealed Top20 carries no `r5` key, the Worker shows
「規則組回測進行中」 and no pill. No number is ever invented, estimated or taken from a fixture here. Never raises (a defect leaves the seal as it was).
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

RECEIPT = Path("config") / "serenity-r5-receipt-v1.json"
LEVELS, TRENDS = ("高", "中", "低"), ("加速", "持平", "減速")
TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.-]{0,14}$")


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def display(root: Path, receipt: dict[str, Any] | None = None, tickers: set[str] | None = None) -> dict[str, Any] | None:
    """{"oos": [pct, n], "pot": {T: [level, trend]}} (either key may be missing), or None when the receipt or its display block is absent or holds nothing valid.
    `tickers` limits `pot` to the names the Top20 carries (a smaller blob)."""
    try:
        doc = receipt if receipt is not None else json.loads((Path(root) / RECEIPT).read_text(encoding="utf-8"))
        block = doc.get("top20_display") if isinstance(doc, dict) and doc.get("schema") == "serenity-r5-receipt-v1" else None
        if not isinstance(block, dict):
            return None
        out: dict[str, Any] = {}
        oos = block.get("oos")
        if isinstance(oos, dict) and _num(oos.get("annualised_excess_pct")) and abs(oos["annualised_excess_pct"]) < 10_000 \
                and isinstance(oos.get("periods"), int) and not isinstance(oos["periods"], bool) and 1 <= oos["periods"] <= 10_000:
            out["oos"] = [round(float(oos["annualised_excess_pct"]), 1), oos["periods"]]
        pot = block.get("potential")
        if isinstance(pot, dict):
            good = {str(t).upper(): [v[0], v[1]] for t, v in sorted(pot.items())
                    if TICKER.match(str(t).upper()) and (tickers is None or str(t).upper() in tickers)
                    and isinstance(v, list) and len(v) == 2 and v[0] in LEVELS and v[1] in TRENDS}
            if good:
                out["pot"] = good
        return out or None
    except Exception:
        return None
