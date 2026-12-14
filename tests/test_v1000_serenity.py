"""v10.0.0 T2: capex-bloat tightening on TTM operating loss, FCF > revenue float guard, multilingual sector keywords."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import serenity_archetypes as sa

CFG = sa.load_config()
BLOAT, FLOAT = "CAPEX_BLOAT_LOW_IROIC", "CASHFLOW_FLOAT_ANOMALY"


def _bloat(**o):
    # 6589.TW shape: TTM EBIT -783M, single-quarter loss narrowed -177.2M -> -70.5M, capex-heavy
    return {"revenue_yoy": 0.30, "revenue": 4.0e8, "revenue_prior": 3.0e8, "ebit": -70.5e6, "ebit_prior": -177.2e6, "ebit_ttm": -783e6, "capex_to_revenue": 0.40, "invested_capital": 5.0e9, **o}


@pytest.mark.parametrize("sic,text", [(None, "生技醫療業"), ("7370", ""), ("2836", ""), ("4581", "")])  # 6589.TW, FSLY, TWST, SKYH shapes
def test_ttm_loss_with_narrowing_quarter_cannot_bypass_capex_bloat(sic, text):
    r = sa.precision_score_v5("X", sic, text, _bloat())
    assert r["archetype"] != "FINANCIAL_EXCHANGE_INFRA" and BLOAT in r["flags"] and r["dampers"]["fragility"] <= 0.6066


def test_profitable_issuer_keeps_incremental_roc_and_loss_fallback():
    assert BLOAT not in sa.precision_score_v5("X", "7370", "", _bloat(ebit_ttm=9e8))["flags"]
    assert BLOAT in sa.precision_score_v5("X", "7370", "", _bloat(ebit=None, ebit_prior=None))["flags"]


def test_fcf_above_revenue_is_float_not_cash_generation():
    m = {"revenue_yoy": 0.25, "revenue_ttm": 25.74e8, "fcf_ttm": 84.84e8, "fcf_margin": 2.52, "net_income": 1e8, "cfo": 9e9, "total_assets": 3e10}
    r = sa.precision_score_v5("X", None, "日本・Information & Communication", m)
    clean = sa.precision_score_v5("X", None, "日本・Information & Communication", {**m, "fcf_margin": None, "fcf_ttm": None})
    assert FLOAT in r["flags"] and FLOAT not in clean["flags"] and r["score"] == clean["score"] and m["fcf_margin"] == 2.52
    assert FLOAT in sa.precision_score_v5("X", None, "", {"revenue_ttm": 1.0, "fcf_ttm": 1.18})["flags"]


def test_negative_fcf_burn_untouched():
    r = sa.precision_score_v5("X", "7370", "", {"revenue_yoy": 0.3, "fcf_margin": -1.5, "fcf_ttm": -3e8, "revenue_ttm": 2e8})
    assert FLOAT not in r["flags"] and "FCF_BURN_DAMPER" in r["flags"]


@pytest.mark.parametrize("text,arch", [
    ("韓國・신탁업 및 집합투자업", "FINANCIAL_EXCHANGE_INFRA"), ("韓國・전동기, 발전기 및 전기 변환 · 공급 · 제어 장치 제조업", "HARDWARE_SUPPLY_BOTTLENECK"),
    ("韓國・건물 건설업", "HARDWARE_SUPPLY_BOTTLENECK"), ("日本・Construction", "HARDWARE_SUPPLY_BOTTLENECK"), ("日本・Wholesale Trade", "CONSUMER_BRAND_PLATFORM"),
    ("日本・Other Products", "CONSUMER_BRAND_PLATFORM"), ("日本・Real Estate", "FINANCIAL_EXCHANGE_INFRA"), ("綠能環保", "ENERGY_COMMODITY_CYCLICAL"),
    ("交通运输、仓储和邮政业", "ENERGY_COMMODITY_CYCLICAL"), ("先進封裝與載板（CoWoS／ABF／玻璃） packaging Glass and Ceramics Products", "HARDWARE_SUPPLY_BOTTLENECK"),
    # collisions: 1605.TW and 1288.HK keep their archetypes
    ("電氣化關鍵戰略金屬（銅／稀土／工業氣體） strategic_metals_copper_rare_earth 電器電纜", "ENERGY_COMMODITY_CYCLICAL"), ("香港市場標的 中國農業銀行", "FINANCIAL_EXCHANGE_INFRA"),
])
def test_multilingual_sector_keywords(text, arch):
    r = sa.classify_archetype("X", None, text, {}, CFG)
    assert (r["basis"], r["archetype"]) == ("KEYWORD", arch)


def test_keywords_unique_lowercase_and_name_words_do_not_classify():
    kws = [k for a in CFG["archetypes"].values() for k in a["keywords"]]
    assert len(kws) == len(set(kws)) and all(k == k.lower() for k in kws)
    assert sa.classify_archetype("X", None, "香港市場標的 汽車之家", {}, CFG)["basis"] != "KEYWORD"


@pytest.mark.parametrize("ic", [5.0e9, 0.0, -1.0e8, None])
def test_ttm_loss_capex_bloat_regardless_of_invested_capital(ic):
    r, base = sa.precision_score_v5("X", "7370", "", _bloat(invested_capital=ic)), sa.precision_score_v5("X", "7370", "", _bloat())
    assert BLOAT in r["flags"] and r["dampers"]["fragility"] == base["dampers"]["fragility"]


def test_profitable_net_cash_compounder_untouched_by_negative_invested_capital():
    a, b = (sa.precision_score_v5("X", "7370", "", _bloat(ebit_ttm=9e8, invested_capital=ic)) for ic in (5.0e9, -1.0e8))
    assert BLOAT not in b["flags"] and a["flags"] == b["flags"] and a["score"] == b["score"]
