"""v3.4.6 (2c): ladder inputs built from held data, flags default on."""
from __future__ import annotations

import json, os, shutil, sys, tempfile, unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import estimate_ladders as el, ladder_inputs as li, v342_cadence as cadence, v342_sec_seal as seal, v345_collect as offslot  # noqa: E402

NOW, REPORT, US, KR, TW = datetime(2026, 11, 28, 6, 0, tzinfo=timezone.utc), json.loads((ROOT / "tests/golive/fixtures/kv-prior/k013.bin").read_bytes()), "MU", "000660.KS", "3006.TW"

def facts(n=14, rpo=True):
    ends, y, m = [], 2026, 9
    for _ in range(n): ends.append(date(y, m, {3: 31, 6: 30, 9: 30, 12: 31}[m])); m -= 3; (y, m) = (y - 1, 12) if m < 3 else (y, m)
    rows = [{"start": (e - timedelta(days=89)).isoformat(), "end": e.isoformat(), "val": 1e9 * (1 + 0.03 * i), "filed": (e + timedelta(days=30)).isoformat(), "form": "10-Q", "accn": f"0-{i}"} for i, e in enumerate(reversed(ends))]
    g = {"Revenues": {"units": {"USD": rows}}, "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": [{"start": "2026-07-01", "end": "2026-09-30", "val": 1.12e9, "filed": "2026-10-20"}]}},
         "ContractWithCustomerLiability": {"units": {"USD": [{"end": "2026-09-30", "val": 6e8, "filed": "2026-10-20"}]}}}
    if rpo: g["RevenueRemainingPerformanceObligation"] = {"units": {"USD": [{"end": "2026-06-30", "val": 4e9, "filed": "2026-08-01"}, {"end": "2026-09-30", "val": 5e9, "filed": "2026-10-20"}]}}
    return {"cik": 723125, "facts": {"us-gaap": g, "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [{"end": "2026-09-30", "val": 1.1e9, "filed": "2026-10-20"}]}}}}}

def prices(now=NOW):
    closes = [[(date(2026, 11, 27) - timedelta(days=7 * (103 - k))).isoformat(), 100 + k] for k in range(104)]
    return {"schema": "v346-prices-fx-v1", "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "fx": {"rates": {"KRW": {"usd_per_unit": 0.00072}}},
            "symbols": {US: {"price_state": "QUOTED", "price": 203.0, "currency": "USD", "closes_w": closes, "shares": 1.1e9, "adr_ratio": None}}}

class Inputs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root = Path(self.tmp.name) / "runtime"; (self.root / "config").mkdir(parents=True)
        shutil.copy(ROOT / "config/bottleneck-layers-v3.json", self.root / "config"); ciks = offslot.companyfacts_cache_dir(self.root) / "ciks"; ciks.mkdir(parents=True)
        (ciks / "CIK0000723125.json").write_text(json.dumps(facts()), encoding="utf-8")
        offslot.write_stamped_cache(self.root, "sec_companyfacts", {"ciks": {"0000723125": {"tickers": [US]}}}, now=NOW, max_age_hours=168.0)
        self.report = {"universe": [{"ticker": t} for t in (US, KR, TW)], "ranks": []}
    def test_slot_data_inventory_timing_basis_and_fallbacks(self):
        inputs = li.build_inputs(self.report, self.root, NOW, prices()); mu = inputs[US]
        self.assertEqual((mu["rev_ccy"], len(mu["quarters"]), mu["orders"]["amount"], mu["orders"]["prior"], mu["contract_liability"]["amount"], mu["shares"], len(mu["price"]["closes"])), ("USD", 14, 5e9, 4e9, 6e8, {"basic_now": 1.1e9, "diluted_latest": 1.12e9}, 104))
        held = el.build_all(inputs, NOW.date())["blocks"][US]["rev"]; self.assertEqual((held["lv"], held["reason"], held["fy"][1:]), (None, el.REV_HOLD, ["T", "MEM"]))
        inputs[US]["layer"] = "compute"; bl = el.build_all(inputs, NOW.date()); cov = bl["coverage"]
        self.assertEqual((bl["blocks"][US]["rev"]["lv"], bl["blocks"][US]["px"]["v"], bl["blocks"][KR]["rev"]["reason"], bl["blocks"][TW]["rev"]["reason"], cov["rev"]["n"]), (3, "QUOTED", "KR_DART_KEY_MISSING", "TW_MONTHLY_HISTORY_INSUFFICIENT", 1))
        self.assertIsNotNone(bl["blocks"][US]["ord"]["lv"])
        for k in ("rev", "ord", "px"): self.assertEqual(cov[k]["n"] + sum(cov[k].get("reasons", {}).values()), 3)
        inv = lambda *rs: {"facts": {"us-gaap": {"InventoryNet": {"units": {"USD": [{"end": e, "val": v, "filed": "2026-10-20"} for e, v in rs]}}}}}
        self.assertAlmostEqual(li.inventory_yoy(inv(("2025-09-30", 100.0), ("2026-06-30", 150.0), ("2026-09-30", 160.0)), NOW.date()), 0.6)
        for doc_i, anc in ((inv(("2026-06-30", 150.0), ("2026-09-30", 160.0)), None), (inv(("2025-03-31", 100.0), ("2026-03-31", 160.0)), None), ({"facts": {"us-gaap": {}}}, None), (inv(("2025-09-30", 100.0), ("2026-09-30", 160.0)), "2026-06-30")):
            self.assertIsNone(li.inventory_yoy(doc_i, NOW.date(), anc))
        self.assertAlmostEqual(li.inventory_yoy(inv(("2025-09-30", 100.0), ("2026-09-30", 160.0)), NOW.date(), "2026-09-30"), 0.6)
        self.assertIsNone(li.build_inputs(self.report, self.root, NOW)[US].get("inv_yoy"))
        f = facts(); f["facts"]["us-gaap"]["Revenues"]["units"]["USD"].pop()
        f["facts"]["us-gaap"]["InventoryNet"] = {"units": {"USD": [{"end": e, "val": v, "filed": "2026-10-20"} for e, v in (("2025-09-30", 100.0), ("2026-09-30", 160.0))]}}
        (offslot.companyfacts_cache_dir(self.root) / "ciks/CIK0000723125.json").write_text(json.dumps(f), encoding="utf-8")
        q = {**li.build_inputs(self.report, self.root, NOW)[US]["quarters"][-1], "end": "2026-09-30"}
        self.assertAlmostEqual(li.build_inputs({**self.report, "revenue_trend_basis": {US: {"revenue_quarters": [q], "operands": [[{"unit": "USD"}]], "yoy": 0.1, "yoy_prev": 0.1}}}, self.root, NOW)[US]["inv_yoy"], 0.6)
        self.assertNotIn("inv_yoy", li.build_inputs(self.report, self.root, NOW)[US])
        cache = self.root / "data/cache/v21/order_timing"; cache.mkdir(parents=True); (cache / "CIK0000723125.json").write_text(json.dumps({"status": "DISCLOSED", "schedule": {"m6": 20.0, "m12": 45.0}}), encoding="utf-8")
        self.assertEqual(el.build_all(li.build_inputs(self.report, self.root, NOW), NOW.date())["blocks"][US]["ord"]["lv"], 1)
        self.assertAlmostEqual(el.build_all(li.build_inputs(self.report, self.root, NOW), NOW.date())["blocks"][US]["ord"]["m12"], 5e9 * 0.45, delta=5e9 * 0.002)
        inp_kr = li.build_inputs({**self.report, "ranks": [{"ticker": KR, "period_end": "2026-06-30", "annual_revenue_usd": 4e9, "prior_annual_revenue_usd": 3e9}]}, self.root, NOW)[KR]
        self.assertEqual((inp_kr["annual"]["revenue"], "why_no_data" in inp_kr), (4e9, False)); inp_kr["layer"] = "compute"
        self.assertEqual(el.build_all({KR: inp_kr}, NOW.date())["blocks"][KR]["rev"]["lv"], 4)
        self.assertNotIn("price", li.build_inputs(self.report, self.root, NOW, prices(NOW - timedelta(days=9)))[US])
        shutil.rmtree(offslot.companyfacts_cache_dir(self.root)); inputs2 = li.build_inputs(self.report, self.root, NOW); b2 = el.build_all(inputs2, NOW.date())["blocks"][US]
        self.assertTrue(inputs2[US]["why_no_data"] == "NO_PERIODIC_REVENUE_SOURCE" and b2["rev"]["lv"] is None and b2["ord"]["reason"] and b2["px"]["reason"])
        r_ifrs = lambda te, val, fl: {"start": f"{int(te[:4])}-01-01", "end": te, "val": val, "filed": fl, "form": "20-F", "accn": "a" + te}
        ifrs = {"cik": 1046179, "facts": {"ifrs-full": {"Revenue": {"units": {"TWD": [r_ifrs("2024-12-31", 3e12, "2025-04-15"), r_ifrs("2023-12-31", 2e12, "2024-04-15")]}}, "RevenueFromContractsWithCustomers": {"units": {"TWD": [r_ifrs("2024-12-31", 3e12, "2025-04-15")]}}}}}
        inp_tsm = li._revenue(ifrs, "x", date(2026, 11, 28)); self.assertEqual(inp_tsm["annual"], {"end": "2024-12-31", "revenue": 3e12, "prior": 2e12})
        self.assertEqual([el.build_all({"TSM": {"symbol": "TSM", **inp_tsm}}, NOW.date())["blocks"]["TSM"][k]["reason"] for k in ("rev", "ord", "px")], ["ANCHOR_STALE"] * 3)

class SealWiring(unittest.TestCase):
    def test_flags_and_ladder_blocks(self):
        with patch.dict(os.environ, {}, clear=False):
            for name in cadence.V346_SEAL_FLAGS:
                os.environ.pop(name, None); self.assertTrue(cadence.v346_flag(name), name)
                with patch.dict(os.environ, {name: "0"}): self.assertFalse(cadence.v346_flag(name), name)
        with tempfile.TemporaryDirectory() as d, patch.object(seal, "SCRATCH", Path(d)):
            shutil.copytree(ROOT / "config", Path(d) / "config", ignore=shutil.ignore_patterns("sources"))
            blocks = seal.ladder_blocks(REPORT, NOW)
            self.assertTrue(len(blocks) == 61 and all(b["rev"]["lv"] or b["rev"]["reason"] for b in blocks.values()))
            with patch.dict(os.environ, {"V346_SEAL_LADDERS": "0"}): self.assertEqual(seal.ladder_blocks(REPORT, NOW), {})
            self.assertEqual(seal.ladder_blocks({"universe": "bad"}, NOW), {})

if __name__ == "__main__": unittest.main()
