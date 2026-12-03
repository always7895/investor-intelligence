"""v3.4.6 (2c) item 1-2: the ladder inputs are built in the slot from held data (companyfacts cache, sealed report, T05 prices), flags default on."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import estimate_ladders as el  # noqa: E402
import ladder_inputs as li  # noqa: E402
import v342_cadence as cadence  # noqa: E402
import v342_sec_seal as seal  # noqa: E402
import v345_collect as offslot  # noqa: E402

NOW = datetime(2026, 11, 28, 6, 0, tzinfo=timezone.utc)
REPORT = json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes())
US, KR, TW = "MU", "000660.KS", "3006.TW"


def facts(n=14, rpo=True):
    ends, y, m = [], 2026, 9
    for _ in range(n):
        ends.append(date(y, m, {3: 31, 6: 30, 9: 30, 12: 31}[m]))
        m -= 3
        if m < 3:
            m, y = 12, y - 1
    ends.reverse()
    rows = [{"start": (e - timedelta(days=89)).isoformat(), "end": e.isoformat(), "val": 1e9 * (1 + 0.03 * i), "filed": (e + timedelta(days=30)).isoformat(),
             "form": "10-Q", "accn": f"0-{i}"} for i, e in enumerate(ends)]
    out = {"cik": 723125, "facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}, "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [
        {"end": "2026-09-30", "val": 1.1e9, "filed": "2026-10-20"}]}}}}}
    g = out["facts"]["us-gaap"]
    g["WeightedAverageNumberOfDilutedSharesOutstanding"] = {"units": {"shares": [{"start": "2026-07-01", "end": "2026-09-30", "val": 1.12e9, "filed": "2026-10-20"}]}}
    g["ContractWithCustomerLiability"] = {"units": {"USD": [{"end": "2026-09-30", "val": 6e8, "filed": "2026-10-20"}]}}
    if rpo:
        g["RevenueRemainingPerformanceObligation"] = {"units": {"USD": [{"end": "2026-06-30", "val": 4e9, "filed": "2026-08-01"},
                                                                       {"end": "2026-09-30", "val": 5e9, "filed": "2026-10-20"}]}}
    return out


def prices(now=NOW):
    closes = [[(date(2026, 11, 27) - timedelta(days=7 * (103 - k))).isoformat(), 100 + k] for k in range(104)]
    return {"schema": "v346-prices-fx-v1", "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "fx": {"rates": {"KRW": {"usd_per_unit": 0.00072}}},
            "symbols": {US: {"price_state": "QUOTED", "price": 203.0, "currency": "USD", "closes_w": closes, "shares": 1.1e9, "adr_ratio": None}}}


class Inputs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "runtime"
        (self.root / "config").mkdir(parents=True)
        shutil.copy(ROOT / "config/bottleneck-layers-v3.json", self.root / "config")
        ciks = offslot.companyfacts_cache_dir(self.root) / "ciks"
        ciks.mkdir(parents=True)
        (ciks / "CIK0000723125.json").write_text(json.dumps(facts()), encoding="utf-8")
        offslot.write_stamped_cache(self.root, "sec_companyfacts", {"ciks": {"0000723125": {"tickers": [US]}}}, now=NOW, max_age_hours=168.0)
        self.report = {"universe": [{"ticker": t} for t in (US, KR, TW)], "ranks": []}

    def tearDown(self):
        self.tmp.cleanup()

    def test_slot_data_becomes_a_complete_input_and_every_name_has_a_level_or_a_reason(self):
        inputs = li.build_inputs(self.report, self.root, NOW, prices())
        mu = inputs[US]
        self.assertEqual(mu["rev_ccy"], "USD")
        self.assertEqual(len(mu["quarters"]), 14)
        self.assertEqual(mu["orders"]["amount"], 5e9)
        self.assertEqual(mu["orders"]["prior"], 4e9)
        self.assertEqual(mu["contract_liability"]["amount"], 6e8)
        self.assertEqual(mu["shares"], {"basic_now": 1.1e9, "diluted_latest": 1.12e9})
        self.assertEqual(len(mu["price"]["closes"]), 104)
        held = el.build_all(inputs, NOW.date())["blocks"][US]["rev"]   # MU is a memory-layer name: since v3.5.4 its estimate is withheld and the reported growth is kept as a fact
        self.assertEqual((held["lv"], held["reason"], held["fy"][1:]), (None, el.REV_HOLD, ["T", "MEM"]))
        inputs[US]["layer"] = "compute"   # the rest of the chain is checked on a layer that is not withheld
        blocks = el.build_all(inputs, NOW.date())
        self.assertEqual(blocks["blocks"][US]["rev"]["lv"], 3)
        self.assertEqual(blocks["blocks"][US]["px"]["v"], "QUOTED")  # 14 quarters give the P/S history
        self.assertIsNotNone(blocks["blocks"][US]["ord"]["lv"])
        self.assertEqual(blocks["blocks"][KR]["rev"]["reason"], "KR_DART_KEY_MISSING")
        self.assertEqual(blocks["blocks"][TW]["rev"]["reason"], "TW_MONTHLY_HISTORY_INSUFFICIENT")
        cov = blocks["coverage"]
        for key in ("rev", "ord", "px"):
            self.assertEqual(cov[key]["n"] + sum(cov[key].get("reasons", {}).values()), 3)
        self.assertEqual(cov["rev"]["n"], 1)

    def test_v354_inventory_yoy_compares_the_same_balance_date_a_year_apart(self):
        inv = lambda *rows: {"facts": {"us-gaap": {"InventoryNet": {"units": {"USD": [{"end": e, "val": v, "filed": "2026-10-20"} for e, v in rows]}}}}}  # noqa: E731
        self.assertAlmostEqual(li.inventory_yoy(inv(("2025-09-30", 100.0), ("2026-06-30", 150.0), ("2026-09-30", 160.0)), NOW.date()), 0.6)
        self.assertIsNone(li.inventory_yoy(inv(("2026-06-30", 150.0), ("2026-09-30", 160.0)), NOW.date()))   # no year-ago date
        self.assertIsNone(li.inventory_yoy(inv(("2025-03-31", 100.0), ("2026-03-31", 160.0)), NOW.date()))   # the newest balance is older than the anchor limit
        self.assertIsNone(li.inventory_yoy({"facts": {"us-gaap": {}}}, NOW.date()))
        full = inv(("2025-09-30", 100.0), ("2026-09-30", 160.0))
        self.assertAlmostEqual(li.inventory_yoy(full, NOW.date(), "2026-09-30"), 0.6)
        self.assertIsNone(li.inventory_yoy(full, NOW.date(), "2026-06-30"))   # R47 F7: the balance date must sit at the revenue anchor it is compared with
        self.assertEqual(li.build_inputs(self.report, self.root, NOW)[US].get("inv_yoy"), None)   # the fixture facts carry no InventoryNet

    def test_v354_inventory_anchor_follows_the_sealed_basis_quarter(self):   # R48 N1
        f = facts()
        f["facts"]["us-gaap"]["Revenues"]["units"]["USD"].pop()   # companyfacts revenue ends 2026-06-30; the sealed basis adds 2026-09-30
        f["facts"]["us-gaap"]["InventoryNet"] = {"units": {"USD": [{"end": e, "val": v, "filed": "2026-10-20"} for e, v in (("2025-09-30", 100.0), ("2026-09-30", 160.0))]}}
        path = offslot.companyfacts_cache_dir(self.root) / "ciks/CIK0000723125.json"
        path.write_text(json.dumps(f), encoding="utf-8")
        q = {**li.build_inputs(self.report, self.root, NOW)[US]["quarters"][-1], "end": "2026-09-30"}
        basis = {US: {"revenue_quarters": [q], "operands": [[{"unit": "USD"}]], "yoy": 0.1, "yoy_prev": 0.1}}
        self.assertAlmostEqual(li.build_inputs({**self.report, "revenue_trend_basis": basis}, self.root, NOW)[US]["inv_yoy"], 0.6)
        self.assertNotIn("inv_yoy", li.build_inputs(self.report, self.root, NOW)[US])   # without the basis the anchor is 2026-06-30, 92 days from the balance date

    def test_rpo_timing_from_the_order_timing_cache_gives_order_level_1(self):
        cache = self.root / "data/cache/v21/order_timing"
        cache.mkdir(parents=True)
        (cache / "CIK0000723125.json").write_text(json.dumps({"status": "DISCLOSED", "schedule": {"m6": 20.0, "m12": 45.0}}), encoding="utf-8")
        block = el.build_all(li.build_inputs(self.report, self.root, NOW), NOW.date())["blocks"][US]
        self.assertEqual(block["ord"]["lv"], 1)
        self.assertAlmostEqual(block["ord"]["m12"], 5e9 * 0.45, delta=5e9 * 0.002)

    def test_the_sealed_basis_wins_and_a_ranked_annual_pair_is_the_fallback(self):
        report = {**self.report, "ranks": [{"ticker": KR, "period_end": "2026-06-30", "annual_revenue_usd": 4e9, "prior_annual_revenue_usd": 3e9}]}
        inp = li.build_inputs(report, self.root, NOW)[KR]
        self.assertEqual(inp["annual"]["revenue"], 4e9)
        self.assertNotIn("why_no_data", inp)
        inp["layer"] = "compute"   # KR is a memory-layer name, whose revenue estimate is withheld since v3.5.4; the fallback chain is checked on another layer
        self.assertEqual(el.build_all({KR: inp}, NOW.date())["blocks"][KR]["rev"]["lv"], 4)

    def test_missing_or_stale_pieces_fall_down_with_named_reasons_and_never_raise(self):
        self.assertNotIn("price", li.build_inputs(self.report, self.root, NOW, prices(NOW - timedelta(days=9)))[US])
        shutil.rmtree(offslot.companyfacts_cache_dir(self.root))
        inputs = li.build_inputs(self.report, self.root, NOW)
        self.assertEqual(inputs[US]["why_no_data"], "NO_PERIODIC_REVENUE_SOURCE")
        block = el.build_all(inputs, NOW.date())["blocks"][US]
        self.assertIsNone(block["rev"]["lv"])
        self.assertTrue(block["ord"]["reason"] and block["px"]["reason"])

    def test_ifrs_annual_pair_uses_two_different_years_and_the_stale_reason_reaches_all_three_estimates(self):
        def row(tag_end, val, filed):
            y = int(tag_end[:4])
            return {"start": f"{y}-01-01", "end": tag_end, "val": val, "filed": filed, "form": "20-F", "accn": "a" + tag_end}
        ifrs = {"cik": 1046179, "facts": {"ifrs-full": {
            "Revenue": {"units": {"TWD": [row("2024-12-31", 3e12, "2025-04-15"), row("2023-12-31", 2e12, "2024-04-15")]}},
            "RevenueFromContractsWithCustomers": {"units": {"TWD": [row("2024-12-31", 3e12, "2025-04-15")]}}}}}
        inp = li._revenue(ifrs, "x", date(2026, 11, 28))
        self.assertEqual(inp["annual"], {"end": "2024-12-31", "revenue": 3e12, "prior": 2e12})
        block = el.build_all({"TSM": {"symbol": "TSM", **inp}}, NOW.date())["blocks"]["TSM"]
        self.assertEqual([block[k]["reason"] for k in ("rev", "ord", "px")], ["ANCHOR_STALE"] * 3)


class SealWiring(unittest.TestCase):
    def test_flags_default_on_and_env_zero_disables(self):
        with patch.dict(os.environ, {}, clear=False):
            for name in cadence.V346_SEAL_FLAGS:
                os.environ.pop(name, None)
                self.assertTrue(cadence.v346_flag(name), name)
                with patch.dict(os.environ, {name: "0"}):
                    self.assertFalse(cadence.v346_flag(name), name)

    def test_ladder_blocks_follow_the_flag_and_never_raise(self):
        with tempfile.TemporaryDirectory() as d, patch.object(seal, "SCRATCH", Path(d)):
            shutil.copytree(ROOT / "config", Path(d) / "config", ignore=shutil.ignore_patterns("sources"))
            blocks = seal.ladder_blocks(REPORT, NOW)
            self.assertEqual(len(blocks), 61)  # no companyfacts: every name keeps a named reason, none is blank
            self.assertTrue(all(b["rev"]["lv"] or b["rev"]["reason"] for b in blocks.values()))
            with patch.dict(os.environ, {"V346_SEAL_LADDERS": "0"}):
                self.assertEqual(seal.ladder_blocks(REPORT, NOW), {})
            self.assertEqual(seal.ladder_blocks({"universe": "bad"}, NOW), {})


if __name__ == "__main__":
    unittest.main()
