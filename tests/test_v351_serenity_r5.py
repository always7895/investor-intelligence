"""v3.5.1-r T2: r5 validation (PIT rows, lookahead trap, survivor-bias plant, Newey-West / BH, KEPT / DROPPED / UNVALIDATED, deterministic receipt) and the r5 score with its audits.
Synthetic fixtures only, no network, no real cache."""
from __future__ import annotations

import copy
import json
import math
import random
import statistics
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import pit_store  # noqa: E402
import serenity_backtest_r5 as bt5  # noqa: E402
import serenity_rows_r5 as rows5  # noqa: E402
import serenity_score_r5 as sc5  # noqa: E402
import universe_pit as pit  # noqa: E402
import universe_prices as up  # noqa: E402
from serenity_build_rows_r4 import quarter_ends  # noqa: E402

TODAY = date(2026, 11, 28)
LAST = "2026-11-27"          # the last price date of the World bars
FAR = "2099-12-31"           # synthetic rows: every horizon has elapsed
OK_META = {"settle": {"complete": True}, "research_universe": None, "pit_coverage": 1.0}   # a finished collector-era run; build_receipt fails closed on anything missing
ENDS = quarter_ends(date(2020, 12, 31), date(2026, 9, 30))


def cfg_small() -> dict:
    """The frozen r5 config with the sample-size floors of a 40-name fixture and fit / test windows that fit the fixture's prices."""
    cfg = copy.deepcopy(rows5.load_config())
    p = cfg["protocol"]
    p.update(min_pass_names_per_group=3, min_pass_names_per_period=20, min_test_quarters={"REV4Q": 3, "EXC6M": 3, "EXC12M": 3})
    p["windows"] = {"REV4Q": {"fit": ["2022-03-31", "2024-03-31"], "test": ["2024-06-30", "2025-03-31"]},
                    "EXC6M": {"fit": ["2024-03-31", "2024-12-31"], "test": ["2025-03-31", "2026-03-31"]},
                    "EXC12M": {"fit": ["2024-03-31", "2024-09-30"], "test": ["2024-12-31", "2025-09-30"]}}
    return cfg


def facts_for(cik: int, growth: float, last_end: str = "2026-09-30", spike: tuple[str, str, float] | None = None) -> dict:
    rows = []
    for t, end in enumerate(ENDS):
        if end > last_end:
            break
        start = (date.fromisoformat(end) - timedelta(days=89)).isoformat()
        rows.append({"start": start, "end": end, "val": round((100 + cik % 50) * (1 + growth) ** (t / 4), 2), "filed": (date.fromisoformat(end) + timedelta(days=35)).isoformat(), "form": "10-Q", "fp": "Q", "accn": "x"})
    if spike:   # a LATER filing with an explosive figure for an already reported quarter-end plus a new quarter
        rows.append({"start": (date.fromisoformat(spike[0]) - timedelta(days=89)).isoformat(), "end": spike[0], "val": spike[2], "filed": spike[1], "form": "10-Q", "fp": "Q", "accn": "y"})
    return {"cik": cik, "facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}}


def weekday_bars(first: date, last: date, drift: float, seed: int, start_px: float = 20.0) -> list[list]:
    rng, out, d = random.Random(seed), [], first
    while d <= last:
        if d.weekday() < 5:
            px = start_px * math.exp(drift * (d - first).days / 365.0 + rng.uniform(-0.01, 0.01))
            out.append([up.day_int(d), round(px, 4), round(px, 4), 1_000_000])
        d += timedelta(days=1)
    return out


class World:
    """40 current names (even CIK = 30 % growth and +60 %/yr price drift, odd = 2 % / flat) and 8 backtest-only failures of the high-growth type (bankrupt, price ends 2025-03-01)."""
    N, FAIL = 40, 8

    def __init__(self):
        self.records, self.bars, self.members, self.names, self.terms = {}, {}, [], {}, {}
        for k in range(self.N):
            cik, high = 1000 + k, k % 2 == 0
            self.records[cik] = pit_store.record(facts_for(cik, 0.30 if high else 0.02), cik, TODAY)
            self.bars[f"T{k}"] = weekday_bars(date(2023, 11, 1), date(2026, 11, 27), 0.6 if high else 0.0, k)
            self.members.append({"cik": cik, "filer": "DOMESTIC", "lines": [f"T{k}"]})
        for j in range(self.FAIL):
            cik = 2000 + j
            self.records[cik] = pit_store.record(facts_for(cik, 0.30, last_end="2024-12-31"), cik, TODAY)
            self.bars[f"F{j}"] = weekday_bars(date(2023, 11, 1), date(2025, 3, 1), -1.5, 100 + j)
            self.members.append({"cik": cik, "filer": "DOMESTIC", "lines": [f"F{j}"], "bt": True, "xd": "2025-03-05"})
            self.names[f"F{j}"] = {"s": "OK", "last": "2025-03-01"}
            self.terms[f"{cik:010d}"] = {"term": "BANKRUPTCY", "xd": "2025-03-05", "tu": "2026-11-28"}
        self.bars["QQQ"] = weekday_bars(date(2023, 11, 1), date(2026, 11, 27), 0.1, 7)
        self.bars["SOXX"] = weekday_bars(date(2023, 11, 1), date(2026, 11, 27), 0.15, 8)

    def ctx(self, cfg=None):
        series = {t: rows5.Series(b) for t, b in self.bars.items()}
        return {"cfg": cfg or cfg_small(), "today": TODAY, "get_series": series.get, "names": self.names, "terms": self.terms, "sic": {}, "events": None}

    def rows(self, cfg=None, members=None):
        return rows5.build_rows(members if members is not None else self.members, self.records.get, self.ctx(cfg))


class RowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.world = World()
        cls.rows, cls.counts = cls.world.rows()

    def test_one_row_per_cik_and_quarter_as_of_the_next_business_day_after_the_filing(self):
        keys = [(r["cik"], r["asof"]) for r in self.rows]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertGreater(len(self.rows), 400)
        filings = sorted(f for f, _ in self.world.records[1000]["i"])
        asofs = {pit.usable_day(date.fromisoformat(f)).isoformat() for f in filings}
        mine = [r for r in self.rows if r["cik"] == 1000]
        self.assertTrue(mine and all(r["asof"] in asofs for r in mine))                          # filing date + 1 business day, nothing else
        self.assertTrue(all(date.fromisoformat(r["asof"]).weekday() < 5 for r in self.rows))
        self.assertEqual(len({r["f"]["revenue_yoy"] is not None for r in mine}), 1)
        self.assertTrue(all(r["q"] == rows5.quarter_end(date.fromisoformat(r["asof"])).isoformat() for r in self.rows))
        self.assertEqual(len({(r["cik"], r["q"]) for r in mine}), len(mine))                      # one row per (CIK, quarter)

    def test_v354_o2_xbrl_values_join_prices_on_the_filing_date_never_the_period_end(self):
        filed_of = {end: (date.fromisoformat(end) + timedelta(days=35)).isoformat() for end in ENDS}   # facts_for: filed = period end + 35 days
        bars = {up.day_int(date.fromisoformat(d)) if isinstance(d, str) else d: b for d, *b in self.world.bars["T0"]}
        mine = [r for r in self.rows if r["cik"] == 1000]
        self.assertTrue(mine)
        joined = 0
        for r in mine:
            usable = pit.usable_day(date.fromisoformat(filed_of[r["qe"]])).isoformat()
            self.assertEqual(r["asof"], usable)                                                   # the value is usable the business day after it was FILED
            self.assertGreater(r["asof"], r["qe"])                                                # never aligned to the period end
            if r["px"] is None:
                continue                                                                           # before the bars start
            self.assertEqual(r["px"], bars[up.day_int(date.fromisoformat(r["asof"]))][0])         # the price joined is the close of the as-of day
            qe_bar = bars.get(up.day_int(date.fromisoformat(r["qe"])))
            self.assertTrue(qe_bar is None or qe_bar[0] != r["px"])                               # not the close of the period end
            joined += 1
        self.assertGreater(joined, 3)

    def test_features_use_only_data_filed_before_the_asof_day_lookahead_trap(self):
        spike_filed = "2026-02-10"
        trapped = World()
        trapped.records[1000] = pit_store.record(facts_for(1000, 0.30, spike=("2025-12-31", spike_filed, 1e9)), 1000, TODAY)   # explosive restated quarter filed later
        rows, _ = trapped.rows()
        before = {(r["cik"], r["asof"]): r["f"] for r in self.rows if r["cik"] == 1000 and r["asof"] <= spike_filed}
        after = {(r["cik"], r["asof"]): r["f"] for r in rows if r["cik"] == 1000 and r["asof"] <= spike_filed}
        self.assertTrue(before)
        self.assertEqual(before, after)                                                          # a later filing never reaches an earlier row
        late = [r for r in rows if r["cik"] == 1000 and r["asof"] > spike_filed]
        self.assertTrue(all(r["f"]["revenue_yoy"] is not None for r in late))
        # prices: bars after the as-of day change the outcome, never a feature or the eligibility
        base = next(r for r in self.rows if r["cik"] == 1000 and r["asof"] >= "2025-01-01")
        mutated = World()
        day = up.day_int(date.fromisoformat(base["asof"]))
        mutated.bars["T0"] = [b if b[0] <= day else [b[0], b[1] * 5, b[2] * 5, b[3]] for b in mutated.bars["T0"]]
        row2 = next(r for r in mutated.rows()[0] if r["cik"] == 1000 and r["asof"] == base["asof"])
        self.assertEqual((row2["f"], row2["elig"], row2["px"], row2["dv60"]), (base["f"], base["elig"], base["px"], base["dv60"]))
        self.assertNotEqual(row2["r6"], base["r6"])

    def test_r25_p2_01_a_row_whose_horizon_is_still_open_is_in_no_sample_survivor_or_failure(self):
        cfg = bt5.rows5.load_config()
        rows = [{"asof": "2026-06-15", "q": "2026-06-30", "elig": True, "r6": None, "tc": None, "td": None},
                {"asof": "2026-06-15", "q": "2026-06-30", "elig": True, "r6": None, "tc": "FAIL", "td": "2026-09-01"},      # failed inside a 6M horizon that ends 2026-12-14
                {"asof": "2026-03-02", "q": "2026-03-31", "elig": True, "r6": 0.1, "tc": None, "td": None},
                {"asof": "2026-03-02", "q": "2026-03-31", "elig": True, "r6": None, "tc": "FAIL", "td": "2026-05-01"}]    # horizon ended 2026-08-31: complete
        got = bt5.outcome_values(rows, "EXC6M", "PRIMARY", cfg, "2026-11-27")
        self.assertEqual(sorted(got), [2, 3])                                                      # the open-horizon failure (row 1) does not enter early
        self.assertEqual(sorted(bt5.outcome_values(rows, "EXC6M", "PRIMARY", cfg, "2026-12-14")), [1, 2, 3])   # it enters when its horizon has elapsed

    def test_planted_failures_stay_in_the_sample_as_terminal_rows_and_end_at_their_delisting_day(self):
        fails = [r for r in self.rows if r["cik"] >= 2000]
        self.assertTrue(fails and all(r["bt"] and r["tc"] == "FAIL" and r["td"] == "2025-03-05" for r in fails))
        self.assertTrue(all(r["asof"] <= "2025-03-05" for r in fails))                           # membership ends at the delisting day
        self.assertTrue(any(r["r6"] is None and r["asof"] > "2024-09-05" for r in fails))        # the raw forward return is missing, the terminal class carries it
        y = bt5.outcome_values(self.rows, "EXC6M", "PRIMARY", cfg_small(), LAST)
        near = [i for i, r in enumerate(self.rows) if r["cik"] >= 2000 and "2024-09-06" <= r["asof"] <= "2025-03-04" and r["elig"]]
        self.assertTrue(near)
        for i in near:
            self.assertIn(i, y)
            self.assertLess(y[i], -0.9)                                                           # -100 % minus a bucket mean near zero
        self.assertTrue(all(i not in bt5.outcome_values(self.rows, "EXC6M", "SENSITIVITY", cfg_small(), LAST) for i in near))

    def test_a_backtest_member_without_listing_evidence_is_not_a_row_source(self):
        world = World()
        world.members = [dict(m, xd=None) if m.get("bt") else m for m in world.members]
        for m in world.members:
            m.pop("xd", None) if m.get("bt") else None
        world.terms = {k: {**v, "xd": None} for k, v in world.terms.items()}                        # the lookup found no Form 25 and no 3.01 either
        rows, counts = world.rows()
        self.assertEqual(counts["bt_without_listing_evidence"], World.FAIL)
        self.assertFalse([r for r in rows if r["bt"]])

    def test_r08_only_for_semiconductor_names_and_the_benchmarks_are_read_from_the_bars(self):
        world = World()
        ctx = world.ctx()
        ctx["sic"] = {1000: "3674"}
        rows, _ = rows5.build_rows(world.members, world.records.get, ctx)
        semi = [r for r in rows if r["cik"] == 1000 and r["f"]["rel_soxx_6m"] is not None]
        self.assertTrue(semi and all(r["semi"] for r in semi))
        self.assertTrue(all(r["f"]["rel_soxx_6m"] is None for r in rows if r["cik"] != 1000))
        self.assertTrue(any(r["f"]["rel_qqq_6m"] is not None for r in rows))
        cfg = cfg_small()
        r08 = next(r for r in cfg["rules"] if r["id"] == "R08_REL_MOMENTUM_SOXX_6M")
        self.assertEqual(bt5.rule_state(r08, {"rel_soxx_6m": None}, False), "NEUTRAL")
        self.assertEqual(bt5.rule_state(r08, {"rel_soxx_6m": None}, True), "UNKNOWN")
        self.assertEqual(bt5.rule_state(r08, {"rel_soxx_6m": 0.1}, True), "PASS")

    def test_rows_are_deterministic_and_independent_of_the_member_order(self):
        shuffled = list(self.world.members)
        random.Random(3).shuffle(shuffled)
        rows, counts = self.world.rows(members=shuffled)
        self.assertEqual((rows5.rows_sha256(rows), counts), (rows5.rows_sha256(self.rows), self.counts))


class ProtocolTests(unittest.TestCase):
    def test_r25_p3_08_09_windows_leave_an_embargo_bucket_and_start_at_the_backtest_member_floor(self):
        cfg = rows5.load_config()
        floor = cfg["protocol"]["backtest_member_floor_bucket"]
        for outcome, w in [*cfg["protocol"]["windows"].items(), *cfg["protocol"]["windows_research"].items()]:
            fit_end, test_start = date.fromisoformat(w["fit"][1]), date.fromisoformat(w["test"][0])
            embargo = rows5.quarter_end(fit_end + timedelta(days=1))                                # the bucket right after the fit
            self.assertEqual(rows5.quarter_end(embargo + timedelta(days=1)), rows5.quarter_end(test_start), outcome)   # exactly one bucket between fit and test
            self.assertGreaterEqual(w["fit"][0], "2022-03-31", outcome)                            # nothing before the first bucket the 6-year compact facts give features for
        for outcome, w in cfg["protocol"]["windows"].items():
            self.assertGreaterEqual(w["fit"][0], floor, outcome)                                   # collector windows: no statistic for buckets that lack the failed names
        for outcome, w in [*cfg["protocol"]["windows"].items(), *cfg["protocol"]["windows_research"].items()]:   # the window can hold the required number of test buckets, and no more is promised
            d, n = date.fromisoformat(w["test"][0]), 0
            while d <= date.fromisoformat(w["test"][1]):
                n, d = n + 1, rows5.quarter_end(d + timedelta(days=1))
            self.assertEqual(n, cfg["protocol"]["min_test_quarters"][outcome], outcome)


class OutcomeTests(unittest.TestCase):
    def test_r25_p3_04_the_revenue_outcome_needs_the_forward_ttm_four_quarters_on(self):
        ends = ["2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30"]
        ser = {e: {"val": v} for e, v in zip(ends, (1, 1, 1, 1, 2, 2, 2))}
        self.assertIsNone(rows5.revenue_outcome(ser, "2024-12-31"))                                # the probe: only q+3 exists, it used to return 0.75
        ser["2025-12-31"] = {"val": 2}
        self.assertAlmostEqual(rows5.revenue_outcome(ser, "2024-12-31"), (2 + 2 + 2 + 2) / (1 + 1 + 1 + 1) - 1, places=6)


    def test_r25_p3_05_a_forward_return_must_end_inside_the_series(self):
        s = rows5.Series([[20260529, 10, 10, 1], [20260601, 10, 10, 1], [20260801, 11, 11, 1], [20261127, 12, 12, 1]])
        self.assertIsNone(s.forward(date(2026, 6, 6), 182))                                        # the probe: horizon end 2026-12-05 is past the last bar (2026-11-27)
        self.assertIsNone(s.forward(date(2026, 6, 1), 200))                                        # 2026-12-18
        self.assertAlmostEqual(s.forward(date(2026, 6, 1), 61), 0.1, places=9)                     # inside: fine
        self.assertAlmostEqual(s.forward(date(2026, 5, 29), 182), 0.2, places=9)                   # ends 2026-11-27, the last bar itself


class RevenueOutcomeTests(unittest.TestCase):
    def test_r26_p3_a_a_failure_gets_no_revenue_value(self):
        cfg = rows5.load_config()
        rows = [{"cik": 1, "asof": "2025-03-03", "q": "2025-03-31", "elig": True, "rev": 0.4, "r6": 0.1, "tc": None, "td": None},
                {"cik": 2, "asof": "2025-03-03", "q": "2025-03-31", "elig": True, "rev": None, "r6": None, "tc": "FAIL", "td": "2025-09-01"}]
        self.assertEqual(sorted(bt5.outcome_values(rows, "REV4Q", "PRIMARY", cfg, "2026-11-27", "2026-11-27")), [0])   # the failure is left out ...
        self.assertIn(1, bt5.outcome_values(rows, "EXC6M", "PRIMARY", cfg, "2026-11-27"))                          # ... but its -100 % stays on the price outcome
        self.assertEqual(bt5.terminal_coverage(rows, cfg, "2026-11-27")["REV4Q"]["failure_rows_left_out"], 1)

    def test_r27_p2_e_the_revenue_outcome_is_due_by_the_fiscal_slot_plus_the_form_deadline_not_by_the_price_date(self):
        cfg = rows5.load_config()
        self.assertEqual(rows5.load_config()["protocol"]["revenue_filing_deadlines"], {"10-Q": 45, "10-K": 90, "10-K405": 90, "10-KT": 90, "20-F": 120, "40-F": 120})
        self.assertEqual(bt5.rev_due({"qe": "2025-09-30", "ff": "10-Q", "asof": "2025-11-05"}, cfg), "2026-11-14")       # 2026-09-30 + 45
        self.assertEqual(bt5.rev_due({"qe": "2025-12-31", "ff": "10-K", "asof": "2026-02-20"}, cfg), "2027-03-31")       # 2026-12-31 + 90
        self.assertEqual(bt5.rev_due({"qe": "2025-12-31", "ff": "20-F", "asof": "2026-04-20"}, cfg), "2027-04-30")       # + 120
        self.assertEqual(bt5.rev_due({"asof": "2025-11-10"}, cfg), "2026-11-15")                                         # no `qe`: as-of - 40 d + 365 + 45
        pending = [{"cik": 1, "asof": "2025-11-05", "q": "2025-12-31", "elig": True, "qe": "2025-09-30", "ff": "10-Q", "rev": None, "r6": None, "tc": None, "td": None},       # due 2026-11-14, nothing filed
                   {"cik": 2, "asof": "2025-11-05", "q": "2025-12-31", "elig": True, "qe": "2025-09-30", "ff": "10-Q", "rev": 0.2, "r6": None, "tc": None, "td": None},       # filed early: a value, entered at once
                   {"cik": 3, "asof": "2026-02-20", "q": "2026-03-31", "elig": True, "qe": "2025-12-31", "ff": "10-K", "rev": None, "r6": None, "tc": None, "td": None},    # 10-K slot: not due yet
                   {"cik": 4, "asof": "2026-02-20", "q": "2026-03-31", "elig": True, "qe": "2025-12-31", "ff": "10-K", "rev": 0.5, "r6": None, "tc": None, "td": None}]      # filed ahead of its 2027-03-31 deadline
        self.assertEqual(sorted(bt5.outcome_values(pending, "REV4Q", "PRIMARY", cfg, "2026-11-20", "2026-11-30")), [1])                  # R28 P3-F: row 4 has a value but is not due: it waits
        self.assertEqual(sorted(bt5.outcome_values(pending, "REV4Q", "PRIMARY", cfg, "2026-11-20", "2027-03-31")), [1, 3])               # due on 2027-03-31: it enters
        self.assertEqual(bt5.terminal_coverage(pending, cfg, "2026-11-20", run_on="2026-11-30")["REV4Q"]["due_without_forward_report"], 1)   # row 3 is not counted: due 2027-03-31

    def test_r27_p2_e_a_research_run_has_enough_revenue_test_quarters_on_the_calendar_of_the_planned_run(self):
        cfg = rows5.load_config()
        cfg["protocol"]["windows"] = cfg["protocol"]["windows_research"]
        rows = []
        q = date(2023, 12, 31)
        while q < date(2026, 12, 31):                                                              # research coverage from 10 years ago: every quarter of the window has names
            qe = q
            for lag in range(35, 91, 5):                                                           # the report of the quarter `qe` is filed `lag` days after its end; the same slot a year on, `lag` days after ITS end
                asof = qe + timedelta(days=lag)
                forward_filed = (qe + timedelta(days=365 + lag))
                for k in range(70):
                    rows.append({"cik": k, "asof": asof.isoformat(), "q": rows5.quarter_end(asof).isoformat(), "elig": True, "qe": qe.isoformat(), "ff": "10-Q",
                                 "rev": (0.1 + (k % 2) * (0.01 + (qe.toordinal() % 7) * 1e-3) + lag * 1e-4) if forward_filed <= date(2026, 11, 30) else None, "tc": None, "td": None})
            q = rows5.quarter_end(q + timedelta(days=1))
        groups = ["PASS" if r["cik"] % 2 else "FAIL" for r in rows]
        ys = bt5.outcome_values(rows, "REV4Q", "PRIMARY", cfg, "2026-11-28", "2026-11-30")
        spreads = bt5.quarterly_spreads(rows, ys, groups, 30)
        w = cfg["protocol"]["windows"]["REV4Q"]["test"]
        ps = bt5.period_stats(spreads, w[0], w[1], "higher", 4, 30, cfg["protocol"]["min_test_quarters"]["REV4Q"])
        self.assertGreaterEqual(ps["quarters_with_spread"], 6)                                      # 2024-09-30 .. 2025-12-31 all mature by their filings (the old as-of + 465 days gave 5)
        self.assertTrue(ps["enough"])
        stale = bt5.period_stats(spreads, w[0], w[1], "higher", 4, 30, cfg["protocol"]["min_test_quarters"]["REV4Q"] + 1)
        self.assertFalse(stale["enough"])                                                           # and a window that is short stays UNVALIDATED (N_TOO_SMALL), never lowered


class ProxyTests(unittest.TestCase):
    def dei(self, public_float=100_000_000.0, filed="2023-03-01", form="10-K", end="2022-12-31"):
        return {"dei": {"EntityPublicFloat": {"units": {"USD": [{"end": end, "val": public_float, "filed": filed, "form": form}]}}}}

    def test_r27b_the_proxy_needs_listing_evidence_and_a_float_of_75m_on_the_latest_annual_cover_filed_by_the_as_of_day(self):
        day, floor = date(2023, 6, 1), 75_000_000
        self.assertTrue(rows5.proxy_eligible(self.dei(), day, floor, "FORM_25"))
        self.assertTrue(rows5.proxy_eligible(self.dei(), day, floor, "TICKER_FILE"))
        self.assertFalse(rows5.proxy_eligible(self.dei(), day, floor, None))                       # no evidence of an exchange listing: no proxy, whatever the float
        self.assertFalse(rows5.proxy_eligible(self.dei(public_float=74_999_999.0), day, floor, "FORM_25"))
        self.assertTrue(rows5.proxy_eligible(self.dei(public_float=75_000_000.0), day, floor, "FORM_25"))
        self.assertFalse(rows5.proxy_eligible(self.dei(filed="2023-06-02"), day, floor, "FORM_25"))   # filed after the as-of day: not visible
        self.assertFalse(rows5.proxy_eligible(self.dei(form="10-Q"), day, floor, "FORM_25"))           # only an annual cover counts
        self.assertTrue(rows5.proxy_eligible(self.dei(form="20-F/A"), day, floor, "FORM_25"))
        self.assertFalse(rows5.proxy_eligible({}, day, floor, "FORM_25"))
        later = self.dei()
        later["dei"]["EntityPublicFloat"]["units"]["USD"].append({"end": "2023-12-31", "val": 1_000_000.0, "filed": "2024-03-01", "form": "10-K"})
        self.assertTrue(rows5.proxy_eligible(later, day, floor, "FORM_25"))                         # the later small float is not yet filed on `day`
        self.assertFalse(rows5.proxy_eligible(later, date(2024, 6, 1), floor, "FORM_25"))

    def test_r28_p2_f_the_proxy_is_aligned_with_the_price_path_a_stale_float_a_delisting_notice_or_a_bankruptcy_stop_it(self):
        day, floor = date(2025, 2, 5), 75_000_000
        cover = self.dei(filed="2023-03-01")                                                          # float period end 2022-12-31
        self.assertFalse(rows5.proxy_eligible(cover, day, floor, "FORM_25"))                        # 25 months old: the price path would have rejected the name long before
        self.assertTrue(rows5.proxy_eligible(cover, date(2024, 3, 1), floor, "FORM_25"))            # 14 months: still fresh
        self.assertFalse(rows5.proxy_eligible(cover, date(2024, 4, 5), floor, "FORM_25"))           # 15 months and a few days: stale
        fresh = self.dei(filed="2025-02-01")
        fresh["dei"]["EntityPublicFloat"]["units"]["USD"][0]["end"] = "2024-12-31"
        self.assertTrue(rows5.proxy_eligible(fresh, day, floor, "FORM_25"))
        self.assertTrue(rows5.proxy_eligible(fresh, day, floor, "FORM_25", stop="2025-02-06"))     # the notice comes after the as-of day
        self.assertFalse(rows5.proxy_eligible(fresh, day, floor, "FORM_25", stop="2025-02-05"))    # on the notice day and after: no proxy
        self.assertFalse(rows5.proxy_eligible(fresh, day, floor, "FORM_25", stop="2024-12-01"))
        member = {"cik": 7, "bt": True, "xd": "2025-06-01"}
        self.assertEqual(rows5.stop_day(member, {}, {"0000000007": {"x301d": "2024-11-04", "x103d": "2025-01-10"}}), "2024-11-04")   # the earlier of 3.01 and 1.03
        self.assertEqual(rows5.stop_day(member, {}, {"0000000007": {"x103d": "2025-01-10"}}), "2025-01-10")
        self.assertIsNone(rows5.stop_day(member, {}, {}))
        current = {"cik": 8, "lines": ["AAA"]}
        self.assertEqual(rows5.stop_day(current, {"AAA": {"x301d": "2025-03-03"}}, {}), "2025-03-03")   # a current member: read from its price line state

    def test_r28_p2_f_the_probe_failure_has_the_same_last_quarters_with_and_without_bars(self):
        world = World()
        cik = 3300
        facts = facts_for(cik, 0.30, last_end="2024-12-31")
        facts["facts"].update(self.dei(filed="2023-03-01"))                                          # the only annual cover is the 2022 one (stale by 2024-04)
        world.records[cik] = pit_store.record(facts, cik, TODAY)
        world.members.append({"cik": cik, "filer": "DOMESTIC", "lines": ["NOPX"], "bt": True, "xd": "2025-03-01"})
        world.terms[f"{cik:010d}"] = {"term": "BANKRUPTCY", "xd": "2025-03-01", "x301d": None, "x103d": "2024-10-15", "tu": "2026-11-28"}
        rows, _ = world.rows()
        mine = [r for r in rows if r["cik"] == cik]
        self.assertTrue(mine)
        late = [r for r in mine if r["asof"] >= "2024-04-05"]
        self.assertTrue(late and not any(r["elig"] for r in late))                                   # stale float, and 1.03 on 2024-10-15: dropped, as the price path would drop it

    def test_r29_p3_g_a_failure_with_only_a_3_01_or_a_1_03_gets_a_terminal_day_and_counts_in_the_failure_coverage(self):
        cik = 3500
        cases = (("DELISTED", {"xd": None, "x301d": "2024-12-15", "x103d": None}, "2024-12-15"),                 # the R29 probe: td used to be None
                 ("BANKRUPTCY", {"xd": None, "x301d": "2024-12-15", "x103d": "2024-10-01"}, "2024-10-01"),       # the bankruptcy 8-K day wins
                 ("BANKRUPTCY", {"xd": "2025-02-01", "x301d": None, "x103d": None}, "2025-02-01"))
        for term, fields, expected in cases:
            world = World()
            facts = facts_for(cik, 0.30, last_end="2024-12-31")
            facts["facts"].update(self.dei(filed="2024-02-20", end="2023-12-31"))
            world.records[cik] = pit_store.record(facts, cik, TODAY)
            world.members.append({"cik": cik, "filer": "DOMESTIC", "lines": ["NOPX"], "bt": True})
            world.terms[f"{cik:010d}"] = {"term": term, **fields, "tu": "2026-11-28"}
            rows, _ = world.rows()
            mine = [r for r in rows if r["cik"] == cik]
            self.assertTrue(mine and all(r["tc"] == "FAIL" and r["td"] == expected for r in mine), (term, expected))
            cov = bt5.terminal_coverage(rows, cfg_small(), LAST)["EXC6M"]
            self.assertGreater(cov["PRIMARY"]["failure_rows"], 0)                                              # it is in the denominator ...
            self.assertGreater(cov["PRIMARY"]["minus_100_applied"], 0)                                         # ... and in the numerator through the proxy
        # the day is never None for a classified member, whatever the evidence
        self.assertEqual(rows5.terminal_of({"cik": 9, "bt": True, "lines": []}, {}, {"0000000009": {"term": "BANKRUPTCY"}}, "2024-06-01", TODAY), ("FAIL", "2024-06-01"))
        self.assertEqual(rows5.terminal_of({"cik": 9, "bt": True, "lines": []}, {}, {"0000000009": {"term": "MERGER"}}, "2024-06-01", TODAY), ("EXCL", "2024-06-01"))
        self.assertEqual(rows5.terminal_of({"cik": 9, "lines": ["A"]}, {"A": {"s": "OK", "term": "DELISTED", "last": "2025-05-02", "x103d": "2025-04-01"}}, {}), ("FAIL", "2025-04-01"))

    def test_r28_p3_e_the_config_note_describes_the_proxy_as_built_and_states_its_residual_limits(self):
        note = rows5.load_config()["protocol"]["eligibility_proxy"]["note"]
        self.assertNotIn("SecurityExchangeName", note)                                              # the string tag is gone
        self.assertNotIn("cover tags", note)
        for needle in ("Form 25", "8-K item 3.01", "SEC ticker file", "456 days", "1.03", "WITHOUT the proxy-admitted rows", "RESIDUAL LIMITS", "going-concern", "eligibility_admission"):
            self.assertIn(needle, note)
        self.assertEqual(rows5.load_config()["protocol"]["eligibility_proxy"]["max_float_age_days"], 456)
        receipt = bt5.build_receipt(synthetic_rows(survivors_only=True), VerdictTests().cfg(), OK_META, "2099-12-31", "x", FAR)
        self.assertTrue(any("Eligibility without a price" in s and "going-concern" in s for s in receipt["limits"]))

    def test_r28_p3_d_a_backtest_member_with_only_an_8k_3_01_reaches_the_evidence_check_and_is_a_member_until_that_day(self):
        world = World()
        cik = 3400
        facts = facts_for(cik, 0.30, last_end="2024-12-31")
        facts["facts"].update(self.dei(filed="2024-02-20", end="2023-12-31"))
        world.records[cik] = pit_store.record(facts, cik, TODAY)
        world.members.append({"cik": cik, "filer": "DOMESTIC", "lines": ["NOPX"], "bt": True})                    # no Form 25, no xd on the member
        world.terms[f"{cik:010d}"] = {"term": "DELISTED", "xd": None, "x301d": "2024-12-15", "x103d": None, "tu": "2026-11-28"}
        rows, counts = world.rows()
        mine = [r for r in rows if r["cik"] == cik]
        self.assertTrue(mine)                                                                                   # it used to be dropped as bt_without_listing_evidence
        self.assertEqual(counts.get("bt_without_listing_evidence", 0), 0)
        self.assertTrue(all(r["asof"] <= "2024-12-15" for r in mine))                                           # membership ends on the notice day
        early = [r for r in mine if "2024-03-01" <= r["asof"] < "2024-12-15"]
        self.assertTrue(early and all(r["ep"] == "proxy" for r in early))                                       # admitted through ITEM_3_01 + a fresh float
        self.assertEqual(rows5.listing_evidence({"cik": cik, "bt": True}, world.terms), "ITEM_3_01")
        self.assertEqual(rows5.listing_end({"cik": cik, "bt": True}, world.terms), "2024-12-15")
        self.assertEqual(rows5.listing_end({"cik": cik, "bt": True, "xd": "2025-01-02"}, world.terms), "2025-01-02")
        none = World()
        none.members.append({"cik": cik, "filer": "DOMESTIC", "lines": ["NOPX"], "bt": True})
        none.records[cik] = world.records[cik]
        self.assertFalse([r for r in none.rows()[0] if r["cik"] == cik])                                        # no evidence at all: still not a member

    def test_r27b_listing_evidence_comes_from_the_ticker_file_a_form_25_or_an_8k_item_3_01(self):
        self.assertEqual(rows5.listing_evidence({"cik": 1, "lines": ["A"]}, {}), "TICKER_FILE")                              # a current member: an exchange line in the SEC list
        self.assertEqual(rows5.listing_evidence({"cik": 2, "bt": True, "xd": "2025-01-02"}, {}), "FORM_25")
        self.assertEqual(rows5.listing_evidence({"cik": 3, "bt": True}, {"0000000003": {"xd": "2025-01-02"}}), "FORM_25")
        self.assertEqual(rows5.listing_evidence({"cik": 4, "bt": True}, {"0000000004": {"x301d": "2024-05-05"}}), "ITEM_3_01")
        self.assertIsNone(rows5.listing_evidence({"cik": 5, "bt": True}, {"0000000005": {"xd": None, "x301d": None}}))
        up = sys.modules["universe_prices"]
        recent = {"form": ["10-K", "8-K", "8-K", "8-K"], "filingDate": ["2024-02-01", "2024-03-01", "2024-09-10", "2024-05-05"], "items": ["", "2.02", "3.01,9.01", "3.01"]}
        self.assertEqual(up.item_day(recent, "3.01"), "2024-05-05")                                 # the earliest day, not a flag
        self.assertIsNone(up.item_day({"form": ["8-K"], "filingDate": ["2024-01-01"], "items": ["2.02"]}, "3.01"))
        self.assertIsNone(up.item_day({"form": ["10-Q"], "filingDate": ["2024-01-01"], "items": ["3.01"]}, "3.01"))   # only an 8-K counts

    def test_r27b_one_definition_for_every_row_failures_and_survivors_without_a_price_use_the_same_proxy_and_the_receipt_counts_each_path(self):
        world = World()
        fail_cik, surv_cik = 3100, 3200
        for cik, last_end in ((fail_cik, "2024-12-31"), (surv_cik, "2026-09-30")):
            facts = facts_for(cik, 0.30, last_end=last_end)
            facts["facts"].update(self.dei(filed="2024-02-20", end="2023-12-31"))                     # fresh until 15 months after 2023-12-31
            world.records[cik] = pit_store.record(facts, cik, TODAY)
        self.assertIn("EntityPublicFloat", world.records[fail_cik]["facts"]["dei"])                 # the float survives the compact record; no string cover tag is needed
        world.members.append({"cik": fail_cik, "filer": "DOMESTIC", "lines": ["NOPX"], "bt": True, "xd": "2025-06-01"})     # a failure whose Form 25 proves the listing, no bars
        world.terms[f"{fail_cik:010d}"] = {"term": "BANKRUPTCY", "xd": "2025-06-01", "x301d": None, "x103d": None, "tu": "2026-11-28"}
        world.members.append({"cik": surv_cik, "filer": "DOMESTIC", "lines": ["NOBR"]})                                    # a current name, listed per the ticker file, the provider has no bars
        rows, _ = world.rows()
        fail = [r for r in rows if r["cik"] == fail_cik and "2024-03-01" <= r["asof"] <= "2025-03-15"]
        surv = [r for r in rows if r["cik"] == surv_cik and "2024-03-01" <= r["asof"] <= "2025-03-15"]
        self.assertTrue(fail and all(r["elig"] and r["ep"] == "proxy" and r["tk"] is None and r["tc"] == "FAIL" for r in fail))
        self.assertTrue(surv and all(r["elig"] and r["ep"] == "proxy" and r["tc"] is None for r in surv))   # the survivor is admitted by the SAME rule
        self.assertTrue(all(r["r6"] is None and r["r12"] is None for r in surv))                       # ... and has no price return: it enters no price outcome (no looser rule for failures)
        self.assertTrue(all(r["ep"] == "price" for r in rows if r["cik"] < 2000 and r["elig"]))        # a name with a price never uses the proxy
        y = bt5.outcome_values(rows, "EXC6M", "PRIMARY", cfg_small(), LAST)
        i = next(i for i, r in enumerate(rows) if r["cik"] == fail_cik and r["asof"] > "2024-12-01")
        self.assertIn(i, y)
        self.assertLess(y[i], -0.9)
        self.assertEqual(bt5.outcome_values([dict(r, tc="EXCL") for r in fail], "EXC6M", "PRIMARY", cfg_small(), LAST), {})   # a merger stays excluded
        receipt = bt5.build_receipt(rows, cfg_small(), OK_META, "2026-11-28", "x", LAST)
        adm = receipt["eligibility_admission"]
        self.assertGreater(adm["failures"]["proxy"], 0)
        self.assertGreater(adm["survivors"]["proxy"], 0)
        self.assertGreater(adm["survivors"]["price"], 0)
        self.assertEqual(adm["failures"]["last_bar"], 0)
        self.assertGreater(receipt["terminal_coverage"]["EXC6M"]["PRIMARY"]["applied_from_eligibility_proxy"], 0)
        # without the float on its cover (or without any listing evidence) the same rows are not eligible
        plain = World()
        plain.records[fail_cik] = pit_store.record(facts_for(fail_cik, 0.30, last_end="2024-12-31"), fail_cik, TODAY)
        plain.members.append({"cik": fail_cik, "filer": "DOMESTIC", "lines": ["NOPX"], "bt": True, "xd": "2025-06-01"})
        plain.terms[f"{fail_cik:010d}"] = {"term": "BANKRUPTCY", "xd": "2025-06-01", "tu": "2026-11-28"}
        self.assertFalse(any(r["elig"] for r in plain.rows()[0] if r["cik"] == fail_cik))


class CoverageTests(unittest.TestCase):
    def fail_row(self, k, elig, lk=False):
        return {"cik": 9000 + k, "asof": "2025-01-10", "q": "2025-03-31", "elig": elig, "lk": lk, "tc": "FAIL", "td": "2025-03-01", "r6": None, "f": {}}

    def test_r25_p2_03_the_receipt_counts_applied_and_dropped_failures_and_a_low_coverage_caps_every_price_verdict(self):
        cfg = cfg_small()
        rows = [self.fail_row(k, k < 3, lk=k == 0) for k in range(10)] + [dict(self.fail_row(50, True), tc="EXCL")]
        cov = bt5.terminal_coverage(rows, cfg, "2026-11-27")["EXC6M"]
        self.assertEqual(cov["PRIMARY"], {"failure_rows": 10, "minus_100_applied": 3, "dropped_no_price_or_liquidity": 7, "applied_from_last_known_eligibility": 1, "applied_from_eligibility_proxy": 0, "merger_class_excluded": 1})
        self.assertEqual((cov["SENSITIVITY"], cov["failure_coverage"], cov["ok"]), ({"terminal_rows_excluded": 11}, 0.3, False))
        self.assertEqual(bt5.terminal_coverage(rows, cfg, "2025-05-01")["EXC6M"]["PRIMARY"]["failure_rows"], 0)   # horizon still open: not counted
        self.assertIsNone(bt5.terminal_coverage([], cfg, "2026-11-27")["EXC6M"]["failure_coverage"])
        base = synthetic_rows(survivors_only=True)
        good = bt5.run_backtest(base, VerdictTests().cfg(), FAR)
        self.assertEqual(good["rules"]["R01_REV_GROWTH_20"]["verdict"], "KEPT")
        thin = [r for r in synthetic_rows() if r["bt"]]                                           # the planted failures
        for r in thin:
            r["elig"] = False                                                                       # ... all without a price: nothing can get -100 %
        capped = bt5.run_backtest(base + thin, VerdictTests().cfg(), FAR)
        got = capped["rules"]["R01_REV_GROWTH_20"]
        self.assertEqual(got["verdict"], "UNVALIDATED")
        self.assertTrue(got["reasons"][0].startswith("TERMINAL_PRICE_COVERAGE:EXC6M:fit:0.0<0.8"))
        self.assertEqual(capped["extra_lines"]["CAPTURE_SCORE_TOP_QUINTILE"]["verdict"], "UNVALIDATED")
        self.assertEqual(capped["terminal_coverage"]["EXC6M"]["PRIMARY"]["minus_100_applied"], 0)

    def test_r25_p2_03_a_failure_whose_series_ended_before_the_as_of_day_is_eligible_from_its_last_liquid_bar(self):
        world = World()
        cik = 3000
        world.records[cik] = pit_store.record(facts_for(cik, 0.30, last_end="2024-06-30"), cik, TODAY)
        world.bars["HALT"] = weekday_bars(date(2023, 11, 1), date(2024, 6, 1), 0.0, 77)                  # halted 2024-06-01, filing of the quarter on 2024-08-04
        world.members.append({"cik": cik, "filer": "DOMESTIC", "lines": ["HALT"], "bt": True, "xd": "2024-09-01"})
        world.names["HALT"] = {"s": "OK", "last": "2024-06-01"}
        world.terms[f"{cik:010d}"] = {"term": "DELISTED", "xd": "2024-09-01", "tu": "2026-11-28"}
        rows, _ = world.rows()
        late = [r for r in rows if r["cik"] == cik and r["asof"] > "2024-06-12"]
        self.assertTrue(late and all(r["tc"] == "FAIL" and r["elig"] and r["lk"] and r["tk"] == "HALT" for r in late))
        self.assertTrue(all(not r["lk"] for r in rows if r["cik"] != cik))
        self.assertTrue(all(r["f"]["rel_qqq_6m"] is None for r in late))                           # no price feature from a series that was gone
        nobars = World()
        nobars.members.append({"cik": cik, "filer": "DOMESTIC", "lines": ["NOPX"], "bt": True, "xd": "2024-09-01"})
        nobars.records[cik] = world.records[cik]
        nobars.terms[f"{cik:010d}"] = {"term": "DELISTED", "xd": "2024-09-01", "tu": "2026-11-28"}
        missing = [r for r in nobars.rows()[0] if r["cik"] == cik]
        self.assertTrue(missing and not any(r["elig"] for r in missing))                          # no bars at all: counted as dropped, never invented


class SurvivorGateTests(unittest.TestCase):
    def gate_cfg(self):
        cfg = VerdictTests().cfg()
        cfg["protocol"]["failure_gate"] = {"universe_names": 30, "min_span_days": 365, "min_failure_rows": 5}   # the fixture is small: 40 names over 21 months must already contain failures
        return cfg

    def test_r26_p2_a_a_big_enough_sample_without_any_failure_row_is_unvalidated_not_a_pass(self):
        cfg = self.gate_cfg()
        survivors = synthetic_rows(survivors_only=True)                                            # the R26 probe A: KEPT with zero failure rows
        self.assertEqual(bt5.run_backtest(survivors, VerdictTests().cfg(), FAR)["rules"]["R01_REV_GROWTH_20"]["verdict"], "KEPT")   # a small universe has no such floor
        got = bt5.run_backtest(survivors, cfg, FAR)
        self.assertEqual(got["rules"]["R01_REV_GROWTH_20"]["verdict"], "UNVALIDATED")
        self.assertEqual(got["rules"]["R01_REV_GROWTH_20"]["reasons"], ["NO_FAILURE_ROWS:EXC6M:fit:0<5", "NO_FAILURE_ROWS:EXC6M:test:0<5"])
        self.assertEqual(got["terminal_coverage"]["EXC6M"]["reason"], "NO_FAILURE_ROWS")

    def test_r26_p2_a_failures_without_a_class_stay_in_the_denominator_and_the_planted_survivor_bias_is_unvalidated(self):
        cfg = self.gate_cfg()
        rows = synthetic_rows()
        for r in rows:
            if r["tc"]:
                r["tc"] = "UNK"                                                                    # the same failures, unclassified (pending lookup / NO_TERMINAL_FORM): not -100 %, not hidden
        got = bt5.run_backtest(rows, cfg, FAR)
        cov = got["terminal_coverage"]["EXC6M"]
        self.assertEqual((cov["PRIMARY"]["failure_rows"], cov["unclassified_endings"] > 0, cov["failure_coverage"], cov["ok"]), (0, True, 0.0, False))
        self.assertEqual(got["rules"]["R01_REV_GROWTH_20"]["verdict"], "UNVALIDATED")
        self.assertTrue(got["rules"]["R01_REV_GROWTH_20"]["reasons"][0].startswith("NO_FAILURE_ROWS"))   # no classified failure at all
        loose = dict(cfg["protocol"]["failure_gate"], min_failure_rows=0)
        cfg["protocol"]["failure_gate"] = loose
        again = bt5.run_backtest(rows, cfg, FAR)["rules"]["R01_REV_GROWTH_20"]
        self.assertTrue(again["verdict"] == "UNVALIDATED" and again["reasons"][0].startswith("TERMINAL_PRICE_COVERAGE:EXC6M:fit:0.0"))   # and the coverage floor catches them even without the count floor

    def test_r26b_a_window_before_the_survivor_list_is_unvalidated_with_the_reason(self):
        rows = synthetic_rows(survivors_only=True)
        cfg = VerdictTests().cfg()                                                                 # EXC6M fit starts 2024-03-31, REV4Q test 2025-03-31
        ok = bt5.run_backtest(rows, cfg, FAR, survivor_floor="2024-03-31")["rules"]["R01_REV_GROWTH_20"]
        self.assertEqual(ok["verdict"], "KEPT")                                                    # the list covers the window from its first bucket on
        early = bt5.run_backtest(rows, cfg, FAR, survivor_floor="2024-06-30")["rules"]["R01_REV_GROWTH_20"]
        self.assertEqual((early["verdict"], early["reasons"]), ("UNVALIDATED", ["WINDOW_BEFORE_SURVIVOR_COVERAGE:EXC6M:2024-03-31<2024-06-30"]))
        late = bt5.run_backtest(rows, cfg, FAR, survivor_floor="2025-06-30")["rules"]["R01_REV_GROWTH_20"]
        self.assertEqual([r.split(":")[1] for r in late["reasons"]], ["EXC6M", "REV4Q"])           # the revenue test window is checked too
        self.assertEqual(bt5.run_backtest(rows, cfg, FAR)["rules"]["R01_REV_GROWTH_20"]["verdict"], "KEPT")   # no floor given: not checked (library default)
        r = bt5.build_receipt(rows, cfg, OK_META, "2099-12-31", "x", FAR, "2024-06-30")
        self.assertEqual((r["survivor_floor_bucket"], r["verdicts"]["R01_REV_GROWTH_20"]), ("2024-06-30", "UNVALIDATED"))

    def test_r26b_the_real_row_builder_makes_the_r26_probe_cases_unvalidated(self):
        gate = {"universe_names": 30, "min_span_days": 365, "min_failure_rows": 5}
        cfg = cfg_small()
        cfg["protocol"]["failure_gate"] = gate
        survivors = World()
        a, _ = survivors.rows(cfg, members=[m for m in survivors.members if not m.get("bt")])                # probe A: nobody ever failed
        got = bt5.build_receipt(a, cfg, OK_META, "2026-11-28", "x", LAST)
        self.assertEqual(got["verdicts"]["R01_REV_GROWTH_20"], "UNVALIDATED")
        self.assertTrue(got["backtest"]["rules"]["R01_REV_GROWTH_20"]["reasons"][0].startswith("NO_FAILURE_ROWS"))
        unclassified = World()
        unclassified.terms = {}                                                                     # probe B: the planted failures ended but no terminal class is known
        b, counts = unclassified.rows(cfg)
        self.assertTrue(any(r["tc"] == "UNK" for r in b) and not any(r["tc"] == "FAIL" for r in b))
        got = bt5.build_receipt(b, cfg, OK_META, "2026-11-28", "x", LAST)
        self.assertEqual(got["verdicts"]["R01_REV_GROWTH_20"], "UNVALIDATED")
        self.assertGreater(got["terminal_coverage"]["EXC6M"]["unclassified_endings"], 0)
        self.assertNotIn("R01_REV_GROWTH_20", got["kept"])

    def test_r27_p2_c_the_gate_is_per_window_failures_of_one_window_do_not_pay_for_a_survivor_only_other(self):
        cfg = self.gate_cfg()
        rows = [r for r in synthetic_rows() if not (r["bt"] and r["q"] <= "2024-12-31")]          # the failures exist only from 2025 on: the fit window (2024) is survivor-only
        got = bt5.run_backtest(rows, cfg, FAR)
        cov = got["terminal_coverage"]["EXC6M"]
        self.assertEqual((cov["windows"]["fit"]["PRIMARY"]["failure_rows"] > 0, cov["windows"]["test"]["PRIMARY"]["failure_rows"] > 0), (False, True))
        self.assertEqual((cov["PRIMARY"]["failure_rows"] > 5, cov["ok"], cov["reason"]), (True, False, "NO_FAILURE_ROWS"))   # the whole sample would pass the old global count
        r01 = got["rules"]["R01_REV_GROWTH_20"]
        self.assertEqual((r01["verdict"], r01["reasons"]), ("UNVALIDATED", ["NO_FAILURE_ROWS:EXC6M:fit:0<5"]))
        full = bt5.run_backtest(synthetic_rows(), cfg, FAR)["terminal_coverage"]["EXC6M"]
        self.assertTrue(all(full["windows"][p]["PRIMARY"]["failure_rows"] > 5 for p in ("fit", "test")) and full["windows"]["fit"]["window"] == ["2024-03-31", "2024-12-31"])

    def test_r26_p2_a_incomplete_terminal_lookups_cap_every_verdict(self):
        rows = synthetic_rows(survivors_only=True)
        done = bt5.run_backtest(rows, VerdictTests().cfg(), FAR, settle_complete=True)
        self.assertEqual(done["rules"]["R01_REV_GROWTH_20"]["verdict"], "KEPT")
        part = bt5.run_backtest(rows, VerdictTests().cfg(), FAR, settle_complete=False)
        self.assertEqual(part["rules"]["R01_REV_GROWTH_20"]["reasons"], ["TERMINAL_LOOKUPS_INCOMPLETE"])
        self.assertEqual(part["extra_lines"]["CAPTURE_SCORE_TOP_QUINTILE"]["verdict"], "UNVALIDATED")
        r = bt5.build_receipt(rows, VerdictTests().cfg(), {"settle": {"complete": False}}, "2026-11-29", "x", FAR)
        self.assertEqual(r["verdicts"]["R01_REV_GROWTH_20"], "UNVALIDATED")

    def test_v354_o1_missing_meta_and_thin_pit_coverage_fail_closed(self):
        rows, cfg = synthetic_rows(survivors_only=True), VerdictTests().cfg()
        verdict = lambda meta: bt5.build_receipt(rows, cfg, meta, "2026-11-29", "x", FAR)["backtest"]["rules"]["R01_REV_GROWTH_20"]   # noqa: E731
        self.assertEqual(verdict(OK_META)["verdict"], "KEPT")
        self.assertEqual(verdict({})["reasons"], ["TERMINAL_LOOKUPS_INCOMPLETE"])                       # no settle flag = incomplete
        self.assertEqual(verdict({k: v for k, v in OK_META.items() if k != "research_universe"})["reasons"], ["RESEARCH_LOOKUPS_INCOMPLETE"])
        self.assertEqual(verdict({**OK_META, "research_universe": {"complete": False}})["reasons"], ["RESEARCH_LOOKUPS_INCOMPLETE"])
        self.assertEqual(verdict({k: v for k, v in OK_META.items() if k != "pit_coverage"})["reasons"], ["PIT_COVERAGE:0.0<0.99"])
        self.assertEqual(verdict({**OK_META, "pit_coverage": 0.98})["reasons"], ["PIT_COVERAGE:0.98<0.99"])
        self.assertEqual(verdict({**OK_META, "pit_coverage": 0.99})["verdict"], "KEPT")

    def test_r26_p2_a_unplaced_endings_count_against_the_floor(self):
        rows = synthetic_rows()
        cov = bt5.terminal_coverage(rows, VerdictTests().cfg(), FAR, unplaced_endings=25)["EXC6M"]
        self.assertEqual(cov["unplaced_endings"], 25)
        self.assertLess(cov["failure_coverage"], 0.8)                                              # 12 failures a quarter x 8 on 25 more candidates: still counted, so the share falls

    def test_r26_p2_a_the_builder_marks_unclassified_endings_and_silent_filers_as_terminal_candidates(self):
        world = World()
        for j in range(World.FAIL):
            world.terms[f"{2000 + j:010d}"] = {"term": "NO_TERMINAL_FORM", "xd": "2025-03-05", "tu": "2026-11-28"}   # the lookup found no reason
        rows, _ = world.rows()
        bt_rows = [r for r in rows if r["cik"] >= 2000]
        self.assertTrue(bt_rows and all(r["tc"] == "UNK" and r["td"] == "2025-03-05" for r in bt_rows))
        cov = bt5.terminal_coverage(rows, cfg_small(), LAST)["EXC6M"]
        self.assertEqual((cov["PRIMARY"]["failure_rows"], cov["unclassified_endings"] > 0, cov["ok"]), (0, True, False))
        # a current name still trading but silent for over 550 days is a candidate too; an unplaceable one is counted
        silent = World()
        silent.records[1000] = pit_store.record(facts_for(1000, 0.30, last_end="2024-12-31"), 1000, TODAY)
        srows, _ = silent.rows()
        mine = [r for r in srows if r["cik"] == 1000]
        self.assertTrue(mine and all(r["tc"] == "UNK" for r in mine))                                # a still-trading name that stopped filing is a candidate
        self.assertEqual(rows5.terminal_of({"cik": 1, "lines": ["X"]}, {}, {}, "2024-12-31", TODAY), ("UNK", (date(2024, 12, 31) + timedelta(days=550)).isoformat()))
        self.assertEqual(rows5.terminal_of({"cik": 1, "lines": ["X"]}, {}, {}, "2026-09-30", TODAY), (None, None))
        self.assertEqual(rows5.terminal_of({"cik": 1, "lines": ["X"]}, {"X": {"s": "OK", "last": "2025-06-01", "u": "2026-11-28"}}, {}), ("UNK", "2025-06-01"))   # the price series ended, no reason
        self.assertEqual(rows5.terminal_of({"cik": 1, "lines": ["X"]}, {"X": {"s": "OK", "last": "2026-11-27", "u": "2026-11-28"}}, {}), (None, None))
        self.assertEqual(rows5.terminal_of({"cik": 1, "lines": ["X"], "bt": True, "xd": "2026-03-02"}, {}, {"0000000001": {"term": "LIVE_OTC", "xd": "2026-03-02"}}), (None, None))
        self.assertTrue(rows5.unplaced_ending({"cik": 1, "lines": ["X"]}, {"X": {"s": "NO_YAHOO_DATA"}}))


class PipelineTests(unittest.TestCase):
    """Rows built from PIT records and bars, then validated: the planted survivor bias flips R01, a price rule is validated, a rule that needs 2 years of prices is UNVALIDATED."""

    def test_the_planted_failures_flip_r01_and_price_rule_r06_is_validated_on_prices(self):
        world, cfg = World(), cfg_small()
        full = bt5.build_receipt(world.rows(cfg)[0], cfg, OK_META, "2026-11-28", "x", LAST)
        survivors = bt5.build_receipt(world.rows(cfg, members=[m for m in world.members if not m.get("bt")])[0], cfg, OK_META, "2026-11-28", "x", LAST)
        self.assertIn("R01_REV_GROWTH_20", survivors["kept"])                                    # on the survivors only the growth rule looks valid ...
        p = lambda receipt, t: receipt["backtest"]["rules"]["R01_REV_GROWTH_20"]["outcomes"]["EXC6M"][t]["test"]["mean_spread"]  # noqa: E731
        self.assertLess(p(full, "PRIMARY"), p(full, "SENSITIVITY"))                              # the failed high-growth names pull the PRIMARY spread below the survivors-only bound (the verdict flip itself: VerdictTests)
        self.assertEqual(p(survivors, "PRIMARY"), p(survivors, "SENSITIVITY"))
        self.assertEqual(full["survivorship"]["rows_terminal_fail"] > 0 and survivors["survivorship"]["rows_terminal_fail"], 0)
        for receipt in (full, survivors):
            self.assertIn("R06_REL_MOMENTUM_6M", receipt["kept"])
            self.assertEqual(receipt["verdicts"]["R07_PRICE_2Y_POSITIVE"], "UNVALIDATED")          # the fixture prices are 3 years: not enough for a 2-year return rule
            self.assertTrue(receipt["backtest"]["rules"]["R07_PRICE_2Y_POSITIVE"]["reasons"][0].startswith("N_TOO_SMALL"))
            self.assertEqual(receipt["risk_flags"], {r: s for r, s in receipt["risk_flags"].items() if r in receipt["dropped"]})


class StatTests(unittest.TestCase):
    def test_newey_west_lag_zero_is_the_plain_standard_error_and_positive_autocorrelation_widens_it(self):
        x = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
        mean, se0 = bt5.newey_west(x, 0)
        self.assertAlmostEqual(se0, math.sqrt(sum((v - mean) ** 2 for v in x) / 8 / 8), places=9)
        self.assertGreater(bt5.newey_west(x, 3)[1], se0)                                        # a trend is positively autocorrelated
        self.assertEqual(bt5.newey_west([2.0, 2.0, 2.0], 1), (2.0, 0.0))
        self.assertIsNone(bt5.one_sided_p(2.0, 0.0, 1, 5))                                       # no variation: not testable, never p = 0
        self.assertAlmostEqual(bt5.one_sided_p(1.645, 1.0, 1, 100000), 0.05, places=3)           # large df: the normal tail

    def test_r25_p2_02_student_t_tail_and_the_error_never_falls_below_the_iid_error(self):
        self.assertAlmostEqual(bt5.t_sf(2.015, 5), 0.05, places=3)
        self.assertAlmostEqual(bt5.t_sf(1.833, 9), 0.05, places=3)
        self.assertAlmostEqual(bt5.t_sf(0.0, 4), 0.5, places=9)
        self.assertAlmostEqual(bt5.t_sf(-2.015, 5), 0.95, places=3)
        mean, se = bt5.inference_se([0.1, 0.0, 0.1, 0.0], 3)                                      # R25 probe: Newey-West alone gave se .0125 and p 3e-5
        self.assertGreaterEqual(se, statistics.stdev([0.1, 0.0, 0.1, 0.0]) / 2 - 1e-12)
        p = bt5.one_sided_p(mean, se, 1, 3)
        self.assertTrue(0.05 < p < 0.15)                                                         # t = 1.73, df 3: about 0.09 (the normal-tail NW p was 3e-5)
        flat = bt5.period_stats({q: {"n_pass": 40, "n_fail": 40, "spread": 0.05} for q in ("2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31")}, "2025-01-01", "2025-12-31", "higher", 2, 20, 3)
        self.assertEqual((flat["enough"], flat["zero_variance"], flat["p_one_sided"]), (False, True, None))

    def test_benjamini_hochberg_matches_the_textbook_example(self):
        p = {"a": 0.001, "b": 0.008, "c": 0.039, "d": 0.041, "e": 0.042, "f": 0.060, "g": 0.074, "h": 0.205, "i": 0.212, "j": 0.216}
        q = bt5.benjamini_hochberg(p)
        self.assertAlmostEqual(q["a"], 0.01, places=9)
        self.assertAlmostEqual(q["b"], 0.04, places=9)
        self.assertAlmostEqual(q["c"], 0.084, places=9)
        self.assertAlmostEqual(q["e"], 0.084, places=9)                                          # monotone: the smaller of the later ones
        self.assertAlmostEqual(q["j"], 0.216, places=9)
        self.assertEqual(bt5.benjamini_hochberg({}), {})


def synthetic_rows(survivors_only: bool = False, failures: int = 12) -> list[dict]:
    """Eight quarters x 40 eligible rows. R01 PASS names beat FAIL names by about 10 points of excess return among the SURVIVORS, but `failures` planted PASS names per quarter go bankrupt inside the horizon."""
    rng, rows = random.Random(5), []
    for q in ("2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"):
        asof = (date.fromisoformat(q) - timedelta(days=20)).isoformat()
        for k in range(40 + (0 if survivors_only else failures)):
            fail = k >= 40
            passes = fail or k % 2 == 0
            ret = rng.uniform(-0.05, 0.05) + (0.10 if passes else 0.0)
            rows.append({"cik": 5000 + k, "asof": asof, "q": q, "tk": f"S{k}", "bt": fail, "elig": True, "px": 10.0, "dv60": 2e6, "semi": False,
                         "f": {"revenue_yoy": 0.4 if passes else 0.05, "revenue_acceleration": 0.0, "gross_margin_change": 0.0, "rpo_yoy": None, "shares_yoy": 0.0, "offerings_12m": None,
                               "late_notices_12m": None, "capture_score": round(rng.uniform(0, 30), 4), "rel_qqq_6m": None, "cagr_2y": None, "rel_soxx_6m": None, "max_drawdown_12m": None},
                         "rev": None if fail else round(ret * 3, 6), "r6": None if fail else round(ret, 6), "r12": None if fail else round(ret * 2, 6),
                         "tc": "FAIL" if fail else None, "td": (date.fromisoformat(asof) + timedelta(days=60)).isoformat() if fail else None})
    return sorted(rows, key=lambda r: (r["asof"], r["cik"]))


def proxy_dependent_rows(seed: int, n_proxy: int) -> list[dict]:
    """Eight quarters x 40 priced names with only a faint R01 effect, plus `n_proxy` proxy-admitted failures a quarter (no price, -100 % on the price outcome) that all sit in the R01 FAIL group."""
    rng, rows = random.Random(seed), []
    blank = {"revenue_acceleration": 0.0, "gross_margin_change": 0.0, "rpo_yoy": None, "shares_yoy": 0.0, "offerings_12m": None, "late_notices_12m": None, "rel_qqq_6m": None, "cagr_2y": None, "rel_soxx_6m": None, "max_drawdown_12m": None}
    for q in ("2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"):
        asof = (date.fromisoformat(q) - timedelta(days=20)).isoformat()
        for k in range(40):
            passes = k % 2 == 0
            ret = rng.uniform(-0.15, 0.15) + (0.03 if passes else 0.0)
            rows.append({"cik": 5000 + k, "asof": asof, "q": q, "tk": f"S{k}", "bt": False, "elig": True, "pe": False, "ep": "price", "px": 10.0, "dv60": 2e6, "semi": False,
                         "f": {**blank, "revenue_yoy": 0.4 if passes else 0.05, "capture_score": rng.uniform(0, 30)},
                         "rev": round(ret * 3 + (0.2 if passes else 0), 6), "r6": round(ret, 6), "r12": round(ret * 2, 6), "tc": None, "td": None})
        for k in range(n_proxy):
            rows.append({"cik": 7000 + k, "asof": asof, "q": q, "tk": None, "bt": True, "elig": True, "pe": True, "ep": "proxy", "px": None, "dv60": None, "semi": False,
                         "f": {**blank, "revenue_yoy": 0.05, "capture_score": 1.0}, "rev": None, "r6": None, "r12": None, "tc": "FAIL", "td": (date.fromisoformat(asof) + timedelta(days=60)).isoformat()})
    return sorted(rows, key=lambda r: (r["asof"], r["cik"]))


class VerdictTests(unittest.TestCase):
    def cfg(self):
        cfg = cfg_small()
        cfg["protocol"].update(min_pass_names_per_period=20, min_test_quarters={"REV4Q": 3, "EXC6M": 3, "EXC12M": 3})
        w = {"fit": ["2024-03-31", "2024-12-31"], "test": ["2025-03-31", "2025-12-31"]}
        cfg["protocol"]["windows"] = {"REV4Q": w, "EXC6M": w, "EXC12M": w}
        return cfg

    def verdict(self, rows, rid="R01_REV_GROWTH_20"):
        return bt5.run_backtest(rows, self.cfg(), FAR)["rules"][rid]

    def test_survivors_only_the_rule_is_kept_with_the_planted_failures_it_is_dropped(self):
        clean = self.verdict(synthetic_rows(survivors_only=True))
        self.assertEqual((clean["verdict"], clean["reasons"]), ("KEPT", []))
        self.assertLessEqual(clean["outcomes"]["EXC6M"]["q"], 0.10)
        biased_out = self.verdict(synthetic_rows())
        self.assertEqual(biased_out["verdict"], "DROPPED")                                       # the survivor-bias plant: the failures flip the verdict
        self.assertIn("TEST_SIGN:EXC6M:PRIMARY", biased_out["reasons"])
        self.assertLess(biased_out["outcomes"]["EXC6M"]["PRIMARY"]["test"]["mean_spread"], 0)
        self.assertGreater(biased_out["outcomes"]["EXC6M"]["SENSITIVITY"]["test"]["mean_spread"], 0)   # terminal names excluded: the optimistic bound

    def test_r28_p2_f_a_kept_must_hold_without_the_proxy_admitted_rows_and_the_receipt_shows_both_q(self):
        rows = proxy_dependent_rows(2, 10)
        got = bt5.run_backtest(rows, self.cfg(), FAR)["rules"]["R01_REV_GROWTH_20"]
        self.assertEqual(got["verdict"], "DROPPED")                                                 # with the proxy rows q is tiny, without them it is not
        self.assertEqual(got["reasons"], [f"WITHOUT_PROXY_FDR_Q:EXC6M:{got['without_proxy']['q']}"])
        wp = got["without_proxy"]
        self.assertEqual(wp["rows_removed"], 80)
        self.assertLess(wp["q_with_proxy"], 0.01)
        self.assertGreater(wp["q"], 0.10)
        self.assertTrue(wp["enough"] and wp["signs_ok"])
        self.assertEqual(got["outcomes"]["EXC6M"]["q"], wp["q_with_proxy"])
        kept = bt5.run_backtest(proxy_dependent_rows(1, 10), self.cfg(), FAR)["rules"]["R01_REV_GROWTH_20"]   # another draw where the effect also holds without them
        self.assertEqual((kept["verdict"], kept["without_proxy"]["rows_removed"]), ("KEPT", 80))
        self.assertLessEqual(kept["without_proxy"]["q"], 0.10)
        none = bt5.run_backtest(proxy_dependent_rows(1, 0), self.cfg(), FAR)["rules"]["R01_REV_GROWTH_20"]["without_proxy"]
        self.assertEqual((none["rows_removed"], none["q"], none["q_with_proxy"]), (0, none["q"], none["q"]))   # no proxy rows: the same sample, the same figure
        receipt = bt5.build_receipt(rows, self.cfg(), OK_META, "2099-12-31", "x", FAR)
        self.assertEqual(receipt["backtest"]["rules"]["R01_REV_GROWTH_20"]["without_proxy"]["rows_removed"], 80)

    def test_not_enough_data_or_no_input_is_unvalidated_with_the_reason_never_kept(self):
        back = bt5.run_backtest(synthetic_rows(), self.cfg(), FAR)
        r07 = back["rules"]["R07_PRICE_2Y_POSITIVE"]
        self.assertEqual((r07["verdict"], r07["reasons"]), ("UNVALIDATED", ["NO_INPUT"]))
        self.assertEqual(back["rules"]["R10_ATM_MATERIAL_DILUTION"]["reasons"], ["NO_INPUT"])
        self.assertEqual(back["extra_lines"]["H6_NO_THESIS_KILLER"]["verdict"], "UNVALIDATED")   # no events file: no late-notice input
        self.assertEqual(back["rules"]["R13_INDEPENDENT_13F_POSITION_CHANGE"]["verdict"], "UNVALIDATED")
        self.assertEqual((back["rules"]["R11"]["verdict"], back["rules"]["R12"]["verdict"]), ("UNDEFINED", "UNDEFINED"))
        thin = [r for r in synthetic_rows(survivors_only=True) if r["q"] in ("2024-03-31", "2024-06-30", "2025-03-31")]
        self.assertTrue(self.verdict(thin)["verdict"] == "UNVALIDATED" and self.verdict(thin)["reasons"][0].startswith("N_TOO_SMALL"))

    def test_a_noise_rule_is_not_kept_and_the_receipt_is_deterministic(self):
        rows = synthetic_rows(survivors_only=True)
        rng = random.Random(9)
        for r in rows:
            r["f"]["shares_yoy"] = 0.0 if rng.random() < 0.5 else 0.5                            # R05 PASS / FAIL independent of the outcome
        cfg = self.cfg()
        self.assertNotEqual(bt5.run_backtest(rows, cfg, FAR)["rules"]["R05_DILUTION_BELOW_5"]["verdict"], "KEPT")
        a = bt5.build_receipt(rows, cfg, {**OK_META, "x": 1}, "2099-12-31", "sha", FAR)
        b = bt5.build_receipt(list(reversed(rows)), cfg, {**OK_META, "x": 1}, "2099-12-31", "sha", FAR)
        self.assertEqual(json.dumps({k: v for k, v in a.items() if k != "rows_sha256"}, sort_keys=True), json.dumps({k: v for k, v in b.items() if k != "rows_sha256"}, sort_keys=True))
        self.assertEqual(set(a["kept"]) | set(a["dropped"]) | set(a["unvalidated"]) | set(a["undefined"]), set(a["verdicts"]))
        self.assertEqual(a["schema"], "serenity-r5-receipt-v1")
        with tempfile.TemporaryDirectory() as tmp:
            p1, p2 = Path(tmp) / "a.json", Path(tmp) / "b.json"
            bt5.write_json(p1, a)
            bt5.write_json(p2, bt5.build_receipt(rows, cfg, {**OK_META, "x": 1}, "2099-12-31", "sha", FAR))
            self.assertEqual(p1.read_bytes(), p2.read_bytes())

    def test_r25_p2_02_too_few_test_quarters_is_unvalidated_even_with_a_perfect_spread(self):
        cfg = self.cfg()
        cfg["protocol"]["min_test_quarters"] = {"REV4Q": 3, "EXC6M": 5, "EXC12M": 3}              # the fixture has 4 test quarters
        got = bt5.run_backtest(synthetic_rows(survivors_only=True), cfg, FAR)["rules"]["R01_REV_GROWTH_20"]
        self.assertEqual(got["verdict"], "UNVALIDATED")
        self.assertIn("N_TOO_SMALL:EXC6M:PRIMARY:test", got["reasons"])

    def test_fdr_is_applied_across_rules_and_outcomes(self):
        back = bt5.run_backtest(synthetic_rows(survivors_only=True), self.cfg(), FAR)
        self.assertGreater(back["family_size"], 3)
        q = back["rules"]["R01_REV_GROWTH_20"]["outcomes"]
        self.assertTrue(all(q[o]["q"] is not None for o in ("REV4Q", "EXC6M", "EXC12M")))

    def test_r25_p3_06_a_rows_capture_cut_sees_only_rows_filed_on_or_before_its_as_of_day(self):
        cfg = self.cfg()
        early = [{"cik": i, "asof": "2025-04-10", "q": "2025-06-30", "f": {"capture_score": float(i)}} for i in range(1, 13)]
        late = [{"cik": 100 + i, "asof": "2025-06-20", "q": "2025-06-30", "f": {"capture_score": 1000.0 + i}} for i in range(12)]   # filed ten weeks later, enormous scores
        cuts_alone = bt5.row_cuts(early, cfg)
        cuts_with_late = bt5.row_cuts(early + late, cfg)
        self.assertEqual(cuts_with_late[:12], cuts_alone)                                          # the later filings do not move an earlier row's cut
        self.assertEqual(cuts_alone[0], sorted(r["f"]["capture_score"] for r in early)[int(12 * 0.8)])
        self.assertGreater(cuts_with_late[12], 1000)                                               # the later rows see everything filed so far
        self.assertEqual(bt5.row_cuts(early[:5], cfg), [None] * 5)                                 # fewer than 10 names filed so far: no cut, UNKNOWN
        self.assertEqual(bt5.capture_cuts(early + late, cfg)["2025-06-30"], sorted(r["f"]["capture_score"] for r in early + late)[int(24 * 0.8)])   # the receipt still shows the end-of-bucket cut

    def test_the_capture_cut_is_the_whole_universe_quintile_of_each_quarter(self):
        rows = synthetic_rows(survivors_only=True)
        cuts = bt5.capture_cuts(rows, self.cfg())
        self.assertEqual(sorted(cuts), sorted({r["q"] for r in rows}))
        q = "2025-03-31"
        scores = sorted(r["f"]["capture_score"] for r in rows if r["q"] == q)
        self.assertEqual(cuts[q], scores[int(len(scores) * 0.8)])
        self.assertEqual(bt5.capture_cuts(rows[:5], self.cfg()), {})                              # fewer than 10 names: no cut, UNKNOWN


class CliTests(unittest.TestCase):
    def test_the_master_command_builds_rows_and_writes_a_receipt_from_local_files_only(self):
        import v345_collect as offslot
        world = World()
        with tempfile.TemporaryDirectory() as tmp:
            root, pit_dir, out = Path(tmp) / "V213Runtime", Path(tmp) / "sec_pit", Path(tmp) / "r5.json"
            bars_dir = offslot.cache_path(root, "universe_prices").parent / "bars"
            bars_dir.mkdir(parents=True)
            for t, b in world.bars.items():
                (bars_dir / f"{t}.json").write_text(json.dumps(b), encoding="utf-8")
            for cik, rec in world.records.items():
                pit_store.write(pit_dir, rec)
            payload = {"universe": {"asof": "2026-11-28", "receipt": {"n_total": 48}, "members": world.members}, "names": world.names, "terms": world.terms, "settle": {"members": 40, "complete": True}}
            now = datetime.now(timezone.utc) - timedelta(hours=1)   # written before the command runs
            offslot.write_stamped_cache(root, "universe_prices", payload, now=now)
            self.assertEqual(bt5.main(["--root", str(root), "--pit-dir", str(pit_dir), "--run-on", "2026-11-28", "--receipt", str(out), "--rows-out", str(Path(tmp) / "rows.gz")]), 0)
            first = out.read_bytes()
            receipt = json.loads(first)
            self.assertEqual((receipt["schema"], receipt["run_on"], receipt["inputs"]["members"], receipt["inputs"]["benchmarks_present"]), ("serenity-r5-receipt-v1", "2026-11-28", 48, {"QQQ": True, "SOXX": True}))
            self.assertGreater(receipt["rows"], 400)
            self.assertEqual(receipt["inputs"]["pit_coverage"], 1.0)                              # every member has a PIT record in this world
            self.assertEqual(receipt["survivorship"]["rows_terminal_fail"] > 0, True)
            self.assertEqual(receipt["config_sha256"], rows5.config_sha256())
            self.assertEqual(bt5.main(["--root", str(root), "--pit-dir", str(pit_dir), "--run-on", "2026-11-28", "--receipt", str(out)]), 0)
            self.assertEqual(out.read_bytes(), first)                                           # deterministic rebuild: byte-identical
            self.assertEqual(bt5.main(["--root", str(Path(tmp) / "none"), "--pit-dir", str(pit_dir), "--run-on", "2026-11-28", "--receipt", str(out)]), 1)


if __name__ == "__main__":
    unittest.main()
