"""v8.0.0 T3: NT late-filing cure (producer + PIT parity), official sector text for layered names, thesis cap."""
from unittest.mock import patch

import global_universe as gu
import serenity_archetypes as sa
import v345_collect as vc
from tests.test_security_and_invariants import AS_OF, _v51_min_rt, date, dp, timedelta


def _recent(rows):
    forms, days = zip(*rows)
    return {"form": list(forms), "filingDate": list(days), "accessionNumber": ["0000000001-26-000001"] * len(rows), "primaryDocument": ["d.htm"] * len(rows), "items": [""] * len(rows)}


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
    inp = dp.Inputs(_v51_min_rt(tmp_path / "rt"))
    inp.fx_rates = {"USD": 1.0, "TWD": 0.03}
    inp.bars = lambda _s: [[int((AS_OF - timedelta(days=25 - i)).strftime("%Y%m%d")), 100.0, 100.0, 2e6] for i in range(26)]
    sym = "9905.TW"
    inp.static_layers = {sym: ("L9", "某層")}
    inp.global_identity = {sym: {"name": "Layered", "currency": "TWD", "sector": "Semiconductors"}}
    ends = ("2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30")
    ser = {"quarterlyTotalRevenue": [{"asOfDate": d, "currencyCode": "TWD", "reportedValue": {"raw": 1e10 * (1.5 if d[:4] == "2026" else 1.0)}} for d in ends]}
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
