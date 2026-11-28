#!/usr/bin/env python3
"""v3.4.7: a compact additive block sealed inside the existing `v213:vm:top20:v1` blob (no new blob, so the per-cycle object and PUT limits of
v342_cadence do not change): `l13f` (T10 Leopold 13F summary).

The v3.4.6 Worker validates the view model by named fields and ignores any other key (cloud/test/v347-payload-contract.test.ts proves it both
ways), so a v3.4.6 Worker reading a v3.4.7 seal and the reverse both work. Every function returns None instead of raising: the SEC core seal
never depends on this block.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

MOVES_SHOWN = 8


def l13f(root: Path, now: datetime, path: Path | None = None) -> tuple[dict[str, Any] | None, str]:
    """(block, reason): the block or None, and "OK" or the named reason it is absent. Never raises: the SEC core seal never depends on this block."""
    try:
        import leopold_positions as lp
        source = path or root / "data" / "cache" / "leopold_13f_t10_latest.json"
        if not source.is_file():
            return None, "CACHE_MISSING"
        doc = json.loads(source.read_bytes().decode("utf-8"))
        if doc.get("refresh_status") != "COMPLETE" or "history" not in doc:
            return None, "CACHE_NOT_COMPLETE"
        period = doc["filing"]["period"]
        if lp.stale_quarter(period, now)["status"] == "STALE_QUARTER":   # aged on the filing period, so a re-generated old filing never lingers
            return None, "STALE_QUARTER"
        change = lambda r: abs(r.get("value_after_usd", 0) + r.get("call_after_usd", 0) - r.get("value_before_usd", 0) - r.get("call_before_usd", 0))  # noqa: E731
        rows = {r["key"]: r for r in doc["exits"] + [p["qoq"] for p in doc["positions"] if p.get("qoq")] if r["ticker"]}   # one row per key
        moves = sorted(rows.values(), key=lambda r: -change(r))[:MOVES_SHOWN]
        recon: dict[str, int] = {}
        for row in doc.get("ownership_reconciliation", []):
            recon[row["status"]] = recon.get(row["status"], 0) + 1
        panel = doc.get("panel") or {}
        return {"v": 1, "period": period, "filed": doc["filing"]["filed"], "lag_days": doc["filing_lag"]["days"], "late_days": doc["filing_lag"]["late_days"],
                "book_usd": doc["long_book_usd"], "positions": len(doc["positions"]), "qoq": doc["qoq_counts"], "periods_held": len(doc["history"]["periods"]),
                "cusip_map_complete": doc["history"]["cusip_coverage"]["map_complete"],
                "moves": [[m["ticker"], m["action"], m["shares_change_pct"]] for m in moves],
                "panel": {"ok": panel.get("filers_ok"), "total": panel.get("filers_total")}, "recon": recon,
                "regime_review": (doc.get("regime") or {}).get("review_overdue")}, "OK"
    except Exception as error:  # a cache that parses to anything unexpected is no block, named by its exception
        return None, f"CACHE_INVALID:{type(error).__name__}"


def l13f_block(root: Path, now: datetime, path: Path | None = None) -> dict[str, Any] | None:
    return l13f(root, now, path)[0]


def extras(root: Path, now: datetime) -> dict[str, Any]:
    """{key: block} for the blocks that exist; empty when the 13F cache is missing, partial or stale."""
    block = l13f_block(root, now)
    return {} if block is None else {"l13f": block}
