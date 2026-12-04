"""V343: option blobs in the v3.4.2 cycle. Offline only: fixtures, patched sync client, no network, no KV."""
from __future__ import annotations
import contextlib, json, shutil, sys, types, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import sealed_product_policy as products, sync_sealed_snapshot_kv as sync, v342_cadence as cadence, v342_cycle as cycle, v342_put_ledger as pl, v342_sec_seal as seal  # noqa: E402

FIXTURE = ROOT / "tests/golive/fixtures/kv-prior/k013.bin"
OPT = json.dumps({"schema": "v213-options-v2", "generated_at": "2026-11-26T09:00:00Z", "options": {"AAOI": {}, "SIVE.ST": {}}}, separators=(",", ":"))
COV = json.dumps({"schema": "v213-options-coverage-v2", "generated_at": "2026-11-26T09:00:00Z"}, separators=(",", ":"))
QUOTES = json.dumps({"schema": "v213-quotes-v1"}, separators=(",", ":"))

def fresh_report(now: datetime) -> dict:
    report = json.loads(FIXTURE.read_bytes()); stamp = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    report["coverage"]["sec_identity_retrieved_at"] = report["coverage"]["sec_annual_retrieved_at"] = stamp; return report

class SealPlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.base = Path(self.tmp.name)
        self.now = datetime.now(timezone.utc).replace(microsecond=0); self.report = fresh_report(self.now); out = self.base / "data/v342-sec-core/output"
        for p in (patch.object(seal, "SCRATCH", self.base), patch.object(seal, "OUT", out), patch.object(seal, "OPTIONS_FILE", self.base / "data/v342-options/m.json"), patch.object(seal, "OPTIONS_FILTERED", out / "filtered.json")):
            p.start(); self.addCleanup(p.stop)
    def run_dir(self, lazy, salt=""):
        d, count = seal.write_run(self.report, b"report-bytes", self.now, lazy, salt)
        return d, json.loads((d / "objects.json").read_text("utf-8")), json.loads((d / "pointer.raw.json").read_text("utf-8")), count
    def test_sec_and_option_run_counts_and_ledger_reuse(self):
        _, objects, pointer, count = self.run_dir({}, salt="sec")
        self.assertEqual(((count, len(objects)), products.write_plan(objects, pointer, {}, self.now, attempts=3)["counts"]), ((15, 15), {"ranking": 48, "market": 0}))
        lazy = {"v213:options:v2": OPT, "v213:options-coverage:v1": COV}; _, objects, pointer, count = self.run_dir(lazy, salt="opt"); keys = list(objects)
        self.assertEqual((count, len(objects)), (17, 17)); self.assertTrue(all(k.startswith("blob:v1:") for k in keys[:2])); self.assertFalse(any(k.startswith("blob:v1:") for k in keys[2:]))
        self.assertEqual(set(products.parts(objects, pointer)["lazy"]), set(lazy))
        plan = products.write_plan(objects, pointer, {}, self.now, attempts=3)
        self.assertEqual(plan["counts"], {"ranking": 48, "market": 6}); self.assertLessEqual(3 * (plan["counts"]["ranking"] + plan["counts"]["market"]), pl.DAY_CAP)
        ledger = {k[len("blob:v1:"):]: self.now.timestamp() for k in objects if k.startswith("blob:v1:")}
        rplan = products.write_plan(objects, pointer, ledger, self.now, attempts=3)
        self.assertEqual((rplan["counts"], len(rplan["reused"])), ({"ranking": 48, "market": 0}, 2))
    def test_valid_plan_accepts_15_and_17_and_rejects_bad_partition_counts(self):
        for lazy, expect in (({}, 48), ({"v213:options:v2": OPT, "v213:options-coverage:v1": COV}, 48)):
            d, *_ = self.run_dir(lazy, salt=str(len(lazy))); self.assertEqual(cycle.valid_plan(d)[2], expect)
        d, objects, *_ = self.run_dir({}, salt="x"); objects["extra"] = "x"; (d / "objects.json").write_text(json.dumps(objects), "utf-8")
        with self.assertRaises(cycle.CycleDenied): cycle.valid_plan(d)
    def test_option_lazy_filters_to_scope_drops_quotes_and_never_raises(self):
        doc = {"schema": "v213-market-observations-v2", "generated_at": "x", "options": {"AAOI": {}, "ZZZZ": {}, "SIVE.ST": {}}, "quotes": {}}
        seal.OPTIONS_FILE.parent.mkdir(parents=True); seal.OPTIONS_FILE.write_text(json.dumps(doc), "utf-8"); seen = {}
        def fake_bodies(path, now): seen.update(json.loads(Path(path).read_text("utf-8"))["options"]); return {"v213:quotes:v1": QUOTES, "v213:options:v2": OPT}
        self.assertIn("AAOI", {row["ticker"] for row in self.report["universe"]})
        with patch.object(seal.pub, "lazy_market_bodies", fake_bodies), patch.object(seal.pub, "lazy_options_coverage_body", return_value={"v213:options-coverage:v1": COV}): lazy = seal.option_lazy(self.report, self.now)
        self.assertEqual((set(lazy), set(seen)), ({"v213:options:v2", "v213:options-coverage:v1"}, {"AAOI", "SIVE.ST"}))
        with patch.object(seal.pub, "lazy_market_bodies", side_effect=RuntimeError("STAGE1F_OPTIONS_CAP_EXCEEDED")): self.assertEqual(seal.option_lazy(self.report, self.now), {})
        seal.OPTIONS_FILE.unlink(); self.assertEqual(seal.option_lazy(self.report, self.now), {})
        seal.OPTIONS_FILE.write_text(json.dumps(doc), "utf-8")
        with patch.object(seal.pub, "lazy_market_bodies", return_value={}): self.assertEqual(seal.option_lazy(self.report, self.now), {})

class BlobCapAndBoundsTests(SealPlanTests):
    def _shard_lazy(self, doc):
        seal.OPTIONS_FILE.parent.mkdir(parents=True, exist_ok=True); seal.OPTIONS_FILE.write_text(json.dumps(doc), "utf-8")
        with patch.object(seal.pub, "lazy_market_bodies", lambda p, n: {"v213:options:v2": Path(p).read_text("utf-8")}), patch.object(seal.pub, "lazy_options_coverage_body", return_value={"v213:options-coverage:v1": COV}):
            return seal.option_lazy(self.report, self.now)
    def test_options_are_sharded_into_at_most_three_bodies_of_100kb_in_priority_order(self):
        ranks = [r["ticker"] for r in self.report["ranks"]]; tail = [r["ticker"] for r in self.report["universe"] if r["ticker"] not in ranks][:8]; names = [*tail, ranks[3], ranks[0]]
        doc = {"schema": "v213-market-observations-v2", "generated_at": "x", "quotes": {}, "options": {**{t: {"pad": "x" * 25_000} for t in names}, "SIVE.ST": {"pad": "x" * 25_000}}}
        lazy = self._shard_lazy(doc); self.assertEqual(set(lazy), {"v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2", "v213:options-coverage:v1"})
        shards = [json.loads(lazy[k])["options"] for k in seal.OPTION_SHARD_KEYS]
        for key in (*seal.OPTION_SHARD_KEYS, "v213:options-coverage:v1"): self.assertLessEqual(len(lazy[key].encode("utf-8")), seal.OPTION_BLOB_MAX_BYTES)
        self.assertEqual(([len(s) for s in shards], shards[0]), ([3, 3, 3], {ranks[0]: doc["options"][ranks[0]], ranks[3]: doc["options"][ranks[3]], tail[0]: doc["options"][tail[0]]}))
        self.assertTrue(set(shards[0]).isdisjoint(shards[1]) and set(shards[1]).isdisjoint(shards[2])); kept = set().union(*map(set, shards))
        self.assertNotIn("SIVE.ST", kept); self.assertNotIn(tail[-1], kept); self.assertEqual(len(names) + 1 - len(kept), 2)
        doc["options"] = {"SIVE.ST": {"pad": "x" * 25_000}, ranks[0]: {"pad": "x" * 25_000}}; self.assertEqual(set(self._shard_lazy(doc)), {"v213:options:v2", "v213:options-coverage:v1"})
        doc["options"] = {"SIVE.ST": {"pad": "x" * 150_000}}; self.assertEqual(self._shard_lazy(doc), {})
    def test_cycle_accepts_options_view_models_and_prices_and_rejects_one_more(self):
        lazy = {"v213:options:v2": OPT, "v213:options:v2:s1": OPT.replace("AAOI", "AMD"), "v213:options:v2:s2": OPT.replace("AAOI", "MU"), "v213:options-coverage:v1": COV,
                "v213:vm:top20:v1": "{\"a\":1}", "v213:vm:company:v1": "{\"a\":2}", "v213:vm:company-deep:v1": "{\"a\":4}", "v213:vm:company:v1:s1": "{\"a\":5}", "v213:vm:company:v1:s2": "{\"a\":6}"}
        for n, market in enumerate(cadence.PRICE_MARKETS):
            lazy[f"v213:prices:v1:{market}"] = json.dumps({"schema": "v213-prices-v1", "market": market}); blobs = len(lazy)
            d, objects, pointer, _ = self.run_dir(dict(lazy), salt=f"px{n}")
            if n < 6: continue
            plan = products.write_plan(objects, pointer, {}, self.now, attempts=3)
            self.assertEqual(plan["counts"]["market"], blobs * cadence.RETRY_ATTEMPTS); self.assertLessEqual(plan["counts"]["market"], cycle.MARKET_PUTS_MAX); self.assertEqual(cycle.valid_plan(d)[2], 48, (n, blobs))
        self.assertEqual(blobs, cadence.CYCLE_BLOBS_MAX); lazy["v213:vm:company:v1:s3"] = "{\"a\":3}"; d, *_ = self.run_dir(lazy, salt="over")
        with self.assertRaises(cycle.CycleDenied): cycle.valid_plan(d)
    def test_four_option_blobs_worst_case_and_fixture_bounds(self):
        lazy = {"v213:options:v2": OPT, "v213:options:v2:s1": OPT.replace("AAOI", "AMD"), "v213:options:v2:s2": OPT.replace("AAOI", "MU"), "v213:options-coverage:v1": COV}
        d, objects, pointer, count = self.run_dir(lazy, salt="four"); plan = products.write_plan(objects, pointer, {}, self.now, attempts=3)
        self.assertEqual(((count, len(objects)), set(products.parts(objects, pointer)["lazy"]), plan["counts"], cycle.valid_plan(d)[2], cycle.MARKET_PUTS_MAX, 3 * (plan["counts"]["ranking"] + plan["counts"]["market"])),
                         ((19, 19), set(lazy), {"ranking": 48, "market": 12}, 48, cadence.MARKET_PUTS_PER_CYCLE, 180))
        self.assertLessEqual(180, pl.DAY_CAP); per_cycle = cadence.RANKING_PUTS_PER_CYCLE + cycle.MARKET_PUTS_MAX
        self.assertEqual((cadence.RANKING_PUTS_PER_CYCLE, cycle.MARKET_PUTS_MAX, per_cycle, cadence.PUTS_PER_CYCLE), (48, 54, 102, 102))
        self.assertLessEqual(3 * per_cycle, pl.DAY_CAP); self.assertLessEqual(cadence.RANKING_WORST + cadence.OTHER_PARTITIONS_WORST, cadence.ACCOUNT_CEILING); self.assertLessEqual(cadence.RANKING_WORST + 3 * cycle.MARKET_PUTS_MAX, cadence.ACCOUNT_CEILING)
        for total in (180, 3 * per_cycle):
            with TemporaryDirectory() as tmp:
                ledger, now = Path(tmp) / "put-ledger.json", datetime(2026, 11, 26, 1, 1, tzinfo=timezone.utc); pl.init(ledger, now)
                self.assertTrue(all(pl.reserve(ledger, now) for _ in range(total))); self.assertEqual(pl.read(ledger, now)["used"], total)
        d, *_ = self.run_dir({"v213:options:v2": OPT, "v213:options-coverage:v1": COV}, salt="first"); self.assertEqual(cycle.valid_plan(d)[2], 48)
        fx = json.loads((ROOT / "cloud/test/fixtures/v13-nordic-options.json").read_text("utf-8"))["both"]["options"]
        sizes = {k: len(json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode()) for k, v in fx.items()}; print("FIXTURE_OPTION_BYTES", sizes)
        self.assertTrue(all(0 < v < 4000 for v in sizes.values()))

class BlobPutReadbackTests(unittest.TestCase):
    def run_put(self, live_value):
        key = "blob:v1:" + "ab" * 32
        with TemporaryDirectory() as tmp:
            fp = Path(tmp) / "b.bin"; fp.write_bytes(b"BODY"); calls = []
            def fake(args):
                calls.append(args[:3])
                return sync.subprocess.CompletedProcess(args, 1, "", "Upstream service unavailable [code: 7009]") if args[:3] == ["kv", "key", "put"] else sync.subprocess.CompletedProcess(args, 0 if live_value is not None else 1, live_value or "", "")
            with patch.object(sync, "_run_cli", fake), patch.object(sync.time, "sleep", lambda s: None): ok = sync.client_put(key, fp, 100)
        return ok, calls
    def test_put_readback_paths_and_non_blob_skip(self):
        ok, calls = self.run_put("BODY"); self.assertEqual((ok, calls.count(["kv", "key", "put"])), (True, 1))
        for live in ("OTHER", None): ok, calls = self.run_put(live); self.assertEqual((ok, calls.count(["kv", "key", "put"])), (False, sync.ATTEMPTS))
        with TemporaryDirectory() as tmp:
            fp = Path(tmp) / "b.bin"; fp.write_bytes(b"X"); calls = []
            with patch.object(sync, "_run_cli", lambda args: calls.append(args[:3]) or sync.subprocess.CompletedProcess(args, 1, "", "[code: 7009]")), patch.object(sync.time, "sleep", lambda s: None):
                self.assertFalse(sync.client_put("snapshot:run:k", fp))
            self.assertNotIn(["kv", "key", "get"], calls)

class BlobUploadAndCycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.base = Path(self.tmp.name); self.root = self.base / "V213Runtime"
        (self.root / "scripts").mkdir(parents=True); (self.root / "scripts/v342_put_ledger.py").write_text("#", "utf-8"); self.now = datetime(2026, 11, 26, 9, 1, tzinfo=timezone.utc)
        self.primary, self.fallback = self.root / "data/v342-snapshots/20261126T090100Z-aaaaaaaaaaaa", self.root / "data/v342-snapshots/20261126T090100Z-bbbbbbbbbbbb"
        for run, n in ((self.primary, 17), (self.fallback, 15)):
            run.mkdir(parents=True); objects = {f"blob:v1:{i:064x}": f"b{i}" for i in range(2)} if n == 17 else {}
            objects.update({f"snapshot:x:k{i}": "v" for i in range(n - len(objects))}); (run / "objects.json").write_text(json.dumps(objects), "utf-8")
        out = self.root / "data/v342-sec-core/output"; out.mkdir(parents=True)
        (out / "v342-seal-latest.json").write_text(json.dumps({"local_seal_relative": str(self.primary.relative_to(self.root)), "fallback_seal_relative": str(self.fallback.relative_to(self.root))}), "utf-8")
        self.puts = []; p = patch.object(sync, "LEDGER", self.base / "cache/kv-blob-ledger.json"); p.start(); self.addCleanup(p.stop)
    def upload(self, fail_put_at=None, bad_readback=False):
        def put(key, fp, ttl=None): self.puts.append(key); return fail_put_at is None or len(self.puts) != fail_put_at
        def get(key): return "tampered" if bad_readback else json.loads((self.primary / "objects.json").read_text("utf-8"))[key]
        with patch.object(sync, "client_put", put), patch.object(sync, "client_get", get), patch.object(cycle.put_ledger, "PutGate", return_value=object()):
            return cycle.upload_option_blobs(self.root, self.primary)
    def full_cycle(self, upload, options=True, sync_result=None, valid=None, patches=()):
        calls = []; shutil.rmtree(self.root / "data/v342-publication", ignore_errors=True); pl.ledger_path(self.root).unlink(missing_ok=True)
        pl.init(pl.ledger_path(self.root), self.now); pl.enable(self.root, self.now)
        ps = [patch.object(cycle, "runtime_root", return_value=self.root), patch.object(cycle, "config", return_value={}), patch.object(cycle, "real_refresh", lambda _: calls.append("refresh")),
              patch.object(cycle, "real_options", lambda _, **kw: calls.append("options") or options), patch.object(cycle, "real_macro", lambda _, **kw: False),
              patch.object(cycle, "real_assemble", lambda _: calls.append("assemble") or self.primary), patch.object(cycle, "valid_plan", **({"side_effect": valid} if valid else {"return_value": ({}, "p", 48)})),
              patch.object(cycle, "upload_option_blobs", lambda r, run: calls.append("blobs") or upload),
              patch.object(cycle, "actual_sync", lambda r, run: calls.append("sync:" + run.name) or (sync_result or {"status": "PUBLISHED_READBACK_CONFIRMED", "pointer_state": "READBACK_CONFIRMED", "real_sync": True})),
              patch.object(cycle.clock, "now", return_value=self.now), *patches]
        with contextlib.ExitStack() as st:
            for p in ps: st.enter_context(p)
            return cycle.cycle(root=self.root, now=self.now), calls
    def timed(self, refresh=0, assemble=0):
        clk, seen = {"t": 0.0}, []; fake_time = types.SimpleNamespace(monotonic=lambda: clk["t"], time=cycle.time.time)
        def do_r(_): clk["t"] += refresh
        def do_o(_, **kw): seen.append(kw.get("seconds")); return True
        def do_a(_): clk["t"] += assemble; return self.primary
        return seen, [patch.object(cycle, "time", fake_time), patch.object(cycle, "real_refresh", do_r), patch.object(cycle, "real_options", do_o), patch.object(cycle, "real_macro", lambda _, **kw: False), patch.object(cycle, "real_assemble", do_a)]
    def test_upload_success_failure_and_gate_denied(self):
        self.assertTrue(self.upload()); self.assertEqual((len(self.puts), len(sync.load_ledger())), (2, 2))
        sync.LEDGER.unlink(missing_ok=True); self.puts.clear(); self.assertFalse(self.upload(fail_put_at=2)); self.assertEqual(sync.load_ledger(), {})
        self.puts.clear(); self.assertFalse(self.upload(bad_readback=True)); self.assertEqual(sync.load_ledger(), {})
        class Denied:
            now = staticmethod(lambda: datetime.now(timezone.utc))
            def permit(self): return False
        with patch.object(cycle.put_ledger, "PutGate", return_value=Denied()), patch.object(sync, "client_put", side_effect=sync.WriteBudgetUnavailable("V342_PUT_GATE_STOP")):
            self.assertFalse(cycle.upload_option_blobs(self.root, self.primary))
    def test_cycle_upload_ok_and_failure_paths(self):
        res, calls = self.full_cycle(upload=True); self.assertEqual((calls, res["options_published"]), (["refresh", "options", "assemble", "blobs", "sync:" + self.primary.name], True))
        res, calls = self.full_cycle(upload=False); self.assertEqual((calls[-1], res["status"], res["options_published"]), ("sync:" + self.fallback.name, "PUBLISHED_READBACK_CONFIRMED", False))
        (self.primary / "objects.json").write_text(json.dumps({f"snapshot:x:k{i}": "v" for i in range(15)}), "utf-8")
        res, calls = self.full_cycle(upload=True, options=False); self.assertEqual((calls, res["options_published"]), (["refresh", "options", "assemble", "sync:" + self.primary.name], False))
    def test_real_options_best_effort_env_switch_and_guard(self):
        seen = {}; stale = self.root / "data/v342-options/market_quotes_options.json"; stale.parent.mkdir(parents=True); stale.write_text("stale", "utf-8")
        def fake_step(cmd, cwd, *, seconds): seen["cmd"], seen["seconds"] = cmd, seconds; raise cycle.CycleDenied("V342_CHILD_STEP_FAILED")
        with patch.dict(cycle.os.environ), patch.object(cycle, "invoke_step", fake_step):
            cycle.os.environ.pop("V343_OPTIONS_DISABLED", None); self.assertFalse(cycle.real_options(self.root))
            self.assertFalse(stale.exists()); self.assertIn("build_market_quotes_options.py", " ".join(seen["cmd"])); self.assertLessEqual(seen["seconds"], 1500)
            cycle.real_options(self.root, seconds=200); self.assertEqual(seen["seconds"], 200); cycle.real_options(self.root, seconds=99999); self.assertEqual(seen["seconds"], cycle.OPTIONS_STEP_SECONDS)
        with patch.dict(cycle.os.environ), patch.object(cycle, "invoke_step", side_effect=cycle.subprocess.TimeoutExpired("x", 1)):
            cycle.os.environ.pop("V343_OPTIONS_DISABLED", None); self.assertFalse(cycle.real_options(self.root))
        with patch.dict(cycle.os.environ, {"V343_OPTIONS_DISABLED": "1"}), patch.object(cycle, "invoke_step", side_effect=AssertionError("BUILDER_LAUNCHED")): self.assertFalse(cycle.real_options(self.root))
        self.assertIn("v342_guard", (ROOT / "scripts/run_v342_sec_refresh.ps1").read_text("utf-8")); self.assertNotIn("PYTHONPATH", (ROOT / "scripts/v342_cycle.py").read_text("utf-8"))
    def test_plan_rejections_and_fallback(self):
        res, calls = self.full_cycle(upload=True, valid=lambda r: (_ for _ in ()).throw(cycle.CycleDenied("V342_SNAPSHOT_PLAN_INVALID")) if r == self.primary else ({}, "p", 48))
        self.assertEqual((calls, res["status"], res["options_published"], cadence.read_state(self.root / "data/v342-publication/cadence-state.json", self.now)["reserved_tries"]),
                         (["refresh", "options", "assemble", "sync:" + self.fallback.name], "PUBLISHED_READBACK_CONFIRMED", False, cadence.PUTS_PER_CYCLE))
        sizes = {self.primary: 49, self.fallback: 48}; res, calls = self.full_cycle(upload=True, valid=lambda r: ({}, "p", sizes[r]))
        self.assertEqual((calls[-1], res["kv_plan_max"]), ("sync:" + self.fallback.name, 48))
        (self.root / "data/v342-sec-core/output/v342-seal-latest.json").write_text(json.dumps({"local_seal_relative": str(self.primary.relative_to(self.root))}), "utf-8")
        with self.assertRaisesRegex(cycle.CycleDenied, "V342_SNAPSHOT_PLAN_INVALID"): self.full_cycle(upload=True, valid=lambda r: (_ for _ in ()).throw(cycle.CycleDenied("V342_SNAPSHOT_PLAN_INVALID")))
    def test_slot_time_budget_paths(self):
        seen, ps = self.timed(refresh=500); self.full_cycle(upload=True, patches=ps)
        self.assertEqual(seen, [cycle.SLOT_BUDGET_SECONDS - cycle.TAIL_RESERVE_SECONDS - 500])
        self.assertLessEqual(600 + cycle.OPTIONS_STEP_SECONDS + cycle.TAIL_RESERVE_SECONDS, cycle.SLOT_BUDGET_SECONDS + 600); self.assertLess(cycle.SLOT_BUDGET_SECONDS, 55 * 60)
        seen, ps = self.timed(refresh=cycle.SLOT_BUDGET_SECONDS - cycle.TAIL_RESERVE_SECONDS); res, _ = self.full_cycle(upload=True, patches=ps)
        self.assertEqual((seen, res["status"]), ([], "PUBLISHED_READBACK_CONFIRMED"))
        _, ps = self.timed(refresh=100, assemble=cycle.OPTIONS_PUBLISH_DEADLINE_SECONDS); res, calls = self.full_cycle(upload=True, patches=ps)
        self.assertNotIn("blobs", calls); self.assertEqual((calls[-1], res["options_published"]), ("sync:" + self.fallback.name, False))

class CoverageAllShardsTests(unittest.TestCase):
    def test_observed_rows_span_all_shards_and_link_binds_shard_zero(self):
        sys.path.insert(0, str(ROOT / "tests")); import publish_sealed_snapshot as publisher, test_options_coverage_body as cov
        doc = cov.admitted_options_document(); s0 = {"schema": doc["schema"], "generated_at": doc["generated_at"], "options": {"SYNTHUS00": doc["options"]["SYNTHUS00"]}}
        s1 = {**s0, "options": {"SYNTHUS01": doc["options"]["SYNTHUS01"]}}; b0, b1 = cov.body_of(s0), cov.body_of(s1)
        with patch.object(cov.option_rights, "load_public_option_policy", return_value=cov.synthetic_policy()):
            alone = json.loads(publisher.lazy_options_coverage_body(b0, cov.NOW)[publisher.COVERAGE_KEY])
            both = json.loads(publisher.lazy_options_coverage_body(b0, cov.NOW, (b1,))[publisher.COVERAGE_KEY])
            skewed = json.loads(publisher.lazy_options_coverage_body(b0, cov.NOW, (cov.body_of({**s1, "generated_at": "2026-09-30T16:59:00Z"}),))[publisher.COVERAGE_KEY])
        self.assertEqual(((alone["observed"][0]["cycle_count"], alone["observed"][0]["ticker_key_count"]), (both["observed"][0]["cycle_count"], both["observed"][0]["ticker_key_count"]),
                          both["options_link"], (skewed["observed"], skewed["options_link"])),
                         ((2, 1), (4, 2), {"key": "v213:options:v2", "sha256": cov.sha(b0), "utf8_bytes": len(b0.encode("utf-8"))}, ([], None)))
    def test_option_lazy_passes_the_other_shards_to_the_coverage_builder(self):
        seen = {}; coverage = lambda first, now, extra=(): seen.__setitem__("extra", tuple(extra)) or {"v213:options-coverage:v1": COV}
        case = BlobCapAndBoundsTests("test_options_are_sharded_into_at_most_three_bodies_of_100kb_in_priority_order"); case.setUp(); self.addCleanup(case.tmp.cleanup)
        ranks = [r["ticker"] for r in case.report["ranks"]]
        doc = {"schema": "v213-market-observations-v2", "generated_at": "x", "quotes": {}, "options": {ranks[i]: {"pad": "x" * 60_000} for i in range(3)}}
        seal.OPTIONS_FILE.parent.mkdir(parents=True, exist_ok=True); seal.OPTIONS_FILE.write_text(json.dumps(doc), "utf-8")
        with patch.object(seal.pub, "lazy_market_bodies", lambda p, n: {"v213:options:v2": Path(p).read_text("utf-8")}), patch.object(seal.pub, "lazy_options_coverage_body", coverage):
            lazy = seal.option_lazy(case.report, case.now)
        self.assertEqual((seen["extra"], len(seen["extra"])), (tuple(lazy[k] for k in seal.OPTION_SHARD_KEYS[1:]), 2)); case.doCleanups()

if __name__ == "__main__": unittest.main()