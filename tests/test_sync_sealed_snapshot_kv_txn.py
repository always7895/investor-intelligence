"""Transaction tests for scripts/sync_sealed_snapshot_kv.py over a fake KV (no network, no credentials)."""
from __future__ import annotations
import json, shutil, sys, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts")); sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_sealed_snapshot_kv as SY  # noqa: E402
from sealed_kv_fakes import NETWORK, NOWRITE, OLD_POINTER, POINTER_KEY, Q_OK, RUN, WRITE_THEN_FAIL, FakeKV, Fixture, KvTestCase, make_cloud, cli_environment, rewrite_objects, rewrite_pointer, run_sy  # noqa: E402

PUT5 = (("put", "B1"), ("put", "B2"), ("put", "B3"), ("put", "S1"), ("put", "S2"))
GET5 = (("get", "B1"), ("get", "B2"), ("get", "B3"), ("get", "S1"), ("get", "S2"))
POINTER_PUT_GET = (("put", "POINTER"), ("get", "POINTER"))
HAPPY_OPS = PUT5 + GET5 + POINTER_PUT_GET
NEW5 = (("B1", "NEW"), ("B2", "NEW"), ("B3", "NEW"), ("S1", "NEW"), ("S2", "NEW"))
NEW5_PTR_CHG = (("B1", "NEW"), ("B2", "NEW"), ("B3", "NEW"), ("POINTER", "CHG"), ("S1", "NEW"), ("S2", "NEW"))
INPUT_INVALID = ("FAILED", "INPUT", "INPUT_INVALID", "NOT_ATTEMPTED")
TTLS = (("B1", 2592000), ("B2", 2592000), ("B3", 2592000), ("S1", 1209600), ("S2", 1209600), ("POINTER", None))

class SyRows(KvTestCase):
    lenient_put_gate = True
    def setUp(self):
        super().setUp(); self.kv = FakeKV({POINTER_KEY: OLD_POINTER}); self.ledger = self.tmp / "ledger/kv-blob-ledger.json"
        self.assertFalse(self.ledger.resolve().is_relative_to(ROOT.resolve()))

    def _reset(self):
        self.kv = FakeKV({POINTER_KEY: OLD_POINTER}); self.ledger.unlink(missing_ok=True)
        for d in ("runs", "cloud"): shutil.rmtree(self.tmp / d, ignore_errors=True)

    def fixture(self, **kwargs) -> Fixture:
        fx = Fixture(RUN, "sy", **kwargs); fx.write_to(self.tmp / "runs" / fx.run); return fx

    def sync(self, fx, seam="A", **kwargs): return run_sy(SY, self.kv, self.tmp / "runs" / fx.run, self.ledger, fx.names, seam=seam, **kwargs)

    def expected_store(self, fx) -> dict: return {**fx.store_bytes(), POINTER_KEY: fx.ptr_raw.encode("utf-8")}

    def test_TS_1_happy_path(self):
        fx = self.fixture(); r = self.sync(fx)
        self.assertRow(r.row(), (0, Q_OK, HAPPY_OPS, NEW5_PTR_CHG, True, False))
        self.assertGreater(max(i for i, op in enumerate(r.ops) if op == ("put", "POINTER")), max(i for i, op in enumerate(r.ops) if op[0] == "get" and op[1] != "POINTER"))
        self.assertEqual(r.puts, TTLS); self.assertEqual(self.kv.store, self.expected_store(fx))

    def test_TS_2_to_TS_5_failure_injection(self):
        cases = (
            ("TS_2_obj_nowrite", lambda fx: self.kv.fail_put(fx.key["B2"], 1, NOWRITE), (1, ("FAILED", "OBJECT_PUT", "NONE", "NOT_ATTEMPTED"), (("put", "B1"), ("put", "B2")), (("B1", "NEW"),), False, True)),
            ("TS_2b_obj_write_fail", lambda fx: self.kv.fail_put(fx.key["B2"], 1, WRITE_THEN_FAIL), (1, ("FAILED", "OBJECT_PUT", "NONE", "NOT_ATTEMPTED"), (("put", "B1"), ("put", "B2")), (("B1", "NEW"), ("B2", "NEW")), False, True)),
            ("TS_3_readback_altered", lambda fx: self.kv.corrupt_get(fx.key["B2"], 1, b"altered-body"), (1, ("FAILED", "OBJECT_READBACK", "READBACK_MISMATCH", "NOT_ATTEMPTED"), PUT5 + (("get", "B1"), ("get", "B2")), NEW5, False, True)),
            ("TS_3b_readback_missing", lambda fx: self.kv.missing_get(fx.key["B2"], 1), (1, ("FAILED", "OBJECT_READBACK", "NONE", "NOT_ATTEMPTED"), PUT5 + (("get", "B1"), ("get", "B2")), NEW5, False, True)),
            ("TS_4_ptr_nowrite", lambda fx: self.kv.fail_put(POINTER_KEY, 1, NOWRITE), (1, ("FAILED", "POINTER_PUT", "NONE", "ATTEMPTED_UNCONFIRMED"), PUT5 + GET5 + (("put", "POINTER"),), NEW5, False, True)),
            ("TS_4b_ptr_write_fail", lambda fx: self.kv.fail_put(POINTER_KEY, 1, WRITE_THEN_FAIL), (1, ("FAILED", "POINTER_PUT", "NONE", "ATTEMPTED_UNCONFIRMED"), PUT5 + GET5 + (("put", "POINTER"),), NEW5_PTR_CHG, False, True)),
            ("TS_5_ptr_readback_altered", lambda fx: self.kv.corrupt_get(POINTER_KEY, 1, b"altered-pointer"), (1, ("FAILED", "POINTER_READBACK", "READBACK_MISMATCH", "ATTEMPTED_UNCONFIRMED"), HAPPY_OPS, NEW5_PTR_CHG, False, True)),
        )
        for label, hook, expected in cases:
            with self.subTest(label):
                self._reset(); fx = self.fixture(); hook(fx); self.assertRow(self.sync(fx).row(), expected)

    def test_TS_6_second_run_reuses_blobs(self):
        fx = self.fixture(); first = self.sync(fx); self.assertRow(first.row(), (0, Q_OK, HAPPY_OPS, NEW5_PTR_CHG, True, False))
        second = self.sync(fx); self.assertRow(second.row(), (0, Q_OK, (("put", "S1"), ("put", "S2")) + GET5 + POINTER_PUT_GET, (), True, False))
        self.assertIn("OBJECTS_UPLOADED 2 BLOBS_REUSED 3", second.stdout.splitlines())

    def test_TS_7_rerun_after_failure(self):
        fx = self.fixture(); self.kv.fail_put(fx.key["B2"], 1, NOWRITE)
        self.assertRow(self.sync(fx).row(), (1, ("FAILED", "OBJECT_PUT", "NONE", "NOT_ATTEMPTED"), (("put", "B1"), ("put", "B2")), (("B1", "NEW"),), False, True))
        self.kv.clear_hooks()
        self.assertRow(self.sync(fx).row(), (0, Q_OK, HAPPY_OPS, (("B2", "NEW"), ("B3", "NEW"), ("POINTER", "CHG"), ("S1", "NEW"), ("S2", "NEW")), True, False))
        self.assertEqual(self.kv.store, self.expected_store(fx))

    def test_TS_8_network_failure_retries(self):
        fx = self.fixture(); self.kv.fail_put(fx.key["B1"], None, NETWORK); r = self.sync(fx, seam="B")
        self.assertRow(r.row("sleeps", "counters"), (1, ("FAILED", "OBJECT_PUT", "NETWORK_FAILURE", "NOT_ATTEMPTED"), (("put", "B1"), ("get", "B1")) * 3, (), False, True, (5.0, 10.0), (3, 3, 1)))
        self.assertEqual(len(r.argv_log), 6)

    def test_TS_1L_and_TS_9_input_validation_and_trailing_newlines(self):
        for suffix in ("\n", "\r"):
            with self.subTest(suffix=repr(suffix)):
                self._reset(); r = self.sync(self.fixture(s1_body='{"slot":"a"}' + suffix), seam="B")
                self.assertRow(r.row(), (1, INPUT_INVALID, (), (), False, False)); self.assertEqual((r.argv_log, r.record["run_id"]), ([], RUN))
        self._reset(); fx_emb = self.fixture(s1_body='{"slot":\n"a"}')
        self.assertRow(self.sync(fx_emb, seam="B").row(), (0, Q_OK, HAPPY_OPS, NEW5_PTR_CHG, True, False))
        self.assertEqual(self.kv.store[fx_emb.key["S1"]], b'{"slot":\n"a"}')
        bad_objs = (("9a_blob_body", lambda fx: {fx.key["B2"]: "edited blob body"}), ("9b_short_digest", lambda fx: {"blob:v1:abc123": "short digest body"}),
                    ("9c_unprefixed", lambda fx: {"unprefixed:key": "{}"}), ("9d_eq_prefix", lambda fx: {f"snapshot:{fx.run}:": "{}"}),
                    ("9e_foreign", lambda fx: {"snapshot:20261002T000000Z-0123456789cd:v213:a:latest": "{}"}), ("9f_pointer", lambda fx: {POINTER_KEY: "{}"}))
        for label, patch in bad_objs:
            with self.subTest(label):
                self._reset(); fx = self.fixture(); rewrite_objects(self.tmp / "runs" / fx.run, {**fx.objects, **patch(fx)})
                self.assertRow(self.sync(fx).row(), (1, INPUT_INVALID, (), (), False, False))
        self._reset(); fx_p = self.fixture(); rewrite_pointer(self.tmp / "runs" / fx_p.run, {**fx_p.pointer, "run_id": "not-a-run-id"})
        self.assertRow(self.sync(fx_p).row(), (1, INPUT_INVALID, (), (), False, False))

    def test_TS_10_cli_command_checks(self):
        def cli_row(**kw):
            self._reset(); fx = self.fixture(); cloud = make_cloud(self.tmp, "4.0.0", **{k: v for k, v in kw.items() if k != "node"})
            node = kw.get("node", self.tmp / "node-stub")
            if node == self.tmp / "node-stub": node.write_bytes(b"")
            with cli_environment(node), mock.patch.object(SY, "CLOUD_DIR", cloud): return fx, cloud, node, self.sync(fx, seam="B", real_cli=True)
        _, cloud, node, r = cli_row()
        self.assertRow(r.row(), (0, Q_OK, HAPPY_OPS, NEW5_PTR_CHG, True, False))
        self.assertEqual((r.argv_log[0][:2], len(r.argv_log)), ([str(Path(node).resolve()), str(cloud / "node_modules/wrangler/bin/wrangler.js")], 12))
        for label, kw in (("10a_declared", {"declared": "4.0.1"}), ("10b_installed", {"installed": "4.0.1"}), ("10c_no_cli", {"with_cli": False}), ("10d_bad_node", {"node": self.tmp / "no-such-node"})):
            with self.subTest(label):
                _, _, _, rr = cli_row(**kw)
                self.assertRow(rr.row("counters"), (1, ("FAILED", "OBJECT_PUT", "CLI_UNAVAILABLE", "NOT_ATTEMPTED"), (), (), False, True, (0, 0, None)))
                self.assertEqual(rr.argv_log, [])

    def test_TS_11_outcome_path(self):
        fx = self.fixture(); t_new = self.tmp / "outcome-new.json"; r = self.sync(fx, outcome_path=t_new)
        self.assertRow(r.row(), (0, Q_OK, HAPPY_OPS, NEW5_PTR_CHG, True, False)); self.assertEqual(json.loads(t_new.read_text("utf-8")), r.record)
        self._reset(); t_old = self.tmp / "outcome-old.json"; t_old.write_bytes(b"older result bytes")
        r_old = self.sync(self.fixture(), outcome_path=t_old)
        self.assertRow(r_old.row("counters"), (1, ("FAILED", "INPUT", "OUTCOME_WRITE_FAILED", "NOT_ATTEMPTED"), (), (), False, False, (0, 0, None)))
        self.assertEqual((self.kv.store[POINTER_KEY], t_old.read_bytes()), (OLD_POINTER, b"older result bytes"))
        self._reset(); t_miss = self.tmp / "missing-dir/outcome.json"
        self.assertRow(self.sync(self.fixture(), outcome_path=t_miss).row(), (1, ("FAILED", "INPUT", "OUTCOME_WRITE_FAILED", "NOT_ATTEMPTED"), (), (), False, False))
        self.assertFalse(t_miss.parent.exists())
        self._reset(); fx_late = self.fixture(); t_late = self.tmp / "outcome-late.json"
        with mock.patch.object(SY.json, "dump", side_effect=OSError("synthetic")): r_late = self.sync(fx_late, outcome_path=t_late)
        self.assertRow(r_late.row(), (1, ("FAILED", "COMPLETE", "OUTCOME_WRITE_FAILED", "READBACK_CONFIRMED"), HAPPY_OPS, NEW5_PTR_CHG, True, False))
        self.assertEqual((t_late.read_bytes(), self.kv.store[POINTER_KEY]), (b"", fx_late.ptr_raw.encode("utf-8")))

if __name__ == "__main__": unittest.main()
