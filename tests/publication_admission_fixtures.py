"""Synthetic sealed operands and guarded native-CLI seam for admission tests."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_sealed_snapshot as publisher
import sealed_product_policy as products
import sync_sealed_snapshot_kv as sync
from rollout_schedule_evidence import SCHEDULE_NAME, VerifiedLaunch
import top20_carry_forward as carry
from sealed_kv_fakes import FakeKV, KvTestCase, POINTER_KEY

NOW = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)


def raw(document) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def stamp(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


class Clock(datetime):
    instant = NOW

    @classmethod
    def now(cls, tz=None):
        return cls.instant.astimezone(tz) if tz else cls.instant.replace(tzinfo=None)


def sealed_run(root: Path, now: datetime, *, reverse=False) -> Path:
    symbols = [f"S{index:02d}" for index in range(20)]
    if reverse:
        symbols.reverse()
    ranking = {"schema": "v213-bottleneck-top20-v3-sealed", "generated_at": stamp(now),
               "top": [{"rank": index + 1, "symbol": symbol} for index, symbol in enumerate(symbols)]}
    run = now.strftime("%Y%m%dT%H%M%SZ") + "-" + sha(raw(ranking))[:12]
    core = {key: raw({"synthetic": key}).decode() for key in publisher.OBJECT_KEYS}
    core[publisher.MACRO_KEY] = raw({"synthetic": "macro"}).decode()
    core[products.PIPELINE_KEY] = stamp(now)
    report = {"generated_at": stamp(now), "records": [
        {"rank": index + 1, "ticker": symbol} for index, symbol in enumerate(symbols)]}
    core["v213:top20-report:latest"] = raw(report).decode()
    lazy = {publisher.BOTTLENECK_V3_KEY: raw(ranking).decode(),
            "v213:quotes:v1": raw({"generated_at": stamp(now), "synthetic": "quotes"}).decode(),
            "v213:identity:v2:sym:S": raw({"generated_at": stamp(now), "synthetic": "identity"}).decode()}
    bodies = {**core, **lazy}
    manifest = {"schema_version": 1, "contract_id": "v213-stored-snapshot-v1", "run_id": run,
                "transaction_id": "0" * 32, "generated_at": stamp(now), "public_data_as_of": stamp(now),
                "provider_scope": "public_only", "owner_watchlist_inherited": False,
                "objects": {key: {"sha256": sha(value.encode()), "utf8_bytes": len(value.encode())}
                            for key, value in bodies.items()}}
    seal = raw(manifest).decode()
    pointer = {"schema_version": 2, "run_id": run, "transaction_id": "0" * 32, "seal_sha256": sha(seal.encode()),
               "public_data_as_of": stamp(now), "promoted_at": stamp(now), "provider_scope": "public_only",
               "owner_watchlist_inherited": False}
    objects = {f"snapshot:{run}:{key}": value for key, value in core.items()}
    objects.update({"blob:v1:" + sha(value.encode()): value for value in lazy.values()})
    objects[f"snapshot:{run}:{publisher.SEAL_KEY}"] = seal
    directory = root / run
    directory.mkdir(parents=True)
    (directory / "objects.json").write_bytes(raw(objects))
    (directory / "pointer.raw.json").write_bytes(raw(pointer))
    # Real product validation, not a mocked validator.
    products.parts(objects, pointer)
    if carry.ranking_from_objects(objects, pointer) is None:
        raise AssertionError("SYNTHETIC_RANKING_NOT_VALID")
    return directory


class AdmissionCase(KvTestCase):
    def setUp(self):
        super().setUp()
        Clock.instant = NOW
        self.snapshots = self.tmp / "snapshots"
        self.old = sealed_run(self.snapshots, NOW - timedelta(hours=1))
        carry.confirm_snapshot(self.old)
        self.old_confirmation = (self.snapshots / carry.CONFIRMED_NAME).read_bytes()
        self.candidate = sealed_run(self.snapshots, NOW, reverse=True)
        objects = json.loads((self.old / "objects.json").read_bytes())
        self.kv = FakeKV({**{key: value.encode() for key, value in objects.items()},
                          POINTER_KEY: (self.old / "pointer.raw.json").read_bytes()})
        self.ledger = self.tmp / "cache" / "kv-blob-ledger.json"
        self.allowance = self.tmp / "allowance.json"
        self.approval = self.allowance_document(self.candidate)
        self.allowance.write_bytes(raw(self.approval))
        self.schedule_trigger = NOW - timedelta(seconds=30)
        self.schedule_launch = NOW
        self.proof_path = self.tmp / "synthetic-process-proof"
        self.proof_path.write_bytes(b"synthetic-only-nonproduction-launch")
        launch_patch = mock.patch.object(sync.rollout_evidence, "load_verified_launch",
                                         side_effect=self.verified_launch)
        launch_patch.start()
        self.addCleanup(launch_patch.stop)
        self.patches = []
        for name, value in (
                ("LEDGER", self.ledger), ("datetime", Clock), ("TOTAL_ATTEMPTS", 0), ("PUT_ATTEMPTS", 0),
                ("ACTIVE_WRITE_BUDGET", None), ("ACTIVE_WRITE_RESERVATION", None),
                ("ACTIVE_APPROVED_ALLOWANCE", None), ("LAST_ADMISSION_REASON", None),
                ("LAST_CALL", {"attempts": 0, "exit_code": None, "error_category": "NONE"}),
                ("LAST_CALL_DETAIL", {"http_status": None, "provider_code": None}), ("LAST_ERROR", [])):
            patcher = mock.patch.object(sync, name, value)
            patcher.start(); self.addCleanup(patcher.stop)

    def allowance_document(self, directory, purpose="ROLLOUT"):
        trigger = NOW - timedelta(seconds=30)
        return {"schema": "publication-allowance-v1", "purpose": purpose, "utc_day": NOW.date().isoformat(),
                "valid_from": stamp(trigger),
                **({"schedule_slot": {"task_name": SCHEDULE_NAME, "trigger_utc": stamp(trigger)}}
                   if purpose == "ROLLOUT" else {}),
                "valid_until": stamp(NOW + (timedelta(seconds=4500 - 30) if purpose == "ROLLOUT"
                                          else timedelta(minutes=25))),
                **({"signed_at": stamp(NOW - timedelta(minutes=2)),
                    "evidence_observed_at": stamp(NOW - timedelta(minutes=8)),
                    "refresh_timeout_seconds": 1800, "post_seal_budget_seconds": 2100,
                    "margin_seconds": 600} if purpose == "ROLLOUT" else {}),
                "approved_r" if purpose == "ROLLOUT" else "approved_b": 1000,
                "account_allowance": 1000, "partition_allowance": {"ranking": 400, "market": 600},
                "objects_sha256": sha((directory / "objects.json").read_bytes()),
                "pointer_sha256": sha((directory / "pointer.raw.json").read_bytes()),
                # v3.4.5+: an approved PUT needs the signed account counter.
                "put_cap": {"schema": "G2_DAILY_PUT_CAP_V1", "utc_day": NOW.date().isoformat(), "baseline_u": 0, "ceiling": 950}}

    def verified_launch(self, ledger_dir):
        return VerifiedLaunch(SCHEDULE_NAME, self.schedule_trigger, self.schedule_launch,
                              self.proof_path, sha(self.proof_path.read_bytes()))

    def write_approval(self, *, sync_slot=True):
        if "put_cap" in self.approval:
            self.approval["put_cap"]["utc_day"] = self.approval["utc_day"]  # the signed cap must name the approval day
        if sync_slot and self.approval["purpose"] == "ROLLOUT":
            self.approval["schedule_slot"]["trigger_utc"] = self.approval["valid_from"]
        self.allowance.write_bytes(raw(self.approval))

    @contextlib.contextmanager
    def transport(self):
        # The inherited guard rejects every real subprocess. This explicit fake
        # recognizes KV argv and runs entirely in memory; _cli_command is never real.
        with mock.patch.object(sync, "_cli_command", return_value=["synthetic-kv"]), \
                mock.patch.object(sync.subprocess, "run", side_effect=self.kv.fake_run), \
                mock.patch.object(sync.time, "sleep", return_value=None), \
                mock.patch.object(sync.time, "time", side_effect=lambda: Clock.instant.timestamp()), \
                contextlib.redirect_stdout(io.StringIO()):
            yield

    def publish(self, *, required=True, path="default"):
        record = sync._outcome("SYNC")
        with self.transport():
            code = sync.sync_run(self.candidate, record, require_approved_allowance=required,
                                 approved_allowance=self.allowance if path == "default" else path)
        sync.validate_outcome_wire(record)
        return code, record

    def counts(self):
        objects = json.loads((self.candidate / "objects.json").read_bytes())
        pointer = json.loads((self.candidate / "pointer.raw.json").read_bytes())
        plan = products.write_plan(objects, pointer, {}, NOW, sync.ATTEMPTS, sync.BLOB_REUSE_SECONDS)
        # Allowance mode reserves one PUT per non-reused object and the pointer plus two shared retries per active partition (sync_run).
        counts = {"ranking": 0, "market": 0}
        for key in objects:
            if key not in plan["reused"]:
                counts[plan["assignment"][key]] += 1
        counts[plan["assignment"]["snapshot:current"]] += 1
        return {part: total + (2 if total else 0) for part, total in counts.items()}

    def assert_refused(self, reason, **kwargs):
        before = dict(self.kv.store)
        code, record = self.publish(**kwargs)
        self.assertEqual((code, record["status"], record.get("admission_reason")), (1, "FAILED", reason))
        self.assertEqual(record["pointer_state"], "NOT_ATTEMPTED")
        self.assertEqual(self.kv.puts, [])
        self.assertEqual(self.kv.store, before)
        return record
