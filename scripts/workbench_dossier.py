#!/usr/bin/env python3
"""v4.0 Owner Workbench dossier: a 9-section Traditional Chinese company and industry deep dossier (JSON + Markdown).

A local loopback LLM (127.0.0.1 / localhost / ::1 only; config/v213-model-profile-v1.json) may draft the text. Every sentence with a number must cite
[E1]..[En] of the evidence list or the draft is rejected; an offline, timed-out or rejected model falls back to deterministic rule-based text.
CLOUD_INFERENCE=DISABLED: a non-loopback URL, a redirect or CLOUD_INFERENCE set to anything else is a hard error. Output goes to the Owner Workbench only.
"""
from __future__ import annotations

import json, math, os, re, sys, urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path: sys.path.insert(0, str(SCRIPT_DIR))
import capital_capture as cc, core_primitives as cp  # noqa: E402

PROFILE = SCRIPT_DIR.parent / "config" / "v213-model-profile-v1.json"
CLOUD_INFERENCE, DEFAULT_URL = "DISABLED", "http://127.0.0.1:8080/v1/chat/completions"
LOOPBACK = frozenset(("127.0.0.1", "localhost", "::1"))
SECTIONS = (("core", "核心結論與反向 DCF 預期差"), ("industry", "產業價值鏈與瓶頸／替代時間"), ("unit_economics", "單位經濟與毛利／營業槓桿鑑識"),
            ("order_bridge", "訂單成長橋（Tier-1/2/3 歸因）"), ("capital", "資本配置（庫藏股／SBC／ATM／CB 瀑布）"), ("valuation", "12M／36M 估值情境與敏感度矩陣"),
            ("options", "四向選項摘要"), ("falsifiers", "有日期的證偽清單與下次檢視日"), ("red_team", "紅隊反論證與事前驗屍"))
CAP_FIELDS = (("buyback_ttm_usd", "近四季庫藏股買回", " 美元"), ("buyback_yield_pct", "買回殖利率", "%"), ("buyback_remaining_auth_usd", "剩餘買回授權", " 美元"),
              ("sbc_ttm_usd", "近四季股權報酬 SBC", " 美元"), ("sbc_pct_of_rev", "SBC 占營收", "%"), ("sbc_offset_ratio", "買回抵銷 SBC 倍數", " 倍"),
              ("atm_remaining_pct_mcap", "ATM／CB／認股權潛在稀釋占市值", "%"), ("atm_qtr_sales_pct_mcap", "上季 ATM 實際出售占市值", "%"), ("net_share_change_yoy_pct", "淨股數年變動", "%"))
SYSTEM_PROMPT = ("你是本機研究助理，只能使用使用者提供的 evidence。輸出 JSON：{\"sections\":[{\"id\":...,\"text\":...}]}，id 依提供順序；繁體中文；"
                 "任何含數字的句子都必須附上 [E編號] 引用，且編號必須存在；不得加入 evidence 以外的數字或推測。")
_CITE = re.compile(r"\[E(\d+)\]")
_LABELS = re.compile(r"\[E\d+\]|(?<![0-9A-Za-z])(?:12M|36M|Tier-?[123](?:/[123])*|8-K|10-[QK]|20-F|S-3|424B5)(?![0-9A-Za-z])")
_SPLIT = re.compile(r"(?<=[。；！？!?;])|(?<=\.)(?<!Q[1-4]\.)(?<![Vv]\d\.)(?=\s)|\n+")
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_nums = lambda text: [float(x.replace(",", "")) for x in _NUM.findall(_LABELS.sub(" ", str(text)))]   # noqa: E731
_clean = lambda text: re.sub(r"[。；！？!?;\r\n]|\.(?=\s)", "，", str(text)).replace("[", "（").replace("]", "）")   # noqa: E731
_cell = lambda v: str(v).replace("|", "\\|").replace("\r", " ").replace("\n", " ")   # noqa: E731


class LoopbackViolation(ValueError):
    pass


def assert_loopback(url: Any) -> str:
    p = urlsplit(str(url or ""))
    if p.scheme not in ("http", "https") or (p.hostname or "").lower() not in LOOPBACK or p.username or p.password:
        raise LoopbackViolation("CLOUD_INFERENCE_DISABLED_NON_LOOPBACK_URL")
    return str(url)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):   # a loopback model never sends the request elsewhere
        raise LoopbackViolation("LLM_REDIRECT_REFUSED")


class LocalLLMClient:
    """OpenAI-compatible chat call to a loopback server only, without proxies or redirects; profile = config/v213-model-profile-v1.json."""
    def __init__(self, url: str | None = None, profile: Mapping[str, Any] | None = None, opener: Any = None):
        if os.environ.get("CLOUD_INFERENCE", CLOUD_INFERENCE).upper() != CLOUD_INFERENCE: raise LoopbackViolation("CLOUD_INFERENCE_MUST_STAY_DISABLED")
        self.profile = dict(profile if profile is not None else (cp.safe_read_json(PROFILE, {}) or {}))
        self.url = assert_loopback(url or os.environ.get("WORKBENCH_LLM_URL") or self.profile.get("base_url") or DEFAULT_URL)
        self.opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def complete(self, system: str, user: str) -> str:
        body = {"model": self.profile.get("model"), "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}], "temperature": 0,
                "max_tokens": int(self.profile.get("max_output_tokens", 1024)), "stream": False, "chat_template_kwargs": {"enable_thinking": bool(self.profile.get("enable_thinking", False))}}
        req = urllib.request.Request(self.url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        with self.opener.open(req, timeout=float(self.profile.get("timeout_ms", 18000)) / 1000.0) as resp:
            return json.loads(cp.read_bounded_stream(resp, 2_000_000).decode("utf-8"))["choices"][0]["message"]["content"]


def verify_citations(doc: Any, n_evidence: int | None = None, evidence: Sequence[Mapping[str, Any]] | None = None) -> tuple[bool, list[str]]:
    """(ok, errors) of {"sections": [{"id", "text"}]} in SECTIONS order: a sentence with a digit (form names, 12M / 36M and Tier labels aside) must cite
    [Ek] with 1 <= k <= n; an uncited number, an unknown citation or a missing section is rejected. With `evidence` (the rows themselves) every number of a
    cited sentence must also appear in the label, unit or value of a row it cites (0.5 % rounding tolerance), so no figure can ride along a valid [Ek]."""
    n = len(evidence) if evidence is not None else int(n_evidence or 0)
    secs = doc.get("sections") if isinstance(doc, dict) else None
    if not isinstance(secs, list) or [s.get("id") if isinstance(s, dict) else None for s in secs] != [k for k, _ in SECTIONS]: return False, ["SCHEMA_SECTIONS"]
    errs: list[str] = []
    for s in secs:
        if not isinstance(s.get("text"), str) or not s["text"].strip(): errs.append(f"EMPTY:{s['id']}"); continue
        for sent in filter(None, _SPLIT.split(s["text"])):
            cites = [int(k) for k in _CITE.findall(sent)]
            if any(not 1 <= k <= n for k in cites): errs.append(f"BAD_CITATION:{s['id']}")
            elif not cites and re.search(r"\d", _LABELS.sub("", sent)): errs.append(f"UNCITED_NUMBER:{s['id']}:{sent.strip()[:40]}")
            elif cites and evidence is not None:
                known = [abs(x) for k in cites for e in (evidence[k - 1],)
                         for x in _nums(e.get("label", "")) + _nums(e.get("value")) + _nums(str(e.get("unit") or ""))
                         + ([abs(float(e["value"]))] if cp.finite_float(e.get("value")) is not None else [])]
                if any(not any(abs(x - y) <= max(0.0051, 0.005 * y) for y in known) for x in _nums(sent)): errs.append(f"UNSUPPORTED_NUMBER:{s['id']}:{sent.strip()[:40]}")
    return not errs, errs


class _Evidence:
    def __init__(self) -> None: self.rows: list[dict[str, Any]] = []

    def line(self, label: str, value: Any, unit: str = "", source: Any = None, nd: int = 2) -> str:
        """One cited sentence; a missing value is still a cited row (value None), never an estimate. Label, value and unit lose sentence breaks and brackets."""
        label, unit = _clean(label), _clean(unit)
        self.rows.append({"id": f"E{len(self.rows) + 1}", "label": label, "value": value, "unit": unit, "source": str(source or "workbench_input")})
        cite = f"[E{len(self.rows)}]"
        if value is None or (isinstance(value, float) and not math.isfinite(value)): self.rows[-1]["value"] = None; return f"{label}：無資料，不推估{cite}。"
        if isinstance(value, (int, float)) and not isinstance(value, bool): shown = f"{value:,.{nd}f}"
        else: shown = _clean(value)
        return f"{label}：{shown}{unit}{cite}。"


def build_red_team_section(ctx: Mapping[str, Any], ev: _Evidence) -> list[str]:
    """Deterministic 3 pre-mortem falsifier paragraphs citing [Ek] via ev.line: (a) margin/demand & inventory gap, (b) dilution/SBC/runway, (c) implied vs evidence gap."""
    ue, br = ctx.get("unit_economics") or {}, ctx.get("bridge") or {}
    cap, val = ctx.get("capital") or {}, ctx.get("valuation") or {}
    forensic, checks = ctx.get("forensic") or {}, ctx.get("checks") or {}
    gm_chg, opm, inc = (cp.finite_float(ue.get(k)) for k in ("gross_margin_change_pp", "operating_margin_pct", "incremental_margin_pct"))
    g_low = cp.finite_float(br.get("low_pct"))
    fflags = [str(f) for f in (forensic.get("flags") or ()) if any(w in str(f) for w in ("DIVERGENCE", "MARGIN_ANOMALY", "SLOAN"))]
    c_fail = [str(f) for f in (checks.get("failed") or ()) if any(w in str(f) for w in ("INVENTORY", "RECEIVABLES", "GM"))]
    p1_parts = [f"毛利率年變動 {gm_chg:+.2f} 個百分點" if gm_chg is not None else "毛利率年變動無資料"]
    if opm is not None and inc is not None: p1_parts.append(f"營業利益率 {opm:.2f}% 對比增量利益率 {inc:.2f}%")
    if g_low is not None: p1_parts.append(f"訂單區間下緣 {g_low:.1f}%")
    p1_parts.append(f"鑑識與工作資本異常：{'、'.join(fflags + c_fail) or '無'}，若需求跌破下緣或庫存／應收年增背離逾 25% 須即刻降檔")
    p1 = ev.line("事前驗屍（一）利潤率與需求反轉壓力（庫存背離門檻 25%）", "，".join(p1_parts), "", "red_team_margin_demand")

    rw, rw_crit = cp.finite_float(val.get("runway_quarters")), bool(val.get("runway_critical"))
    nsc, sbc_pct, atm_rem = (cp.finite_float(cap.get(k)) for k in ("net_share_change_yoy_pct", "sbc_pct_of_rev", "atm_remaining_pct_mcap"))
    grade = cap.get("dilution_grade") or "NONE"
    p2_parts = [f"現金跑道 {rw:.1f} 季（{'低於 6 季警戒線' if rw_crit or (rw is not None and rw < 6.0) else '警戒線 6 季'}）" if rw is not None else "現金跑道無資料（警戒線 6 季）",
                f"稀釋等級 {grade}" + (f"，淨股數年變動 {nsc:+.2f}%" if nsc is not None else "")]
    if sbc_pct is not None: p2_parts.append(f"SBC 占營收 {sbc_pct:.2f}%")
    if atm_rem is not None: p2_parts.append(f"ATM／潛在稀釋占市值 {atm_rem:.2f}%")
    p2_parts.append("若出現結構性稀釋或現金跑道低於 6 季則部位歸零")
    p2 = ev.line("事前驗屍（二）股權稀釋、SBC 與現金跑道壓力", "，".join(p2_parts), "", "red_team_dilution_runway")

    regime = str(val.get("valuation_regime") or val.get("mode") or "")
    g_imp, g_ev, gap, eta = (cp.finite_float(val.get(k)) for k in ("market_implied_cagr_pct", "evidence_cagr_pct", "expectation_gap_pct", "steady_state_eta"))
    if regime == "PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR" or (g_imp is None and gap is None):
        p3_txt = "尚處商業化前或無基本面毛利錨定，無內在價區間（僅隱含預期反推亦不可行），任何倍數假設皆具高失敗率"
    elif regime == "IMPLIED_EXPECTATION_ONLY" or (g_imp is not None and val.get("target_price") is None and "valuation_regime" in val):
        eta_s = f"，穩態轉換率假設 {eta:.2f}" if eta is not None else ""
        gap_s = f"，證據 CAGR {g_ev:.2f}%，預期差 {gap:+.2f} 個百分點" if g_ev is not None and gap is not None else ""
        p3_txt = f"無內在價區間（僅隱含預期反推）：市場隱含 CAGR {g_imp:.2f}%{gap_s}{eta_s}，若自由現金流轉正延遲或轉換率低於假設將觸發大幅下修"
    else:
        p3_txt = (f"市場隱含 CAGR {g_imp:.2f}% 與證據 CAGR {g_ev:.2f}%（預期差 {gap:+.2f} 個百分點），若終端訂單遞延導致成長低於隱含門檻將面臨估值收縮"
                  if None not in (g_imp, g_ev, gap) else "隱含成長與證據成長資料不全，須待下期財報確認成長動能後再評估")
    p3 = ev.line("事前驗屍（三）隱含預期落差與成長驗證風險", p3_txt, "", "red_team_expectation_gap")
    return [p1, p2, p3]


def rule_based_sections(ctx: Mapping[str, Any], today: date) -> tuple[dict[str, str], list[dict[str, Any]], str]:
    """Deterministic 9-section text, its evidence list and next_review_at (earliest upcoming falsifier date, else today + 30 days)."""
    ev, g = _Evidence(), lambda k: ctx.get(k) or {}
    cap, val, mult, br, ind, ue, intel = g("capital"), g("valuation"), g("multiples"), g("bridge"), g("industry"), g("unit_economics"), g("intel")
    sv, sc_, sb, sm = "workbench_valuation.ReverseDCFEngine", "capital_capture.summarize", "workbench_valuation.order_growth_bridge", "workbench_valuation.multiples"
    vetoes = sorted(set(ctx.get("vetoes") or ()) | ({"CAPITAL_" + cap["dilution_grade"]} if cap.get("dilution_grade") in ("BROKEN", "STRUCTURAL_DISQUALIFIER") else set()))
    gap, pay = cp.finite_float(val.get("expectation_gap_pct")), cp.finite_float(val.get("asymmetric_payoff_ratio"))
    verdict = ("結論：Tier-1 否決成立，Tier-2/3 訊號一律不得翻案，僅保留觀察。" if vetoes else "結論：反向 DCF 資料不足，暫不判斷預期差。" if gap is None
               else "結論：證據成長率高於市場隱含成長率，存在正向預期差，仍須逐項通過證偽清單。" if gap > 0 else "結論：市場隱含成長率已高於證據，預期差為負，追價風險高。")
    S: dict[str, list[str]] = {}
    S["core"] = [verdict, ev.line("Tier-1 否決項", ", ".join(vetoes) or "無", "", "tier1_vetoes"), ev.line("市場隱含 CAGR", val.get("market_implied_cagr_pct"), "%", sv),
                 ev.line("證據 CAGR", val.get("evidence_cagr_pct"), "%", sv), ev.line("預期差", gap, " 個百分點", sv)]
    S["industry"] = [ev.line("價值鏈位置", ind.get("value_chain"), "", ind.get("source")), ev.line("瓶頸與約束", ind.get("constraint"), "", ind.get("source")),
                     ev.line("替代或擴產所需時間", ind.get("substitution_years"), " 年", ind.get("source"), 1)]
    gm_chg, inc, opm = (cp.finite_float(ue.get(k)) for k in ("gross_margin_change_pp", "incremental_margin_pct", "operating_margin_pct"))
    S["unit_economics"] = [ev.line("毛利率", ue.get("gross_margin_pct"), "%", ue.get("source")), ev.line("毛利率年變動", gm_chg, " 個百分點", ue.get("source")),
                           ev.line("營業利益率", opm, "%", ue.get("source")), ev.line("增量營業利益率", inc, "%", ue.get("source")),
                           "營業槓桿：增量利潤率高於現有營業利益率，槓桿擴張。" if inc is not None and opm is not None and inc > opm else "營業槓桿：尚未確認擴張，列為待驗證。",
                           "鑑識：毛利率收斂，須確認是產品組合還是價格讓步。" if gm_chg is not None and gm_chg < 0 else "鑑識：毛利率未見收斂訊號。"]
    S["order_bridge"] = ([ev.line("加權訂單成長", br.get("growth_pct"), "%", sb), ev.line("信心區間寬度（正負）", br.get("band_pct"), "%", sb),
                          ev.line("區間下緣", br.get("low_pct"), "%", sb), ev.line("區間上緣", br.get("high_pct"), "%", sb)]
                         + [ev.line(f"Tier-{t} 加權貢獻", c, " 個百分點", sb) for t, c in sorted((br.get("tier_contribution_pct") or {}).items())]
                         + [ev.line(f"缺值推估 {e.get('metric')}（{e.get('basis')}，未確認，區間正負 {e.get('band_pct')}%）", e.get("value"), str(e.get("unit") or ""),
                                    ", ".join(e.get("corroboration_families") or []) or "none") for e in ctx.get("estimates") or ()]
                         + [ev.line("Tier-2/3 獨立來源家族", ", ".join(intel.get("families") or []) or "無", "", "workbench_intel.synthesize_intel"),
                            "Tier-3 訊號只用於缺值推估與提醒，不得覆蓋任何 Tier-1 財務、償債或稀釋否決。"])
    S["capital"] = ([ev.line(lbl, cap.get(k), unit, sc_) for k, lbl, unit in CAP_FIELDS]
                    + [ev.line("稀釋等級", cap.get("dilution_grade"), "", sc_), ev.line("判定理由", ", ".join(cap.get("reasons") or []) or "無", "", sc_),
                       "瀑布：庫藏股買回，先抵銷 SBC，再扣除 ATM、CB 與認股權潛在稀釋，最後得到淨股數年變動。"])
    scn = val.get("scenarios") or {}
    sens = [x for row in ((val.get("sensitivity") or {}).get("upside_pct") or []) for x in row]
    reg = val.get("valuation_regime")
    reg_notes = ([f"估值制度：{'無內在價區間（僅隱含預期反推）' if reg == 'IMPLIED_EXPECTATION_ONLY' else '無基本面毛利錨定，不計算情境區間'}。",
                  ev.line("EV／GP 相對成長倍數", val.get("ev_gp_to_growth"), " 倍", sv),
                  ev.line("現金跑道", val.get("runway_quarters"), " 季", sv, 1)]
                 if reg in ("IMPLIED_EXPECTATION_ONLY", "PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR") else [])
    S["valuation"] = ([ev.line(f"{lbl}情境 {h} 價格變動", (scn.get(k) or {}).get(f"m{h[:2]}_pct"), "%", sv) for h in ("12M", "36M") for k, lbl in (("bear", "空方"), ("base", "基準"), ("bull", "多方"))]
                      + [ev.line("報酬不對稱比", pay, " 倍", sv), ev.line("部分凱利參考倉位（僅限 Workbench，已套上限）", val.get("kelly_fraction_ref"), "", sv, 3),
                         ev.line("敏感度矩陣最低上檔", min(sens) if sens else None, "%", sv), ev.line("敏感度矩陣最高上檔", max(sens) if sens else None, "%", sv),
                         *reg_notes,
                         ev.line("EV／NTM 營收", mult.get("ev_ntm_revenue"), " 倍", sm), ev.line("EV／NTM 毛利", mult.get("ev_ntm_gross_profit"), " 倍", sm),
                         ev.line("EV／NTM EBIT", mult.get("ev_ntm_ebit"), " 倍", sm), ev.line("FCF 殖利率", mult.get("fcf_yield_pct"), "%", sm),
                         ev.line("每股複利成長（扣除淨股數變動）", mult.get("per_share_compounding_pct"), "%", sm)])
    state = "減碼或避開" if vetoes else "加碼" if gap is not None and gap > 0 and pay is not None and pay >= 2 else "持有觀察" if gap is not None and gap > 0 else "等待證偽點"
    S["options"] = ["週／月四策略期權對照（SELL_CALL／SELL_PUT／BUY_CALL／BUY_PUT）：",
                    "加碼（SELL_PUT / BUY_CALL）：沒有否決、預期差為正且報酬不對稱比達兩倍以上；對應現金擔保 SELL_PUT 或低 IV_Rank 之 BUY_CALL。",
                    "持有觀察（SELL_CALL）：預期差為正但不對稱比不足；對應持股搭配保守掩護性 SELL_CALL。",
                    "減碼或避開（BUY_PUT）：任何 Tier-1 否決或稀釋等級達結構性失格；對應保護性 BUY_PUT 或出清。",
                    "等待證偽點：預期差為負或資料不足；不建立部位，等下一個有日期的檢查點。", ev.line("目前落點", state, "", "rule_based_options")]
    fals = sorted((f for f in ctx.get("falsifiers") or () if cp.parse_iso_day(f.get("date"))), key=lambda f: f["date"])
    upcoming = [f["date"] for f in fals if f["date"] >= today.isoformat()]
    next_review = upcoming[0] if upcoming else (today + timedelta(days=30)).isoformat()
    S["falsifiers"] = ([ev.line(f"證偽檢查 {f['date']}", f"{f.get('test')}，門檻 {f.get('threshold')}", "", f.get("source")) for f in fals]
                       + [ev.line("下次檢視日 next_review_at", next_review, "", "earliest_upcoming_falsifier_or_30d")])
    S["red_team"] = build_red_team_section(ctx, ev)
    return {k: "\n".join(v) for k, v in S.items()}, ev.rows, next_review


def render_markdown(doc: Mapping[str, Any]) -> str:
    out = [f"# {doc['ticker']} 公司與產業深度檔案（Owner Workbench，非公開）", "",
           f"> 產生時間 {doc['generated_at']}｜模式 {doc['mode']}｜CLOUD_INFERENCE={CLOUD_INFERENCE}｜next_review_at {doc['next_review_at']}", ""]
    for i, s in enumerate(doc["sections"], 1):
        out += [f"## {i}. {s['title']}", "", *[f"- {x}" for x in s["text"].split("\n") if x.strip()], ""]
    out += ["## 證據清單", "", "| ID | 項目 | 數值 | 來源 |", "|---|---|---|---|"]
    out += [f"| {_cell(e['id'])} | {_cell(e['label'])} | {_cell('無資料' if e['value'] is None else e['value'])} | {_cell(e['source'])} |" for e in doc["evidence"]]
    return "\n".join(out) + "\n"


def _strip_fence(text: str) -> str:
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", str(text).strip())


def build_dossier(ticker: str, ctx: Mapping[str, Any], *, client: Any = None, use_llm: bool = True, out_dir: str | Path | None = None, write: bool = False,
                  now: datetime | None = None) -> dict[str, Any]:
    """Structured JSON + 9-section Markdown. ctx keys: capital, valuation, multiples, bridge, intel, estimates, industry, unit_economics, falsifiers, vetoes, forensic, checks.
    The local model's draft replaces the rule-based text only when it passes verify_citations; written to the Owner Workbench when write or out_dir is set."""
    now = now or cp.utc_now(floor_sec=True)
    texts, evidence, next_review = rule_based_sections(ctx, now.date())
    mode, errors = "RULE_BASED_FALLBACK", []
    if use_llm:
        try:
            client = client or LocalLLMClient()
            draft = json.loads(_strip_fence(client.complete(SYSTEM_PROMPT, json.dumps({"ticker": ticker, "sections": [k for k, _ in SECTIONS], "evidence": evidence}, ensure_ascii=False))))
            ok, errors = verify_citations(draft, evidence=evidence)
            if ok: texts, mode = {s["id"]: s["text"] for s in draft["sections"]}, "LOCAL_LLM_VERIFIED"
        except LoopbackViolation: raise
        except (OSError, TimeoutError, ValueError, KeyError, TypeError, IndexError) as exc: errors = [f"LLM_UNAVAILABLE:{type(exc).__name__}"]
    doc: dict[str, Any] = {"schema": "WORKBENCH_DOSSIER_V1", "track": "OWNER_WORKBENCH_ONLY", "ticker": ticker, "generated_at": cp.utc_iso(now), "mode": mode,
                           "llm_errors": errors[:5], "cloud_inference": CLOUD_INFERENCE, "next_review_at": next_review, "evidence": evidence,
                           "sections": [{"id": k, "title": t, "text": texts[k]} for k, t in SECTIONS]}
    doc["citation_check"] = verify_citations(doc, evidence=evidence)[0]
    doc["markdown"] = render_markdown(doc)
    if write or out_dir is not None:
        folder, stem = cc.workbench_dir(out_dir, "dossiers"), f"{re.sub(r'[^A-Za-z0-9_.-]', '_', ticker)}-{now.date().isoformat()}"
        cp.atomic_write_json(folder / f"{stem}.json", {k: v for k, v in doc.items() if k != "markdown"}, indent=2, newline=True)
        cp.atomic_write_bytes(folder / f"{stem}.md", doc["markdown"].encode("utf-8"))
        doc["paths"] = [str(folder / f"{stem}.json"), str(folder / f"{stem}.md")]
    return doc


def workbench_payload(root: Path, as_of: date, out_dir: Path | None = None) -> dict[str, Any]:
    return {"available": True, "sections": [k for k, _ in SECTIONS], "cloud_inference": CLOUD_INFERENCE, "as_of": as_of.isoformat()}
