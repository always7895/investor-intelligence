"""v8.0.0 T3: NT late-filing cure (producer + PIT parity), official sector text for layered names, thesis cap."""
from unittest.mock import patch

import bottleneck_top20_v3 as top20
import core_primitives as cp
import global_universe as gu
import serenity_archetypes as sa
import v345_collect as vc
from tests.test_security_and_invariants import AS_OF, _v51_min_rt, date, dp, timedelta


def _recent(rows):
    forms, days = zip(*rows)
    return {"form": list(forms), "filingDate": list(days), "accessionNumber": ["0000000001-26-000001"] * len(rows), "primaryDocument": ["d.htm"] * len(rows), "items": [""] * len(rows)}


def _inp(tmp_path, **ident):
    inp = dp.Inputs(_v51_min_rt(tmp_path / "rt"))
    inp.fx_rates, inp.global_identity = {"TWD": 0.03}, {"9905.TW": {"currency": "TWD", **ident}}
    inp.bars = lambda _s: [[int(f"{AS_OF:%Y%m%d}"), 100.0, 100.0, 2e6]] * 100
    return inp


def _ser(n=7, **vals):
    ends = "2025-03-31 2025-06-30 2025-09-30 2025-12-31 2026-03-31 2026-06-30 2026-09-30".split()[7 - n:]
    return {k: [{"asOfDate": e, "reportedValue": {"raw": v * (1.5 if e > "2026" else 1)}} for e in ends] for k, v in vals.items()}


def test_nt_cure_producer_and_pit_parity():
    base = [("NT 10-Q", "2026-12-04"), ("10-Q", "2026-12-09"), ("10-Q", "2026-12-20")]
    kl = vc.killers_meta(_recent(base), 1, date(2026, 12, 11))
    assert kl == [["LATE_FILING_NOTICE", "2026-12-04", "NT 10-Q", "2026-12-09"]]
    assert vc.killers_meta(_recent([("NT 10-K", "2026-12-04")]), 1, date(2026, 12, 11)) == [["LATE_FILING_NOTICE", "2026-12-04", "NT 10-K", None]]
    rows = [{"form": f, "filed": d, "items": ""} for f, d in base]
    assert "LATE_FILING_NOTICE" in gu.killer_flags(rows, "2026-12-06")
    assert "LATE_FILING_NOTICE" not in gu.killer_flags(rows, "2026-12-11")
    chronic = rows + [{"form": "NT 10-K", "filed": "2026-03-02", "items": ""}, {"form": "10-K", "filed": "2026-03-10", "items": ""}]
    assert "LATE_FILING_NOTICE" in gu.killer_flags(chronic, "2026-12-11")
    assert gu.nt_cured_on([("20-F/A", "2026-05-02"), ("20-F", "2026-04-30")], "NT 20-F", "2026-04-28") == "2026-04-30"


def test_nt_amendments_neither_cure_nor_double_count():
    r = lambda f, d, p="2026-09-30": {"form": f, "filed": d, "items": "", "period": p}
    amend_only = [r("NT 10-Q", "2026-11-16"), r("10-Q/A", "2026-11-16", "2026-06-30")]
    assert gu.nt_cured_on([(x["form"], x["filed"], x["period"]) for x in amend_only], "NT 10-Q", "2026-11-16", "2026-09-30") is None
    assert "LATE_FILING_NOTICE" in gu.killer_flags(amend_only, "2026-12-11")
    assert gu.nt_cured_on([("10-Q", "2026-11-20", "2026-06-30")], "NT 10-Q", "2026-11-16", "2026-09-30") is None  # older quarter
    pair = [r("NT 10-Q", "2026-11-16"), r("NT 10-Q/A", "2026-11-18"), r("10-Q", "2026-11-20")]
    assert gu.nt_cured_on([("10-Q", "2026-11-20")], "NT 10-Q/A", "2026-11-18") == "2026-11-20"
    assert "LATE_FILING_NOTICE" not in gu.killer_flags(pair, "2026-12-11")  # one late filing, cured; not chronic
    rec = {**_recent([(x["form"], x["filed"]) for x in pair]), "reportDate": ["2026-09-30"] * 3}
    kl = vc.killers_meta(rec, 1, date(2026, 12, 11))
    assert sorted(k[2] for k in kl) == ["NT 10-Q", "NT 10-Q/A"] and all(k[3] == "2026-11-20" and k[4] == "2026-09-30" for k in kl)
    assert dp.check_filing_killers(None, {"kl": kl}, date(2026, 12, 11), dp.load_config())[0] is None
    old = vc.killers_meta(_recent([("NT 10-K", "2025-12-20")]), 1, date(2026, 12, 11))
    assert old and dp.check_filing_killers(None, {"kl": old}, date(2025, 12, 30), dp.load_config())[0] == "LATE_FILING_NOTICE"  # 2x lookback keeps PIT history


def test_layered_symbol_keeps_official_sector_and_default_basis_is_unclassified(tmp_path):
    sym, inp, ser = "9905.TW", _inp(tmp_path, name="Layered", sector="Semiconductors"), _ser(quarterlyTotalRevenue=1e10)
    inp.static_layers = {sym: ("L9", "某層")}
    texts, real = [], gu.score_v5

    def spy(metrics, **kw):
        texts.append(kw["text"])
        return real(metrics, **kw)

    with patch.object(gu, "score_v5", spy):
        row = gu.evaluate_global_symbol(sym, ser, AS_OF, inp)
    assert texts and "Semiconductors" in texts[0] and "某層" in texts[0]
    assert sa.classify_archetype(sym, None, texts[0])["basis"] == "KEYWORD"
    assert row["archetype"] == "HARDWARE_SUPPLY_BOTTLENECK"

    def default_basis(metrics, **kw):
        score, basis, res5 = real(metrics, **kw)
        return score, basis, {**res5, "archetype_basis": "DEFAULT"}

    with patch.object(gu, "score_v5", default_basis):
        assert gu.evaluate_global_symbol(sym, ser, AS_OF, inp)["archetype"] is None
    inp.global_identity[sym]["sic"] = "1311"  # SIC outranks the sector keyword; the result must not be re-derived without it
    assert gu.evaluate_global_symbol(sym, ser, AS_OF, inp)["archetype"] == "ENERGY_COMMODITY_CYCLICAL"


def test_thesis_capped_for_unclassified_energy_and_exchange_rows():
    metrics = {"gross_margin": 0.55, "gross_margin_change": 0.05}
    flags = ["OPERATING_LEVERAGE_CONFIRMED", "PREPAYMENT_RPO_CONFIRMED"]
    audit = lambda cand: gu.build_serenity_audit(cand, metrics, list(flags), {})["thesis_type"]
    assert audit({"archetype": "HARDWARE_SUPPLY_BOTTLENECK"}) == "BOTTLENECK_THESIS"
    assert audit({}) == "HYBRID"  # a row with no archetype never claims a bottleneck thesis
    for arch in (None, "", "ENERGY_COMMODITY_CYCLICAL", "FINANCIAL_EXCHANGE_INFRA"):
        assert audit({"archetype": arch}) == "HYBRID"


_f = lambda s, e, v, filed="2026-11-20": {"start": s, "end": e, "val": v, "filed": filed}


def test_v900_ttm_stage0_gate_order(tmp_path):
    q1, q3, y = _f("2026-01-26", "2026-04-26", 291018), _f("2026-07-27", "2026-10-26", 422965), _f("2026-01-26", "2026-10-26", 1055854, "2026-12-01")
    old = [_f("2025-07-28", "2025-10-26", 260e3), _f("2025-10-27", "2026-01-25", 274355), q1, q3, y]
    for asof in ("2026-11-30", "2026-12-11"):
        ser = top20._quarter_series(gu.pit_facts_for({"facts": {"us-gaap": {"Revenues": {"units": {"USD": old}}}}}, asof, cp.REVENUE_TAGS), cp.REVENUE_TAGS)[1]
        assert ("2026-07-26" in ser) == (asof > "2026-12")
    assert ser["2026-07-26"]["val"] == 341871 and cp.ttm_sum(ser) == 1330209
    d = lambda qs, y=y, c=(): cp.derive_ytd_gap_candidates({q["end"]: q for q in qs}, {}, {}, [y], c, "USD")
    for qs, yy in (([q3], y), ([q1, {**q3, "start": "2026-09-04"}], y), ([q1, q3], {**y, "val": 7e5}), ([q1, q3], {**y, "val": 16e5}), ([q1, {**q3, "derived": 1}], y)):
        assert d(qs, yy) == {} == d([q1, q3], c=["2026-07-26"])
    qs = [_f("2025-04-23", "2025-07-15", 100), _f("2025-07-16", "2025-10-07", 100), _f("2025-10-08", "2025-12-30", 100)]
    assert d(qs, _f("2025-01-01", "2025-12-30", 433))["2025-04-22"]["val"] == 133
    amend = [_f("2025-01-01", "2025-12-30", 440, "2026-03-01"), _f("2025-01-01", "2025-12-30", 433, "2026-02-01")]
    assert cp.derive_ytd_gap_candidates({q["end"]: q for q in qs}, {}, {}, amend, (), "USD")["2025-04-22"]["val"] == 140
    assert cp.ltm_from_ytd({}, "us-gaap:Revenues", {}) is None
    zq = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": [{**_f(s, e, 5), "form": "10-Q"} for s, e in (("2025-07-01", "2025-09-30"), ("2025-10-01", "2025-12-31"), ("2026-01-01", "2026-03-31"), ("2026-04-01", "2026-06-30"), ("2026-07-01", "2026-09-30"))]}}}}}
    with patch.object(cp, "ltm_from_ytd", lambda *a: 9.0), patch.object(gu, "T11_ttm", lambda s: 0.0):
        assert gu.facts_metrics_bundle(zq, 1, date(2026, 12, 11))[0]["revenue_ttm"] == 0.0
    ltm = lambda rs, end="2026-06-30": cp.ltm_from_ytd({"facts": {"x": {"R": {"units": {"EUR": rs}}}}}, "x:R", {end: {"unit": "EUR"}})
    fy, h1 = _f("2025-01-01", "2025-12-31", 1000), _f("2025-01-01", "2025-06-30", 500)
    assert ltm([fy, h1, _f("2026-01-01", "2026-06-30", 600)]) == 1100 and ltm([fy], "2025-12-31") == 1000
    assert ltm([fy, h1, _f("2026-02-01", "2026-07-31", 600)], "2026-07-31") is None
    inp, bp = _inp(tmp_path, name="S"), tmp_path / "rt/data/cache/universe_prices/bars" / cp.bar_cache_name("A.KS")
    for dv, want in ((4e5, (1, "A.KS")), (2.5e5, None)):
        bp.write_text(str([[20261101 + i, 1, 1, dv] for i in range(20)]))
        assert gu._stage0_tier(tmp_path / "rt", "A.KS", {"market": "US"}, {}, 5e6, 2, 3e5) == want
    run = lambda n=7, **kw: gu.evaluate_global_symbol("9905.TW", _ser(n, quarterlyTotalRevenue=1e9, **kw), AS_OF, inp)
    assert run(quarterlyOperatingIncome=-2e8, quarterlyOperatingCashFlow=-2e8, quarterlyCashAndCashEquivalents=1e8)["exit_reason"] == "FUNDING_RUNWAY_CRITICAL" and run()["exit_reason"] == "REVENUE_TTM_BELOW_MIN"
    assert run(5)["ready"] is True
