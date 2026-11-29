"""v3.5.1-r R26b: the research survivor list: a full-index as deep as the research price history (cached quarter files, fair-access limiter), the backtest-only members only it knows, their
SEC lookups and PIT records, and the r5 backtest reading all of it. Fixture fetch only, no network."""
from __future__ import annotations

import gzip
import json
import shutil
import sys
import tempfile
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from urllib.parse import unquote
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import pit_store  # noqa: E402
import sec_full_index  # noqa: E402
import serenity_backtest_r5 as bt5  # noqa: E402
import universe_prices as up  # noqa: E402
import v345_collect as offslot  # noqa: E402
from test_v351_serenity_r5 import World, facts_for  # noqa: E402

TODAY = date(2026, 11, 28)
NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)


def index_fetch(filers_by_cik, log):
    """form.gz of any quarter: every (cik, name, filed) of `filers_by_cik` whose filing day falls in that quarter."""
    def fetch(url):
        log.append(url)
        year, q = int(url.split("full-index/")[1][:4]), int(url.split("QTR")[1][0])
        lines = ["Form Type   Company Name                          CIK         Date Filed  File Name", "-" * 100]
        for cik, (name, filed, form) in filers_by_cik.items():
            d = date.fromisoformat(filed)
            if d.year == year and (d.month - 1) // 3 + 1 == q:
                lines.append(f"{form:<12}{name:<38}{cik:<12}{filed}  edgar/data/{cik}/0000000000-26-000001.txt")
        return gzip.compress("\n".join(lines).encode())
    return fetch


class ResearchUniverseTests(unittest.TestCase):
    FILERS = {9001: ("Dead Corp", "2022-02-20", "10-K"), 9002: ("Ancient Corp", "2018-05-01", "10-K"), 9003: ("Mid Corp", "2025-03-01", "10-Q"), 9004: ("Blank Check Acquisition Corp", "2022-06-01", "10-Q"),
              9005: ("Gone 20F Ltd", "2022-04-10", "20-F")}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "V213Runtime"
        (self.root / "config").mkdir(parents=True)
        shutil.copy(ROOT / "config" / "public-prices-provider-candidates.json", self.root / "config")
        members = [{"cik": 1, "filer": "DOMESTIC", "lines": ["AAA"]}]
        offslot.write_stamped_cache(self.root, "universe_prices", {"universe": {"asof": "2026-11-28", "receipt": {}, "members": members}, "names": {}}, now=NOW - timedelta(hours=1))
        self.filers = dict(self.FILERS)
        self.log: list[str] = []
        self.sec_log: list[str] = []
        # the collector's own 12-quarter index (it already decided every filer of 2024Q1 on)
        sec_full_index.refresh(offslot.cache_path(self.root, "universe_prices").parent / "fullindex", TODAY, NOW, index_fetch(self.filers, []))
        self.limiter_calls = 0

    def sec(self, url):
        if "full-index" in url:
            return index_fetch(self.filers, self.sec_log)(url)
        self.sec_log.append(url)
        cik = int(url.rsplit("CIK", 1)[1][:10])
        if "submissions" in url:
            forms = {9001: [("8-K", "2022-03-01", "1.03"), ("25-NSE", "2022-04-02", "")], 9005: [("25-NSE", "2022-05-01", "")]}.get(cik, [])
            return json.dumps({"cik": cik, "sic": "6770" if cik == 9004 else "3674", "tickers": ["DEAD"] if cik == 9001 else [],
                               "filings": {"recent": {"form": [f for f, _, _ in forms], "filingDate": [d for _, d, _ in forms], "items": [i for _, _, i in forms]}}}).encode()
        if cik == 9005:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return json.dumps(facts_for(cik, 0.3, last_end="2021-12-31")).encode()

    def limiter(self):
        outer = self

        class L:
            def acquire(self):
                outer.limiter_calls += 1
        return L()

    def run_it(self, years=10, **kw):
        return up.run_research_universe(self.root, NOW, years, sec_fetch=self.sec, limiter=self.limiter(), **kw)

    def test_the_research_index_is_as_deep_as_the_price_history_and_the_collector_keeps_twelve_quarters(self):
        self.run_it()
        rdir = up.research_dir(self.root)
        files = sorted(p.name for p in (rdir / "fullindex").glob("*.json"))
        self.assertEqual(len(files), 40)                                                            # 10 years x 4 quarters, one request each
        self.assertEqual(len([u for u in self.sec_log if "full-index" in u]), 40)
        self.assertEqual(len(list((offslot.cache_path(self.root, "universe_prices").parent / "fullindex").glob("*.json"))), 12)   # the collector's index is untouched
        self.assertEqual(sec_full_index.coverage_start(rdir / "fullindex", TODAY, 40), date(2017, 1, 1))
        self.assertEqual(sec_full_index.coverage_start(offslot.cache_path(self.root, "universe_prices").parent / "fullindex", TODAY), date(2024, 1, 1))
        self.assertIsNone(sec_full_index.coverage_start(rdir / "nothing", TODAY, 40))
        self.assertEqual(self.limiter_calls, len(self.sec_log))                                      # every SEC request went through the limiter
        before = len(self.sec_log)
        self.run_it()
        self.assertEqual(len([u for u in self.sec_log[before:] if "full-index" in u]), 0)           # quarter files are cached: not asked again

    def test_the_research_only_members_are_the_filers_between_the_floor_and_the_collector_coverage(self):
        res = self.run_it()
        state = json.loads((up.research_dir(self.root) / "universe.json").read_text(encoding="utf-8"))
        ciks = [m["cik"] for m in state["members"]]
        self.assertEqual(ciks, [9001, 9002, 9005])                                                  # the list is as long as the research history (10 years): 9002 (2018) is in it; 9003 is the collector's, 9004 a SPAC by name
        self.assertEqual((res["status"], res["new_members"], res["looked_up"], res["coverage_start"]), ("OK", 3, 3, "2017-01-01"))
        self.assertEqual(state["floor_filed"], "2016-11-28")                                       # R27 P3-C: the member bound is the research years, reported
        self.assertEqual(state["progress"]["skipped_no_feature_window"], 1)
        self.assertEqual(state["look"]["0000009002"], {"done": True, "skipped": "NO_FEATURE_WINDOW"})
        self.assertFalse(any("CIK0000009002" in u for u in self.sec_log))                           # no request for a member that cannot have a row
        dead = state["members"][0]
        self.assertEqual((dead["bt"], dead["lines"], dead["filer"]), (True, ["DEAD"], "DOMESTIC"))
        self.assertEqual(state["members"][2]["filer"], "FPI")
        self.assertEqual(state["look"]["0000009001"]["term"], "BANKRUPTCY")
        self.assertEqual(state["look"]["0000009001"]["xd"], "2022-04-02")
        self.assertTrue(pit_store.path(up.research_dir(self.root) / "sec_pit", 9001).is_file())
        self.assertEqual(pit_store.read(up.research_dir(self.root) / "sec_pit", 9005)["i"], [])    # 404: an empty record, the lookup is final

    def test_it_resumes_and_a_looked_up_member_is_not_asked_again(self):
        part = self.run_it(max_names=1)
        self.assertEqual((part["status"], part["looked_up"], part["remaining"]), ("PARTIAL", 2, 1))   # 9002 is settled without a request, 9001 asked, 9005 left
        done = self.run_it()
        self.assertEqual((done["status"], done["looked_up"]), ("OK", 3))
        n = len(self.sec_log)
        self.run_it()
        self.assertEqual(len([u for u in self.sec_log[n:] if "submissions" in u or "companyfacts" in u]), 0)

    def test_the_research_stage_selector_runs_only_the_sec_side_or_only_the_price_side(self):
        yahoo: list[str] = []
        sec_only = up.run_research(self.root, NOW, 10, fetch_fn=lambda u: yahoo.append(u) or (b"{}", "x"), sleep_fn=lambda s: None, universe=True, stage="universe", sec_fetch=self.sec, sec_limiter=self.limiter())
        self.assertEqual((sec_only["status"], yahoo), ("OK", []))                                   # no Yahoo request, the status is the status of stage 1
        self.assertTrue(any("submissions" in u for u in self.sec_log))
        n = len(self.sec_log)

        def fetch(url):
            yahoo.append(url)
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        prices = up.run_research(self.root, NOW, 10, fetch_fn=fetch, sleep_fn=lambda s: None, universe=True, stage="prices", sec_fetch=self.sec, sec_limiter=self.limiter())
        self.assertEqual(len(self.sec_log), n)                                                      # no SEC request in the price stage
        self.assertEqual(sorted(unquote(u.split("/chart/")[1].split("?")[0]) for u in yahoo), ["AAA", "DEAD", "QQQ", "SOXX"])   # the collector member, the research member with a ticker, the benchmarks
        self.assertEqual(prices["status"], "OK")

    def test_r29_p3_h_a_look_entry_of_an_older_schema_is_asked_again(self):
        self.run_it()
        rdir = up.research_dir(self.root)
        state = json.loads((rdir / "universe.json").read_text(encoding="utf-8"))
        for key in ("0000009001", "0000009005"):                                                    # the v3.5.1-r schema before the 3.01 / 1.03 days: a boolean flag, no day keys
            state["look"][key] = {k: v for k, v in state["look"][key].items() if k not in ("x301d", "x103d")} | {"x301": False}
        (rdir / "universe.json").write_text(json.dumps(state), encoding="utf-8")
        n = len([u for u in self.sec_log if "submissions" in u])
        res = self.run_it()
        self.assertEqual(len([u for u in self.sec_log if "submissions" in u]) - n, 2)               # both are asked again, once
        self.assertEqual(res["status"], "OK")
        look = json.loads((rdir / "universe.json").read_text(encoding="utf-8"))["look"]
        self.assertTrue(all("x301d" in look[k] and "x103d" in look[k] and look[k]["done"] for k in ("0000009001", "0000009005")))
        self.assertTrue(look["0000009001"]["x103d"] == "2022-03-01")                                 # the bankruptcy 8-K day of the fixture, now stored
        n = len([u for u in self.sec_log if "submissions" in u])
        self.run_it()
        self.assertEqual(len([u for u in self.sec_log if "submissions" in u]), n)                    # and not again

    def test_structural_names_are_screened_by_the_sic_the_lookup_finds(self):
        self.filers[9006] = ("Quiet Holdings Inc", "2022-07-01", "10-K")
        orig = self.sec

        def with_spac(url):
            if "submissions/CIK0000009006" in url:
                self.sec_log.append(url)
                return json.dumps({"cik": 9006, "sic": "6770", "tickers": [], "filings": {"recent": {"form": [], "filingDate": [], "items": []}}}).encode()
            return orig(url)
        self.sec = with_spac
        self.run_it()
        state = json.loads((up.research_dir(self.root) / "universe.json").read_text(encoding="utf-8"))
        self.assertNotIn(9006, [m["cik"] for m in state["members"]])                                # SIC 6770: out, and no companyfacts was fetched for it
        self.assertFalse(any("companyfacts/CIK0000009006" in u for u in self.sec_log))

    def backtest_env(self):
        world = World()
        root, pit_dir, out = self.root, Path(self.tmp.name) / "sec_pit", Path(self.tmp.name) / "r5.json"
        coll = offslot.cache_path(root, "universe_prices").parent / "bars"
        coll.mkdir(parents=True)
        for t, b in world.bars.items():
            (coll / f"{t}.json").write_text(json.dumps(b), encoding="utf-8")
        for rec in world.records.values():
            pit_store.write(pit_dir, rec)
        payload = {"universe": {"asof": "2026-11-28", "receipt": {"n_total": 48}, "members": world.members}, "names": world.names, "terms": world.terms, "settle": {"members": 40, "complete": True}}
        offslot.write_stamped_cache(root, "universe_prices", payload, now=datetime.now(timezone.utc) - timedelta(hours=1))
        rows_out = Path(self.tmp.name) / "rows.json.gz"
        return world, root, out, rows_out, ["--root", str(root), "--pit-dir", str(pit_dir), "--run-on", "2026-11-28", "--receipt", str(out), "--rows-out", str(rows_out)], coll

    def test_r27_p2_d_unfinished_research_lookups_cap_every_verdict_and_the_run_is_not_ok(self):
        world, root, out, rows_out, cmd, coll = self.backtest_env()
        part = self.run_it(max_names=1)                                                             # stage 1 stops after one of two lookups
        self.assertEqual((part["status"], part["remaining"]), ("PARTIAL", 1))
        rdir = up.research_dir(root)
        (rdir / "bars").mkdir(parents=True, exist_ok=True)
        for t in ("T0", "QQQ", "SOXX"):
            (rdir / "bars" / f"{t}.json").write_text((coll / f"{t}.json").read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(bt5.main(cmd), 0)
        receipt = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(receipt["inputs"]["research_universe"]["complete"], False)
        self.assertEqual((receipt["inputs"]["research_universe"]["remaining"], receipt["inputs"]["research_universe"]["looked_up"]), (1, 2))
        self.assertEqual(receipt["kept"], [])
        self.assertEqual(receipt["backtest"]["rules"]["R01_REV_GROWTH_20"]["reasons"], ["RESEARCH_LOOKUPS_INCOMPLETE"])
        self.run_it()                                                                               # the rest
        self.assertEqual(bt5.main(cmd), 0)
        done = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(done["inputs"]["research_universe"]["complete"], True)
        self.assertNotEqual(done["backtest"]["rules"]["R01_REV_GROWTH_20"]["reasons"], ["RESEARCH_LOOKUPS_INCOMPLETE"])

    def test_r27_p2_d_a_member_whose_lookup_keeps_failing_is_never_done_and_the_run_status_stays_partial(self):
        broken = self.sec

        def failing(url):
            if "submissions/CIK0000009001" in url:
                raise OSError("boom")
            return broken(url)
        self.sec = failing
        res = self.run_it()
        self.assertEqual((res["status"], res["remaining"]), ("PARTIAL", 1))
        state = json.loads((up.research_dir(self.root) / "universe.json").read_text(encoding="utf-8"))
        self.assertEqual(state["progress"], {"new_members": 3, "looked_up": 2, "remaining": 1, "failing": 1, "complete": False, "skipped_no_feature_window": 1})
        full = up.run_research(self.root, NOW, 10, fetch_fn=lambda u: (b"{}", "x"), sleep_fn=lambda s: None, universe=True, sec_fetch=self.sec, sec_limiter=self.limiter())
        self.assertEqual(full["status"], "PARTIAL")                                                  # whatever stage 2 says, stage 1 is unfinished

    def test_r27_p3_c_a_late_stage_one_day_lifts_the_survivor_floor_above_the_fit_window(self):
        world, root, out, rows_out, cmd, coll = self.backtest_env()
        self.run_it()
        rdir = up.research_dir(root)
        (rdir / "bars").mkdir(parents=True, exist_ok=True)
        for t in ("T0", "QQQ", "SOXX"):
            (rdir / "bars" / f"{t}.json").write_text((coll / f"{t}.json").read_text(encoding="utf-8"), encoding="utf-8")
        state = json.loads((rdir / "universe.json").read_text(encoding="utf-8"))
        state["floor_filed"] = "2022-03-01"                                                         # stage 1 would have run on 2027-03-01 with --research-years 5
        (rdir / "universe.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual(bt5.main(cmd), 0)
        receipt = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual((receipt["survivor_floor_bucket"], receipt["inputs"]["survivor_coverage"]["member_filter_floor_bucket"]), ("2022-06-30", "2022-06-30"))
        r01 = receipt["backtest"]["rules"]["R01_REV_GROWTH_20"]
        self.assertTrue(r01["reasons"] and r01["reasons"][0] == "WINDOW_BEFORE_SURVIVOR_COVERAGE:EXC6M:2022-03-31<2022-06-30")   # the fit window opens at 2022-03-31

    def test_the_backtest_uses_the_research_survivor_list_the_longer_windows_and_the_coverage_floor(self):
        world, root, out, rows_out, cmd, coll = self.backtest_env()
        self.assertEqual(bt5.main(cmd), 0)
        plain = json.loads(out.read_text(encoding="utf-8"))
        cov = plain["inputs"]["survivor_coverage"]
        self.assertEqual((cov["source"], cov["windows_used"], cov["floor_bucket"]), ("collector", "collector", "2024-06-30"))   # 12 quarters: from 2024-01-01 + 120 days
        self.assertEqual(plain["survivor_floor_bucket"], "2024-06-30")
        self.assertTrue(all(plain["backtest"]["rules"]["R01_REV_GROWTH_20"]["reasons"][0].startswith("WINDOW_BEFORE_SURVIVOR_COVERAGE") for _ in [0]))   # the collector windows start 2023-12-31
        self.run_it()                                                                               # the research index and members
        rdir = up.research_dir(root)
        (rdir / "bars").mkdir(parents=True, exist_ok=True)
        for t in ("T0", "QQQ", "SOXX"):
            (rdir / "bars" / f"{t}.json").write_text((coll / f"{t}.json").read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual(bt5.main(cmd), 0)
        research = json.loads(out.read_text(encoding="utf-8"))
        cov = research["inputs"]["survivor_coverage"]
        self.assertEqual((cov["source"], cov["windows_used"], cov["floor_bucket"], cov["research_members_added"]), ("research", "research", "2017-06-30", 3))
        self.assertEqual((cov["member_filter_floor_filed"], cov["member_filter_floor_bucket"]), ("2016-11-28", "2017-03-31"))
        self.assertEqual(research["protocol"]["windows"]["EXC6M"]["fit"], ["2022-03-31", "2024-03-31"])
        self.assertFalse(any(r.startswith("WINDOW_BEFORE_SURVIVOR_COVERAGE") for v in research["backtest"]["rules"].values() for r in v.get("reasons", [])))
        import gzip
        rows = json.loads(gzip.decompress(rows_out.read_bytes()).decode("utf-8"))
        dead = [r for r in rows if r["cik"] == 9001]                                                # R27 P2-C: the research survivor list must reach the rows
        self.assertTrue(dead and all(r["bt"] and r["tc"] == "FAIL" and r["td"] == "2022-03-01" for r in dead))   # the bankruptcy 8-K day (R29 P3-G), the Form 25 followed on 2022-04-02
        self.assertTrue(any(r["q"] == "2022-03-31" for r in dead))                                  # in the research fit window
        self.assertEqual(research["terminal_coverage"]["EXC6M"]["windows"]["fit"]["window"], ["2022-03-31", "2024-03-31"])
        self.assertEqual(research["inputs"]["build_counts"].get("bt_without_listing_evidence", 0), 0)


if __name__ == "__main__":
    unittest.main()
