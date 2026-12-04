"""v4.0 valuation and dossier: order growth bridge, FX multiples, reverse DCF, loopback-only LLM, citation verifier, rule-based fallback, workbench output."""
from __future__ import annotations

import io, json, sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import capital_capture as cc, workbench_dossier as wd, workbench_valuation as wv  # noqa: E402

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("signals,growth,band,confirmed", [
    ([{"tier": 1, "growth_pct": 30}, {"tier": 2, "growth_pct": 50}, {"tier": 3, "growth_pct": 100}], 44.118, 27.1, False),
    ([{"tier": 1, "growth_pct": 30}, {"tier": 1, "growth_pct": 20}], 25.0, 10.0, True),
    ([{"tier": 3, "growth_pct": 60}, {"tier": 9, "growth_pct": 999}, {"tier": 2, "growth_pct": None}], 60.0, 80.0, False),
])
def test_order_growth_bridge(signals, growth, band, confirmed):
    b = wv.order_growth_bridge(signals)
    assert (b["growth_pct"], b["band_pct"], b["confirmed"]) == (growth, band, confirmed) and b["low_pct"] < b["growth_pct"] < b["high_pct"]
    assert wv.order_growth_bridge([])["growth_pct"] is None


def test_fx_adjusted_multiples():
    m = wv.multiples(price=100.0, shares=1e9, px_fx=0.0065, fin_fx=0.0065, net_debt=1e10, ntm_revenue=1e11, ntm_gross_profit=4e10, ntm_ebit=-1.0,
                     fcf_ttm=5e9, revenue_cagr_pct=20.0, net_share_change_yoy_pct=5.0)
    assert (m["market_cap_usd"], m["ev_usd"], m["ev_ntm_revenue"], m["ev_ntm_gross_profit"], m["ev_ntm_ebit"], m["fcf_yield_pct"], m["per_share_compounding_pct"]) == \
        (650e6, 715e6, 1.1, 2.75, None, 5.0, 14.29)


def _engine():
    probe = wv.ReverseDCFEngine(ev_usd=1.0, base_revenue_usd=1e9, fcf_margin=0.25, start_margin=0.15)
    return wv.ReverseDCFEngine(ev_usd=probe.ev_at(25.0), base_revenue_usd=1e9, fcf_margin=0.25, start_margin=0.15)


def test_reverse_dcf_gap_payoff_kelly_and_sensitivity():
    eng = _engine()
    assert abs(eng.implied_cagr_pct() - 25.0) < 0.01
    a = eng.analyze(evidence_cagr_pct=35.0, price=50.0, shares=eng.ev_usd / 50.0, net_share_change_yoy_pct=2.0)
    assert abs(a["expectation_gap_pct"] - 10.0) < 0.01 and a["workbench_only"] and 0.0 <= a["kelly_fraction_ref"] <= wv.KELLY_CAP
    sc = a["scenarios"]
    assert sc["bear"]["m36_pct"] < sc["base"]["m36_pct"] < sc["bull"]["m36_pct"] and sc["bear"]["m12_pct"] < sc["bull"]["m12_pct"]
    assert a["asymmetric_payoff_ratio"] == round(sc["bull"]["m36_pct"] / max(-sc["bear"]["m36_pct"], 5.0), 2)
    sens = a["sensitivity"]["upside_pct"]
    assert len(sens) == 3 and all(len(r) == 3 for r in sens) and sens[0][2] > sens[2][0] and sens[1][0] < sens[1][2]
    rich = eng.analyze(evidence_cagr_pct=5.0, price=500.0, shares=eng.ev_usd / 50.0)
    assert rich["expectation_gap_pct"] < 0 and rich["kelly_fraction_ref"] == 0.0
    for bad in ({"years": 6}, {"fcf_margin": -0.1}, {"discount_rate": 0.02}, {"years": True}, {"years": 4.0}, {"ev_usd": float("nan")}, {"start_margin": float("inf")},
                {"terminal_growth": -1.5, "discount_rate": 0.05}, {"terminal_growth": -0.05, "discount_rate": -0.01}, {"discount_rate": float("nan")}):
        with pytest.raises(ValueError): wv.ReverseDCFEngine(**{"ev_usd": 1e9, "base_revenue_usd": 1e9, **bad})
    for kw in ({"scenarios": {"bear": float("nan"), "base": 10.0, "bull": 20.0}}, {"probabilities": {"bear": 0.5, "base": 0.5, "bull": 0.2}},
               {"probabilities": {"bear": -0.1, "base": 0.6, "bull": 0.5}}, {"evidence_cagr_pct": float("inf")}):
        with pytest.raises(ValueError): eng.analyze(**{"evidence_cagr_pct": 30.0, "price": 50.0, "shares": eng.ev_usd / 50.0, **kw})


def test_reverse_dcf_low_rate_clamp_and_non_monotonic_root():
    near = wv.ReverseDCFEngine(ev_usd=5e10, base_revenue_usd=1e9, discount_rate=0.035, terminal_growth=0.03)
    rates = near.analyze(evidence_cagr_pct=20.0, price=10.0, shares=5e9)["sensitivity"]["discount_rates"]
    assert rates == [0.0325, 0.035, 0.045] and rates[0] > near.terminal_growth
    tight = wv.ReverseDCFEngine(ev_usd=5e10, base_revenue_usd=1e9, discount_rate=0.031, terminal_growth=0.03)
    assert tight.analyze(evidence_cagr_pct=20.0, price=10.0, shares=5e9)["sensitivity"]["discount_rates"][0] == 0.031
    probe = wv.ReverseDCFEngine(ev_usd=1.0, base_revenue_usd=1e9, fcf_margin=0.2, start_margin=-0.6)
    target = probe.ev_at(40.0)
    eng = wv.ReverseDCFEngine(ev_usd=target, base_revenue_usd=1e9, fcf_margin=0.2, start_margin=-0.6)
    assert abs(eng.ev_at(eng.implied_cagr_pct()) - target) / target < 1e-4
    assert wv.ReverseDCFEngine(ev_usd=1e3, base_revenue_usd=1e9).implied_cagr_pct() == -60.0 and wv.ReverseDCFEngine(ev_usd=1e20, base_revenue_usd=1e9).implied_cagr_pct() == 300.0


@pytest.mark.parametrize("url,ok", [("http://127.0.0.1:8080/v1/chat/completions", True), ("http://localhost:1234/v1", True), ("http://[::1]:8080/", True),
                                    ("https://api.openai.com/v1", False), ("http://10.0.0.5:8080/v1", False), ("http://127.0.0.1.nip.io/v1", False),
                                    ("http://user:pw@127.0.0.1/", False), ("ftp://127.0.0.1/", False)])
def test_loopback_only(url, ok, monkeypatch):
    monkeypatch.delenv("CLOUD_INFERENCE", raising=False); monkeypatch.delenv("WORKBENCH_LLM_URL", raising=False)
    if ok: assert wd.LocalLLMClient(url=url, profile={}).url == url
    else:
        with pytest.raises(wd.LoopbackViolation): wd.LocalLLMClient(url=url, profile={})


def test_cloud_inference_switch_and_profile(monkeypatch):
    monkeypatch.setenv("CLOUD_INFERENCE", "ENABLED")
    with pytest.raises(wd.LoopbackViolation, match="MUST_STAY_DISABLED"): wd.LocalLLMClient()
    monkeypatch.delenv("CLOUD_INFERENCE"); monkeypatch.setenv("WORKBENCH_LLM_URL", "https://cloud.example.com/v1")
    with pytest.raises(wd.LoopbackViolation): wd.LocalLLMClient()
    monkeypatch.delenv("WORKBENCH_LLM_URL")
    seen = {}
    class Opener:
        def open(self, req, timeout):
            seen.update(url=req.full_url, timeout=timeout, body=json.loads(req.data))
            return io.BytesIO(json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode())
    client = wd.LocalLLMClient(opener=Opener())
    assert client.complete("s", "u") == "ok" and seen["url"] == wd.DEFAULT_URL and seen["timeout"] == 18.0
    assert (seen["body"]["model"], seen["body"]["max_tokens"], seen["body"]["chat_template_kwargs"]) == ("qwen3.8-flash-next-iq3_s", 1024, {"enable_thinking": False})


def _doc(texts):
    return {"sections": [{"id": k, "text": texts.get(k, "依據證據[E1]。")} for k, _ in wd.SECTIONS]}


@pytest.mark.parametrize("doc,ok,err", [
    (_doc({}), True, None), (_doc({"core": "營收年增 35%，毛利率 52.5%[E1]。12M 與 Tier-1/2/3 標籤不需引用。"}), True, None),
    (_doc({"core": "營收年增 35%。"}), False, "UNCITED_NUMBER:core"), (_doc({"capital": "買回 4.3%[E9]。"}), False, "BAD_CITATION:capital"),
    (_doc({"valuation": ""}), False, "EMPTY:valuation"), ({"sections": [{"id": "core", "text": "x"}]}, False, "SCHEMA_SECTIONS"), ("nope", False, "SCHEMA_SECTIONS"),
])
def test_verify_citations(doc, ok, err):
    got, errs = wd.verify_citations(doc, 3)
    assert got is ok and (err is None or any(e.startswith(err) for e in errs))


def _ctx():
    eng = _engine()
    val = eng.analyze(evidence_cagr_pct=35.0, price=50.0, shares=eng.ev_usd / 50.0)
    cap = cc.summarize(mcap_usd=eng.ev_usd, revenue_ttm_usd=1e9, fcf_ttm_usd=2e8, buyback_ttm_usd=eng.ev_usd * 0.04, sbc_ttm_usd=5e7, net_share_change_yoy_pct=-1.0).to_dict()
    return {"capital": cap, "valuation": val, "multiples": wv.multiples(price=50.0, shares=eng.ev_usd / 50.0, ntm_revenue=1.25e9, fcf_ttm=2e8, revenue_cagr_pct=35.0),
            "bridge": wv.order_growth_bridge([{"tier": 1, "growth_pct": 30}, {"tier": 3, "growth_pct": 60}]), "intel": {"families": ["hackernews", "reddit"]},
            "estimates": [{"metric": "hbm_growth", "basis": "TIER3_ESTIMATE", "value": 40.0, "unit": "%", "band_pct": 80.0, "corroboration_families": ["hackernews", "reddit"]}],
            "industry": {"value_chain": "HBM. 3D stacking for 2026 accelerators", "constraint": "TSV yield", "substitution_years": 2.5, "source": "10-K 2025"},
            "unit_economics": {"gross_margin_pct": 52.5, "gross_margin_change_pp": -1.2, "operating_margin_pct": 30.0, "incremental_margin_pct": 45.0, "source": "10-Q"},
            "falsifiers": [{"date": "2027-01-28", "test": "Q4 HBM revenue yoy", "threshold": ">= 30%", "source": "8-K"}, {"date": "2026-01-01", "test": "old", "threshold": "x"}]}


def test_build_dossier_fallback_markdown_and_workbench_output(tmp_path):
    class Offline:
        def complete(self, s, u): raise OSError("connection refused")
    doc = wd.build_dossier("MU", _ctx(), client=Offline(), out_dir=tmp_path, now=NOW)
    assert (doc["mode"], doc["llm_errors"], doc["citation_check"], doc["next_review_at"], doc["track"]) == ("RULE_BASED_FALLBACK", ["LLM_UNAVAILABLE:OSError"], True, "2027-01-28", "OWNER_WORKBENCH_ONLY")
    assert [s["id"] for s in doc["sections"]] == [k for k, _ in wd.SECTIONS] and all(f"## {i}. " in doc["markdown"] for i in range(1, 9))
    core = doc["sections"][0]["text"]
    assert "正向預期差" in core and "目前落點：加碼" in doc["sections"][6]["text"] and "NET_BUYBACK_TAILWIND" in doc["sections"][4]["text"]
    paths = [Path(p) for p in doc["paths"]]
    assert all(p.is_file() and tmp_path in p.parents for p in paths) and json.loads(paths[0].read_text(encoding="utf-8"))["mode"] == "RULE_BASED_FALLBACK"
    for word in ("目標價", "評分", "分數", "target price"): assert word not in doc["markdown"]
    vetoed = wd.build_dossier("MU", {**_ctx(), "vetoes": ["DILUTION_BLOCK"]}, use_llm=False, now=NOW)
    assert "Tier-1 否決成立" in vetoed["sections"][0]["text"] and "目前落點：減碼或避開" in vetoed["sections"][6]["text"] and "paths" not in vetoed
    with pytest.raises(ValueError, match="PUBLIC_TRACK"): wd.build_dossier("MU", _ctx(), use_llm=False, out_dir=ROOT / "state" / "v213-snapshots", now=NOW)


def test_build_dossier_local_llm_verified_or_rejected():
    class Good:
        def complete(self, s, u):
            gap = next(e for e in json.loads(u)["evidence"] if e["label"] == "預期差")
            return "```json\n" + json.dumps(_doc({"core": f"預期差 {gap['value']:.1f} 個百分點{gap['id'].join('[]')}。"})) + "\n```"
    class Smuggler:
        def complete(self, s, u):
            gap = next(e for e in json.loads(u)["evidence"] if e["label"] == "預期差")
            return json.dumps(_doc({"core": f"預期差 {gap['value']:.1f} 個百分點，目標上漲 987%{gap['id'].join('[]')}。"}))
    class Uncited:
        def complete(self, s, u): return json.dumps(_doc({"core": "預期差 10 個百分點。"}))
    good = wd.build_dossier("MU", _ctx(), client=Good(), now=NOW)
    assert good["mode"] == "LOCAL_LLM_VERIFIED" and good["citation_check"] and good["sections"][0]["text"].startswith("預期差")
    bad = wd.build_dossier("MU", _ctx(), client=Uncited(), now=NOW)
    assert bad["mode"] == "RULE_BASED_FALLBACK" and any(e.startswith("UNCITED_NUMBER") for e in bad["llm_errors"])
    smug = wd.build_dossier("MU", _ctx(), client=Smuggler(), now=NOW)
    assert smug["mode"] == "RULE_BASED_FALLBACK" and any(e.startswith("UNSUPPORTED_NUMBER:core") for e in smug["llm_errors"])


def test_evidence_numbers_labels_and_markdown_cells():
    ev = wd._Evidence()
    lines = [ev.line("2026 rev. growth; est [x]", 12.5, "%。"), ev.line("note", "a|b\nc. d", ""), ev.line("FY2027 目標", None)]
    doc = {"sections": [{"id": k, "text": "\n".join(lines) if k == "core" else "依據證據[E1]。"} for k, _ in wd.SECTIONS]}
    assert wd.verify_citations(doc, evidence=ev.rows) == (True, []) and "[x]" not in lines[0] and lines[0].count("。") == 1
    fake = {"sections": [{"id": k, "text": "成長 12.5% 與 44%[E1]。" if k == "core" else "依據證據[E1]。"} for k, _ in wd.SECTIONS]}
    assert wd.verify_citations(fake, 1)[0] and not wd.verify_citations(fake, evidence=ev.rows)[0]
    md = wd.render_markdown({"ticker": "MU", "generated_at": "t", "mode": "m", "next_review_at": "n", "sections": [], "evidence": [{"id": "E1", "label": "x|y", "value": "a|b\r\nc", "source": "s|t"}]})
    assert "| E1 | x\\|y | a\\|b  c | s\\|t |" in md


def test_evidence_unit_digits_stored_and_verified():
    ev = wd._Evidence()
    line = ev.line("每股配息", 5.25, " 每100股")
    assert ev.rows[0]["unit"] == " 每100股"
    doc = {"sections": [{"id": k, "text": line if k == "core" else "依據證據[E1]。"} for k, _ in wd.SECTIONS]}
    assert wd.verify_citations(doc, evidence=ev.rows) == (True, [])

    smug = {"sections": [{"id": k, "text": "每股配息：5.25 每100股，上漲 999%[E1]。" if k == "core" else "依據證據[E1]。"} for k, _ in wd.SECTIONS]}
    ok, errs = wd.verify_citations(smug, evidence=ev.rows)
    assert not ok and any(e.startswith("UNSUPPORTED_NUMBER:core") for e in errs)

    ctx = {**_ctx(), "estimates": [{"metric": "dividend", "basis": "TIER3_ESTIMATE", "value": 5.25, "unit": "每100股", "band_pct": 80.0, "corroboration_families": ["hackernews", "reddit"]}]}
    out = wd.build_dossier("MU", ctx, use_llm=False, now=NOW)
    assert out["citation_check"] is True and any(e.get("unit") == "每100股" for e in out["evidence"])
