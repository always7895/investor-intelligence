"""V343: option blobs in the v3.4.2 cycle. Offline only: fixtures, patched sync client, no network, no KV."""
from __future__ import annotations
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sealed_product_policy as products
import sync_sealed_snapshot_kv as sync
import v342_cadence as cadence
import v342_cycle as cycle
import v342_put_ledger as pl
import v342_sec_seal as seal

FIXTURE = ROOT / "tests/golive/fixtures/kv-prior/k013.bin"
OPT = json.dumps({"schema": "v213-options-v2", "generated_at": "2026-11-26T09:00:00Z", "options": {"AAOI": {}, "SIVE.ST": {}}}, separators=(",", ":"))
COV = json.dumps({"schema": "v213-options-coverage-v2", "generated_at": "2026-11-26T09:00:00Z"}, separators=(",", ":"))
QUOTES = json.dumps({"schema": "v213-quotes-v1"}, separators=(",", ":"))


def fresh_report(now: datetime) -> dict:
    report = json.loads(FIXTURE.read_bytes())
    stamp = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    report["coverage"]["sec_identity_retrieved_at"] = stamp
    report["coverage"]["sec_annual_retrieved_at"] = stamp
    return report


class SealPlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.report = fresh_report(self.now)
        out = self.base / "data/v342-sec-core/output"
        patches = [patch.object(seal, "SCRATCH", self.base), patch.object(seal, "OUT", out),
                   patch.object(seal, "OPTIONS_FILE", self.base / "data/v342-options/m.json"),
                   patch.object(seal, "OPTIONS_FILTERED", out / "filtered.json")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def run_dir(self, lazy, salt=""):
        directory, count = seal.write_run(self.report, b"report-bytes", self.now, lazy, salt)
        objects = json.loads((directory / "objects.json").read_text(encoding="utf-8"))
        pointer = json.loads((directory / "pointer.raw.json").read_text(encoding="utf-8"))
        return directory, objects, pointer, count

    def test_sec_only_run_has_15_objects_and_no_market_puts(self):
        _, objects, pointer, count = self.run_dir({})
        self.assertEqual((count, len(objects)), (15, 15))
        plan = products.write_plan(objects, pointer, {}, self.now, attempts=3)
        self.assertEqual(plan["counts"], {"ranking": 48, "market": 0})

    def test_option_run_has_17_objects_blobs_first_and_partitioned_plan(self):
        lazy = {"v213:options:v2": OPT, "v213:options-coverage:v1": COV}
        _, objects, pointer, count = self.run_dir(lazy)
        self.assertEqual((count, len(objects)), (17, 17))
        keys = list(objects)
        self.assertTrue(all(k.startswith("blob:v1:") for k in keys[:2]))
        self.assertFalse(any(k.startswith("blob:v1:") for k in keys[2:]))
        parts = products.parts(objects, pointer)
        self.assertEqual(set(parts["lazy"]), set(lazy))
        plan = products.write_plan(objects, pointer, {}, self.now, attempts=3)
        self.assertEqual(plan["counts"], {"ranking": 48, "market": 6})
        # 18 launches normal, 54 retry-inclusive per cycle, 162 per day: inside the 240 UTC-day PUT cap.
        self.assertLessEqual(3 * (plan["counts"]["ranking"] + plan["counts"]["market"]), pl.DAY_CAP)

    def test_blob_ledger_makes_blobs_reused_so_main_sync_puts_16(self):
        lazy = {"v213:options:v2": OPT, "v213:options-coverage:v1": COV}
        _, objects, pointer, _ = self.run_dir(lazy)
        ledger = {k[len("blob:v1:"):]: self.now.timestamp() for k in objects if k.startswith("blob:v1:")}
        plan = products.write_plan(objects, pointer, ledger, self.now, attempts=3)
        self.assertEqual(plan["counts"], {"ranking": 48, "market": 0})
        self.assertEqual(len(plan["reused"]), 2)

    def test_valid_plan_accepts_15_and_17_and_rejects_bad_partition_counts(self):
        for lazy, expect in (({}, 48), ({"v213:options:v2": OPT, "v213:options-coverage:v1": COV}, 48)):
            directory, *_ = self.run_dir(lazy, salt=str(len(lazy)))
            _, _, ranking = cycle.valid_plan(directory)
            self.assertEqual(ranking, expect)
        # 16 objects is never valid
        directory, objects, *_ = self.run_dir({}, salt="x")
        objects["extra"] = "x"
        (directory / "objects.json").write_text(json.dumps(objects), encoding="utf-8")
        with self.assertRaises(cycle.CycleDenied):
            cycle.valid_plan(directory)

    def test_option_lazy_filters_to_scope_drops_quotes_and_never_raises(self):
        doc = {"schema": "v213-market-observations-v2", "generated_at": "x",
               "options": {"AAOI": {}, "ZZZZ": {}, "SIVE.ST": {}}, "quotes": {}}
        seal.OPTIONS_FILE.parent.mkdir(parents=True)
        seal.OPTIONS_FILE.write_text(json.dumps(doc), encoding="utf-8")
        seen = {}

        def fake_bodies(path, now):
            seen.update(json.loads(Path(path).read_text(encoding="utf-8"))["options"])
            return {"v213:quotes:v1": QUOTES, "v213:options:v2": OPT}
        tickers = {row["ticker"] for row in self.report["universe"]}
        self.assertIn("AAOI", tickers)
        with patch.object(seal.pub, "lazy_market_bodies", fake_bodies), \
                patch.object(seal.pub, "lazy_options_coverage_body", return_value={"v213:options-coverage:v1": COV}):
            lazy = seal.option_lazy(self.report, self.now)
        self.assertEqual(set(lazy), {"v213:options:v2", "v213:options-coverage:v1"})
        self.assertEqual(set(seen), {"AAOI", "SIVE.ST"})
        with patch.object(seal.pub, "lazy_market_bodies", side_effect=RuntimeError("STAGE1F_OPTIONS_CAP_EXCEEDED")):
            self.assertEqual(seal.option_lazy(self.report, self.now), {})
        seal.OPTIONS_FILE.unlink()
        self.assertEqual(seal.option_lazy(self.report, self.now), {})
        # stale / rejected observations: the sealer returns no bodies
        seal.OPTIONS_FILE.write_text(json.dumps(doc), encoding="utf-8")
        with patch.object(seal.pub, "lazy_market_bodies", return_value={}):
            self.assertEqual(seal.option_lazy(self.report, self.now), {})


class BlobCapAndBoundsTests(SealPlanTests):
    def _shard_lazy(self, doc):
        seal.OPTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        seal.OPTIONS_FILE.write_text(json.dumps(doc), encoding="utf-8")

        def fake_bodies(path, now):
            return {"v213:options:v2": Path(path).read_text(encoding="utf-8")}
        with patch.object(seal.pub, "lazy_market_bodies", fake_bodies),                 patch.object(seal.pub, "lazy_options_coverage_body", return_value={"v213:options-coverage:v1": COV}):
            return seal.option_lazy(self.report, self.now)

    def test_options_are_sharded_into_at_most_three_bodies_of_100kb_in_priority_order(self):
        ranks = [r["ticker"] for r in self.report["ranks"]]
        tail = [r["ticker"] for r in self.report["universe"] if r["ticker"] not in ranks][:8]
        names = [*tail, ranks[3], ranks[0]]
        doc = {"schema": "v213-market-observations-v2", "generated_at": "x", "quotes": {},
               "options": {**{t: {"pad": "x" * 25_000} for t in names}, "SIVE.ST": {"pad": "x" * 25_000}}}
        lazy = self._shard_lazy(doc)
        self.assertEqual(set(lazy), {"v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2", "v213:options-coverage:v1"})
        shards = [json.loads(lazy[k])["options"] for k in seal.OPTION_SHARD_KEYS]
        for key in (*seal.OPTION_SHARD_KEYS, "v213:options-coverage:v1"):
            self.assertLessEqual(len(lazy[key].encode("utf-8")), seal.OPTION_BLOB_MAX_BYTES)
        self.assertEqual([len(s) for s in shards], [3, 3, 3])          # 3 x 25 KB per body; the two lowest-priority tickers drop
        self.assertEqual(shards[0], {ranks[0]: doc["options"][ranks[0]], ranks[3]: doc["options"][ranks[3]], tail[0]: doc["options"][tail[0]]})   # v3.5.8 U1: the US Top20 ranks in order, then the other US names
        self.assertTrue(set(shards[0]).isdisjoint(shards[1]) and set(shards[1]).isdisjoint(shards[2]))
        kept = set().union(*map(set, shards))
        self.assertNotIn("SIVE.ST", kept)                               # a non-US key never crowds a US name out: it is the first to drop
        self.assertNotIn(tail[-1], kept)
        self.assertEqual(len(names) + 1 - len(kept), 2)
        # a smaller document needs fewer shards and no empty shard is published
        doc["options"] = {"SIVE.ST": {"pad": "x" * 25_000}, ranks[0]: {"pad": "x" * 25_000}}
        self.assertEqual(set(self._shard_lazy(doc)), {"v213:options:v2", "v213:options-coverage:v1"})
        # one ticker alone above the cap: nothing fits, the option keys are dropped (the SEC core still publishes)
        doc["options"] = {"SIVE.ST": {"pad": "x" * 150_000}}
        self.assertEqual(self._shard_lazy(doc), {})

    def test_cycle_accepts_options_view_models_and_prices_and_rejects_one_more(self):
        # F1: 4 option blobs + 3 view models (v3.5.1: top20, company core, company deep) + price shards must pass valid_plan; the cap is the cadence constant, not a literal
        lazy = {"v213:options:v2": OPT, "v213:options:v2:s1": OPT.replace("AAOI", "AMD"), "v213:options:v2:s2": OPT.replace("AAOI", "MU"),
                "v213:options-coverage:v1": COV, "v213:vm:top20:v1": "{\"a\":1}", "v213:vm:company:v1": "{\"a\":2}", "v213:vm:company-deep:v1": "{\"a\":4}",
                "v213:vm:company:v1:s1": "{\"a\":5}", "v213:vm:company:v1:s2": "{\"a\":6}"}   # v3.5.8: the company view model may be 3 shards
        for n, market in enumerate(cadence.PRICE_MARKETS):
            lazy[f"v213:prices:v1:{market}"] = json.dumps({"schema": "v213-prices-v1", "market": market})
            blobs = len(lazy)
            directory, objects, pointer, count = self.run_dir(dict(lazy), salt=f"px{n}")
            if n < 6:
                continue                                   # fewer than 7 price shards is covered by the 7 and 9 cases
            plan = products.write_plan(objects, pointer, {}, self.now, attempts=3)
            self.assertEqual(plan["counts"]["market"], blobs * cadence.RETRY_ATTEMPTS)
            self.assertLessEqual(plan["counts"]["market"], cycle.MARKET_PUTS_MAX)
            self.assertEqual(cycle.valid_plan(directory)[2], 48, (n, blobs))       # 7, 8 and all 9 price shards: accepted
        self.assertEqual(blobs, cadence.CYCLE_BLOBS_MAX)
        lazy["v213:vm:company:v1:s3"] = "{\"a\":3}"                                    # the 19th blob
        directory, *_ = self.run_dir(lazy, salt="over")
        with self.assertRaises(cycle.CycleDenied):
            cycle.valid_plan(directory)

    def test_blob_ledger_and_plan_for_four_option_blobs_stay_inside_the_day_cap(self):
        lazy = {"v213:options:v2": OPT, "v213:options:v2:s1": OPT.replace("AAOI", "AMD"), "v213:options:v2:s2": OPT.replace("AAOI", "MU"),
                "v213:options-coverage:v1": COV}
        directory, objects, pointer, count = self.run_dir(lazy, salt="four")
        self.assertEqual((count, len(objects)), (19, 19))
        parts = products.parts(objects, pointer)
        self.assertEqual(set(parts["lazy"]), set(lazy))
        plan = products.write_plan(objects, pointer, {}, self.now, attempts=3)
        self.assertEqual(plan["counts"], {"ranking": 48, "market": 12})
        self.assertEqual(cycle.valid_plan(directory)[2], 48)
        # normal 16 + 4 = 20 PUTs per cycle; retry-inclusive 48 + 12 = 60 per cycle, 180 per day, inside the UTC-day PUT cap
        self.assertEqual(cycle.MARKET_PUTS_MAX, cadence.MARKET_PUTS_PER_CYCLE)
        self.assertLessEqual(3 * (plan["counts"]["ranking"] + plan["counts"]["market"]), pl.DAY_CAP)
        self.assertEqual(3 * (plan["counts"]["ranking"] + plan["counts"]["market"]), 180)
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "put-ledger.json"
            now = datetime(2026, 11, 26, 1, 1, tzinfo=timezone.utc)
            pl.init(ledger, now)
            self.assertTrue(all(pl.reserve(ledger, now) for _ in range(180)))
            self.assertEqual(pl.read(ledger, now)["used"], 180)

    def test_fixture_sizes_are_reported_and_far_below_the_cap(self):
        fx = json.loads((ROOT / "cloud/test/fixtures/v13-nordic-options.json").read_text(encoding="utf-8"))["both"]["options"]
        sizes = {k: len(json.dumps(v, ensure_ascii=False, separators=(",", ":")).encode()) for k, v in fx.items()}
        print("FIXTURE_OPTION_BYTES", sizes)
        self.assertTrue(all(0 < v < 4000 for v in sizes.values()))

    def test_worst_case_17_object_day_stays_inside_every_bound(self):
        # retry-inclusive worst case per cycle: ranking 16 x 3 = 48, non-ranking blobs 16 x 3 = 48 (4 options + 3 view models + 9 prices) -> 96 launches
        per_cycle = cadence.RANKING_PUTS_PER_CYCLE + cycle.MARKET_PUTS_MAX
        self.assertEqual((cadence.RANKING_PUTS_PER_CYCLE, cycle.MARKET_PUTS_MAX, per_cycle, cadence.PUTS_PER_CYCLE), (48, 54, 102, 102))
        self.assertLessEqual(3 * per_cycle, pl.DAY_CAP)                       # 306 <= 600 UTC-day PUT ledger cap
        self.assertLessEqual(cadence.RANKING_WORST + cadence.OTHER_PARTITIONS_WORST, cadence.ACCOUNT_CEILING)   # 240 + 630 = 870 <= 950
        self.assertLessEqual(cadence.RANKING_WORST + 3 * cycle.MARKET_PUTS_MAX, cadence.ACCOUNT_CEILING)
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "put-ledger.json"
            now = datetime(2026, 11, 26, 1, 1, tzinfo=timezone.utc)
            pl.init(ledger, now)
            self.assertTrue(all(pl.reserve(ledger, now) for _ in range(3 * per_cycle)))
            self.assertEqual(pl.read(ledger, now)["used"], 3 * per_cycle)
        # the first slot after deploy: a 17-object plan passes valid_plan with ranking exactly at the bound
        directory, *_ = self.run_dir({"v213:options:v2": OPT, "v213:options-coverage:v1": COV}, salt="first")
        self.assertEqual(cycle.valid_plan(directory)[2], 48)


class BlobPutReadbackTests(unittest.TestCase):
    def run_put(self, live_value):
        key = "blob:v1:" + "ab" * 32
        with TemporaryDirectory() as tmp:
            fp = Path(tmp) / "b.bin"
            fp.write_bytes(b"BODY")
            calls = []

            def fake(args):
                calls.append(args[:3])
                if args[:3] == ["kv", "key", "put"]:
                    return sync.subprocess.CompletedProcess(args, 1, "", "Upstream service unavailable [code: 7009]")
                return sync.subprocess.CompletedProcess(args, 0 if live_value is not None else 1, live_value or "", "")
            with patch.object(sync, "_run_cli", fake), patch.object(sync.time, "sleep", lambda s: None):
                ok = sync.client_put(key, fp, 100)
        return ok, calls

    def test_bytes_already_there_means_no_second_put(self):
        ok, calls = self.run_put("BODY")
        self.assertTrue(ok)
        self.assertEqual(calls.count(["kv", "key", "put"]), 1)

    def test_different_or_missing_bytes_still_retry_the_put(self):
        for live in ("OTHER", None):
            ok, calls = self.run_put(live)
            self.assertFalse(ok)
            self.assertEqual(calls.count(["kv", "key", "put"]), sync.ATTEMPTS)

    def test_non_blob_keys_are_never_read_back(self):
        with TemporaryDirectory() as tmp:
            fp = Path(tmp) / "b.bin"
            fp.write_bytes(b"X")
            calls = []

            def fake(args):
                calls.append(args[:3])
                return sync.subprocess.CompletedProcess(args, 1, "", "[code: 7009]")
            with patch.object(sync, "_run_cli", fake), patch.object(sync.time, "sleep", lambda s: None):
                self.assertFalse(sync.client_put("snapshot:run:k", fp))
        self.assertNotIn(["kv", "key", "get"], calls)


class BlobUploadAndCycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / "V213Runtime"
        (self.root / "scripts").mkdir(parents=True)
        (self.root / "scripts/v342_put_ledger.py").write_text("#", encoding="utf-8")
        self.now = datetime(2026, 11, 26, 9, 1, tzinfo=timezone.utc)
        self.primary = self.root / "data/v342-snapshots/20261126T090100Z-aaaaaaaaaaaa"
        self.fallback = self.root / "data/v342-snapshots/20261126T090100Z-bbbbbbbbbbbb"
        for run, n in ((self.primary, 17), (self.fallback, 15)):
            run.mkdir(parents=True)
            objects = {"blob:v1:%064x" % i: "b%d" % i for i in range(2)} if n == 17 else {}
            objects.update({"snapshot:x:k%d" % i: "v" for i in range(n - len(objects))})
            (run / "objects.json").write_text(json.dumps(objects), encoding="utf-8")
        out = self.root / "data/v342-sec-core/output"
        out.mkdir(parents=True)
        (out / "v342-seal-latest.json").write_text(json.dumps({
            "local_seal_relative": str(self.primary.relative_to(self.root)),
            "fallback_seal_relative": str(self.fallback.relative_to(self.root))}), encoding="utf-8")
        self.puts = []
        patches = [patch.object(sync, "LEDGER", self.base / "cache/kv-blob-ledger.json")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def blob_state(self, fail_put_at=None, bad_readback=False):
        def put(key, fp, ttl=None):
            self.puts.append(key)
            return fail_put_at is None or len(self.puts) != fail_put_at

        def get(key):
            return "tampered" if bad_readback else Path(self.root / "x").name and next(
                v for k, v in json.loads((self.primary / "objects.json").read_text(encoding="utf-8")).items() if k == key)
        return patch.object(sync, "client_put", put), patch.object(sync, "client_get", get)

    def upload(self, **kw):
        a, b = self.blob_state(**kw)
        with a, b, patch.object(cycle.put_ledger, "PutGate", return_value=object()):
            return cycle.upload_option_blobs(self.root, self.primary)

    def test_upload_success_writes_blob_ledger(self):
        self.assertTrue(self.upload())
        self.assertEqual(len(self.puts), 2)
        self.assertEqual(len(sync.load_ledger()), 2)

    def test_upload_failure_returns_false_and_leaves_no_ledger_entry(self):
        self.assertFalse(self.upload(fail_put_at=2))
        self.assertEqual(sync.load_ledger(), {})
        self.puts.clear()
        self.assertFalse(self.upload(bad_readback=True))
        self.assertEqual(sync.load_ledger(), {})

    def test_upload_gate_denied_returns_false(self):
        class Denied:
            now = staticmethod(lambda: datetime.now(timezone.utc))

            def permit(self):
                return False
        with patch.object(cycle.put_ledger, "PutGate", return_value=Denied()), \
                patch.object(sync, "client_put", side_effect=AssertionError("PUT launched")) as put:
            # client_put is patched, so the gate is only exercised inside the real _run_cli; here we prove a
            # raised WriteBudgetUnavailable is swallowed into False.
            put.side_effect = sync.WriteBudgetUnavailable("V342_PUT_GATE_STOP")
            self.assertFalse(cycle.upload_option_blobs(self.root, self.primary))

    def full_cycle(self, upload, options=True, sync_result=None, valid=None, patches=()):
        calls = []
        enabled = [patch.object(cycle, "runtime_root", return_value=self.root), patch.object(cycle, "config", return_value={}),
                   patch.object(cycle, "real_refresh", lambda _: calls.append("refresh")),
                   patch.object(cycle, "real_options", lambda _, **kw: calls.append("options") or options),
                   patch.object(cycle, "real_macro", lambda _, **kw: False),
                   patch.object(cycle, "real_assemble", lambda _: calls.append("assemble") or self.primary),
                   patch.object(cycle, "valid_plan", **({"side_effect": valid} if valid else {"return_value": ({}, "p", 48)})),
                   patch.object(cycle, "upload_option_blobs", lambda r, run: calls.append("blobs") or upload),
                   patch.object(cycle, "actual_sync", lambda r, run: calls.append("sync:" + run.name) or
                                (sync_result or {"status": "PUBLISHED_READBACK_CONFIRMED", "pointer_state": "READBACK_CONFIRMED", "real_sync": True})),
                   patch.object(cycle.clock, "now", return_value=self.now), *patches]
        for p in enabled:
            p.start()
            self.addCleanup(p.stop)
        pl.init(pl.ledger_path(self.root), self.now)
        pl.enable(self.root, self.now)
        return cycle.cycle(root=self.root, now=self.now), calls

    def test_blob_upload_ok_publishes_primary_17_object_seal(self):
        result, calls = self.full_cycle(upload=True)
        self.assertEqual(calls, ["refresh", "options", "assemble", "blobs", "sync:" + self.primary.name])
        self.assertTrue(result["options_published"])

    def test_blob_upload_failure_drops_options_and_still_publishes_sec_seal(self):
        result, calls = self.full_cycle(upload=False)
        self.assertEqual(calls[-1], "sync:" + self.fallback.name)
        self.assertEqual(result["status"], "PUBLISHED_READBACK_CONFIRMED")
        self.assertFalse(result["options_published"])

    def test_builder_failure_still_publishes_15_object_seal_without_blob_step(self):
        for run in (self.primary,):
            (run / "objects.json").write_text(json.dumps({"snapshot:x:k%d" % i: "v" for i in range(15)}), encoding="utf-8")
        result, calls = self.full_cycle(upload=True, options=False)
        self.assertEqual(calls, ["refresh", "options", "assemble", "sync:" + self.primary.name])
        self.assertFalse(result["options_published"])

    def test_real_options_is_best_effort_and_unguarded(self):
        seen = {}

        def fake_step(cmd, cwd, *, seconds):
            seen["cmd"], seen["seconds"] = cmd, seconds
            raise cycle.CycleDenied("V342_CHILD_STEP_FAILED")
        stale = self.root / "data/v342-options/market_quotes_options.json"
        stale.parent.mkdir(parents=True)
        stale.write_text("stale", encoding="utf-8")
        # hermetic: the offline harness exports V343_OPTIONS_DISABLED=1; this test is about the enabled path
        with patch.dict(cycle.os.environ), patch.object(cycle, "invoke_step", fake_step):
            cycle.os.environ.pop("V343_OPTIONS_DISABLED", None)
            self.assertFalse(cycle.real_options(self.root))
        self.assertFalse(stale.exists())
        self.assertIn("build_market_quotes_options.py", " ".join(seen["cmd"]))
        self.assertLessEqual(seen["seconds"], 1500)
        with patch.dict(cycle.os.environ), patch.object(cycle, "invoke_step", side_effect=cycle.subprocess.TimeoutExpired("x", 1)):
            cycle.os.environ.pop("V343_OPTIONS_DISABLED", None)
            self.assertFalse(cycle.real_options(self.root))
        # the slot budget only ever shortens the step
        with patch.dict(cycle.os.environ), patch.object(cycle, "invoke_step", fake_step):
            cycle.os.environ.pop("V343_OPTIONS_DISABLED", None)
            cycle.real_options(self.root, seconds=200)
            self.assertEqual(seen["seconds"], 200)
            cycle.real_options(self.root, seconds=99999)
            self.assertEqual(seen["seconds"], cycle.OPTIONS_STEP_SECONDS)

    def test_env_switch_only_skips_the_step(self):
        with patch.dict(cycle.os.environ, {"V343_OPTIONS_DISABLED": "1"}),                 patch.object(cycle, "invoke_step", side_effect=AssertionError("BUILDER_LAUNCHED")):
            self.assertFalse(cycle.real_options(self.root))

    def test_option_caused_plan_rejection_falls_back_to_the_15_object_seal_in_the_same_slot(self):
        def valid(run):
            if run == self.primary:
                raise cycle.CycleDenied("V342_SNAPSHOT_PLAN_INVALID")
            return ({}, "p", 48)
        result, calls = self.full_cycle(upload=True, valid=valid)
        self.assertEqual(calls, ["refresh", "options", "assemble", "sync:" + self.fallback.name])
        self.assertEqual(result["status"], "PUBLISHED_READBACK_CONFIRMED")
        self.assertFalse(result["options_published"])
        self.assertEqual(cadence.read_state(self.root / "data/v342-publication/cadence-state.json", self.now)["reserved_tries"], cadence.PUTS_PER_CYCLE)

    def test_plan_rejection_without_a_fallback_or_of_a_15_object_run_still_denies(self):
        def always(run):
            raise cycle.CycleDenied("V342_SNAPSHOT_PLAN_INVALID")
        (self.root / "data/v342-sec-core/output/v342-seal-latest.json").write_text(json.dumps({
            "local_seal_relative": str(self.primary.relative_to(self.root))}), encoding="utf-8")
        with self.assertRaisesRegex(cycle.CycleDenied, "V342_SNAPSHOT_PLAN_INVALID"):
            self.full_cycle(upload=True, valid=always)

    def test_option_plan_over_the_ranking_bound_also_falls_back(self):
        sizes = {self.primary: 49, self.fallback: 48}
        result, calls = self.full_cycle(upload=True, valid=lambda run: ({}, "p", sizes[run]))
        self.assertEqual(calls[-1], "sync:" + self.fallback.name)
        self.assertEqual(result["kv_plan_max"], 48)

    def timed(self, refresh=0, assemble=0):
        """Patches with a fake monotonic clock: real_refresh / real_assemble advance it by the given seconds."""
        import types
        clock = {"t": 0.0}
        fake_time = types.SimpleNamespace(monotonic=lambda: clock["t"], time=cycle.time.time)
        seen = []

        def do_refresh(_):
            clock["t"] += refresh

        def do_options(_, **kw):
            seen.append(kw.get("seconds"))
            return True

        def do_assemble(_):
            clock["t"] += assemble
            return self.primary
        return seen, [patch.object(cycle, "time", fake_time), patch.object(cycle, "real_refresh", do_refresh),
                      patch.object(cycle, "real_options", do_options), patch.object(cycle, "real_macro", lambda _, **kw: False),
                      patch.object(cycle, "real_assemble", do_assemble)]

    def test_slot_time_budget_gives_the_options_step_only_what_is_left(self):
        seen, patches = self.timed(refresh=500)
        self.full_cycle(upload=True, patches=patches)
        self.assertEqual(seen, [cycle.SLOT_BUDGET_SECONDS - cycle.TAIL_RESERVE_SECONDS - 500])
        # the worst-case chain stays inside the 55 min task limit: refresh 600 + options step + tail reserve
        self.assertLessEqual(600 + cycle.OPTIONS_STEP_SECONDS + cycle.TAIL_RESERVE_SECONDS, cycle.SLOT_BUDGET_SECONDS + 600)
        self.assertLess(cycle.SLOT_BUDGET_SECONDS, 55 * 60)

    def test_slot_time_budget_skips_the_options_step_when_refresh_used_it_up(self):
        seen, patches = self.timed(refresh=cycle.SLOT_BUDGET_SECONDS - cycle.TAIL_RESERVE_SECONDS)
        result, calls = self.full_cycle(upload=True, patches=patches)
        self.assertEqual(seen, [])
        self.assertEqual(result["status"], "PUBLISHED_READBACK_CONFIRMED")

    def test_slot_time_budget_past_the_deadline_publishes_the_sec_only_seal_without_blob_upload(self):
        seen, patches = self.timed(refresh=100, assemble=cycle.OPTIONS_PUBLISH_DEADLINE_SECONDS)
        result, calls = self.full_cycle(upload=True, patches=patches)
        self.assertNotIn("blobs", calls)
        self.assertEqual(calls[-1], "sync:" + self.fallback.name)
        self.assertFalse(result["options_published"])

    def test_guard_stays_on_for_sec_steps_only(self):
        text = (ROOT / "scripts/run_v342_sec_refresh.ps1").read_text(encoding="utf-8")
        self.assertIn('v342_guard', text)
        src = (ROOT / "scripts/v342_cycle.py").read_text(encoding="utf-8")
        self.assertNotIn("PYTHONPATH", src)


class CoverageAllShardsTests(unittest.TestCase):
    """V343-R2: the coverage object counts the observed rows of every option shard; the link still binds shard 0."""

    def test_observed_rows_span_all_shards_and_link_binds_shard_zero(self):
        sys.path.insert(0, str(ROOT / "tests"))
        import test_options_coverage_body as cov
        import publish_sealed_snapshot as publisher
        document = cov.admitted_options_document()
        shard0 = {"schema": document["schema"], "generated_at": document["generated_at"], "options": {"SYNTHUS00": document["options"]["SYNTHUS00"]}}
        shard1 = {**shard0, "options": {"SYNTHUS01": document["options"]["SYNTHUS01"]}}
        body0, body1 = cov.body_of(shard0), cov.body_of(shard1)
        with patch.object(cov.option_rights, "load_public_option_policy", return_value=cov.synthetic_policy()):
            alone = json.loads(publisher.lazy_options_coverage_body(body0, cov.NOW)[publisher.COVERAGE_KEY])
            both = json.loads(publisher.lazy_options_coverage_body(body0, cov.NOW, (body1,))[publisher.COVERAGE_KEY])
            skewed = json.loads(publisher.lazy_options_coverage_body(
                body0, cov.NOW, (cov.body_of({**shard1, "generated_at": "2026-09-30T16:59:00Z"}),))[publisher.COVERAGE_KEY])
        self.assertEqual((alone["observed"][0]["cycle_count"], alone["observed"][0]["ticker_key_count"]), (2, 1))
        self.assertEqual((both["observed"][0]["cycle_count"], both["observed"][0]["ticker_key_count"]), (4, 2))
        self.assertEqual(both["options_link"], {"key": "v213:options:v2", "sha256": cov.sha(body0), "utf8_bytes": len(body0.encode("utf-8"))})
        self.assertEqual((skewed["observed"], skewed["options_link"]), ([], None))   # a shard with another clock is unprovable

    def test_option_lazy_passes_the_other_shards_to_the_coverage_builder(self):
        seen = {}

        def coverage(first, now, extra=()):
            seen["extra"] = tuple(extra)
            return {"v213:options-coverage:v1": COV}
        case = BlobCapAndBoundsTests("test_options_are_sharded_into_at_most_three_bodies_of_100kb_in_priority_order")
        case.setUp()
        self.addCleanup(case.tmp.cleanup)
        ranks = [r["ticker"] for r in case.report["ranks"]]
        doc = {"schema": "v213-market-observations-v2", "generated_at": "x", "quotes": {},
               "options": {ranks[0]: {"pad": "x" * 60_000}, ranks[1]: {"pad": "x" * 60_000}, ranks[2]: {"pad": "x" * 60_000}}}
        seal.OPTIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        seal.OPTIONS_FILE.write_text(json.dumps(doc), encoding="utf-8")
        with patch.object(seal.pub, "lazy_market_bodies", lambda path, now: {"v213:options:v2": Path(path).read_text(encoding="utf-8")}),                 patch.object(seal.pub, "lazy_options_coverage_body", coverage):
            lazy = seal.option_lazy(case.report, case.now)
        self.assertEqual(seen["extra"], tuple(lazy[k] for k in seal.OPTION_SHARD_KEYS[1:]))
        self.assertEqual(len(seen["extra"]), 2)
        case.doCleanups()


if __name__ == "__main__":
    unittest.main()
