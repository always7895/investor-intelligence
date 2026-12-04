"""v3.4.7 T11a: all-SEC universe classifier, score, weekly job and lookup shards. Synthetic filers, no network."""
from __future__ import annotations

import json, sys, tempfile, unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import sec_universe_t11a as t11, v345_collect as offslot  # noqa: E402

NOW, MAPPING = datetime(2026, 11, 28, 3, 20, tzinfo=timezone.utc), t11.load_mapping()
ENDS = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
def row(end, val, form="10-Q"):
    return {"start": (date.fromisoformat(end) - timedelta(days=89)).isoformat(), "end": end, "val": val, "filed": (date.fromisoformat(end) + timedelta(days=35)).isoformat(), "form": form, "fp": "Q"}
def facts(revenue, gross=None, rd=None, end_shift=0):
    ends = ENDS[-len(revenue):]; node = lambda vals: {"units": {"USD": [row(e, v) for e, v in zip(ends, vals)]}}
    return {"cik": 1, "facts": {"us-gaap": {"Revenues": node(revenue), **({"GrossProfit": node(gross)} if gross else {}), **({"ResearchAndDevelopmentExpense": node(rd)} if rd else {})}}}
GROWER = facts([100e6, 110e6, 125e6, 150e6, 190e6, 250e6, 330e6], gross=[40e6, 45e6, 55e6, 70e6, 95e6, 130e6, 180e6], rd=[10e6] * 7)
FLAT = facts([100e6, 100e6, 101e6, 99e6, 100e6, 100e6, 101e6], gross=[30e6] * 7, rd=[5e6] * 7)
LOWMARGIN = facts([100e6] * 7, gross=[5e6] * 7, rd=[0.5e6] * 7)
TEXT_MEMORY = "item 1. business we make dram and nand flash and high bandwidth memory (hbm) products for data centers. item 1a. risk factors"
TOC_THEN_BODY = "table of contents item 1. business 3 item 1a. risk factors 9 item 1. business we sell dram, nand and hbm memory. item 1a. risk factors dram"
universe_doc = lambda n: json.dumps({str(i): {"cik_str": 1000 + i, "ticker": f"T{i}", "title": f"Name {i}"} for i in range(n)}).encode()

class ClassifierTests(unittest.TestCase):
    metrics = staticmethod(lambda doc: t11.facts_metrics(doc, 1, NOW.date()))
    def test_layer_assignment_text_and_mapping(self):
        m = self.metrics(GROWER)
        self.assertEqual(t11.classify("3674", t11.item1_text(TEXT_MEMORY.encode()), m, MAPPING), {"layer": "memory", "state": "LAYERED", "basis": "SIC+ITEM1+GATE", "hits": 4})
        for sic, txt, met, st in (("3674", "we make shoes", m, "CANDIDATE_NOT_ASSIGNED"), ("5812", None, m, "OUT_OF_SCOPE_SIC"), ("3674", TEXT_MEMORY, None, "CANDIDATE_NO_FINANCIALS"), ("3674", TEXT_MEMORY, self.metrics(LOWMARGIN), "CANDIDATE_NOT_ASSIGNED"), ("3674", None, m, "CANDIDATE_AMBIGUOUS_NO_TEXT")):
            self.assertEqual(t11.classify(sic, txt, met, MAPPING)["state"], st)
        self.assertEqual(t11.classify("3585", None, {**m, "revenue_ttm": 5e8}, MAPPING)["basis"], "SIC_ONLY+GATE")
        text = t11.item1_text(TOC_THEN_BODY.encode())
        self.assertTrue(text.startswith("item 1. business we sell dram") and "risk factors dram" not in text)
        self.assertEqual((t11.needs_text("3674", m, MAPPING), t11.needs_text("3674", self.metrics(LOWMARGIN), MAPPING), t11.needs_text("5812", m, MAPPING)), (True, False, False))
        layers = {l["id"] for l in json.loads((ROOT / "config/bottleneck-layers-v3.json").read_text(encoding="utf-8"))["layers"]}
        self.assertEqual(set(MAPPING["layers"]), layers)
        for r in MAPPING["layers"].values(): self.assertTrue(r["gate"] in MAPPING["gates"] and r["sic"] and len(r["keywords"]) >= MAPPING["min_hits_default"])

class ScoreTests(unittest.TestCase):
    def test_growth_score_ranking_and_stale(self):
        self.assertGreater(t11.score(t11.facts_metrics(GROWER, 1, NOW.date()))[0], t11.score(t11.facts_metrics(FLAT, 1, NOW.date()))[0])
        self.assertEqual(t11.score(None), (0.0, "NO_REVENUE_BASIS", {}))
        recs = {f"{i:010d}": t11.build_record(i, f"T{i}", "N", "3674", m, TEXT_MEMORY, MAPPING, "2026-11-28") for i, m in ((1, t11.facts_metrics(GROWER, 1, NOW.date())), (2, t11.facts_metrics(FLAT, 2, NOW.date())), (3, None))}
        self.assertEqual([r["c"] for r in t11.ranked(recs)], [1, 2])
        stale = t11.facts_metrics(GROWER, 1, NOW.date() + timedelta(days=500))
        self.assertTrue(stale["stale"] and t11.ranked({"x": t11.build_record(4, "T4", "N", "3674", stale, TEXT_MEMORY, MAPPING, "d")}) == [])

class JobTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root, self.cache = Path(self.tmp.name) / "runtime", Path(self.tmp.name) / "Cache/sec_companyfacts"
        (self.root / "scripts").mkdir(parents=True); (self.cache / "ciks").mkdir(parents=True); self.calls, self.sleeps = [], []
    def put_universe(self, n):
        self.n = n; (self.cache / "company_tickers.json").write_bytes(universe_doc(n))
        for i in range(n):
            if i % 5 != 4: (self.cache / "ciks" / f"CIK{1000 + i:010d}.json").write_text(json.dumps({**(GROWER if i % 2 == 0 else FLAT), "cik": 1000 + i}), encoding="utf-8")
    def fetch(self, fail=()):
        def go(url):
            self.calls.append(url)
            if url == offslot.SEC_TICKERS_URL: return universe_doc(self.n)
            if "/submissions/" in url:
                cik = int(url.rsplit("CIK", 1)[1][:10])
                if cik in fail: raise OSError("HTTP 500")
                return json.dumps({"cik": cik, "name": f"Co {cik}", "sic": "3674" if cik % 2 == 0 else "5812", "filings": {"recent": {"form": ["8-K", "10-K"], "accessionNumber": ["0000000001-26-000001", "0000000001-26-000002"], "primaryDocument": ["a.htm", "b.htm"]}}}).encode()
            return TEXT_MEMORY.encode()
        return go
    def run_job(self, now=NOW, **kw):
        lim = offslot.SecRateLimiter(max_rps=8.0, clock_fn=lambda: sum(self.sleeps), sleep_fn=self.sleeps.append)
        return offslot.collect_sec_universe(self.root, now, fetch=kw.pop("fetch", None) or self.fetch(), limiter=lim, cache_dir=self.cache, macro=kw.pop("macro", {}), **kw)
    def test_full_cycle_rate_resume_and_gate(self):
        self.put_universe(40); res = self.run_job(); payload = offslot.load_fresh_cache(self.root, "sec_universe", NOW)["payload"]; s = payload["summary"]; recs = payload["records"]
        self.assertEqual((res["status"], res["processed"], res["complete"], res["requests"], s["universe"], s["classified"], s["classified_pct"]), ("OK", 40, True, len(self.calls), 40, 40, 100.0))
        self.assertTrue(s["layers"]["memory"] > 0 and recs[f"{1000:010d}"]["st"] == "LAYERED" and recs[f"{1004:010d}"]["sb"] == "NO_REVENUE_BASIS" and recs[f"{1001:010d}"]["st"] == "OUT_OF_SCOPE_SIC")
        self.assertGreaterEqual(sum(self.sleeps), (len(self.calls) - 1) / 8.0 - 1e-9)
        self.assertEqual((self.run_job()["status"], sum(1 for u in self.calls if "/submissions/" in u)), ("SKIPPED_FRESH", 40))
        self.assertIn("v213:universe:v1:s0", offslot.load_fresh_cache(self.root, "sec_universe_shards", NOW)["payload"])
        self.assertEqual((payload["rotation"]["companies"]["label"], payload["gate"]["layered_pct"]), (t11.PROXY_LABEL, s["layered_pct"]))
    def test_resume_deadline_and_weekly_partial(self):
        self.put_universe(30); first = self.run_job(max_items=12); seen = len(self.calls); second = self.run_job()
        self.assertEqual((first["processed"], first["complete"], first["remaining"], second["processed"], second["complete"], len([u for u in self.calls[seen:] if "/submissions/" in u])), (12, False, 18, 18, True, 18))
        ticks = iter(range(100)); stopped = self.run_job(force=True, deadline=5.0, clock_fn=lambda: next(ticks))
        self.assertEqual((stopped["processed"], stopped["complete"]), (5, True))
        first_rot = offslot.load_fresh_cache(self.root, "sec_universe", NOW)["payload"]["rotation"]["companies"]["rows"]
        later, ticks2 = NOW + timedelta(days=8), iter(range(100))
        part_res = self.run_job(now=later, deadline=5.0, clock_fn=lambda: next(ticks2)); part = offslot.load_fresh_cache(self.root, "sec_universe", later)["payload"]
        self.assertEqual((part_res["status"], part_res["processed"], part_res["complete"], part["complete"], part["rotation"]["companies"]["rows"]), ("PARTIAL", 5, False, False, first_rot))
        self.assertIn("v213:universe:v1:s0", offslot.load_fresh_cache(self.root, "sec_universe_shards", later)["payload"])
    def test_failed_submissions_and_transient_retry(self):
        self.put_universe(10)
        for i, exp in enumerate(("FETCH_FAILED", "FETCH_FAILED", "NO_SUBMISSIONS")):
            res = self.run_job(fetch=self.fetch(fail={1003}), force=i > 0)
            self.assertEqual(offslot.load_fresh_cache(self.root, "sec_universe", NOW)["payload"]["records"][f"{1003:010d}"]["st"], exp)
        self.assertEqual((res["status"], offslot.load_fresh_cache(self.root, "sec_universe", NOW)["payload"]["summary"].get("missing")), ("PARTIAL", None))
        self.put_universe(10); self.assertTrue(self.run_job(force=True)["complete"])
        good = offslot.load_fresh_cache(self.root, "sec_universe", NOW)["payload"]["records"][f"{1002:010d}"]
        later = NOW + timedelta(days=8); res = self.run_job(now=later, fetch=self.fetch(fail={1002}))
        pl = offslot.load_fresh_cache(self.root, "sec_universe", later)["payload"]
        self.assertEqual((res["status"], res["failed"], res["complete"], {k: v for k, v in pl["records"][f"{1002:010d}"].items() if k != "f"}), ("PARTIAL", 1, False, good))
        self.assertTrue(pl["rotation"]["companies"]["rows"])
        again = self.run_job(now=later, fetch=self.fetch()); self.assertEqual((again["status"], again["complete"]), ("OK", True))
    def test_gate_shards_and_anchor_audit(self):
        low, high = t11.gate({"layered_pct": 7.7}, {"anchors": 40, "same_layer_pct": 30.0}), t11.gate({"layered_pct": 7.7}, {"anchors": 40, "same_layer_pct": 70.0})
        self.assertEqual((low["pass"], low["label"], high["pass"], high["label"], t11.gate({"layered_pct": 7.7}, {})["pass"]), (False, "SEC 分數代理，未經人工層級驗證", True, None, False))
        shards = t11.lookup_shards({f"{i:010d}": t11.build_record(i, f"TK{i}", f"Company number {i}", "3674", t11.facts_metrics(GROWER, i, NOW.date()), TEXT_MEMORY, MAPPING, "d") for i in range(8000)})
        self.assertEqual((len(shards), sum(len(json.loads(b)["rows"]) for b in shards.values()), t11.shard_of("tk5")), (t11.SHARDS, 8000, t11.shard_of("TK5")))
        self.assertLess(max(len(b.encode("utf-8")) for b in shards.values()), 150_000)
        audit = t11.anchor_audit({f"{1:010d}": {"l": "memory", "st": "LAYERED"}, f"{2:010d}": {"l": None, "st": "CANDIDATE_NOT_ASSIGNED"}}, {"MU": 1, "SNDK": 2})
        self.assertEqual((audit["anchors"], audit["same_layer"], audit["misses"][0]["symbol"]), (2, 1, "SNDK"))

if __name__ == "__main__": unittest.main()
