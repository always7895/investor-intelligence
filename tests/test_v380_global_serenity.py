"""Tests for 100x Serenity global dynamic Top 20 selection, thesis killers, FX parity, collector backfill, and sealed gt20 contract."""
from __future__ import annotations

import io, json, shutil, sys, tempfile, unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import active_pool as ap, dynamic_pool as dp, global_universe as gu, pool_quality as pq, sec_filings_t12 as t12, sec_universe_t11a as t11, v345_collect as collect, v345_view_models as vm, v347_seal_blocks as blocks347, yahoo_timeseries as yts  # noqa: E402
from test_v360_denylist import REPORT, violations  # noqa: E402

CFG = dp.load_config()
LIMITS = json.loads((ROOT / "config" / "thesis-phase-policy-v1.json").read_text(encoding="utf-8"))["thresholds"]
DAY = date(2026, 12, 1)
ENDS_8Q = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
GROWING_8Q = [100e6, 110e6, 120e6, 130e6, 150e6, 175e6, 210e6, 260e6]
ypack = lambda ccy, vals, ds=ENDS_8Q: [{"asOfDate": d, "currencyCode": ccy, "reportedValue": {"raw": float(v)}} for d, v in zip(ds, vals)]


def _sec_q_rows(vals, days=91, unit="USD"):
    return {unit: [{"start": (date.fromisoformat(e) - timedelta(days=days - 1)).isoformat(), "end": e, "val": v, "accn": f"0000000000-26-{i:06d}", "fy": 2026, "fp": "Q", "form": "10-Q", "filed": (date.fromisoformat(e) + timedelta(days=30)).isoformat()} for i, (e, v) in enumerate(zip(ENDS_8Q, vals))]}


def _sec_facts(rev=GROWING_8Q, *, unit="USD", gp=None, oi=None, cfo=None, capex=None, cash=None, inv=None, shares=None):
    gaap: dict = {"Revenues": {"units": _sec_q_rows(rev, unit=unit)}}
    for k, vals in (("GrossProfit", gp), ("OperatingIncomeLoss", oi), ("NetCashProvidedByUsedInOperatingActivities", cfo), ("PaymentsToAcquirePropertyPlantAndEquipment", capex)):
        if vals is not None:
            gaap[k] = {"units": _sec_q_rows(vals, unit=unit)}
    if cash is not None:
        gaap["CashAndCashEquivalentsAtCarryingValue"] = {"units": {unit: [{"end": "2026-09-30", "filed": "2026-10-30", "val": cash, "form": "10-Q"}]}}
    if inv is not None:
        gaap["InventoryNet"] = {"units": {unit: [{"end": d, "filed": f, "val": v, "form": "10-Q"} for d, f, v in zip(("2025-09-30", "2026-09-30"), ("2025-10-30", "2026-10-30"), inv)]}}
    dei = {"EntityCommonStockSharesOutstanding": {"units": {"shares": [{"end": d, "filed": f, "val": v, "form": "10-Q"} for d, f, v in zip(("2025-09-30", "2026-09-30"), ("2025-10-30", "2026-10-30"), shares)]}}} if shares is not None else {}
    return {"cik": 1001, "facts": {"us-gaap": gaap, **({"dei": dei} if dei else {})}}


def _yahoo_series(ccy: str, rev_vals: list[float], *, gp_vals=None, oi_vals=None, cfo_vals=None, fcf_vals=None, cash=None, shares=None, inv=None, ends=ENDS_8Q):
    out = {"quarterlyTotalRevenue": ypack(ccy, rev_vals, ends)}
    for k, vals in (("quarterlyGrossProfit", gp_vals), ("quarterlyOperatingIncome", oi_vals), ("quarterlyOperatingCashFlow", cfo_vals), ("quarterlyFreeCashFlow", fcf_vals)):
        if vals is not None:
            out[k] = ypack(ccy, vals, ends)
    if cash is not None:
        out["quarterlyCashAndCashEquivalents"] = ypack(ccy, [cash], [ends[-1]])
    if shares is not None:
        out["quarterlyOrdinarySharesNumber"] = ypack(ccy, shares, [ends[-5], ends[-1]])
    if inv is not None:
        out["quarterlyInventory"] = ypack(ccy, inv, [ends[-5], ends[-1]])
    return out


def _bars(px_local: float, vol: int, count: int = 70, end_day: date = date(2026, 11, 30)):
    out, d = [], end_day
    while len(out) < count:
        if d.weekday() < 5:
            out.append([int(d.strftime("%Y%m%d")), px_local, px_local, vol])
        d -= timedelta(days=1)
    return list(reversed(out))


class Serenity100xGatesTests(unittest.TestCase):
    def test_atm_killers_fx_and_toxic_filings(self):
        facts = _sec_facts(shares=(100_000_000, 101_000_000))
        inp = SimpleNamespace(filings={"NVDA": {"atm": {"p": ["2026-10-01", "1/000000000000000001/b.htm", 0, None]}}, "REAL_ATM": {"atm": {"p": ["2026-10-01", "2/000000000000000002/a.htm", 1, None]}}, "BIG_Q_ATM": {"atm": {"q": ["2026-11-05", None, 300e6, "tag", None]}}, "MED_Q_ATM": {"atm": {"q": ["2026-11-05", None, 50e6, "tag", None]}}})
        self.assertEqual((dp._atm_ratio(inp, "NVDA", facts, 10.0, DAY), dp._atm_ratio(inp, "REAL_ATM", facts, 10.0, DAY)), ((None, False), (None, True)))
        d_big, d_med = dp._atm_details(inp, "BIG_Q_ATM", facts, 10.0, DAY), dp._atm_details(inp, "MED_Q_ATM", facts, 10.0, DAY)
        self.assertTrue(d_big["has_atm"] and d_big["q_sales_pct"] > 25.0)
        eq_b, fl_b = dp.equity_capture_severity({"shares_yoy": 0.01}, None, True, LIMITS, CFG, atm_q_sales_pct=d_big["q_sales_pct"])
        eq_m, fl_m = dp.equity_capture_severity({"shares_yoy": 0.01}, None, True, LIMITS, CFG, atm_q_sales_pct=d_med["q_sales_pct"])
        self.assertEqual(((eq_b, fl_b), dp.gate_reason({"stale": False, "shares_yoy": 0.01}, False, None, {"price_ok": True, "dv_ok": True}, None, LIMITS, CFG, eq_severity=eq_b, atm_q_sales_pct=d_big["q_sales_pct"]), eq_m), (("DESTROYED", ["ATM_SALES_BLOCK"]), "ATM_SALES_BLOCK", "MATERIAL_OVERHANG"))
        self.assertIn("ATM_SALES_OVERHANG", fl_m)
        base = _sec_facts(gp=[v * 0.6 for v in GROWING_8Q], oi=[v * 0.2 for v in GROWING_8Q], cfo=[v * 0.25 for v in GROWING_8Q], capex=[v * 0.05 for v in GROWING_8Q])
        mb = t11.facts_metrics(base, 1001, DAY)
        for item in ("1.03", "2.04", "3.01", "4.02"):
            self.assertEqual(pq.check(base, mb, [["2026-10-15", item, "p"]], DAY, CFG)[0], f"THESIS_KILLER_8K_{item.replace('.', '_')}")
        self.assertIsNone(pq.check(base, mb, [["2026-12-20", "4.02", "p"]], DAY, CFG)[0])
        r401, f401 = pq.check(base, mb, [["2026-10-15", "4.01,2.06", "p"]], DAY, CFG)
        self.assertIsNone(r401)
        self.assertTrue({"AUDITOR_CHANGE_8K_401", "IMPAIRMENT_8K_206", "FCF_POSITIVE_CONFIRMED"} <= set(f401))
        for kw, want in (({"filing_rec": {"kl": [["LATE_FILING_NOTICE", "2026-11-01", "NT 10-Q"]]}}, "LATE_FILING_NOTICE"), ({"filing_rec": {"kl": [["DELISTING_OR_DEREGISTRATION", "2026-11-01", "25-NSE"]]}}, "DELISTING_OR_DEREGISTRATION"), ({"filing_rec": {"atm": {"tx": ["2026-10-01", "1/1/a.htm", ["VARIABLE_CONVERSION"]]}}}, "TOXIC_FINANCING"), ({"sic": "6770"}, "SHELL_OR_SPAC_SIC"), ({"sic": "6351"}, "NON_OPERATING_FINANCIAL_SIC"), ({"sic": "6351", "has_verified_layer": True}, None)):
            self.assertEqual(pq.check(base, mb, None, DAY, CFG, **kw)[0], want)
        neg_gp, col, burn, sburn, inv_d = _sec_facts(gp=[-10e6] * 8), _sec_facts(gp=[v * 0.6 for v in GROWING_8Q[:4]] + [v * 0.45 for v in GROWING_8Q[4:]]), _sec_facts(gp=[v * 0.3 for v in GROWING_8Q], oi=[-40e6] * 8, cfo=[-50e6] * 8, cash=120e6), _sec_facts(gp=[v * 0.3 for v in GROWING_8Q], oi=[-40e6] * 8, cfo=[-50e6] * 8, cash=400e6), _sec_facts(gp=[v * 0.5 for v in GROWING_8Q], inv=(100e6, 300e6))
        self.assertEqual((pq.check(neg_gp, t11.facts_metrics(neg_gp, 1001, DAY), None, DAY, CFG)[0], pq.check(col, t11.facts_metrics(col, 1001, DAY), None, DAY, CFG)[0], pq.check(burn, t11.facts_metrics(burn, 1001, DAY), None, DAY, CFG)[0], pq.check(sburn, t11.facts_metrics(sburn, 1001, DAY), None, DAY, CFG)[0]), ("GROSS_PROFIT_NONPOSITIVE", "SEVERE_MARGIN_COLLAPSE", "FUNDING_RUNWAY_CRITICAL", None))
        ri, fi = pq.check(inv_d, t11.facts_metrics(inv_d, 1001, DAY), None, DAY, CFG)
        self.assertIsNone(ri); self.assertIn("INVENTORY_OUTPACING_REVENUE", fi)
        twd_vals = [v * 30.0 for v in GROWING_8Q]
        twd = _sec_facts(rev=twd_vals, unit="TWD", gp=[v * 0.55 for v in twd_vals]); mtw = t11.facts_metrics(twd, 1001, DAY)
        self.assertEqual((pq.check(twd, mtw, None, DAY, CFG)[0], pq.check(twd, mtw, None, DAY, CFG, fx_rates={"TWD": 0.031})[0], pq.check(twd, mtw, None, DAY, CFG, fx_rates={"TWD": 0.001})[0]), ("REVENUE_UNIT_NON_USD", None, "REVENUE_TTM_BELOW_MIN"))
        rec = t12.company_record({"form": ["NT 10-Q", "8-K", "424B5"], "filingDate": ["2026-11-10", "2026-11-15", "2026-10-01"], "accessionNumber": ["0000000001-26-000001", "0000000001-26-000002", "0000000001-26-000003"], "primaryDocument": ["nt.htm", "k.htm", "p.htm"], "items": ["", "4.02", ""]}, 5, DAY, lambda _u: b"<p>At-the-market offering up to $50 million with a variable conversion price and full-ratchet reset provision.</p>")
        self.assertEqual({r[0] for r in rec["kl"]}, {"LATE_FILING_NOTICE", "NON_RELIANCE_ON_FINANCIALS"})
        self.assertTrue({"VARIABLE_CONVERSION", "RESET_PROVISION"} <= set(rec["atm"]["tx"][2]))


class GlobalUniverseTests(unittest.TestCase):
    def test_roster_fx_evaluation_and_sealed_top20(self):
        id_doc = {"symbol_shards": {"0": {"rows": [["000660", "KRX", "KOREA", "Korea", "SK hynix", "SK하이닉스", "COMMON_STOCK", "KRW", 5, ["SK海力士", "ZHWIKI"]], ["2330", "TWSE", "TAIWAN", "Taiwan", "TSMC", "台積電", "COMMON_STOCK", "TWD", 2, ["台積電", "TWSE"]], ["3363", "TPEX", "TAIWAN", "Taiwan", "FOCI", "上詮", "COMMON_STOCK", "TWD", 2, ["上詮", "TPEX"]], ["4062", "TSE", "JAPAN", "Japan", "IBIDEN", None, "COMMON_STOCK", "JPY", 4, None], ["SU", "EURONEXT PARIS", "EUROPE", "France", "SCHNEIDER ELECTRIC", None, "COMMON_STOCK", "EUR", 6, None], ["ASML", "EURONEXT AMSTERDAM", "EUROPE", "Netherlands", "ASML", None, "COMMON_STOCK", "EUR", 6, None], ["SIVE", "NASDAQ STOCKHOLM", "SWEDEN", "Sweden", "Sivers", None, "COMMON_STOCK", "SEK", 3, None], ["AZN", "MAINMARKET", "UK", "UK", "AstraZeneca", None, "COMMON_STOCK", "GBP", 7, None], ["SPY", "NYSE Arca", "US", "US", "SPDR S&P 500 ETF", None, "ETF", "USD", 1, None], ["NVDA", "NASDAQ", "US", "US", "NVIDIA Corp", None, "COMMON_STOCK", "USD", 1, ["輝達", "OFFICIAL"]]]}}}
        roster, counts = gu.load_global_identity_roster(id_doc)
        self.assertNotIn("SPY", roster)
        self.assertTrue({"000660.KS", "2330.TW", "3363.TWO", "4062.T", "SU.PA", "ASML.AS", "SIVE.ST", "AZN.L", "NVDA"} <= set(roster))
        self.assertEqual((roster["000660.KS"]["name"], counts["TW"], counts["EU"]), ("SK海力士", 2, 2))
        fx = {"USD": 1.0, "KRW": 0.00075, "JPY": 0.0065, "EUR": 1.08, "TWD": 0.031, "CAD": 0.72, "GBP": 1.27, "HKD": 0.128}
        nonsec = {"000660.KS": _yahoo_series("KRW", [v * 1400 for v in GROWING_8Q], gp_vals=[v * 1400 * (0.45 if i < 4 else 0.58) for i, v in enumerate(GROWING_8Q)], oi_vals=[v * 1400 * (0.15 if i < 4 else 0.30) for i, v in enumerate(GROWING_8Q)], cfo_vals=[v * 1400 * 0.35 for v in GROWING_8Q], fcf_vals=[v * 1400 * 0.20 for v in GROWING_8Q], shares=(700e6, 705e6)), "4062.T": _yahoo_series("JPY", [v * 160 for v in GROWING_8Q], gp_vals=[v * 160 * 0.50 for v in GROWING_8Q], oi_vals=[v * 160 * 0.20 for v in GROWING_8Q], fcf_vals=[v * 160 * 0.12 for v in GROWING_8Q], shares=(140e6, 140e6)), "ENR.DE": _yahoo_series("EUR", GROWING_8Q, gp_vals=[v * 0.40 for v in GROWING_8Q], oi_vals=[v * 0.15 for v in GROWING_8Q], fcf_vals=[v * 0.10 for v in GROWING_8Q], inv=(100e6, 300e6)), "DILUTE.KS": _yahoo_series("KRW", [v * 1400 for v in GROWING_8Q], gp_vals=[v * 1400 * 0.5 for v in GROWING_8Q], shares=(100e6, 125e6)), "NEGGP.T": _yahoo_series("JPY", [v * 160 for v in GROWING_8Q], gp_vals=[-10e9] * 8), "THIN.PA": _yahoo_series("EUR", GROWING_8Q, gp_vals=[v * 0.5 for v in GROWING_8Q]), "NOFX.DE": _yahoo_series("CHF", GROWING_8Q, gp_vals=[v * 0.5 for v in GROWING_8Q]), "WAIT4Q.T": _yahoo_series("JPY", [v * 160 for v in GROWING_8Q[-4:]], ends=ENDS_8Q[-4:])}
        bars = {"000660.KS": _bars(200_000.0, 200_000), "4062.T": _bars(6000.0, 500_000), "ENR.DE": _bars(45.0, 500_000), "DILUTE.KS": _bars(200_000.0, 200_000), "NEGGP.T": _bars(6000.0, 500_000), "THIN.PA": _bars(10.0, 50_000), "NOFX.DE": _bars(50.0, 500_000), "WAIT4Q.T": _bars(6000.0, 500_000)}
        inp = SimpleNamespace(cfg=CFG, limits=LIMITS, fx_rates=fx, nonsec_symbols=nonsec, nonus_bases_full={}, tw_rows=[], global_identity={s: {"name": f"Co {s}", "market": gu.market_code_of(s), "currency": "USD"} for s in nonsec}, global_identity_counts={"KR": 2, "JP": 3, "DE": 2, "EU": 1}, static_layers={"000660.KS": ("memory", "記憶體")}, phases={"000660.KS": "COMMERCIAL_VALIDATION"}, leads=set(), pending={}, bars=lambda s: bars.get(s, []), fallback_names={})
        res = gu.evaluate_global(inp, [DAY])[DAY]
        self.assertTrue(res["000660.KS"]["eligible"] and res["000660.KS"]["ready"] and res["4062.T"]["eligible"] and res["ENR.DE"]["eligible"])
        self.assertIn("OPERATING_LEVERAGE_CONFIRMED", res["000660.KS"]["flags"]); self.assertIn("INVENTORY_OUTPACING_REVENUE", res["ENR.DE"]["flags"])
        self.assertEqual((res["000660.KS"]["serenity_audit"]["thesis_type"], res["DILUTE.KS"]["exit_reason"], res["NEGGP.T"]["exit_reason"], res["THIN.PA"]["exit_reason"], res["NOFX.DE"]["exit_reason"], res["WAIT4Q.T"]["exit_reason"], res["WAIT4Q.T"]["ready"]), ("BOTTLENECK_THESIS", "DILUTION_BLOCK", "GROSS_PROFIT_NONPOSITIVE", "ILLIQUID", "NO_FX_RATE", "YOY_NOT_CONFIRMED_2Q", False))
        mixed = {f"G{i:02d}.KS": {"symbol": f"G{i:02d}.KS", "cik": None, "name": f"G{i:02d}.KS", "market": "KR", "currency": "KRW", "sic": None, "sic_group": None, "layer": "memory", "layer_evidence": "VERIFIED_BOTTLENECK_LAYER", "industry": "記憶體", "score": 99.0 - i * 0.2, "basis": "PARTIAL", "eligible": True, "exit_reason": None, "flags": [], "equity_capture": "NONE", "phase": "COMMERCIAL_VALIDATION", "yoy": 1.2, "quarter": "2026-09-30", "ready": True, "wait_reason": None, "why_zh": "韓國（KRW）｜營收年增 +120%（指標值 99.0）", "serenity_audit": gu.build_serenity_audit({"layer_evidence": "VERIFIED_BOTTLENECK_LAYER", "eligible": True}, {}, [], CFG)} for i in range(15)}
        mixed.update({f"U{i:02d}": {"symbol": f"U{i:02d}", "cik": 100 + i, "name": f"U{i:02d}", "market": "US", "currency": "USD", "sic": "3674", "sic_group": "36", "layer": None, "layer_evidence": "SIC_PROXY_CANDIDATE", "industry": "電子", "score": 85.0 - i * 0.5, "basis": "FULL", "eligible": True, "exit_reason": None, "flags": [], "equity_capture": "NONE", "phase": None, "yoy": 0.6, "quarter": "2026-09-30", "ready": True, "wait_reason": None, "why_zh": "營收年增 +60%（SEC r4 指標值 85.0）", "serenity_audit": gu.build_serenity_audit({"eligible": True}, {}, [], CFG)} for i in range(26)})
        entry = dp.advance(None, "2026-12-01", mixed, 0, CFG); entry["names"], entry["last_scores"], entry["last_ranks"] = {s: s for s in entry["order"]}, {}, {}
        doc = dp.pool_doc(entry, mixed, {"days": {"2026-12-01": entry}}, CFG, "2026-12-01", inp=inp)
        self.assertEqual((len(doc["members"]), len(doc["global_top20"]), doc["global_coverage"]["markets_in_top20"], len(doc["sec_core_reserve"])), (30, 20, {"KR": 15, "US": 5}, 9))
        with tempfile.TemporaryDirectory() as td:
            rt = Path(td); (rt / "config").mkdir(); (rt / "data/cache").mkdir(parents=True)
            (rt / "config/bottleneck-layers-v3.json").write_text('{"layers":[]}', encoding="utf-8"); (rt / "data/cache/active_pool.json").write_text(json.dumps(doc), encoding="utf-8")
            syms = {c["symbol"] for lay in ap.layers_doc(rt)["layers"] for c in lay["capturers"]}
            gt20, reason = blocks347.global_top20(rt, datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc))
            sealed = vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, extras={"gt20": gt20})
            self.assertEqual(((len(syms), sum("." not in s for s in syms)), (reason, gt20["mkts"], sorted(sealed)), violations(json.loads(sealed[vm.VM_TOP20_KEY])), violations(doc)), ((39, 24), ("OK", {"KR": 15, "US": 5}, [vm.VM_COMPANY_KEY, vm.VM_TOP20_KEY]), [], []))


class GlobalCollectorAndRankingTests(unittest.TestCase):
    def test_merge_batches_phase_order_e2e_cli_and_audit_fixes(self):
        self.assertEqual([r["asOfDate"] for r in yts.merge_series(_yahoo_series("KRW", GROWING_8Q[:4], ends=ENDS_8Q[:4]), _yahoo_series("KRW", GROWING_8Q[4:], ends=ENDS_8Q[4:]))["quarterlyTotalRevenue"]], ENDS_8Q)
        with tempfile.TemporaryDirectory() as td:
            rt = Path(td); (rt / "data/cache").mkdir(parents=True); (rt / "config").mkdir()
            (rt / "config/bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"id": "m", "name_zh": "m", "capturers": [{"symbol": "000660.KS"}]}]}), encoding="utf-8")
            (rt / "data/cache/identity_shards_latest.json").write_text(json.dumps({"symbol_shards": {"0": {"rows": [["4062", "TSE", "JAPAN", "Japan", "IBIDEN", None, "COMMON_STOCK", "JPY", 4, None], ["6501", "TSE", "JAPAN", "Japan", "HITACHI", None, "COMMON_STOCK", "JPY", 4, None], ["005930", "KRX", "KOREA", "Korea", "SAMSUNG", None, "COMMON_STOCK", "KRW", 5, None]]}}}), encoding="utf-8")
            collect._cache_tw_raw_feed(rt, "TWSE", json.dumps([{"公司代號": "3661", "公司名稱": "世芯-KY", "資料年月": "11510", "出表日期": "1151110", "營業收入-當月營收": "6000000", "營業收入-去年同月增減(%)": "55.0", "累計營業收入-當月累計營收": "45000000", "累計營業收入-前期比較增減(%)": "48.0"}]).encode("utf-8"))
            b1, c1, tot = gu.select_nonsec_batch(rt, cursor=0, batch_size=2, cfg=CFG); b2, c2, _ = gu.select_nonsec_batch(rt, cursor=c1, batch_size=2, cfg=CFG)
            self.assertTrue((rt / "data/cache/tw_monthly_feeds/twse.json").is_file() and tot == 3 and "000660.KS" in b1 and "3661.TW" in b1 and len(b1) >= 4 and c1 != c2 and {"005930.KS", "4062.T", "6501.T"} <= set(b1) | set(b2))
        base_r = {"score": 80.0, "equity_capture": "NONE", "flags": [], "basis": "FULL", "layer_evidence": "VERIFIED_BOTTLENECK_LAYER", "yoy": 0.5}
        cands = [{**base_r, "symbol": s, "phase": p, "ret_1y": r} for s, p, r in (("Z_CONS", "CONSENSUS", 5.0), ("Y_NONE", None, 4.0), ("X_DISC", "DISCOVERY", 3.0), ("W_INST", "INSTITUTIONAL_VALIDATION", 2.0), ("V_EARLY", "EARLY_VALIDATION", 1.0), ("U_COMM", "COMMERCIAL_VALIDATION", -0.5))]
        self.assertEqual([c["symbol"] for c in sorted(cands, key=lambda c: dp.rank_key(c, CFG))], ["U_COMM", "V_EARLY", "W_INST", "X_DISC", "Y_NONE", "Z_CONS"])
        with tempfile.TemporaryDirectory() as td:
            rt = Path(td) / "V213Runtime"
            for sub in ("config", "data/cache/prices", "data/cache/nonsec_fundamentals", "data/cache/universe_prices/bars", "data/cache/sec_universe"):
                (rt / sub).mkdir(parents=True)
            (rt / "config/bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"id": "memory", "name_zh": "記憶體", "capturers": [{"symbol": "000660.KS"}]}]}), encoding="utf-8")
            (rt / "data/cache/sec_universe/latest.json").write_text('{"payload":{"records":{}}}', encoding="utf-8")
            (rt / "data/cache/prices/latest.json").write_text(json.dumps({"fx": {"rates": {"USD": {"usd_per_unit": 1.0}, "KRW": {"usd_per_unit": 0.00075}, "TWD": {"usd_per_unit": 0.031}}}}), encoding="utf-8")
            kr = _yahoo_series("KRW", [v * 1400 for v in GROWING_8Q], gp_vals=[v * 1400 * 0.55 for v in GROWING_8Q], oi_vals=[v * 1400 * 0.25 for v in GROWING_8Q], fcf_vals=[v * 1400 * 0.15 for v in GROWING_8Q], shares=(700e6, 705e6))
            (rt / "data/cache/nonsec_fundamentals/latest.json").write_text(json.dumps({"payload": {"symbols": {"000660.KS": kr}, "tw": {}}}), encoding="utf-8")
            (rt / "data/cache/identity_shards_latest.json").write_text(json.dumps({"symbol_shards": {"0": {"rows": [["000660", "KRX", "KOREA", "Korea", "SK hynix", "SK하이닉스", "COMMON_STOCK", "KRW", 5, ["SK海力士", "ZHWIKI"]]]}}}), encoding="utf-8")
            (rt / "data/cache/universe_prices/bars/NVDA.json").write_text(json.dumps(_bars(150.0, 1_000_000)), encoding="utf-8")
            (rt / "data/cache/universe_prices/bars/000660.KS.json").write_text(json.dumps(_bars(200_000.0, 200_000)), encoding="utf-8")
            inp = dp.Inputs(rt); doc = dp.run_days(inp, ["2026-11-30"], rt)[0]; ref = dp.refresh_numbers(inp, "2026-11-30", rt)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = dp.main(["global-top20", "--root", str(rt), "--day", "2026-11-30"])
            out = json.loads(buf.getvalue())
            self.assertEqual(([m["symbol"] for m in doc["members"]], [m["symbol"] for m in doc["global_top20"]], ref["numbers_asof"], ref["global_top20"][0]["symbol"], rc, out["schema"], out["global_top20"][0]["symbol"], out["global_coverage"]["markets_in_top20"]), (["000660.KS"], ["000660.KS"], "2026-11-30", "000660.KS", 0, "global-top20-serenity-v1", "000660.KS", {"KR": 1}))
        with tempfile.TemporaryDirectory() as td:
            rt = Path(td) / "V213Runtime"; (rt / "config").mkdir(parents=True); (rt / "data/cache").mkdir(parents=True)
            for fn in ("public-data-provider-rights-v1.json", "dynamic-pool-v1.json", "option-adr-map-v1.json"):
                shutil.copy(ROOT / "config" / fn, rt / "config" / fn)
            (rt / "config/bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"id": "m", "name_zh": "m", "capturers": [{"symbol": "000660.KS"}]}]}), encoding="utf-8")
            (rt / "data/cache/identity_shards_latest.json").write_text('{"symbol_shards":{"0":{"rows":[]}}}', encoding="utf-8")
            tw_raw = json.dumps([{"公司代號": "3661", "公司名稱": "世芯-KY", "資料年月": "11510", "出表日期": "1151110", "營業收入-當月營收": "6000000", "營業收入-上月營收": "5500000", "營業收入-去年當月營收": "4000000", "營業收入-去年同月增減(%)": "50.0", "累計營業收入-當月累計營收": "45000000", "累計營業收入-去年累計營收": "30000000", "累計營業收入-前期比較增減(%)": "50.0"}]).encode("utf-8")
            ts_call = {"n": 0}
            def fake_fetch(url: str) -> bytes:
                if "twse" in url or "tpex" in url:
                    return tw_raw
                ts_call["n"] += 1; idx = slice(0, 4) if ts_call["n"] == 1 else slice(4, 8)
                return json.dumps({"timeseries": {"result": [{"quarterlyTotalRevenue": ypack("KRW", GROWING_8Q[idx], ENDS_8Q[idx])}]}}).encode("utf-8")
            t0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
            r1 = collect.collect_nonsec_fundamentals(rt, t0, fetch=fake_fetch, sleep_fn=lambda _: None, force=True)
            r2 = collect.collect_nonsec_fundamentals(rt, t0 + timedelta(days=2), fetch=fake_fetch, sleep_fn=lambda _: None, force=True)
            cached = collect.load_fresh_cache(rt, "nonsec_fundamentals", t0 + timedelta(days=2))["payload"]
            self.assertEqual((r1["status"], r2["status"], (rt / "data/cache/tw_monthly_feeds/twse.json").is_file(), (rt / "data/cache/tw_monthly_feeds/tpex.json").is_file(), [r["asOfDate"] for r in cached["symbols"]["000660.KS"]["quarterlyTotalRevenue"]]), ("OK", "OK", True, True, ENDS_8Q))
        with tempfile.TemporaryDirectory() as td:
            twd = Path(td)
            (twd / "twse.json").write_text(json.dumps([{"公司代號": "9999", "公司名稱": "BadNaN", "資料年月": "11510", "營業收入-去年同月增減(%)": "NaN", "累計營業收入-前期比較增減(%)": "Inf", "累計營業收入-當月累計營收": "10000000"}, {"公司代號": "2330", "公司名稱": "台積電", "資料年月": "11510", "營業收入-去年同月增減(%)": "35.5", "累計營業收入-前期比較增減(%)": "32.0", "累計營業收入-當月累計營收": "90000000"}]), encoding="utf-8")
            self.assertEqual([r["symbol"] for r in dp.Inputs._tw_rows(twd)], ["2330.TW"])
        entry = dp.advance(None, "2026-12-01", {}, 0, CFG); entry["names"], entry["last_scores"], entry["last_ranks"] = {}, {}, {}
        empty_doc = dp.pool_doc(entry, {}, {"days": {"2026-12-01": entry}}, CFG, "2026-12-01")
        b_inv = _sec_facts(gp=[v * 0.5 for v in GROWING_8Q]); b_inv["facts"]["us-gaap"]["InventoryNet"] = {"units": {"USD": [{"end": "bad-date", "filed": "2026-10-30", "val": 100.0}, {"end": "2026-09-30", "filed": "2026-10-30", "val": 200.0}]}}
        self.assertEqual(((empty_doc["members"], empty_doc["global_top20"], empty_doc["sec_core_reserve"]), pq.check(b_inv, t11.facts_metrics(b_inv, 1001, DAY), [["bad", "1.03", "p"]], DAY, CFG)[0]), (([], [], []), None))
        with tempfile.TemporaryDirectory() as td:
            p, fut = Path(td) / "stale.json", Path(td) / "future.json"
            p.write_text('{"asof":"2026-01-01","global_top20":[{"symbol":"MU"}]}', encoding="utf-8"); fut.write_text('{"asof":"2026-12-02","global_top20":[{"symbol":"MU"}]}', encoding="utf-8")
            utc2 = datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc)
            self.assertEqual((blocks347.global_top20(Path(td), utc2), blocks347.global_top20(Path(td), utc2, path=p), blocks347.global_top20(Path(td), utc2, path=fut)), ((None, "POOL_MISSING"), (None, "POOL_STALE"), (None, "POOL_STALE")))
        fx2 = {"USD": 1.0, "KRW": 0.00075, "GBP": 1.27, "HKD": 0.128, "CNY": 0.138, "TWD": 0.031, "EUR": 1.08}
        flat_vals, hi_vals = [100e6] * 8, [100e6, 110e6, 120e6, 130e6, 200e6, 220e6, 250e6, 300e6]
        nonsec2 = {f"{i:06d}.KS": _yahoo_series("KRW", [v * 1400 for v in flat_vals], gp_vals=[v * 700 for v in flat_vals]) for i in range(320)}
        nonsec2.update({"ASML.AS": _yahoo_series("USD", hi_vals, gp_vals=[v * 0.55 for v in hi_vals]), "ZZZ.HK": _yahoo_series("CNY", hi_vals, gp_vals=[v * 0.50 for v in hi_vals]), "LSE.L": _yahoo_series("GBP", hi_vals, gp_vals=[v * 0.50 for v in hi_vals])})
        bmap2 = {"ASML.AS": _bars(800.0, 100_000), "ZZZ.HK": _bars(400.0, 200_000), "LSE.L": _bars(5000.0, 1_000)}
        inp2 = SimpleNamespace(cfg=CFG, limits=LIMITS, fx_rates=fx2, price_currencies={"LSE.L": "GBp"}, nonsec_symbols=nonsec2, nonus_bases_full={"ASML.AS": {"currency": "JPY", "revenue_quarters": [{"end": "2026-09-30", "revenue": 9e12}]}}, tw_rows=[], global_identity={"ZZZ.HK": {"name": "Dual HK", "market": "HK", "currency": "HKD"}, "LSE.L": {"name": "London", "market": "UK", "currency": "GBX"}}, static_layers={}, phases={}, leads=set(), pending={}, bars=lambda s: bmap2.get(s, _bars(100.0, 500_000)), fallback_names={})
        r2d = gu.evaluate_global(inp2, [DAY], pinned_symbols=["000319.KS"])[DAY]
        self.assertTrue("ASML.AS" in r2d and r2d["ASML.AS"]["eligible"] and "000319.KS" in r2d)
        self.assertEqual((r2d["ZZZ.HK"]["currency"], r2d["ZZZ.HK"]["quote_currency"], r2d["LSE.L"]["exit_reason"]), ("CNY", "HKD", "ILLIQUID"))
        self.assertAlmostEqual(r2d["ZZZ.HK"]["liquidity"]["px_usd"], 51.2, places=2); self.assertAlmostEqual(r2d["LSE.L"]["liquidity"]["px_usd"], 63.5, places=2); self.assertAlmostEqual(r2d["ASML.AS"]["yoy"], 300e6 / 130e6 - 1.0, places=9)
        merged = dp._merge_day_candidates({}, {"2383.TW": {"symbol": "2383.TW", "basis": "NO_REVENUE_BASIS", "exit_reason": "INSUFFICIENT_QUARTER_HISTORY", "eligible": False, "score": 0.0}, "9999.TW": {"symbol": "9999.TW", "basis": "FULL", "exit_reason": "GROSS_PROFIT_NONPOSITIVE", "eligible": False, "score": 60.0}}, {"2383.TW": {"symbol": "2383.TW", "eligible": True, "score": 82.0}, "9999.TW": {"symbol": "9999.TW", "eligible": True, "score": 80.0}})
        self.assertEqual((merged["2383.TW"]["eligible"], merged["9999.TW"]["eligible"]), (True, False))
        self.assertEqual(list(dp.evaluate_tw(SimpleNamespace(cfg=CFG, tw_rows=[{"symbol": "2330.TW", "name": "TSMC", "sector": "Semi", "ym": "11510", "yoy": 40.0, "ytd_yoy": 35.0, "ytd_twd": 1e10}, {"symbol": "2317.TW", "name": "Future", "sector": "Elec", "ym": "11512", "yoy": 50.0, "ytd_yoy": 45.0, "ytd_twd": 1e10}], nonus_bases=set()), DAY).keys()), ["2330.TW"])
        sub_rows = {"form": ["424B5", "424B5", "8-K", "8-K"], "filingDate": ["2026-11-15", "2026-09-01", "2026-11-10", "2026-10-01"], "accessionNumber": ["0000000001-26-000004", "0000000001-26-000003", "0000000001-26-000002", "0000000001-26-000001"], "primaryDocument": ["plain.htm", "toxic.htm", "k2.htm", "k1.htm"], "items": ["", "", "4.02", "4.02"]}
        docs = {f"{t12.EDGAR}5/000000000126000004/plain.htm": b"<p>Ordinary underwritten offering of common stock.</p>", f"{t12.EDGAR}5/000000000126000003/toxic.htm": b"<p>Registered direct offering with a variable conversion price and full-ratchet reset provision.</p>"}
        sp = t12.shelf_and_prospectus(sub_rows, 5, DAY, lambda u: docs[u])
        self.assertEqual((sp["tx"][0], len(t12.killers_meta(sub_rows, 5, DAY)), dp.liquidity(_bars(10.0, 1_000_000), DAY, CFG, fx_rate=float("inf"))["px"], dp._atm_details(SimpleNamespace(filings={"ZATM": {"atm": {"q": ["2026-11-05", None, 0.0, "tag", None]}}}), "ZATM", _sec_facts(shares=(100_000_000, 100_000_000)), 10.0, DAY)["q_sales_pct"]), ("2026-09-01", 2, None, 0.0))


if __name__ == "__main__":
    unittest.main()
