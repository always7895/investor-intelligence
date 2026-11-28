#!/usr/bin/env python3
"""v3.4.7: a compact additive block sealed inside the existing `v213:vm:top20:v1` blob (no new blob, so the per-cycle object and PUT limits of
v342_cadence do not change): `l13f` (T10 Leopold 13F summary).

The v3.4.6 Worker validates the view model by named fields and ignores any other key (cloud/test/v347-payload-contract.test.ts proves it both
ways), so a v3.4.6 Worker reading a v3.4.7 seal and the reverse both work. Every function returns None instead of raising: the SEC core seal
never depends on this block.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

MOVES_SHOWN = 8
ROTATION_MAX_AGE = timedelta(days=21)   # the weekly universe job refreshes the cache; older than three weeks means the job is dead, not that the ranks held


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


def rotation(root: Path, now: datetime, path: Path | None = None) -> tuple[dict[str, Any] | None, str]:
    """v3.4.8 (5b): (block, reason) of the T11b rotation lists: the last complete re-rank of the all-SEC Top20 (label [ticker, rank, move, reason]) and of the
    BLS industries ([id, name, rank, move, reason]), with the proxy label while the anchor audit has not passed. Never raises."""
    try:
        source = path or root / "data" / "cache" / "sec_universe" / "latest.json"
        if not source.is_file():
            return None, "CACHE_MISSING"
        doc = json.loads(source.read_bytes().decode("utf-8"))
        collected = datetime.strptime(doc["collected_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if not timedelta(minutes=-5) <= now - collected <= ROTATION_MAX_AGE:
            return None, "STALE_UNIVERSE_CACHE"
        rot = doc["payload"].get("rotation")
        companies = (rot or {}).get("companies") or {}
        if not companies.get("rows"):
            return None, "NO_COMPLETE_ROTATION"
        import sec_universe_t11a as t11
        label = t11.gate({}, (doc["payload"].get("receipt") or {}).get("anchor_audit") or {})["label"]   # F05 from the stored audit, so a cache older than the label code is still labelled
        line = lambda r: [r["rank"], r["move"], r["reason_zh"]]   # noqa: E731
        industries = (rot.get("industries") or {}).get("rows") or []
        return {"v": 1, "q": companies["quarter"], "label": label,
                "co": [[str(r["label"]).upper(), *line(r)] for r in companies["rows"][:20]],
                "ind": [[r["id"], str(r["label"])[:40], *line(r)] for r in industries[:10]]}, "OK"
    except Exception as error:
        return None, f"CACHE_INVALID:{type(error).__name__}"


def l13f_block(root: Path, now: datetime, path: Path | None = None) -> dict[str, Any] | None:
    return l13f(root, now, path)[0]


def extras(root: Path, now: datetime) -> dict[str, Any]:
    """{key: block} for the blocks that exist; empty when the 13F cache is missing, partial or stale."""
    block = l13f_block(root, now)
    return {} if block is None else {"l13f": block}
