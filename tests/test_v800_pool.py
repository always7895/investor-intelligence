"""v8.0.0 T2: model_version re-baseline, NT cure PIT, US prepayment_yoy, eligible-only global_top20."""
import copy
import importlib
import json
from datetime import date, timedelta
from types import SimpleNamespace

dp = importlib.import_module("dynamic_pool")


def _cfg(top_n=3, buffer=1):
    cfg = copy.deepcopy(dp.load_config())
    cfg["size"].update(top_n=top_n, buffer=buffer)
    return cfg


def _c(sym, score, **kw):
    row = {"symbol": sym, "cik": None, "name": sym, "market": "TW", "currency": "TWD", "sic": None, "sic_group": None, "layer": None, "industry": "x", "score": score, "basis": "V5_CONTINUOUS", "eligible": True, "exit_reason": None, "flags": [], "phase": None, "yoy": 0.5, "ready": True, "wait_reason": None, "why_zh": "", "archetype": None}
    row.update(kw)
    return row


def _pool(**scores):
    return {s: _c(s, v) for s, v in scores.items()}


def _stub_eval(monkeypatch, by_day):
    monkeypatch.setattr(dp, "evaluate_us", lambda inp, ids, days, pinned=(): {d: {} for d in days})
    monkeypatch.setattr(dp, "_eval_global", lambda gu, inp, dates, pinned: {d: {} for d in dates})
    monkeypatch.setattr(dp, "_eval_tw", lambda inp, dt: copy.deepcopy(by_day[dt.isoformat()]))
    monkeypatch.setattr(dp, "_cand_ids", lambda inp, members, dt: [])
    monkeypatch.setattr(dp, "dedupe_listings", lambda cand: cand)


def _ledger(out):
    return json.loads((out / "data" / "cache" / dp.LEDGER_FILE).read_text(encoding="utf-8"))


def _seed(out, day, cand, cfg, mv=None):
    entry = dp.advance(None, day, cand, 0, cfg)
    entry.update(entered_on={s: "2026-11-01" for s in entry["order"]}, names={}, last_scores={}, last_ranks={})
    if mv:
        entry["model_version"] = mv
    (out / "data" / "cache").mkdir(parents=True, exist_ok=True)
    (out / "data" / "cache" / dp.LEDGER_FILE).write_text(json.dumps({"schema": "x", "days": {day: entry}}), encoding="utf-8")
    return entry


def test_model_version_rebaseline_one_shot_in_place_and_noop(tmp_path, monkeypatch):
    cfg = _cfg()
    inp = SimpleNamespace(cfg=cfg)
    mv = cfg["rotation"]["model_version"]
    assert mv == "10.0.0"
    d1, d2 = "2026-12-01", "2026-12-02"
    day2 = _pool(A=90, B=80, N=85, C=70, D=40)
    _stub_eval(monkeypatch, {d1: _pool(A=90, B=80, C=70, D=60), d2: day2})
    old = _seed(tmp_path, d1, _pool(A=90, B=80, C=70, D=60), cfg)
    assert "model_version" not in old
    doc = dp.run_days(inp, [d2], tmp_path)[0]
    e = _ledger(tmp_path)["days"][d2]
    assert e["model_version"] == mv and e["rebaseline"] == {"from": "<8.0.0", "to": mv}
    assert e["changes"] == 0 and e["superseded_order"] == old["order"]
    assert e["order"] == ["A", "N", "B", "C"] and e["exited"] == {"D": "POOL_CUTOVER"}
    assert e["entry_codes"]["N"] == "INITIAL" and e["entered_on"]["N"] == d2 and e["entered_on"]["A"] == "2026-11-01"
    assert [r["reason"] for r in doc["evicted"] if r["symbol"] == "D"] == ["POOL_CUTOVER"]
    snap = _ledger(tmp_path)
    dp.run_days(inp, [d2], tmp_path)
    assert _ledger(tmp_path) == snap
    # A target day already sealed under an older model is recomputed in place from its own inputs.
    _seed(tmp_path, d2, _pool(A=90, B=80, C=70, D=60), cfg)
    dp.run_days(inp, [d2], tmp_path)
    e = _ledger(tmp_path)["days"][d2]
    assert list(_ledger(tmp_path)["days"]) == [d2] and e["exited"] == {"D": "POOL_CUTOVER"} and e["model_version"] == mv and e["changes"] == 0


def test_rebaseline_uses_prev_as_reference_and_keeps_scores(tmp_path, monkeypatch):
    cfg = _cfg()
    inp, mv = SimpleNamespace(cfg=cfg), cfg["rotation"]["model_version"]
    d0, d1 = "2026-12-01", "2026-12-02"
    _stub_eval(monkeypatch, {d1: _pool(A=90, N=85, B=80, C=70)})
    e0 = _seed(tmp_path, d0, _pool(A=90, B=80, C=70, D=60), cfg)
    stale = dp.advance(None, d1, _pool(A=90, B=80, X=75, C=70), 0, cfg)
    stale.update(entered_on={s: "2026-11-15" for s in stale["order"]}, names={}, last_scores={}, last_ranks={})
    led = _ledger(tmp_path)
    led["days"][d1] = stale
    (tmp_path / "data" / "cache" / dp.LEDGER_FILE).write_text(json.dumps(led), encoding="utf-8")
    dp.run_days(inp, [d1], tmp_path)
    e = _ledger(tmp_path)["days"][d1]
    assert e["model_version"] == mv and e["superseded_order"] == e0["order"]
    assert set(e0["order"]) - set(e["order"]) == set(e["exited"]) == {"D"}  # conservation against prev, not the stale d1 row
    assert e["entered_on"]["A"] == "2026-11-01" and e["last_scores"]["D"] is not None and e["last_ranks"]["D"] == e0["order"].index("D") + 1
    # Only the stale day itself exists: it is its own reference, so evicted rows still carry scores and ranks.
    _seed(tmp_path, d1, _pool(A=90, B=80, C=70, D=60), cfg)
    dp.run_days(inp, [d1], tmp_path)
    e = _ledger(tmp_path)["days"][d1]
    assert e["exited"] == {"D": "POOL_CUTOVER"} and e["last_scores"]["D"] is not None and e["last_ranks"]["D"] is not None


def test_same_model_version_keeps_anti_whipsaw_rotation(tmp_path, monkeypatch):
    cfg = _cfg()
    assert (cfg["rotation"]["min_delta"], cfg["rotation"]["confirm_days"], cfg["rotation"]["max_changes_per_day"], cfg["rotation"]["max_changes_per_week"]) == (3.0, 2, 2, 6)
    days = ["2026-12-01", "2026-12-02", "2026-12-03"]
    day_n = _pool(A=90, B=80, C=70, D=60, N=85)
    _stub_eval(monkeypatch, {days[0]: _pool(A=90, B=80, C=70, D=60), days[1]: day_n, days[2]: day_n})
    _seed(tmp_path, "2026-11-30", _pool(A=90, B=80, C=70, D=60), cfg, cfg["rotation"]["model_version"])
    dp.run_days(SimpleNamespace(cfg=cfg), days, tmp_path)
    led = _ledger(tmp_path)
    assert not any("rebaseline" in led["days"][d] for d in days)
    assert "N" not in led["days"][days[1]]["order"] and "N" in led["days"][days[2]]["order"]
    rep = dp.analyze(led, days)
    assert rep["max_day"] <= 2 and rep["total"] == 1 and rep["aba_flips"] == []


def test_nt_cure_is_pit_and_chronic_late_filer_stays_blocked():
    cfg = dp.load_config()
    one = {"kl": [["LATE_FILING_NOTICE", "2026-11-10", "NT 10-Q", "2026-11-20"]]}
    assert dp.check_filing_killers(None, one, date(2026, 11, 15), cfg)[0] == "LATE_FILING_NOTICE"
    assert dp.check_filing_killers(None, one, date(2026, 11, 20), cfg)[0] is None
    assert dp.check_filing_killers(None, one, date(2026, 11, 25), cfg)[0] is None
    legacy = {"kl": [["LATE_FILING_NOTICE", "2026-11-10", "NT 10-Q"]]}
    assert dp.check_filing_killers(None, legacy, date(2026, 11, 25), cfg)[0] == "LATE_FILING_NOTICE"
    chronic = {"kl": [["LATE_FILING_NOTICE", "2026-06-01", "NT 10-K", "2026-06-10"], *one["kl"]]}
    assert dp.check_filing_killers(None, chronic, date(2026, 11, 25), cfg)[0] == "LATE_FILING_NOTICE"


def test_us_prepayment_yoy_pit_and_materiality():
    def pit(rows):
        return {"facts": {"us-gaap": {"ContractWithCustomerLiability": {"units": {"USD": rows}}}}}
    rows = [{"end": "2025-09-30", "val": 100e6, "filed": "2025-10-30"}, {"end": "2026-09-30", "val": 250e6, "filed": "2026-10-30"}]
    assert dp._prepay(pit(rows), "2026-09-30", "2026-11-01", 1e9, {}) == {"prepayment_yoy": 1.5}
    assert dp._prepay(pit(rows), "2026-09-30", "2026-10-15", 1e9, {}) == {}
    assert dp._prepay(pit(rows), "2026-09-30", "2026-11-01", 1e9, {"rpo_yoy": 0.3}) == {}
    tiny = [{"end": "2025-09-30", "val": 76e3, "filed": "2025-10-30"}, {"end": "2026-09-30", "val": 284e3, "filed": "2026-10-30"}]
    assert dp._prepay(pit(tiny), "2026-09-30", "2026-11-01", 1e8, {}) == {} and dp._prepay(pit(tiny), "2026-09-30", "2026-11-01", 2e7, {}) == {}
    boom = [{"end": "2025-09-30", "val": 1e3, "filed": "2025-10-30"}, {"end": "2026-09-30", "val": 10.5e6, "filed": "2026-10-30"}]
    assert dp._prepay(pit(boom), "2026-09-30", "2026-11-01", 5e8, {}) == {}  # $1k base: no +1,049,900 %
    mu = [{"end": "2025-08-28", "val": 169e6, "filed": "2025-10-03"}, {"end": "2026-08-27", "val": 13.0e9, "filed": "2026-10-02"}]
    assert dp._prepay(pit(mu), "2026-08-27", "2026-11-01", 133e9, {})["prepayment_yoy"] > 75.0
    two = {"facts": {"us-gaap": {"ContractWithCustomerLiability": {"units": {"USD": [{"end": "2025-09-30", "val": 0.0, "filed": "2025-10-30"}, {"end": "2026-09-30", "val": 0.0, "filed": "2026-10-30"}]}}, "ContractWithCustomerLiabilityCurrent": {"units": {"USD": rows}}}}}
    assert dp._prepay(two, "2026-09-30", "2026-11-01", 1e9, {}) == {"prepayment_yoy": 1.5}  # zero first tag falls through


def test_global_top20_skips_disqualified_and_refresh_syncs_numbers(tmp_path, monkeypatch):
    cfg = _cfg(top_n=2, buffer=1)
    day = "2026-12-01"
    cand = _pool(A=90, B=80, C=70)
    entry = dp.advance(None, day, cand, 0, cfg)
    entry.update(names={}, last_scores={}, last_ranks={})
    led = {"days": {day: entry}}
    assert [r["symbol"] for r in dp.pool_doc(entry, cand, led, cfg, day)["global_top20"]] == ["A", "B"]
    cand["A"].update(eligible=False, exit_reason="LATE_FILING_NOTICE")
    doc = dp.pool_doc(entry, cand, led, cfg, day)
    assert [r["symbol"] for r in doc["global_top20"]] == ["B", "C"] and len(doc["members"]) == 3
    doc = dp.pool_doc(entry, _pool(A=90, B=80, C=70), led, cfg, day)
    (tmp_path / "data" / "cache").mkdir(parents=True)
    (tmp_path / "data" / "cache" / dp.POOL_FILE).write_text(json.dumps(doc), encoding="utf-8")
    now = {"A": _c("A", 91, archetype="HARDWARE_SUPPLY_BOTTLENECK", industry="半導體業", yoy=1.23456), "B": _c("B", 10, eligible=False, exit_reason="LATE_FILING_NOTICE"), "C": _c("C", 70)}
    monkeypatch.setattr(dp, "_eval_1d", lambda gu, inp, ids, dt, pinned: now)
    out = dp.refresh_numbers(SimpleNamespace(cfg=cfg), "2026-12-02", tmp_path)
    rows = {r["symbol"]: r for r in out["members"]}
    assert rows["A"]["archetype"] == "HARDWARE_SUPPLY_BOTTLENECK" and rows["A"]["industry"] == "半導體業" and rows["A"]["yoy"] == 1.2346 and rows["A"]["score"] == 91
    assert rows["B"]["gate_reason"] == "LATE_FILING_NOTICE" and [r["symbol"] for r in out["global_top20"]] == ["A", "C"]
    assert rows["B"]["eligible"] is False and rows["A"]["eligible"] is True and [r["rank"] for r in out["global_top20"]] == [1, 2] and rows["C"]["rank"] == 3
    assert json.loads((tmp_path / "data" / "cache" / dp.POOL_FILE).read_text(encoding="utf-8"))["numbers_asof"] == "2026-12-02"


# v9.0.0 T2: revenue floor is the last quality gate; radar = sub-floor names passing every v5 gate
RTBM = "REVENUE_TTM_BELOW_MIN"
DAY = date(2026, 12, 1)
ENDS = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
REV = [100e6, 110e6, 120e6, 130e6, 150e6, 175e6, 210e6, 260e6]


def _q8(vals):
    rows = []
    for end, val in zip(ENDS, vals):
        e = date.fromisoformat(end)
        rows.append({"start": (e - timedelta(days=90)).isoformat(), "end": end, "val": val, "filed": (e + timedelta(days=30)).isoformat(), "form": "10-Q"})
    return {"units": {"USD": rows}}


def _check(scale, ttm_none=False, **tags):
    rev = [v * scale for v in REV]
    doc = {"cik": 7, "facts": {"us-gaap": {"Revenues": _q8(rev), "GrossProfit": _q8([v * 0.5 for v in rev]), **tags}}}
    metrics = importlib.import_module("global_universe").facts_metrics(doc, 7, DAY)
    if ttm_none:
        metrics["revenue_ttm"] = None
    return dp.check(doc, metrics, None, DAY, dp.load_config())[0]


def test_check_runs_every_gate_before_revenue_floor():
    burn = {
        "OperatingIncomeLoss": _q8([-5e6] * 8),
        "NetCashProvidedByUsedInOperatingActivities": _q8([-5e6] * 8),
        "CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [{"end": "2026-09-30", "val": 1e6, "filed": "2026-10-30", "form": "10-Q"}]}},
    }
    assert _check(0.1, **burn) == "FUNDING_RUNWAY_CRITICAL"
    assert _check(0.1) == RTBM
    assert _check(1.0, ttm_none=True) == RTBM
    assert _check(1.0) is None
    assert _check(1.0, **burn) == "FUNDING_RUNWAY_CRITICAL"


def test_gate_reason_ranks_revenue_floor_after_price_before_liquidity():
    cfg = dp.load_config()
    gates = cfg["gates"]
    limits = {gates["dilution_pct_policy_key"]: 20.0, gates["atm_pct_policy_key"]: 50.0}

    def reason(shares_yoy=0.0, price_ok=True, dv_ok=True):
        metrics = {"stale": False, "shares_yoy": shares_yoy}
        liq = {"price_ok": price_ok, "dv_ok": dv_ok}
        return dp.gate_reason(metrics, False, None, liq, None, limits, cfg, RTBM)

    assert reason(shares_yoy=0.30) == "DILUTION_BLOCK"
    assert reason(dv_ok=False) == RTBM
    assert reason(price_ok=False, dv_ok=False) == "PRICE_BELOW_MIN"
    assert reason() == RTBM
    assert dp.gate_reason({"stale": False, "shares_yoy": 0.0}, False, None, {"price_ok": True, "dv_ok": False}, None, limits, cfg, None) == "ILLIQUID"


def test_waiting_global_skips_sub_floor_yoy_failures():
    cfg = _cfg(top_n=2, buffer=1)
    day = "2026-12-01"
    cand = _pool(A=90, B=80, C=70)
    for sym, rev in (("SMALL.T", 5e7), ("BIG.T", 3e8), ("NOREV.T", None)):
        cand[sym] = _c(sym, 40, market="JP", eligible=False, exit_reason="YOY_NOT_CONFIRMED_2Q", revenue_ttm_usd=rev)
    entry = dp.advance(None, day, cand, 0, cfg)
    entry.update(names={}, last_scores={}, last_ranks={})
    doc = dp.pool_doc(entry, cand, {"days": {day: entry}}, cfg, day)
    assert {"BIG.T", "NOREV.T"} <= set(doc["waiting_global"])
    assert "SMALL.T" not in doc["waiting_global"]


def _radar_cand():
    base = {"market": "KR", "currency": "KRW", "exit_reason": RTBM, "revenue_ttm_usd": 5e7, "liquidity": {"dv": 1e6}, "eligible": False}
    rows = {
        "A": dict(score=80, industry="Biotechnology", equity_capture="NONE", gross_margin=0.6, shares_yoy=0.05, flags=["Z_FLAG", "A_FLAG"]),
        "B": dict(score=80, exit_reason="ILLIQUID", revenue_ttm_usd=3e8, industry="Banks"),
        "C": dict(score=70, liquidity={"dv": 6e6}, industry="Semiconductors"),
        "D": dict(score=50, ready=None, exit_reason=None, revenue_ttm_usd=3e8, liquidity={"dv": 4e6}),
        "LIVE": dict(score=99),
        "DILU": dict(score=99, exit_reason="DILUTION_BLOCK"),
        "BASIS": dict(score=99, basis="NO_REVENUE_BASIS"),
        "NOTREADY": dict(score=99, ready=False),
        "TINY": dict(score=99, revenue_ttm_usd=1e7),
        "NOREV": dict(score=99, revenue_ttm_usd=None),
        "THIN": dict(score=99, liquidity={"dv": 1e5}),
        "MAIN": dict(score=99, exit_reason=None, revenue_ttm_usd=3e8, liquidity={"dv": 6e6}),
        "LOW": dict(score=49.9),
    }
    return {sym: _c(sym, kw.pop("score"), **{**base, **kw}) for sym, kw in rows.items()}


def test_discovery_radar_admission_order_and_tags():
    cfg = _cfg()
    cfg["discovery_radar"].update(enabled=True, top_n=20, min_score=50.0)
    rows = dp.discovery_radar(_radar_cand(), {"LIVE"}, cfg)
    assert [(r["rank"], r["symbol"]) for r in rows] == [(1, "A"), (2, "B"), (3, "C"), (4, "D")]
    tags = {r["symbol"]: r["risk_tags"] for r in rows}
    assert tags == {"A": ["SMALL_CAP_DISCOVERY", "LIQUIDITY_TIER_B"], "B": ["LIQUIDITY_TIER_B"], "C": ["SMALL_CAP_DISCOVERY"], "D": ["LIQUIDITY_TIER_B"]}
    a = rows[0]
    assert a["industry"] == "Biotechnology" and a["flags"] == ["A_FLAG", "Z_FLAG"] and a["pool_exit_reason"] == RTBM
    assert (a["yoy"], a["gross_margin"], a["shares_yoy"], a["equity_capture"], a["currency"]) == (0.5, 0.6, 0.05, "NONE", "KRW")
    assert (a["revenue_ttm_usd"], a["adv_usd"], a["score"]) == (5e7, 1e6, 80.0)
    assert set(dp.RADAR_KEYS) | {"rank", "revenue_ttm_usd", "adv_usd", "flags", "pool_exit_reason", "risk_tags"} == set(a)
    cfg["discovery_radar"]["top_n"] = 2
    assert [r["symbol"] for r in dp.discovery_radar(_radar_cand(), {"LIVE"}, cfg)] == ["A", "B"]
    cfg["discovery_radar"]["enabled"] = False
    assert dp.discovery_radar(_radar_cand(), set(), cfg) == []
    assert dp.RADAR_EXITS == (None, RTBM, "ILLIQUID") and dp.load_config()["rotation"]["model_version"] == "10.0.0"


def _ytd_doc(quarters, fy, y25, y26, filed="2026-10-30"):
    rows = [r for r in _q8(quarters)["units"]["USD"] if r["end"] not in ("2026-03-31", "2026-06-30")]
    for s, e, v in (("2025-01-01", "2025-12-31", fy), ("2025-01-01", "2025-09-30", y25), ("2026-01-01", "2026-09-30", y26)):
        rows.append({"start": s, "end": e, "val": v, "filed": filed, "form": "10-Q"})
    return {"units": {"USD": rows}}


def _f1b(gm=None, **tags):
    """F1b-bridged issuer: the revenue quarter series has a hole, so revenue_ttm came from FY + YTD."""
    rev = {"units": {"USD": [r for r in _q8(REV)["units"]["USD"] if r["end"] != "2026-03-31"]}}
    doc = {"cik": 7, "facts": {"us-gaap": {"Revenues": rev, **tags}}}
    m = importlib.import_module("global_universe").facts_metrics(doc, 7, DAY)
    m.update(revenue_ttm=sum(REV[-4:]), revenue_yoy=0.5, revenue_yoy_prev=0.5, quarter_end="2026-09-30", gross_margin=gm)
    return dp.check(doc, m, None, DAY, dp.load_config())[0]


def test_f1b_bridged_issuer_gets_symmetric_ttm_gates():
    gp = lambda k: _ytd_doc([v * k for v in REV], 520e6 * k, 360e6 * k, 645e6 * k)
    assert _f1b() == "REVENUE_CONCEPT_PARTIAL"  # no constructible profit / cash TTM
    assert _f1b(gm=-0.05) == "GROSS_PROFIT_NONPOSITIVE"
    assert _f1b(GrossProfit=gp(-0.2)) == "GROSS_PROFIT_NONPOSITIVE"  # GP TTM only exists as FY + YTD - prior YTD
    assert _f1b(GrossProfit=gp(0.5)) is None
    burn = {"GrossProfit": gp(0.5), "OperatingIncomeLoss": gp(-0.1), "NetCashProvidedByUsedInOperatingActivities": gp(-0.1),
            "CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [{"end": "2026-09-30", "val": 1e6, "filed": "2026-10-30", "form": "10-Q"}]}}}
    assert _f1b(**burn) == "FUNDING_RUNWAY_CRITICAL"
    acq = lambda v: {"BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual": {"units": {"USD": [{"start": "2026-01-01", "end": "2026-09-30", "val": v, "filed": "2026-10-30", "form": "10-Q"}]}}}
    assert _f1b(GrossProfit=gp(0.5), **acq(1e8)) == "ACQUISITION_DRIVEN"  # no prior FY revenue to measure against: fail closed
    fy_rev = {"start": "2025-01-01", "end": "2025-12-31", "val": 500e6, "filed": "2026-02-15", "form": "10-K"}
    rev_fy = lambda v: _f1b(GrossProfit=gp(0.5), **acq(v), Revenues={"units": {"USD": [r for r in _q8(REV)["units"]["USD"] if r["end"] != "2026-03-31"] + [fy_rev]}})
    assert rev_fy(2e8) == "ACQUISITION_DRIVEN" and rev_fy(1e7) is None  # TTM 795M vs FY 500M: 200M of 295M growth acquired


def test_waiting_global_drops_every_sub_floor_name():
    cfg = _cfg(top_n=2, buffer=1)
    day = "2026-12-01"
    cand = _pool(A=90, B=80, C=70)
    cand["IPO.T"] = _c("IPO.T", 60, market="JP", eligible=False, exit_reason=RTBM, ready=False, wait_reason="COLD_START_NO_BARS", revenue_ttm_usd=5e7)
    cand["BIGIPO.T"] = _c("BIGIPO.T", 60, market="JP", eligible=False, ready=False, wait_reason="COLD_START_NO_BARS", revenue_ttm_usd=3e8)
    entry = dp.advance(None, day, cand, 0, cfg)
    entry.update(names={}, last_scores={}, last_ranks={})
    wg = dp.pool_doc(entry, cand, {"days": {day: entry}}, cfg, day)["waiting_global"]
    assert "BIGIPO.T" in wg and "IPO.T" not in wg


def test_us_sub_floor_ipo_waits_for_bars(tmp_path):
    import os
    from unittest.mock import patch
    import global_universe as gu
    from tests.test_security_and_invariants import AS_OF, _v51_min_rt
    rt, pit = _v51_min_rt(tmp_path / "V213Runtime"), tmp_path / "Cache" / "sec_pit"
    pit.mkdir(parents=True)
    rows = [{"start": f"{y}-{m:02d}-01", "end": f"{y}-{m + 2:02d}-{30 if m + 2 in (6, 9) else 31}", "val": 0.2 * 1.3 ** (y - 2024) * 1e8, "filed": (date(y, m + 2, 28) + timedelta(days=20)).isoformat(), "form": "10-Q"} for y in (2024, 2025, 2026) for m in (1, 4, 7, 10)]
    gu.write(pit, {"v": 2, "cik": 1, "facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}}})
    (rt / "data/cache/sec_universe/latest.json").write_text(json.dumps({"records": {"0000000001": {"t": "T1", "n": "Name 1", "s": "3674", "c": 1}}}), encoding="utf-8")
    bars = rt / "data/cache/universe_prices/bars" / "T1.json"
    for n, ready in ((35, False), (300, True)):
        bars.write_text(json.dumps([[int((AS_OF - timedelta(days=n - j)).strftime("%Y%m%d")), 20.0, 20.0, 1e6] for j in range(n)]), encoding="utf-8")
        with patch.dict(os.environ, {"II_FAST_CACHE_DISABLE": "1"}):
            row = dp.evaluate_us(dp.Inputs(rt), ["0000000001"], [AS_OF])[AS_OF]["T1"]
        assert row["exit_reason"] == RTBM and row["ready"] is ready and row["wait_reason"] == (None if ready else "COLD_START_NO_BARS")
