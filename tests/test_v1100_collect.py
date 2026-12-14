"""v11.0.0 T1: LSE/Nordic feeds, split re-basing, Yahoo keys, FPI cursor, MOPS dedupe."""
import io
import json
import shutil
import sqlite3
import sys
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_identity_shards as bis  # noqa: E402
import build_price_shards as bps  # noqa: E402
import global_universe as gu  # noqa: E402
import v345_collect as vc  # noqa: E402


def test_lse_workbook_nordic_sectors_and_one_download(monkeypatch):
    rows = [["x"], ["TIDM", "Issuer Name", "Instrument Name", "MiFIR Identifier Code", "ICB Super-Sector Name", "Trading Currency", "LSE Market"]]
    rows += [r.split("|") for r in ("RPI|RPI PLC|ORD|SHRS|Tech|GBX|MAIN MARKET", "RR.|RR PLC|ORD|SHRS|Ind||MAIN MARKET", "SMSN|SAMSUNG|GDR|DPRS|Tel|USD|MAIN MARKET", "PFX|P|8% PREF|SHRS|Bank|GBP|MAIN MARKET", "ISF|I|ETF|ETFS|F|GBX|MAIN MARKET", "IQE|IQE PLC|ORD|SHRS|Tech|GBX|AIM")]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + "".join("<row>" + "".join(f'<c t="inlineStr"><is><t>{v}</t></is></c>' for v in r) + "</row>" for r in rows) + "</sheetData></worksheet>")
    raw = buf.getvalue()
    assert [(r[0], r[6], r[7]) for r in bis.parse_feed("lse-main-market", raw)] == [("RPI", "COMMON_STOCK", "GBX"), ("RR.", "COMMON_STOCK", "GBX"), ("SMSN", "ADR", "USD"), ("PFX", "PREFERRED_STOCK", "GBP")]
    assert bis.parse_feed("lse-aim", raw) == [["IQE", "LSE", "UK", "United Kingdom", "IQE PLC", None, "COMMON_STOCK", "GBX"]]
    assert bis.feed_sectors("lse-main-market", raw) == {"RPI.L": "Tech", "RR.L": "Ind", "SMSN.L": "Tel", "PFX.L": "Bank"}
    assert bis.feed_sectors("lse-aim", b"[]") == {}  # legacy JSON keeps lse_rows (tests/test_options_and_collectors.py)
    nordic = json.dumps({"data": {"instrumentListing": {"rows": [{"symbol": "VOLV B", "sector": "Industrials"}]}}}).encode()
    assert [bis.feed_sectors(f, nordic) for f in ("nasdaq-stockholm-first-north", "nasdaq-hel", "nasdaq-cph", "nasdaq-ice")] == [{f"VOLV-B.{s}": "Industrials"} for s in ("ST", "HE", "CO", "IC")]
    calls, link = [], bis.FEEDS["lse-aim"].split("#")[0]
    monkeypatch.setattr(bis, "_LSE_BOOK", {})
    monkeypatch.setattr(bis, "_fetch", lambda u: calls.append(u) or (json.dumps({"Data": [{"downloadLink": link}]}).encode() if u.endswith(".json") else raw))
    assert bis.http_get(bis.FEEDS["lse-main-market"]) == bis.http_get(bis.FEEDS["lse-aim"]) == raw and calls[1:] == [link]
    calls.clear()
    monkeypatch.setattr(bis, "_fetch", lambda u: b"ok" if calls else calls.append(u) or (_ for _ in ()).throw(TimeoutError()))
    with patch.object(bis.time, "sleep"):
        assert bis.http_get("https://x.cn/") == b"ok" and calls == ["https://x.cn/"]  # one retry


def bars(d0, d1, px, adj=None):
    return [[d, px, adj or px, 900] for d in range(d0, d1)]


def refresh(tmp, mp, old, chunks, repair=None):
    starts = []
    bps.write_cache_atomic(bps.bars_file(tmp, "ZZ"), old)
    mp.setattr(bps, "_fetch_bars_with_meta", lambda t, f, lim, s, e, sl: (starts.append(s), chunks[len(starts) - 1])[1])
    st = bps.refresh("ZZ", None, tmp, None, None, date(2026, 12, 11), None, repair)
    return st, bps.load_bars(tmp, "ZZ"), starts


def test_split_rebase_adj_jump_refetch_and_repair(tmp_path, monkeypatch):
    ts = int(datetime(2026, 12, 9, tzinfo=timezone.utc).timestamp())
    ev = {"a": {"date": ts, "numerator": 3.0, "denominator": 1.0}, "b": {"date": ts, "numerator": 2, "denominator": 2}, "c": 1}
    assert bps.parse_bars_with_meta(json.dumps({"chart": {"result": [{"timestamp": [ts], "indicators": {"quote": [{"close": [1.0]}]}, "events": {"splits": ev}}]}}).encode())[2] == [[20261209, 3.0, 1.0]]
    st, got, starts = refresh(tmp_path, monkeypatch, bars(20261123, 20261131, 300.0) + bars(20261201, 20261205, 300.0), [(bars(20261201, 20261212, 100.0), "USD", [[20261209, 3.0, 1.0]])])
    assert {b[1] for b in got} == {100.0} and got[0][3] == 2700 and st["sp"] == [[20261209, 3.0, 1.0]] and st["sp_ok"] == 1 and starts == [date(2026, 11, 27)]
    _, got, _ = refresh(tmp_path, monkeypatch, bars(20261123, 20261131, 1.0), [(bars(20261201, 20261212, 10.0), None, [[20261201, 1.0, 10.0]])])
    assert {b[1] for b in got} == {10.0} and got[0][3] == 90
    _, got, starts = refresh(tmp_path, monkeypatch, bars(20261120, 20261131, 50.0, 40.0), [(bars(20261127, 20261205, 50.0, 38.0), None, [])])
    assert abs(got[0][2] - 38.0) < 1e-9 and len(starts) == 1
    full = bps.request_start(date(2026, 12, 11), bps.HISTORY_YEARS)
    _, got, starts = refresh(tmp_path, monkeypatch, bars(20261120, 20261125, 100.0), [(bars(20261201, 20261205, 140.0), None, []), (bars(20261201, 20261205, 70.0), None, [])])
    assert starts[1] == full and {b[1] for b in got} == {70.0}
    halved, box = bars(20261101, 20261111, 80.0) + bars(20261111, 20261121, 40.0), [1]
    st, _, starts = refresh(tmp_path, monkeypatch, halved, [(bars(20261118, 20261121, 40.0), None, [])], [0])
    assert "sp_ok" not in st and starts == [date(2026, 11, 13)]
    st, got, starts = refresh(tmp_path, monkeypatch, halved, [(bars(20261101, 20261121, 40.0), None, [])], box)
    assert starts == [full] and box == [0] and st["sp_ok"] == 1 and {b[1] for b in got} == {40.0}


def test_nonsec_keys_backfill_fpi_cursor_mops_dedupe_and_tw_fields(tmp_path):
    shutil.copytree(ROOT / "config", tmp_path / "config")
    now = datetime(2026, 12, 14, 9, tzinfo=timezone.utc)
    row = lambda e, v=1e9: {"asOfDate": e, "currencyCode": "TWD", "reportedValue": {"raw": v}}
    q = [row(f"{e}-30") for e in ("2025-09", "2025-12", "2026-03", "2026-06", "2026-09")]
    keys = {"quarterlyTotalRevenue": q, "annualTotalRevenue": [row(f"{y}-12-31") for y in range(2022, 2026)], "trailingOperatingRevenue": [row("2026-06-30")], "quarterlyNonCurrentDeferredRevenue": q, "quarterlyIssuanceOfCapitalStock": q}
    assert set(keys) <= set(bps.TYPES) and "F-3ASR" in vc.SHELF_FORMS and vc._observed_ccy(keys) == "TWD" and vc._observed_ccy({}) is None
    seen = []
    with patch.object(gu, "select_nonsec_batch", lambda *a, **k: (["TSM", "SAP.DE"], 1, 2)):
        vc.collect_nonsec_fundamentals(tmp_path, now, fetch=lambda u: seen.append(u) or (json.dumps({"timeseries": {"result": [keys]}}).encode() if "yahoo" in u else b"[]"), force=True, sleep_fn=lambda s: None)
    assert sum(f"period1={int(now.timestamp()) - 8 * 365 * 86400}&" in u for u in seen) == 2  # 4 annual rows no longer skip the backfill
    db = sqlite3.connect(tmp_path / gu.DEFAULT_REL)
    assert dict(db.execute("SELECT symbol, source_id FROM filings_cursor")) == {"TSM": "nonsec-timeseries-fpi", "SAP.DE": "issuer-quarterly"}
    assert db.execute("SELECT filed_date FROM fundamentals_pit WHERE metric='trailingOperatingRevenue' AND symbol='TSM'").fetchall() == [("2026-09-28",)]
    conn, r = gu.connect(tmp_path / "p.sqlite"), {"symbol": "2330.TW", "metric": "m", "period_end": "2026-09-30", "filed_date": "2026-11-10", "observed_at_utc": "2026-12-01T00:00:00Z", "value": 5.0, "tier": 1, "source_id": "tw-mops-openapi"}
    assert vc._new_pit_rows(conn, [r, r]) == [r] and gu.upsert_fundamentals(conn, [r]) == 1
    assert vc._new_pit_rows(conn, [{**r, "observed_at_utc": "2026-12-02T00:00:00Z"}]) == [] and len(vc._new_pit_rows(conn, [{**r, "value": 6.0}])) == 1
    feed = {"資料年月": "11511", "出表日期": "1151210", "公司代號": "3450", "營業收入-當月營收": "1200", "營業收入-去年當月營收": "600", "累計營業收入-當月累計營收": "9000", "累計營業收入-去年累計營收": "5000"}
    m = vc.parse_tw_monthly_feed(json.dumps([feed]).encode(), source_id="TWSE", source_url=vc.TWSE_MONTHLY_URL, symbols=["3450.TW"])["3450.TW"]["months"]["2026-11"]
    assert [m[k] for k in ("revenue_twd", "revenue_ly_twd", "cum_revenue_twd", "cum_revenue_ly_twd")] == [1.2e6, 6e5, 9e6, 5e6]
    assert vc.merge_monthly_history({"2026-11": m}, {"2026-11": {"revenue_twd": 1.0, "filed": "2027-01-10"}})["2026-11"]["cum_revenue_ly_twd"] == 5e6
