#!/usr/bin/env python3
"""v3.4.7: compact additive blocks sealed inside `v213:vm:top20:v1` (`l13f`, `rot`, `gt20`)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

MOVES_SHOWN, ROTATION_MAX_AGE = 8, timedelta(days=21)

def l13f(root: Path, now: datetime, path: Path | None = None) -> tuple[dict[str, Any] | None, str]:
    try:
        import leopold_positions as lp; src = path or root / "data/cache/leopold_13f_t10_latest.json"
        if not src.is_file(): return None, "CACHE_MISSING"
        doc = json.loads(src.read_bytes().decode("utf-8"))
        if doc.get("refresh_status") != "COMPLETE" or "history" not in doc: return None, "CACHE_NOT_COMPLETE"
        period = doc["filing"]["period"]
        if lp.stale_quarter(period, now)["status"] == "STALE_QUARTER": return None, "STALE_QUARTER"
        chg = lambda r: abs(r.get("value_after_usd", 0) + r.get("call_after_usd", 0) - r.get("value_before_usd", 0) - r.get("call_before_usd", 0))
        rows = {r["key"]: r for r in doc["exits"] + [p["qoq"] for p in doc["positions"] if p.get("qoq")] if r["ticker"]}
        moves, recon, panel = sorted(rows.values(), key=lambda r: -chg(r))[:MOVES_SHOWN], {}, (doc.get("panel") or {})
        for row in doc.get("ownership_reconciliation", []): recon[row["status"]] = recon.get(row["status"], 0) + 1
        return {"v": 1, "period": period, "filed": doc["filing"]["filed"], "lag_days": doc["filing_lag"]["days"], "late_days": doc["filing_lag"]["late_days"],
                "book_usd": doc["long_book_usd"], "positions": len(doc["positions"]), "qoq": doc["qoq_counts"], "periods_held": len(doc["history"]["periods"]),
                "cusip_map_complete": doc["history"]["cusip_coverage"]["map_complete"], "moves": [[m["ticker"], m["action"], m["shares_change_pct"]] for m in moves],
                "panel": {"ok": panel.get("filers_ok"), "total": panel.get("filers_total")}, "recon": recon, "regime_review": (doc.get("regime") or {}).get("review_overdue")}, "OK"
    except Exception as err: return None, f"CACHE_INVALID:{type(err).__name__}"

def rotation(root: Path, now: datetime, path: Path | None = None) -> tuple[dict[str, Any] | None, str]:
    try:
        src = path or root / "data/cache/sec_universe/latest.json"
        if not src.is_file(): return None, "CACHE_MISSING"
        doc = json.loads(src.read_bytes().decode("utf-8"))
        if not timedelta(minutes=-5) <= now - datetime.strptime(doc["collected_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) <= ROTATION_MAX_AGE:
            return None, "STALE_UNIVERSE_CACHE"
        rot = doc["payload"].get("rotation"); companies = (rot or {}).get("companies") or {}
        if not companies.get("rows"): return None, "NO_COMPLETE_ROTATION"
        import sec_universe_t11a as t11
        label = t11.gate({}, (doc["payload"].get("receipt") or {}).get("anchor_audit") or {})["label"]
        line = lambda r: [r["rank"], r["move"], r["reason_zh"]]
        return {"v": 1, "q": companies["quarter"], "label": label, "co": [[str(r["label"]).upper(), *line(r)] for r in companies["rows"][:20]],
                "ind": [[r["id"], str(r["label"])[:40], *line(r)] for r in ((rot.get("industries") or {}).get("rows") or [])[:10]]}, "OK"
    except Exception as err: return None, f"CACHE_INVALID:{type(err).__name__}"

def global_top20(root: Path, now: datetime, path: Path | None = None) -> tuple[dict[str, Any] | None, str]:
    try:
        if not (src := path or root / "data/cache/active_pool.json").is_file(): return None, "POOL_MISSING"
        doc = json.loads(src.read_bytes().decode("utf-8")); asof = str(doc.get("asof") or "")
        if len(asof) != 10: return None, "POOL_ASOF_INVALID"
        if not 0 <= (now.date() - datetime.strptime(asof, "%Y-%m-%d").date()).days <= 14: return None, "POOL_STALE"
        if not isinstance(raw_rows := doc.get("global_top20"), list) or not raw_rows: return None, "NO_GLOBAL_TOP20"
        cov = doc.get("global_coverage") if isinstance(doc.get("global_coverage"), dict) else {}; mkts, rows = {}, []
        for idx, m in enumerate(raw_rows[:20], 1):
            if not isinstance(m, dict) or not m.get("symbol"): continue
            sym, mkt = str(m["symbol"]).upper()[:15], str(m.get("market") or "US").upper()[:8]; mkts[mkt] = mkts.get(mkt, 0) + 1
            audit, yoy_v = (m.get("serenity_audit") if isinstance(m.get("serenity_audit"), dict) else {}), m.get("yoy")
            yoy = round(float(yoy_v), 4) if isinstance(yoy_v, (int, float)) and not isinstance(yoy_v, bool) else None
            rows.append([int(m.get("rank") or idx), sym, mkt, yoy, str(audit.get("thesis_type") or "EXPANSION_THESIS")[:24], str(m.get("equity_capture") or audit.get("equity_capture") or "NONE")[:24], str(m["phase"])[:32] if m.get("phase") else None, str(m.get("industry") or "")[:24]])
        if not rows: return None, "EMPTY_GLOBAL_ROWS"
        return {"v": 1, "asof": asof, "cov": [int(cov.get(k) or 0) for k in ("global_identity_total", "evaluated_us", "evaluated_nonus", "eligible_us", "eligible_nonus")], "mkts": dict(sorted(mkts.items())), "rows": rows}, "OK"
    except Exception as err: return None, f"POOL_INVALID:{type(err).__name__}"

def l13f_block(root: Path, now: datetime, path: Path | None = None) -> dict[str, Any] | None: return l13f(root, now, path)[0]
def extras(root: Path, now: datetime) -> dict[str, Any]: return {"l13f": block} if (block := l13f_block(root, now)) is not None else {}
