"""v3.4.7 T11a: all-SEC universe classifier, score, weekly job (incremental, resumable, deadline, rate) and lookup shards. Synthetic filers, no network."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sec_universe_t11a as t11  # noqa: E402
import v345_collect as offslot  # noqa: E402

NOW = datetime(2026, 11, 28, 3, 20, tzinfo=timezone.utc)
MAPPING = t11.load_mapping()
ENDS = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]


def row(end, val, form="10-Q"):
    start = (date.fromisoformat(end) - timedelta(days=89)).isoformat()
    return {"start": start, "end": end, "val": val, "filed": (date.fromisoformat(end) + timedelta(days=35)).isoformat(), "form": form, "fp": "Q"}


def facts(revenue, gross=None, rd=None, end_shift=0):
    ends = ENDS[-len(revenue):]
    node = lambda vals: {"units": {"USD": [row(e, v) for e, v in zip(ends, vals)]}}  # noqa: E731
    out = {"us-gaap": {"Revenues": node(revenue)}}
    if gross:
        out["us-gaap"]["GrossProfit"] = node(gross)
    if rd:
        out["us-gaap"]["ResearchAndDevelopmentExpense"] = node(rd)
    return {"cik": 1, "facts": out}


GROWER = facts([100e6, 110e6, 125e6, 150e6, 190e6, 250e6, 330e6], gross=[40e6, 45e6, 55e6, 70e6, 95e6, 130e6, 180e6], rd=[10e6] * 7)
FLAT = facts([100e6, 100e6, 101e6, 99e6, 100e6, 100e6, 101e6], gross=[30e6] * 7, rd=[5e6] * 7)
LOWMARGIN = facts([100e6] * 7, gross=[5e6] * 7, rd=[0.5e6] * 7)
TEXT_MEMORY = "item 1. business we make dram and nand flash and high bandwidth memory (hbm) products for data centers. item 1a. risk factors"
TOC_THEN_BODY = "table of contents item 1. business 3 item 1a. risk factors 9 item 1. business we sell dram, nand and hbm memory. item 1a. risk factors dram"


class ClassifierTests(unittest.TestCase):
    def metrics(self, doc):
        return t11.facts_metrics(doc, 1, NOW.date())

    def test_layer_assigned_by_sic_item1_keywords_and_gate(self):
        m = self.metrics(GROWER)
        self.assertEqual(t11.classify("3674", t11.item1_text(TEXT_MEMORY.encode()), m, MAPPING),
                         {"layer": "memory", "state": "LAYERED", "basis": "SIC+ITEM1+GATE", "hits": 4})
        self.assertEqual(t11.classify("3674", "we make shoes", m, MAPPING)["state"], "CANDIDATE_NOT_ASSIGNED")
        self.assertEqual(t11.classify("5812", None, m, MAPPING)["state"], "OUT_OF_SCOPE_SIC")
        self.assertEqual(t11.classify("3674", TEXT_MEMORY, None, MAPPING)["state"], "CANDIDATE_NO_FINANCIALS")
        self.assertEqual(t11.classify("3674", TEXT_MEMORY, self.metrics(LOWMARGIN), MAPPING)["state"], "CANDIDATE_NOT_ASSIGNED")  # margin and R&D gate

    def test_no_text_is_assigned_only_when_the_sic_names_one_layer(self):
        m = self.metrics(GROWER)
        self.assertEqual(t11.classify("3674", None, m, MAPPING)["state"], "CANDIDATE_AMBIGUOUS_NO_TEXT")   # SIC 3674 is in six layers
        self.assertEqual(t11.classify("3585", None, {**m, "revenue_ttm": 5e8}, MAPPING)["basis"], "SIC_ONLY+GATE")

    def test_item1_skips_the_table_of_contents(self):
        text = t11.item1_text(TOC_THEN_BODY.encode())
        self.assertTrue(text.startswith("item 1. business we sell dram"))
        self.assertNotIn("risk factors dram", text)

    def test_needs_text_only_for_gate_passing_candidates(self):
        self.assertTrue(t11.needs_text("3674", self.metrics(GROWER), MAPPING))
        self.assertFalse(t11.needs_text("3674", self.metrics(LOWMARGIN), MAPPING))
        self.assertFalse(t11.needs_text("5812", self.metrics(GROWER), MAPPING))

    def test_mapping_covers_every_layer_and_gate(self):
        layers = {layer["id"] for layer in json.loads((ROOT / "config" / "bottleneck-layers-v3.json").read_text(encoding="utf-8"))["layers"]}
        self.assertEqual(set(MAPPING["layers"]), layers)
        for row_ in MAPPING["layers"].values():
            self.assertIn(row_["gate"], MAPPING["gates"])
            self.assertTrue(row_["sic"] and len(row_["keywords"]) >= MAPPING["min_hits_default"])


class ScoreTests(unittest.TestCase):
    def test_growth_scores_above_flat_and_a_missing_basis_is_zero_and_unranked(self):
        grower, flat = t11.score(t11.facts_metrics(GROWER, 1, NOW.date())), t11.score(t11.facts_metrics(FLAT, 1, NOW.date()))
        self.assertGreater(grower[0], flat[0])
        self.assertEqual(t11.score(None), (0.0, "NO_REVENUE_BASIS", {}))
        recs = {f"{i:010d}": t11.build_record(i, f"T{i}", "N", "3674", m, TEXT_MEMORY, MAPPING, "2026-11-28") for i, m in
                ((1, t11.facts_metrics(GROWER, 1, NOW.date())), (2, t11.facts_metrics(FLAT, 2, NOW.date())), (3, None))}
        self.assertEqual([r["c"] for r in t11.ranked(recs)], [1, 2])
        stale = t11.facts_metrics(GROWER, 1, NOW.date() + timedelta(days=500))
        self.assertTrue(stale["stale"])
        self.assertEqual(t11.ranked({"x": t11.build_record(4, "T4", "N", "3674", stale, TEXT_MEMORY, MAPPING, "d")}), [])


def universe_doc(n):
    return json.dumps({str(i): {"cik_str": 1000 + i, "ticker": f"T{i}", "title": f"Name {i}"} for i in range(n)}).encode()


class JobTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "runtime"
        (self.root / "scripts").mkdir(parents=True)
        self.cache = Path(self.tmp.name) / "Cache" / "sec_companyfacts"
        (self.cache / "ciks").mkdir(parents=True)
        self.calls: list[str] = []
        self.sleeps: list[float] = []

    def tearDown(self):
        self.tmp.cleanup()

    def put_universe(self, n):
        self.n = n
        (self.cache / "company_tickers.json").write_bytes(universe_doc(n))
        for i in range(n):
            if i % 5 != 4:   # every fifth filer has no companyfacts
                (self.cache / "ciks" / f"CIK{1000 + i:010d}.json").write_text(json.dumps({**(GROWER if i % 2 == 0 else FLAT), "cik": 1000 + i}), encoding="utf-8")

    def fetch(self, fail=()):
        def go(url):
            self.calls.append(url)
            if url == offslot.SEC_TICKERS_URL:
                return universe_doc(self.n)
            if "/submissions/" in url:
                cik = int(url.rsplit("CIK", 1)[1][:10])
                if cik in fail:
                    raise OSError("HTTP 500")
                return json.dumps({"cik": cik, "name": f"Co {cik}", "sic": "3674" if cik % 2 == 0 else "5812",
                                   "filings": {"recent": {"form": ["8-K", "10-K"], "accessionNumber": ["0000000001-26-000001", "0000000001-26-000002"], "primaryDocument": ["a.htm", "b.htm"]}}}).encode()
            return TEXT_MEMORY.encode()
        return go

    def run_job(self, **kw):
        limiter = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: sum(self.sleeps), sleep_fn=self.sleeps.append)
        return offslot.collect_sec_universe(self.root, NOW, fetch=kw.pop("fetch", None) or self.fetch(), limiter=limiter, cache_dir=self.cache, macro=kw.pop("macro", {}), **kw)

    def test_full_cycle_classifies_everything_then_skips_until_a_record_is_a_week_old(self):
        self.put_universe(40)
        res = self.run_job()
        self.assertEqual((res["status"], res["processed"], res["complete"]), ("OK", 40, True))
        payload = offslot.load_fresh_cache(self.root, "sec_universe", NOW)["payload"]
        summary = payload["summary"]
        self.assertEqual((summary["universe"], summary["classified"], summary["classified_pct"]), (40, 40, 100.0))
        self.assertGreater(summary["layers"]["memory"], 0)
        records = payload["records"]
        self.assertEqual(records[f"{1000:010d}"]["st"], "LAYERED")              # SIC 3674 + grower + keywords
        self.assertEqual(records[f"{1004:010d}"]["sb"], "NO_REVENUE_BASIS")      # no companyfacts: still classified by SIC, scored 0, unranked
        self.assertEqual(records[f"{1001:010d}"]["st"], "OUT_OF_SCOPE_SIC")
        self.assertEqual(self.run_job()["status"], "SKIPPED_FRESH")
        self.assertEqual(sum(1 for url in self.calls if "/submissions/" in url), 40)   # the second run made no request
        self.assertIn("v213:universe:v1:s0", offslot.load_fresh_cache(self.root, "sec_universe_shards", NOW)["payload"])

    def test_rate_stays_under_8_requests_per_second(self):
        self.put_universe(20)
        res = self.run_job()
        self.assertEqual(res["requests"], len(self.calls))
        self.assertGreaterEqual(sum(self.sleeps), (len(self.calls) - 1) / 8.0 - 1e-9)   # every request was spaced by >= 1/8 s

    def test_resumes_with_the_remaining_records_and_stops_at_the_deadline(self):
        self.put_universe(30)
        first = self.run_job(max_items=12)
        self.assertEqual((first["processed"], first["complete"], first["remaining"]), (12, False, 18))
        seen = len(self.calls)
        second = self.run_job()
        self.assertEqual((second["processed"], second["complete"]), (18, True))
        self.assertEqual(len([u for u in self.calls[seen:] if "/submissions/" in u]), 18)   # nothing is fetched twice
        ticks = iter(range(100))
        stopped = self.run_job(force=True, deadline=5.0, clock_fn=lambda: next(ticks))
        self.assertEqual((stopped["processed"], stopped["complete"]), (5, True))   # deadline 5 ticks; records of the earlier cycles keep it complete

    def test_failed_submissions_are_retried_then_named(self):
        self.put_universe(10)
        bad = {1003}
        for expected in ("FETCH_FAILED", "FETCH_FAILED", "NO_SUBMISSIONS"):
            res = self.run_job(fetch=self.fetch(fail=bad), force=True) if expected != "FETCH_FAILED" or self.calls else self.run_job(fetch=self.fetch(fail=bad))
            records = offslot.load_fresh_cache(self.root, "sec_universe", NOW)["payload"]["records"]
            self.assertEqual(records[f"{1003:010d}"]["st"], expected)
        self.assertEqual(res["status"], "PARTIAL")
        self.assertIsNone(offslot.load_fresh_cache(self.root, "sec_universe", NOW)["payload"]["summary"].get("missing"))

    def test_weekly_refresh_stopped_by_the_deadline_is_partial_and_keeps_the_last_complete_rotation(self):
        self.put_universe(30)
        self.assertTrue(self.run_job()["complete"])
        first = offslot.load_fresh_cache(self.root, "sec_universe", NOW)["payload"]
        self.assertTrue(first["rotation"]["companies"]["rows"])
        later = NOW + timedelta(days=8)   # every record is now older than the 7-day floor
        ticks = iter(range(100))
        res = offslot.collect_sec_universe(self.root, later, fetch=self.fetch(), limiter=offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: sum(self.sleeps), sleep_fn=self.sleeps.append),
                                           cache_dir=self.cache, macro={}, deadline=5.0, clock_fn=lambda: next(ticks))
        self.assertEqual((res["status"], res["processed"], res["complete"]), ("PARTIAL", 5, False))
        part = offslot.load_fresh_cache(self.root, "sec_universe", later)["payload"]
        self.assertFalse(part["complete"])
        self.assertEqual(part["rotation"]["companies"]["rows"], first["rotation"]["companies"]["rows"])   # not dropped
        self.assertIn("v213:universe:v1:s0", offslot.load_fresh_cache(self.root, "sec_universe_shards", later)["payload"])

    def test_one_transient_failure_keeps_the_good_record_and_the_rotation_then_a_retry_completes(self):
        self.put_universe(10)
        self.assertTrue(self.run_job()["complete"])
        good = offslot.load_fresh_cache(self.root, "sec_universe", NOW)["payload"]["records"][f"{1002:010d}"]
        later = NOW + timedelta(days=8)
        run = lambda fail: offslot.collect_sec_universe(self.root, later, fetch=self.fetch(fail=fail), limiter=offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: sum(self.sleeps), sleep_fn=self.sleeps.append),  # noqa: E731
                                                       cache_dir=self.cache, macro={})
        res = run({1002})
        payload = offslot.load_fresh_cache(self.root, "sec_universe", later)["payload"]
        self.assertEqual((res["status"], res["failed"], res["complete"]), ("PARTIAL", 1, False))
        self.assertEqual(({k: v for k, v in payload["records"][f"{1002:010d}"].items() if k != "f"}), good)      # last good record kept, one failure counted
        self.assertTrue(payload["rotation"]["companies"]["rows"])
        again = run(set())
        self.assertEqual((again["status"], again["complete"]), ("OK", True))

    def test_gate_labels_ranks_as_a_proxy_until_the_anchor_audit_passes(self):
        summary = {"layered_pct": 7.7}
        low, high = t11.gate(summary, {"anchors": 40, "same_layer_pct": 30.0}), t11.gate(summary, {"anchors": 40, "same_layer_pct": 70.0})
        self.assertEqual((low["pass"], low["label"]), (False, "SEC 分數代理，未經人工層級驗證"))
        self.assertEqual((high["pass"], high["label"]), (True, None))
        self.assertFalse(t11.gate(summary, {})["pass"])
        self.put_universe(20)
        self.run_job()
        payload = offslot.load_fresh_cache(self.root, "sec_universe", NOW)["payload"]
        self.assertEqual(payload["rotation"]["companies"]["label"], t11.PROXY_LABEL)   # the synthetic universe holds no anchors
        self.assertEqual(payload["gate"]["layered_pct"], payload["summary"]["layered_pct"])

    def test_lookup_shards_are_eight_small_bodies_with_one_row_per_company(self):
        records = {f"{i:010d}": t11.build_record(i, f"TK{i}", "Company number %d" % i, "3674", t11.facts_metrics(GROWER, i, NOW.date()), TEXT_MEMORY, MAPPING, "d") for i in range(8000)}
        shards = t11.lookup_shards(records)
        self.assertEqual(len(shards), t11.SHARDS)
        self.assertLess(max(len(body.encode("utf-8")) for body in shards.values()), 150_000)
        self.assertEqual(sum(len(json.loads(body)["rows"]) for body in shards.values()), 8000)
        self.assertEqual(t11.shard_of("tk5"), t11.shard_of("TK5"))

    def test_anchor_audit_reports_misses(self):
        records = {f"{1:010d}": {"l": "memory", "st": "LAYERED"}, f"{2:010d}": {"l": None, "st": "CANDIDATE_NOT_ASSIGNED"}}
        audit = t11.anchor_audit(records, {"MU": 1, "SNDK": 2})
        self.assertEqual((audit["anchors"], audit["same_layer"]), (2, 1))
        self.assertEqual(audit["misses"][0]["symbol"], "SNDK")


if __name__ == "__main__":
    unittest.main()
