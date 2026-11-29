"""v3.5.0 (T16) estimate scorecard: ledger is append-only and idempotent, scoring is a deterministic recomputation, the sealed lines only read scored.json."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import estimate_ladders as el  # noqa: E402
import estimate_scorecard as sc  # noqa: E402

ENDS = ["2023-12-31", "2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31",
        "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
QS = [{"end": e, "revenue": r} for e, r in zip(ENDS, (60.0, 64.0, 68.0, 75.0, 80.0, 85.0, 90.0, 100.0, 110.0, 120.0, 130.0, 140.0))]
AS_OF = date(2026, 11, 28)
NOW = datetime(2027, 6, 1, 3, 0, tzinfo=timezone.utc)
PX = {"v": "QUOTED", "h6": [-5.0, 3.0, 9.0], "h12": [-10.0, 8.0, 20.0], "as_of": "2026-11-27"}


def block():
    inp = {"symbol": "T1", "layer": "L", "rev_ccy": "USD", "quarters": QS, "quarters_kind": "FILING"}
    b = el.build_all({"T1": inp}, AS_OF)["blocks"]["T1"]
    b["px"] = PX
    return b


def later(*vals):
    ends = ("2026-12-31", "2027-03-31", "2027-06-30", "2027-09-30")
    return {"rev_ccy": "USD", "quarters": QS + [{"end": e, "revenue": v} for e, v in zip(ends, vals)],
            "price": {"closes": [["2026-11-27", 100.0], ["2027-05-28", 110.0]]}}


class Scorecard(unittest.TestCase):
    def test_rows_carry_the_published_estimate_only(self):
        b = block()
        self.assertEqual(b["rev"]["an"], "2026-09-30")
        rows = sc.rows_from_block("T1", b, "run1")
        self.assertEqual([(r["m"], r["h"], r["v"]) for r in rows], [("rev", 6, b["rev"]["m6"]), ("rev", 12, b["rev"]["m12"]), ("px", 6, 3.0), ("px", 12, 8.0)])
        self.assertEqual(sc.rows_from_block("T1", {**b, "px": {"v": "無報價情境"}}, "r")[-1]["m"], "rev")   # a no-quote scenario is never scored
        self.assertEqual(sc.rows_from_block("T1", {**b, "rev": {k: v for k, v in b["rev"].items() if k != "an"}}, "r")[0]["m"], "px")   # an older seal has no anchor

    def test_ledger_is_append_only_and_idempotent(self):
        rows = sc.rows_from_block("T1", block(), "run1")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertEqual(sc.append(root, rows), 4)
            first = (root / sc.DIR / "ledger.jsonl").read_bytes()
            self.assertEqual(sc.append(root, [{**r, "run": "run2"} for r in rows]), 0)   # a re-seal of the same quarter / month adds nothing
            self.assertEqual(sc.append(root, [{**rows[0], "an": "2026-12-31", "run": "run3"}]), 1)
            self.assertTrue((root / sc.DIR / "ledger.jsonl").read_bytes().startswith(first))

    def test_score_recomputation_is_deterministic(self):
        b = block()
        rows = sc.rows_from_block("T1", b, "run1")
        inputs = {"T1": later(150.0, 160.0)}
        out = sc.score(rows, inputs, NOW.date())
        act6, band = 310.0, b["rev"]["band"]["pct"]
        want_hit = int(abs(act6 / b["rev"]["m6"] - 1) * 100 <= band)
        self.assertEqual(out["last"]["T1"], [["px", 6, "QUOTED", 3.0, 10.0, 0], ["rev", 6, "L3", b["rev"]["m6"], act6, want_hit]])   # 12M rows are still pending
        self.assertEqual(out["by"], {"px:QUOTED": [0, 1], "rev:L3": [want_hit, 1]})
        self.assertEqual((out["rec"], out["n"]), (4, 2))
        self.assertEqual(json.dumps(out), json.dumps(sc.score(list(rows), inputs, NOW.date())))
        full = sc.score(rows, {"T1": later(150.0, 160.0, 170.0, 180.0)}, NOW.date())["last"]["T1"]
        self.assertEqual([r[:2] for r in full], [["px", 6], ["rev", 6], ["rev", 12]])
        self.assertEqual(full[2][4], 660.0)   # 12M scored once four quarters exist

    def test_price_rows_score_on_every_day_of_a_resampled_cache(self):
        px6 = [r for r in sc.rows_from_block("T1", block(), "r") if r["m"] == "px" and r["h"] == 6]
        start, scored = date(2026, 10, 1), 0
        for k in range(12):   # the cache keeps every 5th bar counted back from the newest bar, so the exact as_of / target day is usually missing
            newest = date(2027, 5, 29) + timedelta(days=k)
            days = [newest - timedelta(days=5 * i) for i in range(60)]
            closes = [[d.isoformat(), 100.0 + (d - start).days * 0.1] for d in sorted(days)]
            out = sc.score(px6, {"T1": {"price": {"closes": closes}}}, newest)
            scored += out["n"]
        self.assertEqual(scored, 12)

    def test_revenue_actual_is_frozen_once_scored(self):
        rows = [r for r in sc.rows_from_block("T1", block(), "r") if r["m"] == "rev" and r["h"] == 6]
        frozen: dict = {}
        first = sc.score(rows, {"T1": later(150.0, 160.0)}, NOW.date(), frozen)
        restated = sc.score(rows, {"T1": later(150.0, 400.0)}, NOW.date(), frozen)   # a restatement of the second quarter
        self.assertEqual(first["last"], restated["last"])
        self.assertEqual(restated["last"]["T1"][0][4], 310.0)
        self.assertNotEqual(sc.score(rows, {"T1": later(150.0, 400.0)}, NOW.date())["last"]["T1"][0][4], 310.0)   # without the freeze it would move

    def test_unscorable_stays_pending(self):
        rows = sc.rows_from_block("T1", block(), "run1")
        wrong_ccy = {"T1": {**later(150.0, 160.0), "rev_ccy": "EUR"}}
        self.assertEqual(sc.score(rows, wrong_ccy, NOW.date())["n"], 1)   # the price row only
        gap = {"T1": later(150.0)}
        gap["T1"]["quarters"].append({"end": "2027-09-30", "revenue": 99.0})   # a missing quarter breaks the chain
        self.assertEqual(sc.score(rows, gap, NOW.date())["last"]["T1"][0][:2], ["px", 6])
        self.assertEqual(sc.score(rows, {"T1": later(150.0, 160.0)}, date(2027, 5, 1))["n"], 2 - 1)   # price horizon not reached yet

    def test_run_records_the_latest_seal_and_never_raises(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            seal = root / "data/v342-snapshots/RUN1"
            seal.mkdir(parents=True)
            body = json.dumps({"schema": "V345_COMPANY_VIEW_MODEL_V1", "cards": {"T1": {"estimate_ladders": block()}, "T2": {}}})
            (seal / "objects.json").write_text(json.dumps({"blob:v1:x": body, "other": "{}"}), encoding="utf-8")
            out = root / "data/v342-sec-core/output"
            out.mkdir(parents=True)
            (out / "v342-seal-latest.json").write_text(json.dumps({"local_seal_relative": "data/v342-snapshots/RUN1"}), encoding="utf-8")
            res = sc.run(root, NOW)   # no growth report: scoring fails by name, the ledger is still written
            self.assertEqual((res["added"], res["status"]), (4, "FAILED"))
            self.assertEqual(sc.run(root, NOW)["added"], 0)
            self.assertEqual({r["run"] for r in sc.load_ledger(root)}, {"RUN1"})

    def test_a_scorecard_error_never_fails_the_seal(self):
        import contextlib
        import io
        from unittest.mock import patch
        sys.path.insert(0, str(ROOT / "tests"))
        import test_v342_macro_cycle as fixture
        import v342_sec_seal as seal
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "data/v342-sec-core/output"
            out.mkdir(parents=True)
            (out / "v342-sec-growth-report.json").write_text(json.dumps(fixture.fresh_report(datetime.now(timezone.utc).replace(microsecond=0))), encoding="utf-8")
            buf = io.StringIO()
            with patch.object(seal, "SCRATCH", Path(d)), patch.object(seal, "OUT", out), patch.object(sc, "summary", side_effect=KeyError("rec")), contextlib.redirect_stdout(buf):
                seal.main()
            res = json.loads(buf.getvalue().splitlines()[-1])
            self.assertEqual((res["status"], res["sc"]), ("SEALED_OFFLINE_HOLD", "SC_KeyError"))

    def test_attach_and_summary_read_only_a_fresh_scored_file(self):
        rows = sc.rows_from_block("T1", block(), "run1")
        doc = {**sc.score(rows, {"T1": later(150.0, 160.0)}, NOW.date()), "at": "2027-06-01T02:00:00Z"}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / sc.DIR).mkdir(parents=True)
            self.assertIsNone(sc.summary(root, NOW))
            (root / sc.DIR / "scored.json").write_text(json.dumps(doc), encoding="utf-8")
            blocks = sc.attach({"T1": {}, "T2": {}}, root, NOW)
            self.assertEqual(sorted(blocks["T1"]["sc"]), ["hr", "p"])
            self.assertNotIn("sc", blocks["T2"])
            self.assertEqual(sc.summary(root, NOW)["rec"], 4)
            stale = datetime(2027, 6, 20, tzinfo=timezone.utc)
            self.assertIsNone(sc.summary(root, stale))
            self.assertNotIn("sc", sc.attach({"T1": {}}, root, stale)["T1"])


if __name__ == "__main__":
    unittest.main()
