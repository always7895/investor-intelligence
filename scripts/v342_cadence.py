#!/usr/bin/env python3
from __future__ import annotations; import argparse, json, os, re, sys; from datetime import datetime, timedelta, timezone; from pathlib import Path; from typing import Literal
import ranking_write_policy as old_budget
from core_primitives import atomic_write_bytes
SCHEMA, UTC_SLOTS, SCHEDULED_MAX, RECOVERY_MAX = "V342_SEC_CADENCE_V1", (1, 9, 17), 3, 2; SLOT_GUARD_BEFORE_MINUTES, SLOT_TASK_LIMIT_MINUTES, COLLECTOR_TASK_LIMIT_MINUTES = 5, 55, 45; EAGER_KEYS, SEAL_KEYS, POINTER_KEYS, RETRY_ATTEMPTS, OPTION_BLOBS, VIEW_MODEL_BLOBS, COMPANY_SHARD_EXTRA_MAX = 14, 1, 1, 3, 4, 3, 2; VIEW_MODEL_BLOBS_MAX = VIEW_MODEL_BLOBS + COMPANY_SHARD_EXTRA_MAX; V351_SEAL_FLAGS, V346_SEAL_FLAGS = ("V351_SPLIT_COMPANY", "V351_SEAL_METRICS"), ("V346_SEAL_LADDERS", "V346_SEAL_PRICES"); v346_flag = lambda name: os.environ.get(name, "1") != "0"; PRICE_MARKETS = ("US", "TAIWAN", "SWEDEN", "EUROPE", "JAPAN", "KOREA", "UK", "HK", "CANADA"); PRICE_BLOBS = len(PRICE_MARKETS); CYCLE_BLOBS_MAX = OPTION_BLOBS + VIEW_MODEL_BLOBS_MAX + PRICE_BLOBS; RANKING_PUTS_PER_CYCLE, OPTION_PUTS_PER_CYCLE, VIEW_MODEL_PUTS_PER_CYCLE, PRICE_PUTS_PER_CYCLE = (EAGER_KEYS + SEAL_KEYS + POINTER_KEYS) * RETRY_ATTEMPTS, OPTION_BLOBS * RETRY_ATTEMPTS, VIEW_MODEL_BLOBS_MAX * RETRY_ATTEMPTS, PRICE_BLOBS * RETRY_ATTEMPTS; MARKET_PUTS_PER_CYCLE = CYCLE_BLOBS_MAX * RETRY_ATTEMPTS; PUTS_PER_CYCLE = RANKING_PUTS_PER_CYCLE + MARKET_PUTS_PER_CYCLE; LEGACY_PUTS_PER_CYCLE = (48, 60, 66, 93, 96); RANKING_WORST, RESERVED_WORST = (SCHEDULED_MAX + RECOVERY_MAX) * RANKING_PUTS_PER_CYCLE, (SCHEDULED_MAX + RECOVERY_MAX) * PUTS_PER_CYCLE; NAMED_PARTITIONS_WORST = {"options": 60, "market_prices": 135, "estimate_blobs": 195, "identity_shards": 195, "leopold_13f": 45}; OTHER_PARTITIONS_WORST, OTHER_PARTITIONS_OWNER_APPROVAL = sum(NAMED_PARTITIONS_WORST.values()), "OWNER_APPROVED_D2_2026-12-01_600_TO_630"; PUT_LEDGER_CAP, PUT_DAILY_LIMIT, DAILY_TARGET_CEILING, ACCOUNT_CEILING = 600, 549, 800, 950; ACCOUNT_WORST = RANKING_WORST + OTHER_PARTITIONS_WORST; MARGIN = ACCOUNT_CEILING - ACCOUNT_WORST; assert (RANKING_PUTS_PER_CYCLE, OPTION_PUTS_PER_CYCLE, VIEW_MODEL_PUTS_PER_CYCLE, PRICE_PUTS_PER_CYCLE, MARKET_PUTS_PER_CYCLE, PUTS_PER_CYCLE, OTHER_PARTITIONS_WORST, RANKING_WORST, ACCOUNT_WORST, MARGIN, RESERVED_WORST) == (48, 12, 15, 27, 54, 102, 630, 240, 870, 80, 510); assert ACCOUNT_WORST <= 870 and SCHEDULED_MAX * PUTS_PER_CYCLE <= PUT_DAILY_LIMIT < PUT_LEDGER_CAP < DAILY_TARGET_CEILING and PUT_DAILY_LIMIT < 550 and PUT_LEDGER_CAP <= ACCOUNT_WORST and RANKING_WORST <= 400; assert NAMED_PARTITIONS_WORST["market_prices"] >= (SCHEDULED_MAX + RECOVERY_MAX) * PRICE_PUTS_PER_CYCLE and NAMED_PARTITIONS_WORST["options"] >= (SCHEDULED_MAX + RECOVERY_MAX) * OPTION_PUTS_PER_CYCLE
class CadenceDenied(ValueError): pass
def utc(now: datetime) -> datetime:
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None: raise CadenceDenied("UTC_CLOCK_INVALID")
    return now.astimezone(timezone.utc)
slot = lambda now: u.hour if (u := utc(now)).hour in UTC_SLOTS and u.minute < 10 else None; overlaps_slot = lambda now, run_minutes=COLLECTOR_TASK_LIMIT_MINUTES: (lambda u, end: any(u < b + timedelta(minutes=SLOT_TASK_LIMIT_MINUTES) and end > b - timedelta(minutes=SLOT_GUARD_BEFORE_MINUTES) for off in (-1, 0, 1) for hour in UTC_SLOTS for b in [(u + timedelta(days=off)).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(hours=hour)]))(utc(now), utc(now) + timedelta(minutes=run_minutes)); empty = lambda day: {"schema": SCHEMA, "utc_day": day, "scheduled_slots": [], "recovery_count": 0, "reserved_tries": 0}
def read_state(path: Path, now: datetime) -> dict:
    today = utc(now).strftime("%Y-%m-%d"); old_budget._safe_path(path)
    if not path.exists(): return empty(today)
    if path.stat().st_size > 2048: raise CadenceDenied("CADENCE_LEDGER_INVALID")
    try:
        x = json.loads(path.read_text(encoding="utf-8")); assert isinstance(x, dict) and set(x) == {"schema", "utc_day", "scheduled_slots", "recovery_count", "reserved_tries"} and x["schema"] == SCHEMA and isinstance(x["utc_day"], str) and datetime.strptime(x["utc_day"], "%Y-%m-%d").strftime("%Y-%m-%d") == x["utc_day"] and x["utc_day"] <= today; assert isinstance(x["scheduled_slots"], list) and all(type(i) == int and i in UTC_SLOTS for i in x["scheduled_slots"]) and x["scheduled_slots"] == sorted(set(x["scheduled_slots"])) and type(x["recovery_count"]) == int and 0 <= x["recovery_count"] <= RECOVERY_MAX and len(x["scheduled_slots"]) <= SCHEDULED_MAX
        if x["utc_day"] == today: spent = len(x["scheduled_slots"]) + x["recovery_count"]; assert type(x["reserved_tries"]) == int and x["reserved_tries"] in (spent * PUTS_PER_CYCLE, *(spent * old for old in LEGACY_PUTS_PER_CYCLE)); x["reserved_tries"] = spent * PUTS_PER_CYCLE
    except (ValueError, TypeError, KeyError, AssertionError, OverflowError): raise CadenceDenied("CADENCE_LEDGER_INVALID") from None
    return empty(today) if x["utc_day"] < today else x
def evaluate(state: dict, now: datetime, mode: Literal["scheduled", "recovery"], *, signed_allowance: bool = False) -> tuple[str, dict]:
    if state["utc_day"] != (u := utc(now)).strftime("%Y-%m-%d"): raise CadenceDenied("DAY_STATE_MISMATCH")
    res = {**state, "scheduled_slots": list(state["scheduled_slots"])}
    if mode == "scheduled":
        if (s := slot(u)) is None: return "OUTSIDE_PUBLICATION_WINDOW", state
        if s in state["scheduled_slots"]: return "DUPLICATE_SCHEDULED_SLOT", state
        if len(state["scheduled_slots"]) >= SCHEDULED_MAX: return "SCHEDULED_DAILY_LIMIT", state
        res["scheduled_slots"] = sorted([*res["scheduled_slots"], s])
    elif mode == "recovery":
        if not signed_allowance: return "SIGNED_RECOVERY_ALLOWANCE_REQUIRED", state
        if state["recovery_count"] >= RECOVERY_MAX: return "RECOVERY_DAILY_LIMIT", state
        res["recovery_count"] += 1
    else: raise CadenceDenied("MODE_INVALID")
    res["reserved_tries"] += PUTS_PER_CYCLE
    if res["reserved_tries"] > RESERVED_WORST: raise CadenceDenied("RANKING_CADENCE_OVER_BUDGET")
    if (len(res["scheduled_slots"]) + res["recovery_count"]) * RANKING_PUTS_PER_CYCLE + OTHER_PARTITIONS_WORST > ACCOUNT_CEILING - MARGIN: raise CadenceDenied("ACCOUNT_CADENCE_OVER_BUDGET")
    return "ADMITTED_RESERVED", res
write_atomic = lambda path, state: (old_budget._safe_path(path), atomic_write_bytes(path, json.dumps(state, sort_keys=True, separators=(",", ":")).encode("utf-8"), fsync_dir=False))[1]
def admit(path: Path, now: datetime, mode: Literal["scheduled", "recovery"], *, signed_allowance: bool = False, commit: bool = False) -> tuple[str, dict]:
    now = utc(now); old_budget._safe_path(path); lock = path.with_name(path.name + ".lock"); old_budget._safe_path(lock)
    if not commit: return evaluate(read_state(path, now), now, mode, signed_allowance=signed_allowance)
    path.parent.mkdir(parents=True, exist_ok=True)
    with old_budget._locked(lock):
        decision, updated = evaluate(read_state(path, now), now, mode, signed_allowance=signed_allowance)
        if decision == "ADMITTED_RESERVED": write_atomic(path, updated)
        return decision, updated
proof = lambda: {"schema": "B36_DETERMINISTIC_KV_DAILY_WORST_V1", "scheduled_windows_utc": list(UTC_SLOTS), "scheduled_runs_per_day": SCHEDULED_MAX, "recovery_runs_per_day": RECOVERY_MAX, "total_max_cycles": SCHEDULED_MAX + RECOVERY_MAX, "eager_objects": EAGER_KEYS, "seal_objects": SEAL_KEYS, "pointer_objects": POINTER_KEYS, "objects_per_cycle": EAGER_KEYS + SEAL_KEYS + POINTER_KEYS, "retry_attempts": RETRY_ATTEMPTS, "retry_inclusive_puts_per_cycle": PUTS_PER_CYCLE, "ranking_puts_per_cycle": RANKING_PUTS_PER_CYCLE, "market_option_blob_puts_per_cycle": OPTION_PUTS_PER_CYCLE, "view_model_blob_puts_per_cycle": VIEW_MODEL_PUTS_PER_CYCLE, "price_blob_puts_per_cycle": PRICE_PUTS_PER_CYCLE, "market_puts_per_cycle": MARKET_PUTS_PER_CYCLE, "ranking_max_attempts_day": RANKING_WORST, "unchanged_ranking_partition_limit": 400, "other_products_partition_limit": OTHER_PARTITIONS_WORST, "other_products_partition_limit_original": 600, "other_products_partition_limit_owner_approval": OTHER_PARTITIONS_OWNER_APPROVAL, "named_other_partitions_daily_worst": dict(NAMED_PARTITIONS_WORST), "daily_target_ceiling": DAILY_TARGET_CEILING, "deterministic_partition_worst_case_daily": ACCOUNT_WORST, "account_target": ACCOUNT_CEILING, "headroom_margin": MARGIN, "put_ledger": "V342_UTC_DAY_PUT_LEDGER_V1_RESERVED_BEFORE_EVERY_PUT", "signed_allowance": "NOT_USED_V342_UNSIGNED_SCHEDULED_MODE", "recovery_mode": "DISABLED", "put_ledger_cap": PUT_LEDGER_CAP, "cadence_state_nonrefundable": True, "real_cloudflare_kv_puts": 0}
ROOT, RUN_RE = Path(__file__).resolve().parents[1], re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{12}$")
class PlanDenied(ValueError): pass
def read_json(path: Path):
    if ROOT.resolve() not in path.resolve().parents: raise PlanDenied("INSTALLED_ROOT_REQUIRED")
    return json.loads(path.read_text(encoding="utf-8"))
def offline_plan(argv=None) -> int:
    import ranking_write_policy as products; cadence = sys.modules[__name__]; ap = argparse.ArgumentParser(); ap.add_argument("--run-id", default=""); ap.add_argument("--out", default="data/v342-sec-core/output/v342-zero-put-plan.json"); args, base = ap.parse_args(argv), ROOT / "data/v342-snapshots"
    if args.run_id and not RUN_RE.fullmatch(args.run_id): raise PlanDenied("RUN_ID_INVALID")
    if args.run_id: run = base / args.run_id
    else:
        if not (matches := sorted(p for p in base.glob("*") if p.is_dir() and RUN_RE.fullmatch(p.name))): raise PlanDenied("SNAPSHOT_MISSING")
        run = matches[-1]
    objects, pointer = read_json(run / "objects.json"), read_json(run / "pointer.raw.json")
    if not 15 <= len(objects) <= 15 + CYCLE_BLOBS_MAX: raise PlanDenied("OBJECT_SET_INVALID")
    sealed, selected = products.parts(objects, pointer), products.write_plan(objects, pointer, {}, datetime.now(timezone.utc), attempts=3); attempts = selected["counts"]["ranking"]
    if attempts > RANKING_PUTS_PER_CYCLE or attempts <= 0 or selected["counts"]["market"] > MARKET_PUTS_PER_CYCLE: raise PlanDenied("KV_ATTEMPTS_EXCEED_CADENCE")
    pf = proof(); assert pf["ranking_max_attempts_day"] == 240 and pf["deterministic_partition_worst_case_daily"] == ACCOUNT_WORST; outcome = {"schema": "V342_INSTALLED_ZERO_PUT_PLAN_V1", "sealed_verified": True, "sealed_run_id": pointer["run_id"], "core_run_id": sealed["core_run_id"], "publisher": "SEC_ACC_BOUND_NO_QUOTE", "objects": len(objects), "pointer_write_last": True, "retry_inclusive_write_attempt_max": attempts, "enforced_scheduled_windows_UTC": list(UTC_SLOTS), "scheduled_max_per_day": 3, "approved_recovery_max_per_day": 2, "account_conservative_writes_max": ACCOUNT_WORST, "required_margin_to_950": MARGIN, "original_partition_caps_unchanged":False,"other_partition_cap":cadence.OTHER_PARTITIONS_WORST,"original_other_partition_cap":600,"other_partition_cap_owner_approval":cadence.OTHER_PARTITIONS_OWNER_APPROVAL, "signed_go_live_account_receipt": "REQUIRED_NOT_CREATED_BY_THIS_SCRIPT", "real_remote_puts": 0, "real_line_calls": 0}; target = (ROOT / args.out).resolve()
    if target != ROOT.resolve() and ROOT.resolve() not in target.parents: raise PlanDenied("OUTPUT_OUTSIDE_RUNTIME")
    target.parent.mkdir(parents=True, exist_ok=True); target.write_text(json.dumps(outcome, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8"); print(json.dumps({"status": "V342_READ_ONLY_QUOTA_PLAN_VERIFIED", "objects": len(objects), "per_run_max": attempts, "account_daily_worst": ACCOUNT_WORST, "margin": MARGIN, "remote_puts": 0}, sort_keys=True)); return 0
if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--preflight-only", action="store_true"); ap.add_argument("--mode", choices=["scheduled", "recovery"], default="scheduled"); ap.add_argument("--ledger"); ap.add_argument("--approved-allowance"); args = ap.parse_args()
    if not args.preflight_only: raise SystemExit("V342_EXECUTE_ONLY_THROUGH_MASTER_SIGNED_WRAPPER")
    try: decision = admit(Path(args.ledger), datetime.now(timezone.utc), args.mode, signed_allowance=bool(args.approved_allowance), commit=False)[0] if args.ledger else "NO_LEDGER_PRECHECK"
    except (CadenceDenied, OSError, ValueError): decision = "PRECHECK_REFUSED"
    print(json.dumps({"decision": decision, "proof": proof()}, sort_keys=True))
