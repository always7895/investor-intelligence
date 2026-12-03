"""v3.4.9 (11): L4 counts customer deposits beside the contract liability (us-gaap and ifrs-full), one balance date, labelled 預收款/合約負債(不是訂單)."""
from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import estimate_ladders as el  # noqa: E402
import ladder_inputs as li  # noqa: E402


def row(end, val):
    return {"end": end, "val": val, "filed": "2026-10-20"}


def gaap(**tags):
    return {"facts": {"us-gaap": {t: {"units": {"USD": [row(*r) for r in rows]}} for t, rows in tags.items()}}}


class Prepayments(unittest.TestCase):
    def test_us_gaap_total_plus_both_deposit_tags_on_one_date(self):
        got = li.prepayments(gaap(ContractWithCustomerLiability=[("2026-09-30", 6e8)], CustomerDepositsCurrent=[("2026-09-30", 1e8)],
                                  CustomerDepositsNoncurrent=[("2026-09-30", 5e7)]), "USD")
        self.assertEqual(got, {"amount": 7.5e8, "as_of": "2026-09-30", "deposits": 1.5e8})

    def test_current_and_noncurrent_parts_replace_a_missing_total(self):
        got = li.prepayments(gaap(ContractWithCustomerLiabilityCurrent=[("2026-09-30", 3e8)], ContractWithCustomerLiabilityNoncurrent=[("2026-09-30", 2e8)]), "USD")
        self.assertEqual((got["amount"], got["deposits"]), (5e8, 0))

    def test_parts_from_an_older_balance_date_are_never_mixed_in(self):
        got = li.prepayments(gaap(ContractWithCustomerLiability=[("2026-06-30", 6e8)], CustomerDepositsCurrent=[("2026-09-30", 1e8)]), "USD")
        self.assertEqual(got, {"amount": 1e8, "as_of": "2026-09-30", "deposits": 1e8})

    def test_ifrs_contract_liabilities_in_the_reporting_unit_and_no_tag_is_none(self):
        facts = {"facts": {"ifrs-full": {"ContractLiabilities": {"units": {"TWD": [row("2026-06-30", 9e10)]}}}}}
        self.assertEqual(li.prepayments(facts, "TWD"), {"amount": 9e10, "as_of": "2026-06-30", "deposits": 0})
        self.assertIsNone(li.prepayments(facts, "USD"))
        self.assertIsNone(li.prepayments({"facts": {}}, "USD"))

    def test_deposits_feed_level_4_with_the_new_label_and_the_floor_is_not_an_order(self):
        ends = ("2023-12-31", "2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")
        quarters = [{"end": e, "revenue": 1e9 * (1 + 0.03 * i)} for i, e in enumerate(ends)]
        base = {"symbol": "ZZ", "layer": "L1", "rev_ccy": "USD", "quarters": quarters, "quarters_kind": "FILING"}
        with_dep = {**base, "contract_liability": {"amount": 7.5e8, "as_of": "2026-09-30", "deposits": 1.5e8}}
        blocks = el.build_all({"ZZ": with_dep}, date(2026, 11, 28))["blocks"]["ZZ"]
        self.assertEqual((blocks["ord"]["lv"], blocks["ord"]["label"]), (4, "預收款/合約負債(不是訂單)"))
        self.assertAlmostEqual(blocks["ord"]["m12"], 7.5e8, delta=7.5e8 * 0.002)


if __name__ == "__main__":
    unittest.main()
