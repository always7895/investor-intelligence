from __future__ import annotations
import sys, unittest
from datetime import date
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import industry_rotation as ir, thesis_phase as tp, validated_rule_engine as vre  # noqa: E402
URL = "https://example.gov/synthetic"
def sig(kind, as_of, family, direction=None, value=None, lens=None, sid=None):
    row = {"kind": kind, "as_of": as_of, "evidence_family": family, "source_url": URL, "signal_id": sid or f"{kind}-{as_of}-{family}"}
    if direction: row["direction"] = direction
    if value is not None: row["value"] = value
    if lens: row["lens"] = lens
    return row
STORY = [sig("LEAD_TIME", "2025-01-10", "gov_regulator", "UP", 30), sig("PRICE", "2025-03-01", "utility_buyer", "UP", 12), sig("COMPANY_PRICING", "2025-05-01", "issuer", "UP", 8), sig("LEAD_TIME", "2025-05-10", "gov_regulator", "UP", 33), sig("PRICE", "2025-07-01", "utility_buyer", "UP", 9), sig("COVERAGE_INITIATIONS", "2025-08-01", "sell_side", value=4), sig("COMPANY_MARGIN", "2025-08-15", "issuer", "UP", 3), sig("LEAD_TIME", "2025-09-01", "gov_regulator", "UP", 34), sig("VALUATION_PERCENTILE", "2025-10-01", "market", value=85), sig("COVERAGE_INITIATIONS", "2025-10-10", "sell_side", value=5), sig("CAPACITY_ADDITION", "2026-01-01", "issuer_peer", value=1), sig("LEAD_TIME", "2026-02-01", "gov_regulator", "DOWN", 20)]
class PhaseTests(unittest.TestCase):
    def setUp(self): self.policy = tp.load_policy()
    phase = lambda self, when, signals=STORY, **kw: tp.assess_phase(signals, when, policy=self.policy, **kw)
    def test_phase_moves_with_time_as_evidence_arrives(self):
        for when, ph in (("2025-01-20", "DISCOVERY"), ("2025-03-05", "EARLY_VALIDATION"), ("2025-05-15", "COMMERCIAL_VALIDATION"), ("2025-08-05", "INSTITUTIONAL_VALIDATION"), ("2025-10-03", "CONSENSUS"), ("2026-02-05", "RELIEVING")): self.assertEqual(self.phase(when)["phase"], ph, when)
    def test_market_signals_expire_fast_and_the_view_reverts(self): res = self.phase("2025-10-20"); self.assertEqual(res["phase"], "INSTITUTIONAL_VALIDATION"); self.assertIn("VALUATION_PERCENTILE-2025-10-01-market", res["expired_signal_ids"])
    def test_stale_constraint_evidence_downgrades_without_refresh(self): stale = STORY[:3]; self.assertEqual((self.phase("2025-05-15", stale)["phase"], self.phase("2025-06-01", stale)["phase"]), ("COMMERCIAL_VALIDATION", "DISCOVERY"))
    def test_relief_maps_to_engine_flags(self): res = self.phase("2026-02-05"); self.assertEqual((res["engine_lifecycle"], res["shortage_relieved"], res["relief_families"]), ("CONSENSUS", True, ["gov_regulator", "issuer_peer"]))
    def test_context_lens_is_recorded_but_never_counted(self): res = self.phase("2025-01-20", [sig("LEAD_TIME", "2025-01-10", "gov_regulator", "UP"), sig("BUYER_CAPEX", "2025-01-12", "aschenbrenner_13f", "UP", lens="ASCHENBRENNER_CONTEXT")]); self.assertEqual((res["phase"], res["context_only_signal_ids"]), ("DISCOVERY", ["BUYER_CAPEX-2025-01-12-aschenbrenner_13f"]))
    def test_dilution_breaks_or_flags_equity_capture(self): base = STORY[:3]; ov = self.phase("2025-05-15", base + [sig("DILUTION", "2025-05-12", "issuer", value=8)]); self.assertEqual((self.phase("2025-05-15", base + [sig("DILUTION", "2025-05-12", "issuer", value=25)])["phase"], ov["phase"], ov["dilution_overhang"]), ("BROKEN", "COMMERCIAL_VALIDATION", True))
    def test_ramp_evidence_reaches_commercial_validation_before_margins(self): self.assertEqual((self.phase("2025-03-15", STORY[:2] + [sig("RAMP_EVIDENCE", "2025-03-10", "customer_disclosure")])["phase"], self.phase("2025-03-15", STORY[:2] + [sig("RAMP_EVIDENCE", "2025-03-10", "customer_disclosure", "DOWN")])["phase"]), ("COMMERCIAL_VALIDATION", "EARLY_VALIDATION"))
    def test_active_atm_blocks_entry_until_finished(self): base = STORY[:3]; blk = self.phase("2025-05-15", base + [sig("ATM_CAPACITY", "2025-05-05", "issuer", value=55)]); fin = base + [sig("ATM_CAPACITY", "2025-05-05", "issuer", value=55), sig("ATM_CAPACITY", "2025-05-12", "issuer", value=0, sid="atm-done")]; self.assertEqual((blk["phase"], self.phase("2025-05-15", fin)["phase"]), ("BROKEN", "COMMERCIAL_VALIDATION")); self.assertIn("ATM_CAPACITY", blk["reasons"][0]); self.assertTrue(self.phase("2025-05-15", base + [sig("ATM_CAPACITY", "2025-05-05", "issuer", value=12)])["dilution_overhang"])
    def test_industry_scope_ignores_company_capture_and_consensus(self): self.assertEqual(self.phase("2025-10-03", scope="industry")["phase"], "EARLY_VALIDATION")
    def test_next_review_is_the_earliest_supporting_expiry_or_catalyst(self): ann, unann = {**sig("CATALYST", "2025-04-15", "issuer"), "announced_at": "2025-02-20"}, sig("CATALYST", "2025-04-15", "issuer"); self.assertEqual((self.phase("2025-03-05")["next_review_at"], self.phase("2025-03-05", STORY + [ann])["next_review_at"], self.phase("2025-03-05", STORY + [unann])["next_review_at"]), ("2025-05-25", "2025-04-15", "2025-05-25"))
    def test_timeline_marks_transitions(self): self.assertEqual([(r["phase"], r["changed"]) for r in tp.phase_timeline(STORY, ["2025-01-20", "2025-02-01", "2025-03-05"], policy=self.policy)], [("DISCOVERY", True), ("DISCOVERY", False), ("EARLY_VALIDATION", True)])
    def test_screen_prefers_information_gap_and_puts_broken_last(self): early = [sig("LEAD_TIME", "2025-09-20", "gov_regulator", "UP"), sig("PRICE", "2025-09-25", "utility_buyer", "UP"), sig("COMPANY_PRICING", "2025-09-28", "issuer", "UP")]; order = [r["subject"] for r in tp.screen({"LATE": STORY[:9], "EARLY": early, "DEAD": early + [sig("THESIS_KILLER", "2025-09-30", "issuer")], "STALE": STORY[:3]}, "2025-10-03", policy=self.policy)]; self.assertEqual((order[-1], order[:3]), ("DEAD", ["EARLY", "LATE", "STALE"]))
    def test_invalid_signals_fail_closed(self):
        for bad in ({**STORY[0], "source_url": "http://insecure.example"}, {**STORY[0], "kind": "RUMOR"}, {**STORY[0], "value": True}, {**STORY[0], "as_of": "yesterday"}, {**STORY[0], "evidence_family": "Bad Family"}, {**STORY[0], "direction": "SIDEWAYS"}):
            with self.assertRaises(tp.ThesisPhaseError): tp.assess_phase([bad], "2025-02-01", policy=self.policy)
        with self.assertRaises(tp.ThesisPhaseError): tp.assess_phase(STORY, "2025-02-01", policy=self.policy, scope="sector")
        with self.assertRaises(tp.ThesisPhaseError): tp.assess_phase(STORY, "2025-02-01", policy=self.policy, prior_phase="SIDEWAYS")
    def test_early_erosion_warns_without_vetoing_and_stays_separate_from_acute_breaks(self):
        warn = STORY[:3] + [sig("COMPANY_MARGIN", "2025-05-10", "issuer", "DOWN", -2), sig("INVENTORY_BUILD", "2025-05-12", "issuer", value=15)]; ok, dead = self.phase("2025-05-15", warn), self.phase("2025-05-15", warn + [sig("THESIS_KILLER", "2025-05-14", "issuer")])
        self.assertEqual((ok["phase"], ok["early_erosion_flags"], ok["acute_vetoes"], dead["phase"], dead["acute_vetoes"], dead["early_erosion_flags"]), ("COMMERCIAL_VALIDATION", ["INVENTORY_BUILD", "MARGIN_CONTRACTION"], [], "BROKEN", ["THESIS_KILLER"], ["INVENTORY_BUILD", "MARGIN_CONTRACTION"]))
        rpo = STORY[:3] + [sig("BACKLOG", "2025-02-01", "sec_issuer", "UP", 40), sig("BACKLOG", "2025-05-01", "sec_issuer", "UP", 18)]; self.assertEqual((self.phase("2025-05-15", rpo)["early_erosion_flags"], self.phase("2025-05-15", rpo[:-1])["early_erosion_flags"]), (["BACKLOG_SLOWING"], []))
    def test_hysteresis_holds_borderline_jitter_but_never_delays_an_acute_veto(self):
        val, dil = (lambda v, extra=(): STORY[:3] + [sig("VALUATION_PERCENTILE", "2025-05-14", "market", value=v), *extra]), (lambda v: (sig("DILUTION", "2025-05-12", "issuer", value=v),)); got = lambda v, prior, extra=(), **kw: ((r := self.phase("2025-05-15", val(v, extra), prior_phase=prior, **kw))["phase"], r["transition_reason"])
        self.assertEqual([got(81, None), got(81, "CONSENSUS"), got(79, "CONSENSUS"), got(81, "INSTITUTIONAL_VALIDATION"), got(85, "INSTITUTIONAL_VALIDATION"), got(70, "CONSENSUS")], [("CONSENSUS", None), ("CONSENSUS", "UNCHANGED"), ("CONSENSUS", "HYSTERESIS_HOLD"), ("INSTITUTIONAL_VALIDATION", "HYSTERESIS_HOLD"), ("CONSENSUS", "ADVANCE"), ("INSTITUTIONAL_VALIDATION", "REGRESS")])
        self.assertEqual([got(50, "COMMERCIAL_VALIDATION", dil(20.5)), got(50, "BROKEN", dil(19.5)), got(50, "BROKEN", dil(12)), got(50, "BROKEN", dil(19.5), scope="industry")], [("BROKEN", "ACUTE_VETO"), ("BROKEN", "HYSTERESIS_HOLD"), ("COMMERCIAL_VALIDATION", "VETO_CLEARED"), ("EARLY_VALIDATION", "VETO_CLEARED")])
        jit, days = STORY[:3] + [sig("VALUATION_PERCENTILE", f"2025-05-{d}", "market", value=v) for d, v in (("10", 81), ("11", 79), ("12", 81), ("13", 79))], ["2025-05-10", "2025-05-11", "2025-05-12", "2025-05-13"]; line = tp.phase_timeline(jit, days, policy=self.policy); self.assertEqual(([(r["phase"], r["changed"]) for r in line], line), ([("CONSENSUS", True)] + [("CONSENSUS", False)] * 3, tp.phase_timeline(jit[::-1], days, policy=self.policy)))
def cluster(target, gm=None, cfg=None):  # 4 flat 8-issuer background SICs fix the universe median/MAD; target = (rev_now, rev_prior, prev_quarter_yoy) rows for SIC 3827; gm = per-issuer gross-margin change
    fr, sic_map = {k: {} for k in ("revenue_now", "revenue_prior", "revenue_prev_now", "revenue_prev_prior", "gross_profit_now", "gross_profit_prior")}, {}
    for cik, (sic, rn, rp, q1) in enumerate([(s, 1e8, 1e8, 0.0) for s in ("3999", "3499", "3489", "3479") for _ in range(8)] + [("3827", *t) for t in target], 1001):
        sic_map.setdefault(sic, []).append(cik); fr["revenue_now"][cik], fr["revenue_prior"][cik], fr["revenue_prev_now"][cik], fr["revenue_prev_prior"][cik] = {"val": rn, "end": "2026-09-30", "name": f"C{cik}"}, {"val": rp}, {"val": 1e8 * (1 + q1)}, {"val": 1e8}
        if gm and sic == "3827" and (g := gm[len(sic_map[sic]) - 1]) is not None: fr["gross_profit_now"][cik], fr["gross_profit_prior"][cik] = {"val": rn * (0.35 + g)}, {"val": rp * 0.35}
    return [r for r in ir.discover_emerging_clusters(fr, sic_map, config=cfg, today=date(2026, 12, 3)) if r["sic"] == ["3827"]]
class ClusterPricingPowerTests(unittest.TestCase):
    BROAD = [(1.5e8, 1e8, 0.3)] * 8
    def test_gross_margin_breadth_rejects_pass_through_inflation_and_keeps_minimal_fixtures(self):
        base, up = cluster(self.BROAD), cluster(self.BROAD, [0.05] * 8); self.assertEqual((len(base), base[0]["gm_change_breadth"], up[0]["gm_change_breadth"], up[0]["gm_change_pp"]), (1, None, 1.0, 5.0))
        for gm in ([-0.05] * 8, [0.005] * 4 + [-0.08] * 4): self.assertEqual(cluster(self.BROAD, gm), [], gm)  # broad compression; half up by a hair but net compression
        self.assertEqual(len(cluster(self.BROAD, [-0.05] * 5 + [None] * 3)), 1)  # fewer than 6 GM reporters: cannot judge, stay backward compatible
    def test_top1_share_is_capped_at_half_and_strength_uses_the_robust_yoy(self):
        cfg = ir.load_config(); loose = {**cfg, "emerging_discovery": {**cfg["emerging_discovery"], "max_top1_share": 0.9}}; self.assertEqual(cluster([(1.3e8, 1e8, 0.1)] * 7 + [(4e8, 1e8, 0.1)], cfg=loose), [])
        two_giants = cluster([(1.6e9, 1e9, 0.1)] * 2 + [(1.2e8, 1e8, 0.1)] * 6)[0]; self.assertEqual((two_giants["revenue"]["yoy_pct"], two_giants["winsorized_yoy_pct"], two_giants["strength"]), (50.77, 30.0, 15))
class RuleProvenanceTests(unittest.TestCase):
    CUT, SEC = date(2026, 11, 26), "https://data.sec.gov/api/xbrl/companyfacts/CIK0001045810.json"
    fund = lambda self, **kw: {"source": "SEC EDGAR XBRL companyfacts", "source_url": self.SEC, "filed": "2026-08-27", "quarter_end": "2026-07-27", "revenue_yoy": 0.5, **kw}; status = lambda self, rid, fund=None, market=None: next(r["status"] for r in vre.evaluate(fund, market, cutoff=self.CUT)["rules"] if r["rule_id"] == rid)
    def test_hostile_or_malformed_source_urls_fail_closed_without_crashing(self):
        self.assertEqual((vre._source_url(self.SEC, "fundamentals"), self.status("R01_REV_GROWTH_20", self.fund())), (self.SEC, "PASS"))
        for bad in ("https://data.sec.gov:99999/x", "https://data.sec.gov:abc/x", "https://data.sec.gov/x\n", "https://data.sec.gov/a\tb", "https://data.sec.gov\\@evil.example/", "https://data.sec.gov/a b", "http://data.sec.gov/x", "https://data.sec.gov.evil.example/x"):
            with self.subTest(url=bad): self.assertIsNone(vre._source_url(bad, "fundamentals")); self.assertEqual(self.status("R01_REV_GROWTH_20", self.fund(source_url=bad)), "UNKNOWN")
    def test_official_non_sec_pit_sources_stay_unknown_under_the_research_only_ruleset(self):
        for label, url in (("EDINET", "https://api.edinet-fsa.go.jp/api/v2/documents/S100TEST"), ("OpenDART", "https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json"), ("TWSE MOPS", "https://mops.twse.com.tw/mops/web/t164sb03"), ("HKEXnews", "https://www1.hkexnews.hk/listedco/listconews/sehk/2026/0828/x.pdf"), ("SEC EDGAR XBRL companyfacts", "https://mops.twse.com.tw/x")):
            with self.subTest(source=label): res = vre.evaluate(self.fund(source=label, source_url=url), None, cutoff=self.CUT); self.assertEqual((res["state"], res["ruleset"], res["rules_kept"], {r["status"] for r in res["rules"]}), ("UNVERIFIED", "r3-research-only-v1", 0, {"UNKNOWN"}))
        self.assertEqual([r["label_zh"] for r in vre.display_projection(res)["rules"]], [label for _, label, *_ in vre.RULES])
    def test_pit_dates_and_return_windows_must_be_ordered(self):
        for kw in ({"filed": "2026-07-01"}, {"filed": "2026-11-27"}): self.assertEqual(self.status("R01_REV_GROWTH_20", self.fund(**kw)), "UNKNOWN", kw)  # filed before period end; filed after cutoff
        row = lambda r, start: {"source": "Yahoo Finance chart (unofficial)", "source_url": "https://query1.finance.yahoo.com/v8/finance/chart/X", "asof": "2026-11-26", "ret_6m": r, "ret_6m_start": start}; self.assertEqual([self.status("R06_REL_MOMENTUM_6M", market={**row(0.3, s), "benchmarks": {"QQQ": row(0.1, s), "SOXX": row(0.1, s)}}) for s in ("2026-05-28", "2026-12-01", "2026-11-20", "2025-11-26")], ["PASS", "UNKNOWN", "UNKNOWN", "UNKNOWN"])
if __name__ == "__main__": unittest.main()
