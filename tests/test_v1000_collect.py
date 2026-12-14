"""v10.0.0 T3: collector anti-starvation, goodwill timeseries, sub-unit price FX, HKEX dual counters, MOPS YTD P&L."""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_identity_shards as bis  # noqa: E402
import build_price_shards as yts  # noqa: E402
import v345_collect as vc  # noqa: E402

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


def test_freshness_grace_lets_an_hourly_run_collect_over_sub_second_jitter(tmp_path):
    vc.write_stamped_cache(tmp_path, "nonus_revenue", {"x": 1}, now=NOW, max_age_hours=1.0)
    assert vc.load_fresh_cache(tmp_path, "nonus_revenue", NOW + timedelta(seconds=3000)) is not None
    assert vc.load_fresh_cache(tmp_path, "nonus_revenue", NOW + timedelta(seconds=3599.5)) is None


def test_price_seed_is_fair_per_suffix_capped_and_skips_recent_attempts(tmp_path, monkeypatch):
    import global_universe as gu
    roster = [f"{i:06d}.SZ" for i in range(300)] + [f"{600000 + i}.SS" for i in range(50)] + ["DEAD.L", "OLD.L"]
    monkeypatch.setattr(gu, "nonsec_priority_anchors", lambda root: [])
    monkeypatch.setattr(gu, "load_global_identity_roster_file", lambda path: (roster, {}))
    names = {"DEAD.L": {"s": "FETCH_FAILED", "f": 1, "a": "2026-12-12"}, "OLD.L": {"s": "NO_YAHOO_DATA", "f": 5, "u": "2026-11-01"}}
    seed = vc._global_price_targets(tmp_path, NOW, names)
    assert len(seed) == vc.GLOBAL_PRICES_ROSTER_SEED == 200 and "DEAD.L" not in seed and "OLD.L" in seed
    assert sum(s.endswith(".SS") for s in seed[:20]) >= 5  # .SS no longer waits behind 2,900 .SZ names
    assert vc._global_price_targets(tmp_path, NOW) == vc._global_price_targets(tmp_path, NOW, {})


def test_fetch_failed_backoff_and_attempt_stamp(tmp_path, monkeypatch):
    today = NOW.date()
    ff = lambda f, days: {"s": "FETCH_FAILED", "f": f, "a": (today - timedelta(days=days)).isoformat()}
    assert vc._price_backoff(ff(1, 0), today) and not vc._price_backoff(ff(1, 1), today)
    assert vc._price_backoff(ff(2, 2), today) and not vc._price_backoff(ff(2, 3), today)
    assert vc._price_backoff(ff(9, 13), today) and not vc._price_backoff(ff(9, 14), today)
    assert not vc._price_backoff(None, today) and not vc._price_backoff({"s": "OK", "u": today.isoformat()}, today)
    assert not vc._price_backoff({"s": "FETCH_FAILED", "f": 1}, today)  # legacy state without a stamp is due
    monkeypatch.setattr(yts, "fetch_bars", lambda *a: (_ for _ in ()).throw(OSError("down")))
    st = yts.refresh("ZZZZ.L", None, tmp_path, None, None, today, lambda s: None)
    assert st["s"] == "FETCH_FAILED" and st["a"] == today.isoformat() and "u" not in st


def test_goodwill_and_other_intangibles_timeseries_are_requested():
    for base in ("Goodwill", "OtherIntangibleAssets"):
        assert base in yts.BASES_Q and base in yts.BASES_A
        assert f"quarterly{base}" in yts.TYPES and f"annual{base}" in yts.TYPES


def test_sub_unit_quote_currencies_map_to_major_currency():
    assert {yts.normalize_quote_currency(c) for c in ("GBp", "GBx", "GBX")} == {"GBX"}
    assert {c: yts.SUBUNIT_CCY.get(yts.normalize_quote_currency(c)) for c in ("ZAc", "ZAC", "ILA", "EUR")} == {"ZAc": "ZAR", "ZAC": "ZAR", "ILA": "ILS", "EUR": None}
    assert set(yts.SUBUNIT_CCY.values()) <= set(yts.TARGET_CURRENCIES)


def test_hkex_dual_counter_keeps_the_hkd_primary_listing():
    from tests import test_options_and_collectors as toc
    hdr = ["Stock Code", "Name of Securities", "Category", "Sub-Category", "Board Lot", "Trading Currency", "RMB Counter"]
    rows = [["List of Securities"], hdr, ["00700", "TENCENT", "Equity", "Equity Securities (Main Board)", "100", "HKD", "80700"], ["80700", "TENCENT-R", "Equity", "Equity Securities (Main Board)", "100", "RMB", ""], ["00005", "HSBC HOLDINGS", "Equity", "Equity Securities (Main Board)", "400", "HKD", ""]]
    assert sorted(r[0] for r in bis.parse_feed("hkex-listed", toc.xlsx(rows))) == ["0005", "0700"]


def test_optional_feed_failure_records_exception_type():
    from tests import test_options_and_collectors as toc
    lse = {bis.FEEDS["lse-main-market"], bis.FEEDS["lse-aim"]}
    fetch = lambda url: (_ for _ in ()).throw(ConnectionResetError("x")) if url in lse else toc.fetch(url)
    doc = bis.build(fetch, datetime(2026, 12, 1, tzinfo=timezone.utc), ({}, None), sec_cache=None)
    skipped, errs = doc["skipped_optional_feeds"], doc["skipped_optional_feed_errors"]
    assert skipped[:2] == ["lse-main-market", "lse-aim"] and [e.split(":")[0] for e in errs] == skipped
    assert errs[:2] == ["lse-main-market:ConnectionResetError", "lse-aim:ConnectionResetError"]


def test_mops_ytd_keeps_gp_oi_ni_when_prior_ytd_is_missing():
    row = {"公司代號": "2330", "年度": "115", "季別": "3", "出表日期": "1151110", "營業收入": "3000", "營業毛利（毛損）淨額": "1800", "營業利益（損失）": "1400", "本期淨利（淨損）": "1200"}
    fetch = lambda url: json.dumps([row]).encode("utf-8") if url == vc.TWSE_IS else b"[]"
    series, _, pit, diag = vc.collect_tw_quarterly(fetch, today=date(2026, 12, 1))
    ser = series["2330.TW"]
    assert diag["missing_prior_ytd"] == 1 and "quarterlyTotalRevenue" not in ser
    assert {k: ser[k][0]["reportedValue"]["raw"] for k in ("ytdTotalRevenue_Q3", "ytdGrossProfit_Q3", "ytdOperatingIncome_Q3", "ytdNetIncome_Q3")} == {"ytdTotalRevenue_Q3": 3e6, "ytdGrossProfit_Q3": 1.8e6, "ytdOperatingIncome_Q3": 1.4e6, "ytdNetIncome_Q3": 1.2e6}
    assert {r["metric"] for r in pit} >= {"ytdGrossProfit_Q3", "ytdOperatingIncome_Q3", "ytdNetIncome_Q3"}


def test_post_run_steps_stop_before_the_task_scheduler_limit(tmp_path, monkeypatch):
    assert vc.COLLECTOR_SAFE_STOP_SECONDS < vc.TASK_STOP_SECONDS <= 38 * 60 < 45 * 60
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/v345_collect.py").write_text("", encoding="utf-8")
    called = []
    monkeypatch.setattr(vc, "run_all", lambda root, **kw: {"results": [], "failed": 0})
    monkeypatch.setattr(vc, "heal_stale_caches", lambda *a, **k: called.append("heal"))
    monkeypatch.setattr(vc, "refresh_revenue_consensus", lambda *a, **k: called.append("consensus"))
    monkeypatch.setattr(vc, "stale_lines", lambda root, now: [])
    monkeypatch.setattr(vc.cadence, "append_run_log", lambda *a: None)
    monkeypatch.setattr(vc, "TASK_STOP_SECONDS", vc.POST_STEP_MIN_SECONDS)  # budget already spent
    assert vc.main(["--runtime-root", str(tmp_path)]) == 0 and called == []
