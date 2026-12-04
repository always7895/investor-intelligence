"""v4.0 Workbench: strict PIT backtest, v4 accountability ledger, the offline CLI, and Dual-Track isolation (no Workbench artifact,
Tier-3 estimate, TAIFEX EOD row, target price or Buy Call / Buy Put contract can reach the sealed public KV views)."""
from __future__ import annotations

import json
import os
import re
import stat
import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import estimate_scorecard as sc  # noqa: E402
import workbench_backtest_pit as bt  # noqa: E402
import workbench_cli as cli  # noqa: E402

D0 = date(2025, 1, 1)
MARKERS = ("WORKBENCH", "TIER3", "TAIFEX", "EOD_NON_EXECUTABLE", "BUY_CALL", "BUY_PUT", "THEORETICAL_REFERENCE_ONLY", "target_price", "ledger_v4")


def series(p0, p1, days=400, split=None):
    out = []
    for t in range(days):
        p = p0 + (p1 - p0) * t / (days - 1)
        out.append([(D0 + timedelta(days=t)).isoformat(), p / (2 if split is not None and t >= split else 1)])
    return out


PRICES = {"AAA": series(100, 140), "BBB": series(100, 80), "ACWI": series(100, 110), "SPY": series(100, 112), "QQQ": series(100, 115)}
SIGNALS = [{"symbol": "AAA", "filed_date": "2025-01-05", "score": 10}, {"symbol": "BBB", "filed_date": "2025-03-01", "score": 99}]


def test_pit_visibility_withholds_later_filings():
    vis, fut = bt.pit_visible(SIGNALS, date(2025, 2, 1))
    assert (list(vis), fut) == (["AAA"], 1)
    out = bt.run_pit_backtest(SIGNALS, PRICES, ["2025-02-01", "2025-04-01"], as_of=date(2025, 12, 31), horizons=(30,))
    assert [w["n"] for w in out["windows"]] == [1, 2] and out["future_signals_withheld"] == 1
    assert (out["pit_rule"], out["public_kv"], out["turnover"]) == ("filed_date <= rebalance_date", False, 0.5)


@pytest.mark.parametrize("symbol,market,bps", [("AAA", None, 20.0), ("X.KS", None, 40.0), ("AAA", "NONUS", 40.0), ("X.T", "US", 20.0)])
def test_slippage_per_leg(symbol, market, bps):
    assert bt.slippage_bps(symbol, market) == bps


def test_position_return_slippage_delisting_and_split():
    rb, ex = D0, D0 + timedelta(days=30)
    gross = PRICES["AAA"][30][1] / 100
    assert bt.position_return("AAA", rb, ex, PRICES) == pytest.approx(gross * 0.998 / 1.002 - 1)
    assert bt.position_return("AAA", rb, ex, PRICES, market="NONUS") == pytest.approx(gross * 0.996 / 1.004 - 1)
    dl = {"AAA": {"date": (D0 + timedelta(days=10)).isoformat(), "return": -0.5}}
    assert bt.position_return("AAA", rb, ex, PRICES, delistings=dl) == pytest.approx(PRICES["AAA"][10][1] / 100 * 0.5 * 0.998 / 1.002 - 1)
    split = {"CCC": series(100, 140, split=15)}
    act = {"CCC": [{"date": (D0 + timedelta(days=15)).isoformat(), "split_factor": 2.0}]}
    assert bt.position_return("CCC", rb, ex, split, actions=act) == pytest.approx(gross * 0.998 / 1.002 - 1)
    assert bt.position_return("ZZZ", rb, ex, PRICES) is None


def test_pre_split_cash_is_not_magnified_and_order_free():
    px = {"A": [["2025-01-01", 100.0], ["2025-02-01", 55.0]]}
    acts = [{"date": "2025-01-10", "cash": 5.0}, {"date": "2025-01-20", "split_factor": 2.0}]
    for order in (acts, list(reversed(acts))):
        got = bt.position_return("A", date(2025, 1, 1), date(2025, 2, 1), px, actions={"A": order})
        assert got == pytest.approx((2 * 55 + 5) / 100 * 0.998 / 1.002 - 1)   # gross 1.15, never (0.55 + 0.05) x 2 = 1.20
    bad = [{"date": "2025-01-10", "cash": float("nan")}]
    assert bt.position_return("A", date(2025, 1, 1), date(2025, 2, 1), px, actions={"A": bad}) == pytest.approx(0.55 * 0.998 / 1.002 - 1)


def test_delisting_after_a_long_suspension_keeps_the_drawdown():
    px = {"S": [["2025-01-01", 100.0], ["2025-01-20", 40.0]]}   # last trade, then 60+ days suspended before the delisting
    got = bt.position_return("S", date(2025, 1, 1), date(2025, 4, 1), px, delistings={"S": {"date": "2025-03-25", "return": -0.5}})
    assert got == pytest.approx(0.40 * 0.5 * 0.998 / 1.002 - 1)
    nan_dl = {"S": {"date": "2025-03-25", "return": float("nan")}}
    assert bt.position_return("S", date(2025, 1, 1), date(2025, 4, 1), {"S": [["2025-01-01", 100.0]]}, delistings=nan_dl) == -1.0


def test_non_finite_scores_ties_benchmarks_and_adr_subject():
    sig = [{"symbol": "A", "filed_date": "2025-01-05", "score": float("nan")}, {"symbol": "A", "filed_date": "2025-01-05", "score": 5, "tag": "x"},
           {"symbol": "A", "filed_date": "2025-01-05", "score": 5, "tag": "y"}, {"symbol": "B", "filed_date": "2025-01-05", "score": float("inf")}]
    for order in (sig, list(reversed(sig))):
        vis, fut = bt.pit_visible(order, date(2025, 2, 1))
        assert (list(vis), vis["A"]["tag"], fut) == (["A"], "y", 0)
    out = bt.run_pit_backtest(SIGNALS, PRICES, ["2025-04-01"], as_of=date(2025, 12, 31), horizons=(30,), benchmarks=("SPY",))
    w, m = out["windows"][0], out["horizons"]["30"]
    assert set(m["alpha_vs"]) == {"SPY"} and m["win_rate"] == float(w["alpha"]["SPY"] > 0)
    rec = {"symbol": "6758.T", "source": {"underlying": "SONY"}, "cycles": {"MONTHLY": {"expiry": "2026-12-18", "SELL_PUT": {"status": "CANDIDATE", "strike": 20.0, "bid": 0.5, "ask": 0.55}}}}
    row = bt.option_ledger_rows(rec, "2026-Q4")[0]
    assert (row["subject"], row["listing"], row["id"].split("|")[0]) == ("SONY", "6758.T", "SONY")


def test_metrics_benchmarks_and_pending_windows():
    out = bt.run_pit_backtest(SIGNALS, PRICES, [f"2025-{m:02d}-01" for m in (2, 3, 4, 5, 6)], as_of=date(2025, 8, 1))
    h30, h365 = out["horizons"]["30"], out["horizons"]["365"]
    assert set(h30) == {"n", "mean_return", "alpha_vs", "win_rate", "sharpe", "sortino", "max_drawdown"} and set(h30["alpha_vs"]) == {"ACWI", "SPY", "QQQ"}
    assert h365 == {"n": 0} and h30["n"] == 5 and h30["max_drawdown"] <= 0
    w = out["windows"][0]
    assert w["alpha"]["ACWI"] == pytest.approx(w["port"] - w["bench"]["ACWI"], abs=1e-6)


def test_v4_ledger_append_only_fills_and_demotion(tmp_path):
    rows = [{"kind": "est", "id": f"T|{w}|{s}", "state": "SETTLED", "source": s, "window": w, "estimate": e, "lo": e * 0.95, "hi": e * 1.05, "actual": 100.0}
            for w in ("2026-Q1", "2026-Q2") for s, e in (("TIER1", 101.0), ("TIER3_SOCIAL", 130.0), ("CONSENSUS", 108.0))]
    trade = {"kind": "opt", "rule": "BUY_CALL", "side": "BUY", "type": "C", "strike": 100.0, "bid": 2.0, "ask": 2.2}
    rows += [{**trade, "id": f"O|{w}", "state": "SETTLED", "window": w, "settle_close": c} for w, c in (("2026-Q1", 101.0), ("2026-Q2", 100.5))]
    rows += [{**trade, "rule": "SELL_CALL", "side": "SELL", "id": f"S|{w}", "state": "SETTLED", "window": w, "settle_close": c} for w, c in (("2026-Q1", 103.0), ("2026-Q2", 99.0))]
    assert (bt.append_v4_ledger(tmp_path, rows), bt.append_v4_ledger(tmp_path, rows)) == (len(rows), 0)
    assert bt.settle_option({**trade, "side": "SELL", "bid": 2.0}, 103.0) == {"pnl": -100.0, "pnl_mid": -90.0, "fill": 2.0, "intrinsic": 3.0}
    assert bt.settle_option(trade, 106.0)["pnl"] == 380.0
    got = bt.score_v4_ledger(bt.load_v4_ledger(tmp_path))
    assert got["estimates"]["TIER3_SOCIAL"] == {"n": 2, "mae_pct": 30.0, "interval_hit_rate": 0.0} and got["estimates"]["TIER1"]["interval_hit_rate"] == 1.0
    assert got["options"]["BUY_CALL"]["profit_factor"] is None or got["options"]["BUY_CALL"]["net_pnl"] < 0
    assert got["options"]["SELL_CALL"] == {"n": 2, "win_rate": 0.5, "profit_factor": 2.0, "max_single_loss": -100.0, "net_pnl": 100.0, "net_pnl_mid": 120.0}
    assert got["demote"] == ["rule:BUY_CALL", "source:TIER3_SOCIAL"]


def test_v4_ledger_windows_settled_precedence_and_invalid_quotes():
    assert (sc._window_day("2026-Q1"), sc._window_day("2026-Q2"), sc._window_day("2026-Q3"), sc._window_day("2026-Q4")) == (
        date(2026, 3, 31), date(2026, 6, 30), date(2026, 9, 30), date(2026, 12, 31))
    assert sc._trailing_losses({"2026-Q1": True, "2026-Q2": True, "LIVE": False}) == 2   # a free label never breaks (or extends) the run
    assert sc._trailing_losses({"2026-03-31": True, "2026-Q2": True, "2026-Q3": False}) == 0
    assert sc._trailing_losses({"2026-03-15": False, "2026-Q1": True}) == 1
    assert sc._trailing_losses({"2026-03-15": True, "2026-Q1": False}) == 0
    assert sc._trailing_losses({"2026-03-15": True, "2026-Q1": True, "2026-03-01": False}) == 2
    assert sc._trailing_losses({"2026-06-15": False, "2026-Q2": True, "2026-09-15": True, "2026-Q3": True}) == 3
    t = {"kind": "opt", "rule": "SELL_PUT", "side": "SELL", "type": "P", "strike": 100.0, "bid": 2.0, "ask": 2.2, "window": "2026-Q1", "id": "X"}
    got = sc.score_v4_ledger([{**t, "state": "SETTLED", "settle_close": 90.0}, {**t, "state": "OPEN"}])   # a later OPEN copy never hides the settlement
    assert got["options"]["SELL_PUT"]["net_pnl"] == -800.0
    for bad in ({"bid": 2.5}, {"bid": -0.1}, {"ask": float("nan")}, {"strike": float("inf")}):
        with pytest.raises(ValueError):
            sc.v4_option_pnl({**t, **bad}, 95.0)
        assert sc.score_v4_ledger([{**t, **bad, "state": "SETTLED", "settle_close": 95.0}])["options"] == {}


def test_option_ledger_rows_trade_only_candidates():
    rec = {"symbol": "AAA", "cycles": {"MONTHLY": {"expiry": "2026-12-18", "SELL_CALL": {"status": "CANDIDATE", "strike": 110.0, "bid": 1.0, "ask": 1.1},
                                                   "BUY_CALL": {"status": "REJECTED", "rejection_reasons": ["IV_TOO_RICH"]},
                                                   "SELL_PUT": {"status": "THEORETICAL_REFERENCE_ONLY"}}}}
    rows = bt.option_ledger_rows(rec, "LIVE")
    assert [(r["rule"], r["side"], r["type"], r["state"]) for r in rows] == [("SELL_CALL", "SELL", "C", "OPEN")]
    assert bt.settle_rows(rows, {"AAA|2026-12-18": 112.0})[0]["settle_close"] == 112.0


def test_cli_offline_demo_writes_only_to_out_dir(tmp_path, capsys):
    out = tmp_path / "wb"
    assert cli.main(["--offline-demo", "--render-dashboard", "--out-dir", str(out), "--as-of", "2026-12-01"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "OK"
    receipt = json.loads((out / "receipts/workbench-receipt.json").read_text("utf-8"))
    written = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    assert written == set(receipt["files"]) | {"receipts/workbench-receipt.json", "ledger/ledger_v4.jsonl"}
    html = (out / "dashboard.html").read_text("utf-8")
    assert len(html) > 5000 and all(t in html for t in cli.TABS) and "http" not in html.replace("http-equiv", "")
    assert (receipt["public_kv"], receipt["track"], receipt["data_basis"]) == (False, "WORKBENCH_LOCAL_ONLY", "SYNTHETIC_DEMO")
    for rel in receipt["files"]:
        if rel.endswith(".json"):
            doc = json.loads((out / rel).read_text("utf-8"))
            assert doc["public_kv"] is False and not any(str(k).startswith(("blob:v1:", "snapshot:")) for k in doc)
    assert cli.main(["--offline-demo", "--out-dir", str(ROOT / "data" / "wb")]) == 2   # an out dir inside the repository is refused
    data = html.split('<script id="wb-data" type="application/json">', 1)[1].split("</script>", 1)[0]
    assert "<" not in data and json.loads(data)["public_kv"] is False
    assert all(re.fullmatch(r"dossiers/[A-Za-z0-9_-]+\.md", r) for r in receipt["files"] if r.startswith("dossiers/"))
    assert [cli.safe_name(s) for s in ("../x", "a\\b:c", "2330.TW")] == ["___x", "a_b_c", "2330_TW"]
    with pytest.raises(ValueError):
        cli.safe_target(out, "../escape.txt")
    ledger = [json.loads(x) for x in (out / "ledger/ledger_v4.jsonl").read_text("utf-8").splitlines()]
    assert {r["window"] for r in ledger if r.get("state") == "OPEN"} <= {"2026-Q4"}


def test_seal_side_never_imports_or_reads_workbench(tmp_path):
    for name in ("v342_sec_seal.py", "v345_view_models.py", "publish_sealed_snapshot.py", "sync_sealed_snapshot_kv.py", "v342_cycle.py", "sealed_product_policy.py", "v349_seal_blocks.py"):
        assert "workbench" not in (ROOT / "scripts" / name).read_text("utf-8").lower(), name
    sc.append_v4_ledger(tmp_path / sc.DIR, [{"id": "x", "kind": "est", "source": "TIER3_SOCIAL", "estimate": 1.0, "actual": 1.0}])
    assert sc.load_ledger(tmp_path) == [] and sc.summary(tmp_path, cli.datetime(2026, 12, 1, tzinfo=cli.timezone.utc)) is None


def test_workbench_adrs_do_not_widen_public_option_scope_or_parents():
    import v342_sec_seal as seal
    import v358_u4
    assert seal.option_scope({"universe": [{"ticker": "AAA"}]}) == {"AAA", "TSM", "UMC", "ASX"}
    assert v358_u4.adr_parents(ROOT) == {"TSM": "2330.TW", "UMC": "2303.TW", "ASX": "3711.TW"}


def test_sealed_views_stay_clean_while_workbench_artifacts_exist(tmp_path):
    import v345_view_models as vm
    from test_v360_denylist import REPORT, violations
    assert cli.main(["--offline-demo", "--render-dashboard", "--out-dir", str(tmp_path / "wb"), "--as-of", "2026-12-01"]) == 0
    wb = (tmp_path / "wb/receipts/options-4way.json").read_text("utf-8") + (tmp_path / "wb/receipts/rotation.json").read_text("utf-8")
    assert all(m in wb for m in ("BUY_CALL", "TAIFEX", "TIER3_SOCIAL", "EOD_NON_EXECUTABLE"))   # the Workbench side really carries them
    sealed = vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={})
    assert sealed
    for key, body in sealed.items():
        assert not [m for m in MARKERS if m in body], key
        assert violations(json.loads(body)) == [], key


def test_workbench_lexical_reparse_checked_before_resolve(tmp_path, monkeypatch):
    real_out = tmp_path / "real_out"
    real_out.mkdir()
    clean_in = tmp_path / "sub" / ".." / "clean_wb"
    lexical_clean = Path(os.path.abspath(clean_in))
    events: list[tuple[str, str]] = []
    orig_resolve = Path.resolve
    orig_reparse = cli.cp.assert_no_reparse
    orig_inside = cli.cp.assert_inside
    orig_lstat = Path.lstat

    def spy_resolve(self, *args, **kwargs):
        if self == lexical_clean or self == real_out or str(self).startswith(str(tmp_path)):
            events.append(("resolve", str(self)))
        return orig_resolve(self, *args, **kwargs)

    def spy_reparse(path, *, check_file=True, err="UNSAFE_PATH"):
        events.append(("reparse", f"{path}:{check_file}:{err}"))
        return orig_reparse(path, check_file=check_file, err=err)

    def spy_inside(root, target, *, err="OFFSLOT_PATH_OUTSIDE_ROOT"):
        events.append(("inside", f"{root}->{target}:{err}"))
        return orig_inside(root, target, err=err)

    monkeypatch.setattr(Path, "resolve", spy_resolve)
    monkeypatch.setattr(cli.cp, "assert_no_reparse", spy_reparse)
    monkeypatch.setattr(cli.cp, "assert_inside", spy_inside)

    out = cli.safe_out_dir(clean_in)
    assert out == orig_resolve(lexical_clean)
    assert events == [("reparse", f"{lexical_clean}:False:WORKBENCH_UNSAFE_PATH"), ("resolve", str(lexical_clean))]

    events.clear()
    out.mkdir(parents=True)
    target = cli.safe_target(out, "receipts/top20.json")
    raw_target = out / "receipts/top20.json"
    assert events[:4] == [
        ("reparse", f"{raw_target}:True:WORKBENCH_UNSAFE_PATH"),
        ("resolve", str(raw_target)),
        ("resolve", str(out)),
        ("inside", f"{out}->{target}:WORKBENCH_UNSAFE_PATH"),
    ]

    (out / "existing_dir").mkdir()
    with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
        cli.safe_target(out, "existing_dir")

    # Simulate a symlink / reparse point that .resolve() would silently dereference to a clean path
    link_out = tmp_path / "link_out"
    link_dossiers = out / "dossiers"
    safe_sub = out / "safe_sub"
    safe_sub.mkdir()
    reparse_attr = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    fake_link_stat = SimpleNamespace(st_mode=stat.S_IFLNK | 0o777, st_file_attributes=reparse_attr)

    def sim_resolve(self, *args, **kwargs):
        if self == link_out:
            events.append(("resolve", str(self)))
            return orig_resolve(real_out)
        if self == link_dossiers or link_dossiers in self.parents:
            events.append(("resolve", str(self)))
            rel = self.relative_to(link_dossiers) if self != link_dossiers else Path(".")
            return orig_resolve(safe_sub / rel)
        return orig_resolve(self, *args, **kwargs)

    def sim_lstat(self):
        if self in (link_out, link_dossiers):
            return fake_link_stat
        return orig_lstat(self)

    monkeypatch.setattr(Path, "resolve", sim_resolve)
    monkeypatch.setattr(Path, "lstat", sim_lstat)

    events.clear()
    with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
        cli.safe_out_dir(link_out)
    assert not any(ev[0] == "resolve" for ev in events)

    events.clear()
    with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
        cli.safe_target(out, "dossiers/DEMOUS.md")
    assert not any(ev[0] in ("resolve", "inside") for ev in events)


def test_workbench_windows_junction_refused(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows NTFS junction test")
    import _winapi

    real_out = tmp_path / "real_out"
    real_out.mkdir()
    junc_out = tmp_path / "junc_out"
    _winapi.CreateJunction(str(real_out), str(junc_out))
    try:
        with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
            cli.safe_out_dir(junc_out)
        assert cli.main(["--offline-demo", "--out-dir", str(junc_out), "--as-of", "2026-12-01"]) == 2
        assert list(real_out.iterdir()) == []
    finally:
        junc_out.rmdir()

    wb_dir = tmp_path / "wb_real"
    wb_dir.mkdir()
    safe_target_dir = wb_dir / "safe_inside"
    safe_target_dir.mkdir()
    junc_dossiers = wb_dir / "dossiers"
    _winapi.CreateJunction(str(safe_target_dir), str(junc_dossiers))
    try:
        with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
            cli.safe_target(wb_dir, "dossiers/DEMOUS.md")
        assert cli.main(["--offline-demo", "--out-dir", str(wb_dir), "--as-of", "2026-12-01"]) == 2
        assert list(safe_target_dir.iterdir()) == []
    finally:
        junc_dossiers.rmdir()

    wb_ledger_dir = tmp_path / "wb_ledger"
    wb_ledger_dir.mkdir()
    real_ledger = wb_ledger_dir / "real_ledger"
    real_ledger.mkdir()
    junc_ledger = wb_ledger_dir / "ledger"
    _winapi.CreateJunction(str(real_ledger), str(junc_ledger))
    try:
        with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"):
            cli.safe_target(wb_ledger_dir, "ledger/ledger_v4.jsonl")
        assert cli.main(["--offline-demo", "--out-dir", str(wb_ledger_dir), "--as-of", "2026-12-01"]) == 2
        assert list(real_ledger.iterdir()) == []
    finally:
        junc_ledger.rmdir()
