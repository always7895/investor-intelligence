"""v4.0 capital capture: SEC buyback / SBC helpers, non-US official parsers, CapitalCaptureSummary grade and dual-track isolation."""
from __future__ import annotations

import json, os, stat, sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import capital_capture as cc, sec_filings_t12 as t12  # noqa: E402

TODAY = date(2026, 11, 28)
flow = lambda a, p, c: [{"start": "2025-01-01", "end": "2025-12-31", "val": a, "filed": "2026-02-15", "form": "10-K"},
                        {"start": "2025-01-01", "end": "2025-09-30", "val": p, "filed": "2025-11-01", "form": "10-Q"},
                        {"start": "2026-01-01", "end": "2026-09-30", "val": c, "filed": "2026-11-05", "form": "10-Q"}]
FACTS = {"facts": {"us-gaap": {
    "PaymentsForRepurchaseOfCommonStock": {"units": {"USD": flow(400e6, 300e6, 330e6)}},
    "ShareBasedCompensation": {"units": {"USD": flow(200e6, 140e6, 160e6)}},
    "StockRepurchasedDuringPeriodShares": {"units": {"shares": [{"start": "2025-01-01", "end": "2025-12-31", "val": 5e6, "filed": "2026-02-15"}]}},
    "StockRepurchaseProgramAuthorizedAmount1": {"units": {"USD": [{"end": "2026-09-30", "val": 1e9, "filed": "2026-11-05"}]}},
    "StockRepurchaseProgramRemainingAuthorizedRepurchaseAmount1": {"units": {"USD": [{"end": "2025-12-31", "val": 8e8, "filed": "2026-02-15"}, {"end": "2026-09-30", "val": 5.7e8, "filed": "2026-11-05"}]}}}}}
TENQ = ("<p>In August 2026, our Board of Directors authorized a share repurchase program of up to $1.0 billion. As of September 30, 2026, $600 million remained "
        "available under our share repurchase program. During the three months ended September 30, 2026, we sold 1,200,000 shares of common stock under the "
        "at-the-market program for gross proceeds of $45.2 million.</p>")
ATM_424B5 = ("<p>We have entered into a sales agreement with a sales agent relating to shares of our common stock offered by this prospectus supplement. Sales may be "
             "made in at-the-market offerings. We may offer and sell shares having an aggregate offering price of up to $150,000,000.</p>")
RECENT = {"form": ["10-Q", "424B5"], "filingDate": ["2026-11-05", "2026-10-01"], "accessionNumber": ["0000000001-26-000010", "0000000001-26-000020"],
          "primaryDocument": ["q.htm", "atm.htm"], "items": ["", ""]}
DOCS = {t12.EDGAR + "5/000000000126000010/q.htm": TENQ, t12.EDGAR + "5/000000000126000020/atm.htm": ATM_424B5}


def test_sec_capital_facts_ttm_and_authorization_text():
    cap = t12.capital_facts(FACTS)
    assert cap == {"buyback_usd": [430e6, "2026-09-30"], "buyback_shares": [5e6, "2025-12-31"], "auth_usd": [1e9, "2026-09-30"],
                   "auth_remaining_usd": [5.7e8, "2026-09-30"], "sbc_usd": [220e6, "2026-09-30"]}
    txt = t12.buyback_authorization(TENQ)
    assert (txt["auth_usd"][0], txt["remaining_usd"][0]) == (1e9, 6e8) and "remained" in txt["remaining_usd"][1]
    assert t12.buyback_authorization("<p>We sold shares under the at-the-market program for gross proceeds of $9 million.</p>") == {}
    got = t12.buyback_filings(RECENT, 5, TODAY, lambda u: DOCS[u].encode())
    assert got["remaining_usd"][:2] == ["2026-11-05", 6e8] and got["auth_usd"][3] == "5/000000000126000010/q.htm"
    assert t12.capital_facts(None) == {} and t12.capital_facts({"facts": {"us-gaap": {"ShareBasedCompensation": {"units": {"USD": [{"start": "2026-01-01", "end": "2026-03-31", "val": 1.0, "filed": "2025-01-01"}]}}}}}) == {}


def test_us_inputs_combine_xbrl_text_and_atm():
    inp = cc.us_inputs(FACTS, RECENT, 5, TODAY, lambda u: DOCS[u].encode())
    assert (inp["buyback_ttm_usd"], inp["sbc_ttm_usd"], inp["remaining_auth_usd"]) == (430e6, 220e6, 5.7e8)   # XBRL remaining wins over the text
    assert inp["atm"]["p"][2:] == [1, 1.5e8] and inp["atm"]["q"][2] == 45.2e6
    s = cc.summarize(mcap_usd=1e10, revenue_ttm_usd=2e9, fcf_ttm_usd=5e8, net_share_change_yoy_pct=-1.5, today=TODAY, **inp)
    assert (s.buyback_yield_pct, s.sbc_pct_of_rev, s.sbc_offset_ratio, s.atm_remaining_pct_mcap, s.atm_qtr_sales_pct_mcap) == (4.3, 11.0, 1.95, 1.05, 0.45)
    assert s.dilution_grade == "NET_BUYBACK_TAILWIND" and s.to_dict()["buyback_remaining_auth_usd"] == 5.7e8
    assert cc.sec_inputs({}, {"remaining_usd": ["2026-11-05", 6e8, "s", "p"]})["remaining_auth_usd"] == 6e8


@pytest.mark.parametrize("market,rows,want", [
    ("TW", [{"發言日期": "115/11/20", "主旨": "本公司董事會決議買回庫藏股", "預定買回總金額": "3,000,000,000"},
            {"發言日期": "115/10/01", "主旨": "發行國內第三次無擔保轉換公司債", "發行總額": "2,000,000,000"}, {"主旨": "董事會決議股利分派"}],
     [("BUYBACK", "2026-11-20", 3e9), ("CONVERTIBLE", "2026-10-01", 2e9)]),
    ("JP", [{"docDescription": "自己株式の取得状況に関する報告書", "submitDateTime": "2026-11-18 15:00"},
            {"title": "第三者割当による行使価額修正条項付第10回新株予約権（MSワラント）の発行", "date": "20261101"},
            {"title": "自己株式取得に係る事項の決定（取得価額の総額 100億円）", "date": "2026-11-25"}],
     [("BUYBACK", "2026-11-18", None), ("TOXIC_WARRANT", "2026-11-01", None), ("BUYBACK", "2026-11-25", 1e10)]),
    ("KR", [{"report_nm": "주요사항보고서(자기주식취득결정)", "rcept_dt": "20261115", "aqpln_prc_ostk": "50,000,000,000"},
            {"report_nm": "주요사항보고서(전환사채권발행결정)", "rcept_dt": "20261001", "bd_fta": "30,000,000,000"},
            {"report_nm": "주요사항보고서(유상증자결정)", "rcept_dt": "20260901", "nstk_ostk_cnt": "1,000,000"}],
     [("BUYBACK", "2026-11-15", 5e10), ("CONVERTIBLE", "2026-10-01", 3e10), ("EQUITY_RAISE", "2026-09-01", None)]),
    ("HK", [{"title": "Next Day Disclosure Return", "body": "Share repurchases on 2026-11-20", "date": "2026-11-21", "consideration": "HK$12,345,678", "shares": "100,000"},
            {"title": "Placing of New Shares under General Mandate", "date": "2026-11-02", "amount": "HK$500 million"}],
     [("BUYBACK", "2026-11-21", 12345678.0), ("EQUITY_RAISE", "2026-11-02", 5e8)]),
])
def test_nonus_official_parsers(market, rows, want):
    parser = {"TW": cc.parse_tw_mops, "JP": cc.parse_jp_edinet, "KR": cc.parse_kr_dart, "HK": cc.parse_hk_hkex}[market]
    got = parser(rows)
    assert [(e["kind"], e["date"], e["amount_local"]) for e in got] == want and {e["currency"] for e in got} == {cc.CCY[market]}


@pytest.mark.parametrize("args,grade", [
    ((22.0, 1.0, None, 5.0, True), "BROKEN"), ((1.0, 55.0, None, 5.0, True), "BROKEN"), ((25.0, 60.0, 30.0, None, False, True), "BROKEN"),
    ((1.0, 2.0, None, None, True, True), "STRUCTURAL_DISQUALIFIER"), ((1.0, 2.0, 26.0, None, True), "STRUCTURAL_DISQUALIFIER"),
    ((16.0, 16.0, None, None, True), "STRUCTURAL_DISQUALIFIER"), ((6.0, None, None, None, True), "MATERIAL_OVERHANG"),
    ((0.0, 4.0, 3.5, None, True), "MATERIAL_OVERHANG"), ((-2.0, None, None, 3.0, True), "NET_BUYBACK_TAILWIND"),
    ((-2.0, None, None, 3.0, False), "NONE"), ((0.5, None, None, 4.0, True), "NONE"), ((None, None, None, None, False), "NONE"),
])
def test_dilution_grade_rule5(args, grade):
    assert cc.dilution_grade(*args, lim=cc.DEFAULT_LIMITS)[0] == grade and cc.limits()["dilution_broken_pct"] == 20.0


def test_summarize_nonus_fx_toxic_and_shares():
    kr = cc.parse_kr_dart([{"report_nm": "자기주식취득결정", "rcept_dt": "20261115", "aqpln_prc_ostk": "50,000,000,000"},
                           {"report_nm": "전환사채권발행결정", "rcept_dt": "20261001", "bd_fta": "30,000,000,000"},
                           {"report_nm": "유상증자결정", "rcept_dt": "20260901"}, {"report_nm": "자기주식취득결정", "rcept_dt": "20240101", "amount": "9e12"}])
    s = cc.summarize(mcap_usd=1e9, fcf_ttm_usd=1e8, nonus_events=kr, fx={"KRW": 0.00075}, shares_now=99e6, shares_year_ago=100e6, today=TODAY)
    assert (s.buyback_ttm_usd, s.buyback_yield_pct, s.atm_remaining_pct_mcap, s.net_share_change_yoy_pct, s.dilution_grade) == (37.5e6, 3.75, 2.25, -1.0, "NET_BUYBACK_TAILWIND")
    assert s.notes == ["NO_FX_OR_AMOUNT:KR:EQUITY_RAISE"]
    jp = cc.parse_jp_edinet([{"title": "行使価額修正条項付新株予約権の発行", "date": "2026-11-01"}])
    assert cc.summarize(mcap_usd=1e9, nonus_events=jp, fx={"JPY": 0.0065}, today=TODAY).dilution_grade == "STRUCTURAL_DISQUALIFIER"
    assert cc.summarize(mcap_usd=1e9, atm={"p": ["2026-10-01", "p", 1, 6e8]}, today=TODAY).dilution_grade == "BROKEN"
    assert cc.summarize(mcap_usd=None, buyback_ttm_usd=1e6).buyback_yield_pct is None


def test_workbench_dir_dual_track(tmp_path, monkeypatch):
    for bad in (ROOT / "state" / "v213-snapshots", ROOT / "data" / "cache", ROOT, tmp_path / "v213-snapshots"):
        with pytest.raises(ValueError, match="WORKBENCH_PATH_ON_PUBLIC_TRACK"): cc.workbench_dir(bad)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    with pytest.raises(ValueError, match="LOCALAPPDATA_MISSING"): cc.workbench_dir()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert cc.workbench_dir() == (tmp_path / "InvestorIntelligence" / "workbench").resolve()
    path = cc.save_json({"grade": "NONE"}, "MU.json", None, "capital")
    assert json.loads(path.read_text(encoding="utf-8")) == {"grade": "NONE"} and path.parent.name == "capital"
    with pytest.raises(ValueError, match="BAD_NAME"): cc.save_json({}, "../x.json", tmp_path)
    for name in ("..", "."):
        with pytest.raises(ValueError, match="BAD_NAME"): cc.save_json({}, name, tmp_path)


@pytest.mark.parametrize("out,sub,err", [("tmp", ("..",), "BAD_SUBDIR"), ("tmp", ("a/b",), "BAD_SUBDIR"), ("tmp", ("a\\b",), "BAD_SUBDIR"), ("tmp", ("c:x",), "BAD_SUBDIR"),
                                         ("tmp", ("",), "BAD_SUBDIR"), ("tmp", ("a\x00",), "BAD_SUBDIR"), ("repo_up", ("x",), "PUBLIC_TRACK")])
def test_workbench_dir_traversal_refused(tmp_path, out, sub, err):
    base = tmp_path if out == "tmp" else ROOT / "scripts" / ".." / "state"   # resolved after the join: lands inside the repository
    with pytest.raises(ValueError, match=err): cc.workbench_dir(base, *sub)
    assert cc.workbench_dir(tmp_path / "x" / "..", "dossiers") == (tmp_path / "dossiers").resolve()


@pytest.mark.parametrize("raw,day", [("115/11/20", "2026-11-20"), ("1151120", "2026-11-20"), ("21/11/2026", "2026-11-21"), ("21/11/2026 19:00", "2026-11-21"),
                                     ("20261101", "2026-11-01"), ("115/11/201", None), ("115/13/01", None), ("", None)])
def test_day_formats(raw, day):
    assert cc._day(raw) == day


@pytest.mark.parametrize("text,amount", [("取得総額 5千万円", 5e7), ("總額 500仟元", 5e5), ("1.2兆원", 1.2e12), ("3천만원", 3e7), ("2億円", 2e8), ("NT$3千萬", 3e7)])
def test_cjk_multipliers_longest_first(text, amount):
    assert cc.text_amount(text) == amount and cc.money(text.split()[-1]) == amount


def test_explicit_currency_overrides_market_default():
    got = cc.parse_tw_mops([{"發言日期": "1151120", "主旨": "發行海外可轉換公司債", "發行總額": "US$50,000,000"}, {"主旨": "買回庫藏股", "發行總額": "3億元"}])
    assert [(e["currency"], e["amount_local"], e["date"]) for e in got] == [("USD", 5e7, "2026-11-20"), ("TWD", 3e8, None)]
    assert cc.parse_hk_hkex([{"title": "Placing of shares (EUR tranche)", "amount": "€20 million"}])[0]["currency"] == "EUR"


def _make_dir_reparse(target: Path, link: Path) -> None:
    try: os.symlink(target, link, target_is_directory=True)
    except OSError:
        import _winapi
        _winapi.CreateJunction(str(target), str(link))


def test_workbench_dir_refuses_reparse_before_resolve(tmp_path, monkeypatch):
    outside = tmp_path / "outside_secret"
    outside.mkdir()
    wb = tmp_path / "wb"
    wb.mkdir()
    _make_dir_reparse(outside, wb / "capital")
    with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"): cc.workbench_dir(wb, "capital")
    with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"): cc.workbench_dir(wb, "capital", "nested")
    with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"): cc.save_json({"x": 1}, "MU.json", wb, "capital")
    assert list(outside.iterdir()) == []

    seen: list[tuple[Path, bool]] = []
    real_check = cc.cp.assert_no_reparse
    def spy(path: Path, *, check_file: bool = True, err: str = "UNSAFE_PATH") -> None:
        seen.append((path, check_file))
        real_check(path, check_file=check_file, err=err)
    monkeypatch.setattr(cc.cp, "assert_no_reparse", spy)
    got = cc.workbench_dir(wb / "x" / "..", "dossiers")
    assert got == (wb / "dossiers").resolve()
    assert seen == [(Path(os.path.abspath(wb / "x" / "..")) / "dossiers", False)]

    # Even if assert_no_reparse is bypassed, assert_inside blocks resolved escape outside base_res
    monkeypatch.setattr(cc.cp, "assert_no_reparse", lambda *a, **kw: None)
    with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"): cc.workbench_dir(wb, "capital")


def test_save_json_refuses_target_file_reparse_or_directory(tmp_path, monkeypatch):
    wb = tmp_path / "wb"
    wb.mkdir()
    (wb / "dir_target.json").mkdir()
    with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"): cc.save_json({}, "dir_target.json", wb)

    outside_file = tmp_path / "outside.json"
    outside_file.write_text('{"keep":true}', encoding="utf-8")
    link_file = wb / "link.json"
    try: os.symlink(outside_file, link_file)
    except OSError:
        link_file.write_text("{}", encoding="utf-8")
        real_lstat = Path.lstat
        def fake_lstat(self: Path, *args, **kwargs):
            st = real_lstat(self, *args, **kwargs)
            if self == link_file:
                return os.stat_result((stat.S_IFLNK | 0o777, *st[1:]))
            return st
        monkeypatch.setattr(Path, "lstat", fake_lstat)
    with pytest.raises(ValueError, match="WORKBENCH_UNSAFE_PATH"): cc.save_json({"hijacked": 1}, "link.json", wb)
    assert json.loads(outside_file.read_text(encoding="utf-8")) == {"keep": True}

    p = cc.save_json({"v": 1}, "ok.json", wb)
    assert cc.save_json({"v": 2}, "ok.json", wb) == p and json.loads(p.read_text(encoding="utf-8")) == {"v": 2}
