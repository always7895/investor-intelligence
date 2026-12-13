"""v8.0.0 T2: model_version re-baseline, NT cure PIT, US prepayment_yoy, eligible-only global_top20."""
import copy
import importlib
import json
from datetime import date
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
    assert mv == "8.0.0"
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
