"""Tests for 100x Serenity global dynamic Top 20 selection, thesis killers, FX parity, collector backfill, and sealed gt20 contract."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import active_pool as ap  # noqa: E402
import dynamic_pool as dp  # noqa: E402
import global_universe as gu  # noqa: E402
import pool_quality as pq  # noqa: E402
import sec_filings_t12 as t12  # noqa: E402
import sec_universe_t11a as t11  # noqa: E402
import v345_collect as collect  # noqa: E402
import v345_view_models as vm  # noqa: E402
import v347_seal_blocks as blocks347  # noqa: E402
import yahoo_timeseries as yts  # noqa: E402
from test_v360_denylist import REPORT, violations  # noqa: E402

CFG = dp.load_config()
LIMITS = json.loads((ROOT / "config" / "thesis-phase-policy-v1.json").read_text(encoding="utf-8"))["thresholds"]
DAY = date(2026, 12, 1)
ENDS_8Q = ["2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
GROWING_8Q = [100e6, 110e6, 120e6, 130e6, 150e6, 175e6, 210e6, 260e6]


def _sec_q_rows(vals, days=91, unit="USD"):
    rows = []
    for i, (end, val) in enumerate(zip(ENDS_8Q, vals)):
        e = date.fromisoformat(end)
        rows.append({
            "start": (e - timedelta(days=days - 1)).isoformat(), "end": end, "val": val,
            "accn": f"0000000000-26-{i:06d}", "fy": 2026, "fp": "Q", "form": "10-Q",
            "filed": (e + timedelta(days=30)).isoformat(),
        })
    return {unit: rows}


def _sec_facts(rev=GROWING_8Q, *, unit="USD", gp=None, oi=None, cfo=None, capex=None, cash=None, inv=None, shares=None):
    gaap: dict = {"Revenues": {"units": _sec_q_rows(rev, unit=unit)}}
    if gp is not None:
        gaap["GrossProfit"] = {"units": _sec_q_rows(gp, unit=unit)}
    if oi is not None:
        gaap["OperatingIncomeLoss"] = {"units": _sec_q_rows(oi, unit=unit)}
    if cfo is not None:
        gaap["NetCashProvidedByUsedInOperatingActivities"] = {"units": _sec_q_rows(cfo, unit=unit)}
    if capex is not None:
        gaap["PaymentsToAcquirePropertyPlantAndEquipment"] = {"units": _sec_q_rows(capex, unit=unit)}
    if cash is not None:
        gaap["CashAndCashEquivalentsAtCarryingValue"] = {"units": {unit: [{"end": "2026-09-30", "filed": "2026-10-30", "val": cash, "form": "10-Q"}]}}
    if inv is not None:
        gaap["InventoryNet"] = {"units": {unit: [
            {"end": "2025-09-30", "filed": "2025-10-30", "val": inv[0], "form": "10-Q"},
            {"end": "2026-09-30", "filed": "2026-10-30", "val": inv[1], "form": "10-Q"},
        ]}}
    dei = {}
    if shares is not None:
        dei["EntityCommonStockSharesOutstanding"] = {"units": {"shares": [
            {"end": "2025-09-30", "filed": "2025-10-30", "val": shares[0], "form": "10-Q"},
            {"end": "2026-09-30", "filed": "2026-10-30", "val": shares[1], "form": "10-Q"},
        ]}}
    return {"cik": 1001, "facts": {"us-gaap": gaap, **({"dei": dei} if dei else {})}}


def _yahoo_series(ccy: str, rev_vals: list[float], *, gp_vals=None, oi_vals=None, cfo_vals=None, fcf_vals=None, cash=None, shares=None, inv=None, ends=ENDS_8Q):
    def pack(vals, ds=ends):
        return [{"asOfDate": d, "currencyCode": ccy, "reportedValue": {"raw": float(v)}} for d, v in zip(ds, vals)]

    out = {"quarterlyTotalRevenue": pack(rev_vals)}
    if gp_vals is not None:
        out["quarterlyGrossProfit"] = pack(gp_vals)
    if oi_vals is not None:
        out["quarterlyOperatingIncome"] = pack(oi_vals)
    if cfo_vals is not None:
        out["quarterlyOperatingCashFlow"] = pack(cfo_vals)
    if fcf_vals is not None:
        out["quarterlyFreeCashFlow"] = pack(fcf_vals)
    if cash is not None:
        out["quarterlyCashAndCashEquivalents"] = pack([cash], [ends[-1]])
    if shares is not None:
        out["quarterlyOrdinarySharesNumber"] = pack(shares, [ends[-5], ends[-1]])
    if inv is not None:
        out["quarterlyInventory"] = pack(inv, [ends[-5], ends[-1]])
    return out


def _bars(px_local: float, vol: int, count: int = 70, end_day: date = date(2026, 11, 30)):
    out = []
    d = end_day
    while len(out) < count:
        if d.weekday() < 5:
            out.append([int(d.strftime("%Y%m%d")), px_local, px_local, vol])
        d -= timedelta(days=1)
    return list(reversed(out))


class Serenity100xGatesTests(unittest.TestCase):
    def test_atm_bug_fix_distinguishes_ordinary_424b5_from_real_atm_and_quarterly_sales(self):
        facts = _sec_facts(shares=(100_000_000, 101_000_000))
        inp = SimpleNamespace(filings={
            "NVDA": {"atm": {"p": ["2026-10-01", "1/000000000000000001/b.htm", 0, None]}},
            "REAL_ATM": {"atm": {"p": ["2026-10-01", "2/000000000000000002/a.htm", 1, None]}},
            "BIG_Q_ATM": {"atm": {"q": ["2026-11-05", None, 300e6, "tag", None]}},
            "MED_Q_ATM": {"atm": {"q": ["2026-11-05", None, 50e6, "tag", None]}},
        })
        # Ordinary non-ATM 424B5 (p[2]==0) must NEVER trigger ATM flag
        self.assertEqual(dp._atm_ratio(inp, "NVDA", facts, 10.0, DAY), (None, False))
        # Real ATM with unknown cap -> has_atm True, cap None
        self.assertEqual(dp._atm_ratio(inp, "REAL_ATM", facts, 10.0, DAY), (None, True))
        # Quarterly ATM sales = $300M / $1.01B mcap = 29.7% -> >= 25% ATM_SALES_BLOCK
        d_big = dp._atm_details(inp, "BIG_Q_ATM", facts, 10.0, DAY)
        self.assertTrue(d_big["has_atm"] and d_big["q_sales_pct"] > 25.0)
        eq_b, fl_b = dp.equity_capture_severity({"shares_yoy": 0.01}, None, True, LIMITS, CFG, atm_q_sales_pct=d_big["q_sales_pct"])
        self.assertEqual((eq_b, fl_b), ("DESTROYED", ["ATM_SALES_BLOCK"]))
        self.assertEqual(
            dp.gate_reason({"stale": False, "shares_yoy": 0.01}, False, None, {"price_ok": True, "dv_ok": True}, None, LIMITS, CFG, eq_severity=eq_b, atm_q_sales_pct=d_big["q_sales_pct"]),
            "ATM_SALES_BLOCK",
        )
        # Quarterly ATM sales = $50M / $1.01B = 4.95% -> MATERIAL_OVERHANG + ATM_SALES_OVERHANG
        d_med = dp._atm_details(inp, "MED_Q_ATM", facts, 10.0, DAY)
        eq_m, fl_m = dp.equity_capture_severity({"shares_yoy": 0.01}, None, True, LIMITS, CFG, atm_q_sales_pct=d_med["q_sales_pct"])
        self.assertEqual(eq_m, "MATERIAL_OVERHANG")
        self.assertIn("ATM_SALES_OVERHANG", fl_m)

    def test_sec_thesis_killers_toxic_financing_negative_gp_margin_collapse_runway_and_inventory(self):
        base = _sec_facts(gp=[v * 0.6 for v in GROWING_8Q], oi=[v * 0.2 for v in GROWING_8Q], cfo=[v * 0.25 for v in GROWING_8Q], capex=[v * 0.05 for v in GROWING_8Q])
        m_base = t11.facts_metrics(base, 1001, DAY)
        # 8-K killers (1.03, 2.04, 3.01, 4.02) block immediately; future-dated does NOT leak
        for item in ("1.03", "2.04", "3.01", "4.02"):
            reason, _ = pq.check(base, m_base, [["2026-10-15", item, "p"]], DAY, CFG)
            self.assertEqual(reason, f"THESIS_KILLER_8K_{item.replace('.', '_')}")
        self.assertIsNone(pq.check(base, m_base, [["2026-12-20", "4.02", "p"]], DAY, CFG)[0])
        # 8-K 4.01 & 2.06 flag warnings without blocking
        reason, flags = pq.check(base, m_base, [["2026-10-15", "4.01,2.06", "p"]], DAY, CFG)
        self.assertIsNone(reason)
        self.assertTrue({"AUDITOR_CHANGE_8K_401", "IMPAIRMENT_8K_206", "FCF_POSITIVE_CONFIRMED"} <= set(flags))
        # NT late filing, delisting form, and toxic financing block immediately
        self.assertEqual(pq.check(base, m_base, None, DAY, CFG, filing_rec={"kl": [["LATE_FILING_NOTICE", "2026-11-01", "NT 10-Q"]]})[0], "LATE_FILING_NOTICE")
        self.assertEqual(pq.check(base, m_base, None, DAY, CFG, filing_rec={"kl": [["DELISTING_OR_DEREGISTRATION", "2026-11-01", "25-NSE"]]})[0], "DELISTING_OR_DEREGISTRATION")
        self.assertEqual(pq.check(base, m_base, None, DAY, CFG, filing_rec={"atm": {"tx": ["2026-10-01", "1/1/a.htm", ["VARIABLE_CONVERSION"]]}})[0], "TOXIC_FINANCING")
        # Shell/SPAC and non-operating financial SIC excluded unless verified bottleneck layer
        self.assertEqual(pq.check(base, m_base, None, DAY, CFG, sic="6770")[0], "SHELL_OR_SPAC_SIC")
        self.assertEqual(pq.check(base, m_base, None, DAY, CFG, sic="6351")[0], "NON_OPERATING_FINANCIAL_SIC")
        self.assertIsNone(pq.check(base, m_base, None, DAY, CFG, sic="6351", has_verified_layer=True)[0])
        # Negative gross profit -> GROSS_PROFIT_NONPOSITIVE
        neg_gp = _sec_facts(gp=[-10e6] * 8)
        self.assertEqual(pq.check(neg_gp, t11.facts_metrics(neg_gp, 1001, DAY), None, DAY, CFG)[0], "GROSS_PROFIT_NONPOSITIVE")
        # Severe margin collapse (-12pp YoY) -> SEVERE_MARGIN_COLLAPSE
        collapse = _sec_facts(gp=[v * 0.6 for v in GROWING_8Q[:4]] + [v * 0.45 for v in GROWING_8Q[4:]])
        self.assertEqual(pq.check(collapse, t11.facts_metrics(collapse, 1001, DAY), None, DAY, CFG)[0], "SEVERE_MARGIN_COLLAPSE")
        # Funding runway < 4 quarters with negative OI & negative CFO -> FUNDING_RUNWAY_CRITICAL
        burn = _sec_facts(gp=[v * 0.3 for v in GROWING_8Q], oi=[-40e6] * 8, cfo=[-50e6] * 8, cash=120e6)  # TTM burn 200M, cash 120M -> 2.4Q runway
        self.assertEqual(pq.check(burn, t11.facts_metrics(burn, 1001, DAY), None, DAY, CFG)[0], "FUNDING_RUNWAY_CRITICAL")
        safe_burn = _sec_facts(gp=[v * 0.3 for v in GROWING_8Q], oi=[-40e6] * 8, cfo=[-50e6] * 8, cash=400e6)  # 8Q runway
        self.assertIsNone(pq.check(safe_burn, t11.facts_metrics(safe_burn, 1001, DAY), None, DAY, CFG)[0])
        # Inventory outpacing revenue by > 25pp -> INVENTORY_OUTPACING_REVENUE
        inv_doc = _sec_facts(gp=[v * 0.5 for v in GROWING_8Q], inv=(100e6, 300e6))  # inv YoY +200% vs rev YoY +100%
        reason, flags = pq.check(inv_doc, t11.facts_metrics(inv_doc, 1001, DAY), None, DAY, CFG)
        self.assertIsNone(reason)
        self.assertIn("INVENTORY_OUTPACING_REVENUE", flags)

    def test_fpi_fx_conversion_passes_with_fx_and_fails_closed_without_fx(self):
        twd_vals = [v * 30.0 for v in GROWING_8Q]
        twd_facts = _sec_facts(rev=twd_vals, unit="TWD", gp=[v * 0.55 for v in twd_vals])
        m = t11.facts_metrics(twd_facts, 1001, DAY)
        self.assertEqual(pq.check(twd_facts, m, None, DAY, CFG)[0], "REVENUE_UNIT_NON_USD")
        self.assertIsNone(pq.check(twd_facts, m, None, DAY, CFG, fx_rates={"TWD": 0.031})[0])
        self.assertEqual(pq.check(twd_facts, m, None, DAY, CFG, fx_rates={"TWD": 0.001})[0], "REVENUE_TTM_BELOW_MIN")

    def test_sec_filings_t12_captures_toxic_terms_and_killers_meta_only_when_present(self):
        rows = {
            "form": ["NT 10-Q", "8-K", "424B5"],
            "filingDate": ["2026-11-10", "2026-11-15", "2026-10-01"],
            "accessionNumber": ["0000000001-26-000001", "0000000001-26-000002", "0000000001-26-000003"],
            "primaryDocument": ["nt.htm", "k.htm", "p.htm"],
            "items": ["", "4.02", ""],
        }
        toxic_html = b"<p>At-the-market offering up to $50 million with a variable conversion price and full-ratchet reset provision.</p>"
        rec = t12.company_record(rows, 5, DAY, lambda _url: toxic_html)
        self.assertEqual({r[0] for r in rec["kl"]}, {"LATE_FILING_NOTICE", "NON_RELIANCE_ON_FINANCIALS"})
        self.assertIn("VARIABLE_CONVERSION", rec["atm"]["tx"][2])
        self.assertIn("RESET_PROVISION", rec["atm"]["tx"][2])


class GlobalUniverseTests(unittest.TestCase):
    def test_identity_roster_maps_all_global_markets_and_excludes_etfs(self):
        id_doc = {
            "symbol_shards": {
                "0": {"rows": [
                    ["000660", "KRX", "KOREA", "Korea", "SK hynix", "SK하이닉스", "COMMON_STOCK", "KRW", 5, ["SK海力士", "ZHWIKI"]],
                    ["2330", "TWSE", "TAIWAN", "Taiwan", "TSMC", "台積電", "COMMON_STOCK", "TWD", 2, ["台積電", "TWSE"]],
                    ["3363", "TPEX", "TAIWAN", "Taiwan", "FOCI", "上詮", "COMMON_STOCK", "TWD", 2, ["上詮", "TPEX"]],
                    ["4062", "TSE", "JAPAN", "Japan", "IBIDEN", None, "COMMON_STOCK", "JPY", 4, None],
                    ["SU", "EURONEXT PARIS", "EUROPE", "France", "SCHNEIDER ELECTRIC", None, "COMMON_STOCK", "EUR", 6, None],
                    ["ASML", "EURONEXT AMSTERDAM", "EUROPE", "Netherlands", "ASML", None, "COMMON_STOCK", "EUR", 6, None],
                    ["SIVE", "NASDAQ STOCKHOLM", "SWEDEN", "Sweden", "Sivers", None, "COMMON_STOCK", "SEK", 3, None],
                    ["AZN", "MAINMARKET", "UK", "UK", "AstraZeneca", None, "COMMON_STOCK", "GBP", 7, None],
                    ["SPY", "NYSE Arca", "US", "US", "SPDR S&P 500 ETF", None, "ETF", "USD", 1, None],
                    ["NVDA", "NASDAQ", "US", "US", "NVIDIA Corp", None, "COMMON_STOCK", "USD", 1, ["輝達", "OFFICIAL"]],
                ]}
            }
        }
        roster, counts = gu.load_global_identity_roster(id_doc)
        self.assertNotIn("SPY", roster)
        self.assertTrue({"000660.KS", "2330.TW", "3363.TWO", "4062.T", "SU.PA", "ASML.AS", "SIVE.ST", "AZN.L", "NVDA"} <= set(roster))
        self.assertEqual(roster["000660.KS"]["name"], "SK海力士")
        self.assertEqual(counts["TW"], 2)
        self.assertEqual(counts["EU"], 2)

    def test_global_serenity_evaluation_fx_gates_and_unrestricted_global_top20_with_sec_reserve(self):
        fx = {"USD": 1.0, "KRW": 0.00075, "JPY": 0.0065, "EUR": 1.08, "TWD": 0.031, "CAD": 0.72, "GBP": 1.27, "HKD": 0.128}
        nonsec = {
            # Eligible KR champion: TTM ~1.1T KRW (~$825M), YoY > +80%, GM expanding, OI & FCF positive, 1% share growth
            "000660.KS": _yahoo_series("KRW", [v * 1400 for v in GROWING_8Q], gp_vals=[v * 1400 * (0.45 if i < 4 else 0.58) for i, v in enumerate(GROWING_8Q)],
                                       oi_vals=[v * 1400 * (0.15 if i < 4 else 0.30) for i, v in enumerate(GROWING_8Q)],
                                       cfo_vals=[v * 1400 * 0.35 for v in GROWING_8Q], fcf_vals=[v * 1400 * 0.20 for v in GROWING_8Q],
                                       shares=(700e6, 705e6)),
            # Eligible JP champion
            "4062.T": _yahoo_series("JPY", [v * 160 for v in GROWING_8Q], gp_vals=[v * 160 * 0.50 for v in GROWING_8Q],
                                    oi_vals=[v * 160 * 0.20 for v in GROWING_8Q], fcf_vals=[v * 160 * 0.12 for v in GROWING_8Q],
                                    shares=(140e6, 140e6)),
            # Eligible DE champion with inventory warning
            "ENR.DE": _yahoo_series("EUR", GROWING_8Q, gp_vals=[v * 0.40 for v in GROWING_8Q],
                                    oi_vals=[v * 0.15 for v in GROWING_8Q], fcf_vals=[v * 0.10 for v in GROWING_8Q],
                                    inv=(100e6, 300e6)),
            # Rejected: KR dilution >= 20%
            "DILUTE.KS": _yahoo_series("KRW", [v * 1400 for v in GROWING_8Q], gp_vals=[v * 1400 * 0.5 for v in GROWING_8Q], shares=(100e6, 125e6)),
            # Rejected: JP negative gross profit
            "NEGGP.T": _yahoo_series("JPY", [v * 160 for v in GROWING_8Q], gp_vals=[-10e9] * 8),
            # Rejected: EU illiquid (< $5M USD median daily volume)
            "THIN.PA": _yahoo_series("EUR", GROWING_8Q, gp_vals=[v * 0.5 for v in GROWING_8Q]),
            # Rejected: missing FX (CHF)
            "NOFX.DE": _yahoo_series("CHF", GROWING_8Q, gp_vals=[v * 0.5 for v in GROWING_8Q]),
            # Waiting: only 4 quarters (no 2Q YoY yet)
            "WAIT4Q.T": _yahoo_series("JPY", [v * 160 for v in GROWING_8Q[-4:]], ends=ENDS_8Q[-4:]),
        }
        bars_map = {
            "000660.KS": _bars(200_000.0, 200_000),      # $150 * 200k = $30M/day
            "4062.T": _bars(6000.0, 500_000),            # $39 * 500k = $19.5M/day
            "ENR.DE": _bars(45.0, 500_000),              # $48.6 * 500k = $24.3M/day
            "DILUTE.KS": _bars(200_000.0, 200_000),
            "NEGGP.T": _bars(6000.0, 500_000),
            "THIN.PA": _bars(10.0, 50_000),              # $10.8 * 50k = $540k < $5M
            "NOFX.DE": _bars(50.0, 500_000),
            "WAIT4Q.T": _bars(6000.0, 500_000),
        }
        inp = SimpleNamespace(
            cfg=CFG, limits=LIMITS, fx_rates=fx, nonsec_symbols=nonsec, nonus_bases_full={}, tw_rows=[],
            global_identity={s: {"name": f"Co {s}", "market": gu.market_code_of(s), "currency": "USD"} for s in nonsec},
            global_identity_counts={"KR": 2, "JP": 3, "DE": 2, "EU": 1},
            static_layers={"000660.KS": ("memory", "記憶體")},
            phases={"000660.KS": "COMMERCIAL_VALIDATION"},
            leads=set(), pending={}, bars=lambda s: bars_map.get(s, []), fallback_names={},
        )
        res = gu.evaluate_global(inp, [DAY])[DAY]
        self.assertTrue(res["000660.KS"]["eligible"] and res["000660.KS"]["ready"])
        self.assertEqual(res["000660.KS"]["serenity_audit"]["thesis_type"], "BOTTLENECK_THESIS")
        self.assertIn("OPERATING_LEVERAGE_CONFIRMED", res["000660.KS"]["flags"])
        self.assertTrue(res["4062.T"]["eligible"] and res["ENR.DE"]["eligible"])
        self.assertIn("INVENTORY_OUTPACING_REVENUE", res["ENR.DE"]["flags"])
        self.assertEqual(res["DILUTE.KS"]["exit_reason"], "DILUTION_BLOCK")
        self.assertEqual(res["NEGGP.T"]["exit_reason"], "GROSS_PROFIT_NONPOSITIVE")
        self.assertEqual(res["THIN.PA"]["exit_reason"], "ILLIQUID")
        self.assertEqual(res["NOFX.DE"]["exit_reason"], "NO_FX_RATE")
        self.assertEqual(res["WAIT4Q.T"]["exit_reason"], "YOY_NOT_CONFIRMED_2Q")
        self.assertFalse(res["WAIT4Q.T"]["ready"])

        # Unrestricted Global Top 20 with 15 non-US leaders + 26 US candidates -> sec_core_reserve keeps >= 24 US SEC names
        mixed = {}
        for i in range(15):
            sym = f"G{i:02d}.KS"
            mixed[sym] = {"symbol": sym, "cik": None, "name": sym, "market": "KR", "currency": "KRW", "sic": None, "sic_group": None,
                          "layer": "memory", "layer_evidence": "VERIFIED_BOTTLENECK_LAYER", "industry": "記憶體", "score": 99.0 - i * 0.2,
                          "basis": "PARTIAL", "eligible": True, "exit_reason": None, "flags": [], "equity_capture": "NONE",
                          "phase": "COMMERCIAL_VALIDATION", "yoy": 1.2, "quarter": "2026-09-30", "ready": True, "wait_reason": None,
                          "why_zh": "韓國（KRW）｜營收年增 +120%（指標值 99.0）", "serenity_audit": gu.build_serenity_audit({"layer_evidence": "VERIFIED_BOTTLENECK_LAYER", "eligible": True}, {}, [], CFG)}
        for i in range(26):
            sym = f"U{i:02d}"
            mixed[sym] = {"symbol": sym, "cik": 100 + i, "name": sym, "market": "US", "currency": "USD", "sic": "3674", "sic_group": "36",
                          "layer": None, "layer_evidence": "SIC_PROXY_CANDIDATE", "industry": "電子", "score": 85.0 - i * 0.5,
                          "basis": "FULL", "eligible": True, "exit_reason": None, "flags": [], "equity_capture": "NONE",
                          "phase": None, "yoy": 0.6, "quarter": "2026-09-30", "ready": True, "wait_reason": None,
                          "why_zh": "營收年增 +60%（SEC r4 指標值 85.0）", "serenity_audit": gu.build_serenity_audit({"eligible": True}, {}, [], CFG)}
        entry = dp.advance(None, "2026-12-01", mixed, 0, CFG)
        entry["names"], entry["last_scores"], entry["last_ranks"] = {s: s for s in entry["order"]}, {}, {}
        doc = dp.pool_doc(entry, mixed, {"days": {"2026-12-01": entry}}, CFG, "2026-12-01", inp=inp)
        self.assertEqual(len(doc["members"]), 30)
        self.assertEqual(len(doc["global_top20"]), 20)
        self.assertEqual(doc["global_coverage"]["markets_in_top20"], {"KR": 15, "US": 5})
        self.assertEqual(len(doc["sec_core_reserve"]), 9)  # 15 US in members + 9 reserve = 24 US floor
        with tempfile.TemporaryDirectory() as td:
            rt = Path(td)
            (rt / "config").mkdir()
            (rt / "data/cache").mkdir(parents=True)
            (rt / "config/bottleneck-layers-v3.json").write_text(json.dumps({"layers": []}), encoding="utf-8")
            (rt / "data/cache/active_pool.json").write_text(json.dumps(doc), encoding="utf-8")
            layers = ap.layers_doc(rt)["layers"]
            all_syms = {c["symbol"] for lay in layers for c in lay["capturers"]}
            self.assertEqual(len(all_syms), 39)
            self.assertEqual(sum(1 for s in all_syms if "." not in s), 24)
            # Sealed gt20 block must pass denylist cleanly and keep exact blob count
            gt20, reason = blocks347.global_top20(rt, datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc))
            self.assertEqual(reason, "OK")
            self.assertEqual(gt20["mkts"], {"KR": 15, "US": 5})
            sealed = vm.build_view_model_lazy(REPORT, report_body=json.dumps(REPORT), option_lazy={}, extras={"gt20": gt20})
            self.assertEqual(sorted(sealed), [vm.VM_COMPANY_KEY, vm.VM_TOP20_KEY])
            self.assertEqual(violations(json.loads(sealed[vm.VM_TOP20_KEY])), [])
            self.assertEqual(violations(doc), [])


class GlobalCollectorAndRankingTests(unittest.TestCase):
    def test_yahoo_merge_series_accumulates_8q_history_across_rolling_windows(self):
        old = _yahoo_series("KRW", GROWING_8Q[:4], ends=ENDS_8Q[:4])
        new = _yahoo_series("KRW", GROWING_8Q[4:], ends=ENDS_8Q[4:])
        merged = yts.merge_series(old, new)
        self.assertEqual([r["asOfDate"] for r in merged["quarterlyTotalRevenue"]], ENDS_8Q)

    def test_tw_raw_feed_caching_and_nonsec_batch_rotation(self):
        with tempfile.TemporaryDirectory() as td:
            rt = Path(td)
            (rt / "data/cache").mkdir(parents=True)
            (rt / "config").mkdir(parents=True)
            (rt / "config/bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"id": "m", "name_zh": "m", "capturers": [{"symbol": "000660.KS"}]}]}), encoding="utf-8")
            (rt / "data/cache/identity_shards_latest.json").write_text(json.dumps({
                "symbol_shards": {"0": {"rows": [
                    ["4062", "TSE", "JAPAN", "Japan", "IBIDEN", None, "COMMON_STOCK", "JPY", 4, None],
                    ["6501", "TSE", "JAPAN", "Japan", "HITACHI", None, "COMMON_STOCK", "JPY", 4, None],
                    ["005930", "KRX", "KOREA", "Korea", "SAMSUNG", None, "COMMON_STOCK", "KRW", 5, None],
                ]}}
            }), encoding="utf-8")
            tw_raw = json.dumps([{"公司代號": "3661", "公司名稱": "世芯-KY", "資料年月": "11510", "出表日期": "1151110",
                                  "營業收入-當月營收": "6000000", "營業收入-去年同月增減(%)": "55.0",
                                  "累計營業收入-當月累計營收": "45000000", "累計營業收入-前期比較增減(%)": "48.0"}]).encode("utf-8")
            collect._cache_tw_raw_feed(rt, "TWSE", tw_raw)
            self.assertTrue((rt / "data/cache/tw_monthly_feeds/twse.json").is_file())
            batch1, cur1, total = gu.select_nonsec_batch(rt, cursor=0, batch_size=2, cfg=CFG)
            self.assertEqual(total, 3)
            self.assertIn("000660.KS", batch1)
            self.assertIn("3661.TW", batch1)
            self.assertGreaterEqual(len(batch1), 4)
            batch2, cur2, _ = gu.select_nonsec_batch(rt, cursor=cur1, batch_size=2, cfg=CFG)
            self.assertNotEqual(cur1, cur2)
            self.assertTrue({"005930.KS", "4062.T", "6501.T"} <= set(batch1) | set(batch2))

    def test_phase_information_gap_tie_break_and_zero_price_momentum_dependence(self):
        base = {"score": 80.0, "equity_capture": "NONE", "flags": [], "basis": "FULL", "layer_evidence": "VERIFIED_BOTTLENECK_LAYER", "yoy": 0.5}
        cands = [
            {**base, "symbol": "Z_CONS", "phase": "CONSENSUS", "ret_1y": 5.0},
            {**base, "symbol": "Y_NONE", "phase": None, "ret_1y": 4.0},
            {**base, "symbol": "X_DISC", "phase": "DISCOVERY", "ret_1y": 3.0},
            {**base, "symbol": "W_INST", "phase": "INSTITUTIONAL_VALIDATION", "ret_1y": 2.0},
            {**base, "symbol": "V_EARLY", "phase": "EARLY_VALIDATION", "ret_1y": 1.0},
            {**base, "symbol": "U_COMM", "phase": "COMMERCIAL_VALIDATION", "ret_1y": -0.5},
        ]
        ordered = [c["symbol"] for c in sorted(cands, key=lambda c: dp.rank_key(c, CFG))]
        self.assertEqual(ordered, ["U_COMM", "V_EARLY", "W_INST", "X_DISC", "Y_NONE", "Z_CONS"])

    def test_end_to_end_global_pool_refresh_and_cli_global_top20(self):
        import io
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as td:
            rt = Path(td) / "V213Runtime"
            (rt / "config").mkdir(parents=True)
            (rt / "data/cache/prices").mkdir(parents=True)
            (rt / "data/cache/nonsec_fundamentals").mkdir(parents=True)
            (rt / "data/cache/universe_prices/bars").mkdir(parents=True)
            (rt / "data/cache/sec_universe").mkdir(parents=True)
            (rt / "config/bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"id": "memory", "name_zh": "記憶體", "capturers": [{"symbol": "000660.KS"}]}]}), encoding="utf-8")
            (rt / "data/cache/sec_universe/latest.json").write_text(json.dumps({"payload": {"records": {}}}), encoding="utf-8")
            (rt / "data/cache/prices/latest.json").write_text(json.dumps({"fx": {"rates": {"USD": {"usd_per_unit": 1.0}, "KRW": {"usd_per_unit": 0.00075}, "TWD": {"usd_per_unit": 0.031}}}}), encoding="utf-8")
            kr_series = _yahoo_series("KRW", [v * 1400 for v in GROWING_8Q], gp_vals=[v * 1400 * 0.55 for v in GROWING_8Q],
                                      oi_vals=[v * 1400 * 0.25 for v in GROWING_8Q], fcf_vals=[v * 1400 * 0.15 for v in GROWING_8Q], shares=(700e6, 705e6))
            (rt / "data/cache/nonsec_fundamentals/latest.json").write_text(json.dumps({"payload": {"symbols": {"000660.KS": kr_series}, "tw": {}}}), encoding="utf-8")
            (rt / "data/cache/identity_shards_latest.json").write_text(json.dumps({"symbol_shards": {"0": {"rows": [
                ["000660", "KRX", "KOREA", "Korea", "SK hynix", "SK하이닉스", "COMMON_STOCK", "KRW", 5, ["SK海力士", "ZHWIKI"]],
            ]}}}), encoding="utf-8")
            (rt / "data/cache/universe_prices/bars/NVDA.json").write_text(json.dumps(_bars(150.0, 1_000_000)), encoding="utf-8")
            (rt / "data/cache/universe_prices/bars/000660.KS.json").write_text(json.dumps(_bars(200_000.0, 200_000)), encoding="utf-8")
            # Seal day + refresh_numbers updates global member without losing global_top20
            inp = dp.Inputs(rt)
            doc = dp.run_days(inp, ["2026-11-30"], rt)[0]
            self.assertEqual([m["symbol"] for m in doc["members"]], ["000660.KS"])
            self.assertEqual([m["symbol"] for m in doc["global_top20"]], ["000660.KS"])
            refreshed = dp.refresh_numbers(inp, "2026-11-30", rt)
            self.assertEqual(refreshed["numbers_asof"], "2026-11-30")
            self.assertEqual(refreshed["global_top20"][0]["symbol"], "000660.KS")
            # On-demand CLI global-top20
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = dp.main(["global-top20", "--root", str(rt), "--day", "2026-11-30"])
            self.assertEqual(rc, 0)
            out = json.loads(buf.getvalue())
            self.assertEqual(out["schema"], "global-top20-serenity-v1")
            self.assertEqual(out["global_top20"][0]["symbol"], "000660.KS")
            self.assertEqual(out["global_coverage"]["markets_in_top20"], {"KR": 1})

    def test_collect_nonsec_fundamentals_merges_history_and_caches_tw_raw_feeds(self):
        import shutil
        with tempfile.TemporaryDirectory() as td:
            rt = Path(td) / "V213Runtime"
            (rt / "config").mkdir(parents=True)
            (rt / "data/cache").mkdir(parents=True)
            for fname in ("public-data-provider-rights-v1.json", "dynamic-pool-v1.json", "option-adr-map-v1.json"):
                shutil.copy(ROOT / "config" / fname, rt / "config" / fname)
            (rt / "config/bottleneck-layers-v3.json").write_text(json.dumps({"layers": [{"id": "m", "name_zh": "m", "capturers": [{"symbol": "000660.KS"}]}]}), encoding="utf-8")
            (rt / "data/cache/identity_shards_latest.json").write_text(json.dumps({"symbol_shards": {"0": {"rows": []}}}), encoding="utf-8")
            tw_raw = json.dumps([{"公司代號": "3661", "公司名稱": "世芯-KY", "資料年月": "11510", "出表日期": "1151110",
                                  "營業收入-當月營收": "6000000", "營業收入-上月營收": "5500000", "營業收入-去年當月營收": "4000000",
                                  "營業收入-去年同月增減(%)": "50.0", "累計營業收入-當月累計營收": "45000000",
                                  "累計營業收入-去年累計營收": "30000000", "累計營業收入-前期比較增減(%)": "50.0"}]).encode("utf-8")
            ts_call = {"n": 0}

            def fake_fetch(url: str) -> bytes:
                if "twse" in url or "tpex" in url:
                    return tw_raw
                ts_call["n"] += 1
                chunk = ENDS_8Q[:4] if ts_call["n"] == 1 else ENDS_8Q[4:]
                vals = GROWING_8Q[:4] if ts_call["n"] == 1 else GROWING_8Q[4:]
                return json.dumps({"timeseries": {"result": [{"quarterlyTotalRevenue": [
                    {"asOfDate": d, "currencyCode": "KRW", "reportedValue": {"raw": v}} for d, v in zip(chunk, vals)
                ]}]}}).encode("utf-8")

            t0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
            res1 = collect.collect_nonsec_fundamentals(rt, t0, fetch=fake_fetch, sleep_fn=lambda _: None, force=True)
            self.assertEqual(res1["status"], "OK")
            self.assertTrue((rt / "data/cache/tw_monthly_feeds/twse.json").is_file())
            self.assertTrue((rt / "data/cache/tw_monthly_feeds/tpex.json").is_file())
            # Second run with newer 4 quarters must accumulate to 8 quarters instead of overwriting!
            res2 = collect.collect_nonsec_fundamentals(rt, t0 + timedelta(days=2), fetch=fake_fetch, sleep_fn=lambda _: None, force=True)
            self.assertEqual(res2["status"], "OK")
            cached = collect.load_fresh_cache(rt, "nonsec_fundamentals", t0 + timedelta(days=2))["payload"]
            dates = [r["asOfDate"] for r in cached["symbols"]["000660.KS"]["quarterlyTotalRevenue"]]
            self.assertEqual(dates, ENDS_8Q)

    def test_edge_cases_empty_nan_corrupted_inputs_never_crash(self):
        with tempfile.TemporaryDirectory() as td:
            tw_dir = Path(td)
            (tw_dir / "twse.json").write_text(json.dumps([
                {"公司代號": "9999", "公司名稱": "BadNaN", "資料年月": "11510", "營業收入-去年同月增減(%)": "NaN", "累計營業收入-前期比較增減(%)": "Inf", "累計營業收入-當月累計營收": "10000000"},
                {"公司代號": "2330", "公司名稱": "台積電", "資料年月": "11510", "營業收入-去年同月增減(%)": "35.5", "累計營業收入-前期比較增減(%)": "32.0", "累計營業收入-當月累計營收": "90000000"},
            ]), encoding="utf-8")
            rows = dp.Inputs._tw_rows(tw_dir)
            self.assertEqual([r["symbol"] for r in rows], ["2330.TW"])
        # Empty candidate map -> advance & pool_doc stay valid with 0 members
        entry = dp.advance(None, "2026-12-01", {}, 0, CFG)
        entry["names"], entry["last_scores"], entry["last_ranks"] = {}, {}, {}
        doc = dp.pool_doc(entry, {}, {"days": {"2026-12-01": entry}}, CFG, "2026-12-01")
        self.assertEqual((doc["members"], doc["global_top20"], doc["sec_core_reserve"]), ([], [], []))
        # Corrupted k8 dates & instant dates never crash pool_quality
        base = _sec_facts(gp=[v * 0.5 for v in GROWING_8Q])
        base["facts"]["us-gaap"]["InventoryNet"] = {"units": {"USD": [{"end": "bad-date", "filed": "2026-10-30", "val": 100.0}, {"end": "2026-09-30", "filed": "2026-10-30", "val": 200.0}]}}
        reason, _ = pq.check(base, t11.facts_metrics(base, 1001, DAY), [["bad", "1.03", "p"]], DAY, CFG)
        self.assertIsNone(reason)
        # Missing/stale/future active_pool -> blocks347.global_top20 fails soft with named reason
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(blocks347.global_top20(Path(td), datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc)), (None, "POOL_MISSING"))
            p = Path(td) / "stale.json"
            p.write_text(json.dumps({"asof": "2026-01-01", "global_top20": [{"symbol": "MU"}]}), encoding="utf-8")
            self.assertEqual(blocks347.global_top20(Path(td), datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc), path=p), (None, "POOL_STALE"))
            fut = Path(td) / "future.json"
            fut.write_text(json.dumps({"asof": "2026-12-02", "global_top20": [{"symbol": "MU"}]}), encoding="utf-8")
            self.assertEqual(blocks347.global_top20(Path(td), datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc), path=fut), (None, "POOL_STALE"))

    def test_gemini_audit_fixes_prefilter_fx_pence_merge_pit_and_concurrency(self):
        # B-01: >300 digit-prefixed tickers must NOT truncate high-growth A-Z EU tickers or pinned active members
        fx = {"USD": 1.0, "KRW": 0.00075, "GBP": 1.27, "HKD": 0.128, "CNY": 0.138, "TWD": 0.031, "EUR": 1.08}
        flat_vals = [100e6] * 8
        high_vals = [100e6, 110e6, 120e6, 130e6, 200e6, 220e6, 250e6, 300e6]
        nonsec = {f"{i:06d}.KS": _yahoo_series("KRW", [v * 1400 for v in flat_vals], gp_vals=[v * 700 for v in flat_vals]) for i in range(320)}
        nonsec["ASML.AS"] = _yahoo_series("USD", high_vals, gp_vals=[v * 0.55 for v in high_vals])
        nonsec["ZZZ.HK"] = _yahoo_series("CNY", high_vals, gp_vals=[v * 0.50 for v in high_vals])  # B-02 dual-ccy: CNY report, HKD quote
        nonsec["LSE.L"] = _yahoo_series("GBP", high_vals, gp_vals=[v * 0.50 for v in high_vals])   # B-02 LSE: GBP report, GBp pence quote (0.01 GBP)
        bars_map = {
            "ASML.AS": _bars(800.0, 100_000),
            "ZZZ.HK": _bars(400.0, 200_000),       # 400 HKD * 0.128 * 200k = $10.24M/day
            "LSE.L": _bars(5000.0, 1_000),         # 5000 GBp = £50 = $63.5 * 1k = $63.5k/day (< $5M -> ILLIQUID; unfixed GBP*1 would falsely inflate 100x to $6.35M!)
        }
        inp = SimpleNamespace(
            cfg=CFG, limits=LIMITS, fx_rates=fx, price_currencies={"LSE.L": "GBp"},
            nonsec_symbols=nonsec,
            # Mismatched currency T04a basis must NOT pollute Yahoo USD revenue series
            nonus_bases_full={"ASML.AS": {"currency": "JPY", "revenue_quarters": [{"end": "2026-09-30", "revenue": 9e12}]}},
            tw_rows=[],
            global_identity={"ZZZ.HK": {"name": "Dual HK", "market": "HK", "currency": "HKD"}, "LSE.L": {"name": "London", "market": "UK", "currency": "GBX"}},
            static_layers={}, phases={}, leads=set(), pending={}, bars=lambda s: bars_map.get(s, _bars(100.0, 500_000)), fallback_names={},
        )
        res = gu.evaluate_global(inp, [DAY], pinned_symbols=["000319.KS"])[DAY]
        self.assertIn("ASML.AS", res)
        self.assertTrue(res["ASML.AS"]["eligible"])
        self.assertIn("000319.KS", res)
        self.assertEqual(res["ZZZ.HK"]["currency"], "CNY")
        self.assertEqual(res["ZZZ.HK"]["quote_currency"], "HKD")
        self.assertAlmostEqual(res["ZZZ.HK"]["liquidity"]["px_usd"], 51.2, places=2)
        self.assertEqual(res["LSE.L"]["exit_reason"], "ILLIQUID")
        self.assertAlmostEqual(res["LSE.L"]["liquidity"]["px_usd"], 63.5, places=2)
        # Disjoint nonus_basis currency did not overwrite ASML.AS 2026-09-30 USD value
        self.assertAlmostEqual(res["ASML.AS"]["yoy"], 300e6 / 130e6 - 1.0, places=9)

        # M-01: incomplete 2Q Yahoo record must NOT overwrite qualified TW monthly candidate; complete FAILING Yahoo DOES gate it
        tw_map = {"2383.TW": {"symbol": "2383.TW", "eligible": True, "score": 82.0}, "9999.TW": {"symbol": "9999.TW", "eligible": True, "score": 80.0}}
        gl_map = {
            "2383.TW": {"symbol": "2383.TW", "basis": "NO_REVENUE_BASIS", "exit_reason": "INSUFFICIENT_QUARTER_HISTORY", "eligible": False, "score": 0.0},
            "9999.TW": {"symbol": "9999.TW", "basis": "FULL", "exit_reason": "GROSS_PROFIT_NONPOSITIVE", "eligible": False, "score": 60.0},
        }
        merged = dp._merge_day_candidates({}, gl_map, tw_map)
        self.assertTrue(merged["2383.TW"]["eligible"])
        self.assertFalse(merged["9999.TW"]["eligible"])

        # M-02: evaluate_tw excludes future ROC ym; t12 preserves older toxic 424B5 when newer plain 424B5 exists; killers_meta keeps multiple dates
        tw_fut = SimpleNamespace(
            cfg=CFG,
            tw_rows=[
                {"symbol": "2330.TW", "name": "TSMC", "sector": "Semi", "ym": "11510", "yoy": 40.0, "ytd_yoy": 35.0, "ytd_twd": 1e10},
                {"symbol": "2317.TW", "name": "Future", "sector": "Elec", "ym": "11512", "yoy": 50.0, "ytd_yoy": 45.0, "ytd_twd": 1e10},
            ],
            nonus_bases=set(),
        )
        self.assertEqual(list(dp.evaluate_tw(tw_fut, date(2026, 12, 1)).keys()), ["2330.TW"])

        sub_rows = {
            "form": ["424B5", "424B5", "8-K", "8-K"],
            "filingDate": ["2026-11-15", "2026-09-01", "2026-11-10", "2026-10-01"],
            "accessionNumber": ["0000000001-26-000004", "0000000001-26-000003", "0000000001-26-000002", "0000000001-26-000001"],
            "primaryDocument": ["plain.htm", "toxic.htm", "k2.htm", "k1.htm"],
            "items": ["", "", "4.02", "4.02"],
        }
        docs = {
            f"{t12.EDGAR}5/000000000126000004/plain.htm": b"<p>Ordinary underwritten offering of common stock.</p>",
            f"{t12.EDGAR}5/000000000126000003/toxic.htm": b"<p>Registered direct offering with a variable conversion price and full-ratchet reset provision.</p>",
        }
        sp = t12.shelf_and_prospectus(sub_rows, 5, DAY, lambda u: docs[u])
        self.assertIn("tx", sp)
        self.assertEqual(sp["tx"][0], "2026-09-01")
        km = t12.killers_meta(sub_rows, 5, DAY)
        self.assertEqual(len(km), 2)

        # M-04: liquidity guards float('inf'), _atm_details treats q[2]==0 as 0.0% instead of None, pq checks gp_ttm * fx_rate
        self.assertEqual(dp.liquidity(_bars(10.0, 1_000_000), DAY, CFG, fx_rate=float("inf"))["px"], None)
        zero_q_inp = SimpleNamespace(filings={"ZATM": {"atm": {"q": ["2026-11-05", None, 0.0, "tag", None]}}})
        zd = dp._atm_details(zero_q_inp, "ZATM", _sec_facts(shares=(100_000_000, 100_000_000)), 10.0, DAY)
        self.assertEqual(zd["q_sales_pct"], 0.0)


if __name__ == "__main__":
    unittest.main()
