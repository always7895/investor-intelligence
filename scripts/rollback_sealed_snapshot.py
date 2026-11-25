"""Disaster-recovery rollback for the sealed snapshot pointer.

Rolls `snapshot:current` back to a specified prior RUN whose sealed objects were
previously published to the production PUBLIC_CACHE.

Contract (strict fail-closed; the ONLY mutation ever performed is the pointer key):
  1. The target run dir must exist locally AND be tracked in git
     (`git ls-files` must list its pointer.raw.json) — we only roll back to
     committed integrity-proven runs.
  2. The target's committed pointer seal is recomputed-checkable: every key
     of the run's objects.json (bodies, seal, lazy blobs) is read back live from
     KV and verified byte-identical (sha256) against the committed body bytes.
  3. If the live pointer already equals the target pointer text -> NO-OP.
  4. Only then is `snapshot:current` written with the target's committed pointer
     bytes (canonical, stripped), followed by a readback verification.

A failure before the pointer put exits non-zero WITHOUT touching the pointer;
a failed put or readback exits non-zero with the pointer state UNKNOWN (classify
the live bytes before re-running). A plain invocation is a dry-run that verifies
and reports only; only `--apply` writes. The kv layer is injectable for tests
(get/put callables); the default runs the sync's locked Wrangler CLI
(`kv key ... --namespace-id <PUBLIC_CACHE> --remote`, never npx --yes) via the
cached session. No credentials are read or printed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAP_DIR = ROOT / "state" / "v213-snapshots"
NS = "96142af40b5d4213862d5483fe3a66da"
POINTER_KEY = "snapshot:current"
sys.path.insert(0, str(ROOT / "scripts"))
import sync_sealed_snapshot_kv as sync  # noqa: E402  the sync's locked Wrangler CLI (never npx --yes)
from publication_allowance import ApprovedAllowance, AllowanceRejected  # noqa: E402
import ranking_write_policy as write_policy  # noqa: E402
import sealed_product_policy as products  # noqa: E402
import recover_confirmed_sealed_snapshot as approved_recovery  # noqa: E402 budget-only scope


class RollbackError(RuntimeError):
    pass


def sha(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def clean(raw: str) -> str:
    body = raw
    while body and body[-1] in "\r\n":
        body = body[:-1]
    return body


# ---------------------------------------------------------------- kv layer
def _cli() -> list[str]:
    """The sync's locked CLI (Wrangler matching manifest and lock, managed Node); no install, no npx --yes."""
    try:
        return sync._cli_command()
    except sync.CliUnavailable:
        raise RollbackError("locked Wrangler CLI unavailable - no KV call was made") from None


def wrangler_kv_get(key: str) -> str | None:
    p = subprocess.run(
        [*_cli(), "kv", "key", "get", key, "--namespace-id", NS, "--remote"],
        cwd=str(ROOT / "cloud"), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    if p.returncode != 0:
        return None
    return clean(p.stdout)


def wrangler_kv_put(key: str, body: str) -> bool:
    # write to a gitignored staging path; wrangler --path needs a file
    stage = ROOT / "data" / "cache" / "rollback-stage.txt"
    stage.parent.mkdir(parents=True, exist_ok=True)
    stage.write_bytes(body.encode("utf-8"))
    # Never launch the direct legacy subprocess writer; every real pointer
    # PUT must use the shared, durable G2 950/day cap BEFORE launch.
    # Without an approved RECOVERY scope even manual --apply fails closed.
    try:
        p = sync._run_cli(["kv", "key", "put", key,
                           "--path", str(stage), "--namespace-id", NS, "--remote"])
    except (sync.WriteBudgetUnavailable, AllowanceRejected):
        raise RollbackError("G2_ACCOUNT_PUT_CAP_UNAVAILABLE_CONTAIN") from None
    return p.returncode == 0


# --------------------------------------------------------------- contract
def load_target(run_id: str) -> dict:
    run_dir = SNAP_DIR / run_id
    obj_file = run_dir / "objects.json"
    ptr_file = run_dir / "pointer.raw.json"
    if not obj_file.is_file() or not ptr_file.is_file():
        raise RollbackError(f"target run dir incomplete: {run_dir}")
    tracked = subprocess.run(
        ["git", "ls-files", "state/v213-snapshots/" + run_id + "/pointer.raw.json"],
        cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
    ).stdout.strip()
    if tracked != "state/v213-snapshots/" + run_id + "/pointer.raw.json":
        raise RollbackError(f"target run {run_id} is not git-tracked (refusing uncommitted runs)")
    objects = json.loads(obj_file.read_text(encoding="utf-8"))
    pointer_text = clean(ptr_file.read_text(encoding="utf-8"))
    pointer = json.loads(pointer_text)
    if pointer.get("run_id") != run_id:
        raise RollbackError("pointer run_id mismatch inside target dir")
    if set(pointer) != {"schema_version", "run_id", "transaction_id", "seal_sha256",
                        "public_data_as_of", "promoted_at", "provider_scope",
                        "owner_watchlist_inherited"}:
        raise RollbackError("pointer schema mismatch")
    return {"run_id": run_id, "objects": objects, "pointer_text": pointer_text, "pointer": pointer}


def verify_objects(target: dict, kv_get) -> list[dict]:
    rows = []
    for key, body in target["objects"].items():
        live = kv_get(key)
        ok = live is not None and sha(live) == sha(body)
        rows.append({"key": key, "verified": ok})
        if not ok:
            raise RollbackError(f"object readback mismatch: {key}")
    return rows


def rollback(run_id: str, apply: bool, kv_get=None, kv_put=None, *,
             rollout_mode: bool = False, approved_allowance_path: Path | None = None,
             clock=None) -> dict:
    # Manual, non-rollout behavior is untouched. Explicit rollout cannot
    # downgrade to manual mode or bypass the RECOVERY one-use budget.
    if rollout_mode and approved_allowance_path is None:
        raise RollbackError("RECOVERY_ALLOWANCE_REQUIRED_FOR_ROLLOUT")
    if not rollout_mode and approved_allowance_path is not None:
        raise RollbackError("RECOVERY_ALLOWANCE_MODE_REQUIRED")
    now = clock or (lambda: datetime.now(timezone.utc))
    approved = None
    if rollout_mode:
        try:
            approved = ApprovedAllowance.load(Path(approved_allowance_path), now(), purpose="RECOVERY")
        except AllowanceRejected as error:
            raise RollbackError("RECOVERY_" + error.reason) from None
    kv_get = kv_get or wrangler_kv_get
    kv_put = kv_put or wrangler_kv_put
    target = load_target(run_id)
    rows = verify_objects(target, kv_get)
    live_ptr = kv_get(POINTER_KEY)
    if live_ptr == target["pointer_text"]:
        return {"status": "NOOP", "run_id": run_id, "verified_objects": len(rows), "applied": False}
    result = {"status": "PLANNED", "run_id": run_id, "verified_objects": len(rows),
              "seal": target["pointer"]["seal_sha256"], "from_run": None, "to_run": run_id,
              "applied": False}
    if live_ptr:
        try:
            result["from_run"] = json.loads(live_ptr).get("run_id")
        except Exception:
            result["from_run"] = "<unparseable>"
    if not apply:
        result["status"] = "DRY_RUN"
        return result
    def write_and_verify_pointer() -> None:
        if not kv_put(POINTER_KEY, target["pointer_text"]):
            raise RollbackError("pointer put failed - pointer state UNKNOWN (the put may have been applied), "
                                "classify the live bytes before re-running")
        if kv_get(POINTER_KEY) != target["pointer_text"]:
            raise RollbackError("pointer readback mismatch — state UNKNOWN, investigate before re-running")

    if approved is None:
        # Preserve the original manual mode and its exact single-write behavior.
        write_and_verify_pointer()
    else:
        # Rollout's pointer budget is one PUT. The historical committed pointer
        # may have a terminal newline; the CLI writes its canonical trimmed
        # content. Pin the EXACT bytes to be written in an isolated short-lived
        # staging directory while admission, launch and readback complete.
        try:
            source = SNAP_DIR / run_id / "objects.json"
            write_policy._safe_path(source)
            ledger_parent = sync.LEDGER.parent
            # _safe_path is a file guard (a directory operand is rejected);
            # inspect a prospective file under the ledger parent instead.
            write_policy._safe_path(ledger_parent / "rollback-stage.guard")
            ledger_parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix="rollback-approved-", dir=ledger_parent) as staging:
                stage = Path(staging)
                (stage / "objects.json").write_bytes(source.read_bytes())
                (stage / "pointer.raw.json").write_bytes(target["pointer_text"].encode("utf-8"))
                plan = products.write_plan(target["objects"], target["pointer"], {}, now(),
                                           sync.ATTEMPTS, sync.BLOB_REUSE_SECONDS)
                product = plan["assignment"][POINTER_KEY]
                counts = {"ranking": 0, "market": 0}
                counts[product] = 1
                budget = write_policy.PublicationWriteBudget(
                    sync.LEDGER.with_name("ranking-kv-write-budget.json"))
                approved.reserve_plan(stage, target["objects"], target["pointer_text"],
                                      counts, budget, ledger_parent / "approved-allowances", now())
                reservation = write_policy.PublicationWriteReservation(budget, counts)
                if not reservation.authorize(now()):
                    raise RollbackError("RECOVERY_DURABLE_RESERVATION_REFUSED")
                approved.check_launch(now(), product)
                # Consumed allowance and durable partition reservation are
                # never refunded, including an uncertain pointer PUT.
                if kv_put is wrangler_kv_put:
                    # Production CLI writer uses the EXACT same cap path as
                    # forward/retry/recovery; no second recording of the launch.
                    reservation.select(product)
                    with approved_recovery._sync_context(budget, reservation, approved):
                        write_and_verify_pointer()
                else:
                    # The injected dry-run/offline test KV double has no CLI
                    # launch to count; retain the original allowance accounting.
                    approved.record_launch(product)
                    write_and_verify_pointer()
        except AllowanceRejected as error:
            raise RollbackError("RECOVERY_" + error.reason) from None
        except (OSError, KeyError, ValueError, TypeError):
            raise RollbackError("RECOVERY_ALLOWANCE_PLAN_INVALID") from None
    result["status"] = "ROLLED_BACK"
    result["applied"] = True
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--target-run", required=True)
    ap.add_argument("--apply", action="store_true",
                    help="Actually rewrite snapshot:current (default: dry-run verify only)")
    ap.add_argument("--rollout-mode", action="store_true",
                    help="Require the one-use RECOVERY budget; never fall back to manual mode")
    ap.add_argument("--approved-allowance", type=Path,
                    help="Controller-approved purpose=RECOVERY one-use allowance (rollout only)")
    args = ap.parse_args(argv)
    try:
        out = rollback(args.target_run, apply=args.apply, rollout_mode=args.rollout_mode,
                       approved_allowance_path=args.approved_allowance)
    except RollbackError as e:
        print(f"ROLLBACK ABORT: {e}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())