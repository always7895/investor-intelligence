#!/usr/bin/env python3
"""Local-only SEC growth snapshot, using original pinned v213 seal math without any KV PUT."""
from __future__ import annotations
import json, re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from core_primitives import finite_float, parse_utc_iso, pos_float, sha256_hex as sha
import publish_sealed_snapshot as pub, v342_cadence as cadence, v345_collect as offslot, v345_view_models as vm_builder, v347_seal_blocks as blocks347, v349_seal_blocks as blocks349, yahoo_timeseries as yts

SCRATCH = Path(__file__).resolve().parents[1]; OUT = SCRATCH / "data/v342-sec-core/output"
OPTIONS_FILE, OPTIONS_FILTERED = SCRATCH / "data/v342-options/market_quotes_options.json", OUT / "v342-options-filtered.json"
PRICE_CACHE_FILE, PRICE_BLOB_MAX_BYTES, OPTION_BLOB_MAX_BYTES, MACRO_BODY_MAX_BYTES = SCRATCH / "data/cache/prices/latest.json", 100_000, 100_000, 100_000
OPTION_KEYS, OPTION_SHARD_KEYS = ("v213:options:v2", "v213:options-coverage:v1"), ("v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2")
jd = lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
_rj = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
def _priority_nonus(report):
    seen, out = set(), []
    def _add(sym):
        s = str(sym or "").strip().upper()
        if s and "." in s and s not in seen: seen.add(s); out.append(s)
    for r in report.get("universe") or (): _add(r.get("ticker"))
    try:
        rmap = _rj(SCRATCH / "config/serenity-ticker-map-v1.json")
        for sec in ("cashtags", "names"):
            for it in (rmap.get(sec) or {}).values(): _add((it or {}).get("symbol"))
    except (OSError, ValueError, TypeError, AttributeError): pass
    try:
        import active_pool
        ev_day = date.fromisoformat(str(report["generated_at"])[:10]) if report.get("generated_at") else date.today()
        for s in sorted(active_pool.evicted(SCRATCH, ev_day)): _add(s)
        for s in active_pool.global_symbols(SCRATCH): _add(s)
    except Exception: pass
    return out
def _interleave_by_suffix(symbols):
    buckets, order = {}, []
    for raw in symbols:
        s = str(raw or "").strip().upper()
        if "." not in s: continue
        suf = "." + s.rsplit(".", 1)[1]
        if suf in (".TW", ".TWO"): suf = ".TW"
        elif suf in (".KS", ".KQ"): suf = ".KS"
        elif suf in (".DE", ".PA", ".AS", ".MI", ".BR"): suf = ".EU"
        if suf not in buckets: buckets[suf] = []; order.append(suf)
        buckets[suf].append(s)
    out, i = [], 0
    while True:
        added = False
        for k in order:
            if i < len(buckets[k]): out.append(buckets[k][i]); added = True
        if not added: break
        i += 1
    return out
def option_scope(report):
    keep = {r["ticker"].upper() for r in report["universe"]}
    try: keep |= {str(r["adr"]).upper() for r in _rj(SCRATCH / "config/option-adr-map-v1.json")["listings"].values()}
    except (OSError, ValueError, KeyError, TypeError): pass
    try:
        import active_pool
        ev_day = date.fromisoformat(str(report["generated_at"])[:10]) if report.get("generated_at") else date.today()
        keep |= {s for s in sorted(active_pool.evicted(SCRATCH, ev_day)) if "." not in s}
    except Exception: pass
    return keep
def option_priority(report, keys):
    order, cohort = {r["ticker"].upper(): i for i, r in enumerate(report["ranks"])}, {r["ticker"].upper() for r in report["universe"]}
    p_nonus = {s: i for i, s in enumerate(_priority_nonus(report))}
    return sorted(keys, key=lambda k: ((0, order[u]) if (u := str(k).upper()) in order else (1, 0) if "." not in u else (2, 0) if u in cohort else (3, p_nonus[u]) if u in p_nonus else (4, 0), str(k)))
def option_lazy(report, now):
    try:
        doc = _rj(OPTIONS_FILE); keep = option_scope(report); all_opts = {k: v for k, v in doc["options"].items() if str(k).upper() in keep or str(k).upper().endswith(".ST")}
        rem = option_priority(report, all_opts); OUT.mkdir(parents=True, exist_ok=True); lazy = {}
        def _try(ks):
            if not ks: return None
            doc["options"] = {x: all_opts[x] for x in ks}; OPTIONS_FILTERED.write_text(jd(doc), encoding="utf-8")
            b = pub.lazy_market_bodies(OPTIONS_FILTERED, now).get("v213:options:v2"); return b if b and len(b.encode("utf-8")) <= OPTION_BLOB_MAX_BYTES else None
        for idx, sk in enumerate(OPTION_SHARD_KEYS):
            if not rem: break
            body = _try(rem)
            if body is None and len(rem) > 1:
                doc["options"] = {x: all_opts[x] for x in rem}; OPTIONS_FILTERED.write_text(jd(doc), encoding="utf-8")
                if pub.lazy_market_bodies(OPTIONS_FILTERED, now).get("v213:options:v2"):
                    lo, hi, best = 1, len(rem) - 1, None
                    while lo <= hi:
                        if (got := _try(rem[:(mid := (lo + hi) // 2)])) is not None: best, lo = got, mid + 1
                        else: hi = mid - 1
                    body = best
            if not body:
                if idx == 0: return {}
                break
            lazy[sk] = body; kept = set(json.loads(body)["options"]); rem = [k for k in rem if k not in kept]
        lazy.update(pub.lazy_options_coverage_body(lazy["v213:options:v2"], now, tuple(lazy[k] for k in OPTION_SHARD_KEYS[1:] if k in lazy)))
        cov = lazy.get("v213:options-coverage:v1")
        return {} if (cov is None or len(cov.encode("utf-8")) > OPTION_BLOB_MAX_BYTES or any(len(b.encode("utf-8")) > OPTION_BLOB_MAX_BYTES for b in lazy.values())) else lazy
    except Exception: return {}
def hv_blocks(report, prices, bars_cache=None, tickers=None):
    try:
        import v358_u4
        base = [str(r["ticker"]) for r in report["universe"]]
        all_t = list(dict.fromkeys([*base, *(str(t).upper() for t in (tickers or ()))]))
        return v358_u4.hv_blocks(SCRATCH, prices, all_t, bars_cache=bars_cache)
    except Exception: return {}
def price_doc(now, path=None):
    try:
        import build_t05_prices_fx as t05, public_prices_provider_gate as pgate; tgt = Path(path) if path is not None else PRICE_CACHE_FILE
        return _rj(tgt) if pgate.price_provider_admitted(t05.PROVIDER_ID, SCRATCH, today=now.astimezone(timezone.utc).date()) and tgt.is_file() else None
    except Exception: return None
def price_lazy(now, path=None, doc=None):
    try:
        import build_t05_prices_fx as t05
        if (doc := doc if doc is not None else price_doc(now, path)) is None: return {}
        shards, _ = t05.build_sealed_price_shards(doc, now, max_bytes=PRICE_BLOB_MAX_BYTES); return {} if any(len(b.encode("utf-8")) > PRICE_BLOB_MAX_BYTES for b in shards.values()) else shards
    except Exception: return {}
macro_file = lambda: SCRATCH / "data/v342-macro/industry_rotation_latest.json"
def macro_body(now_stamp):
    try:
        builder, now_dt = pub.macro_builder, parse_utc_iso(now_stamp); cached = offslot.load_fresh_cache(SCRATCH, "macro_industry", now_dt)
        if cached is not None and isinstance(cached.get("payload"), dict):
            tp = OUT / "v345-macro-cached-rotation.json"; tp.parent.mkdir(parents=True, exist_ok=True); tp.write_text(jd(cached["payload"]), encoding="utf-8")
            cands, deep, rot = builder.load_rotation_candidates(tp)
        else: cands, deep, rot = builder.load_rotation_candidates(macro_file())
        if rot is None: return None
        scoped, (qual, disq) = {k: v for k, v in rot.items() if k != "company_ranking"}, builder.evaluate_candidates(cands); import macro_top5_history
        hist = macro_top5_history.update(SCRATCH / "data/v342-macro/top5_history.json", [{"id": c["industry_id"], "name": c["industry_name"]} for c in qual[:5]],
                                         scoped.get("industries") or [], (now_dt + timedelta(hours=8)).strftime("%Y-%m-%d"), {c["industry_id"] for c in qual})
        for analyses in (deep, {}):
            if len((body := jd(builder.build_macro_overview_output(qual, disq, deep_analyses=analyses, rotation=scoped, generated_at=now_stamp, rotation_history=hist))).encode("utf-8")) <= MACRO_BODY_MAX_BYTES: return body
        return None
    except Exception: return None
def _nonsec_payload(now):
    try:
        doc = offslot.load_fresh_cache(SCRATCH, "nonsec_fundamentals", now, max_age_hours=96.0); p = doc["payload"] if doc else {}
        return ({str(s).upper(): v for s, v in (p.get("symbols") or {}).items()} if doc else None), {str(s).upper(): v for s, v in (p.get("tw") or {}).items()}
    except Exception: return None, {}
fundamentals_cache = lambda now: _nonsec_payload(now)[0]
def ladder_blocks(report, now, prices=None, fund=None, index=None, tw=None, load=None, bars_cache=None):
    try:
        if not cadence.v346_flag("V346_SEAL_LADDERS"): return {}
        import estimate_ladders as ladders, estimate_scorecard, ladder_inputs
        return estimate_scorecard.attach(ladders.build_all(ladder_inputs.build_inputs(report, SCRATCH, now, prices, fund if fund is not None else fundamentals_cache(now), index=index, tw=tw, load=load, bars_cache=bars_cache), now.date())["blocks"], SCRATCH, now)
    except Exception: return {}
def u4_blocks(report, now, metrics, prices=None, index=None, fund=None, tw=None, load=None):
    try:
        import ladder_inputs, v358_u4
        if fund is None and tw is None: fund, tw = _nonsec_payload(now)
        return v358_u4.build(report["universe"], index if index is not None else ladder_inputs.facts_index(SCRATCH, now), metrics, fund or {}, tw or {}, now.date(), load, v358_u4.adr_parents(SCRATCH), ((prices or {}).get("fx") or {}).get("rates")) or None
    except Exception: return None
def metric_blocks(report, now, prices, index=None, fund=None, load=None):
    try:
        if not cadence.v346_flag("V351_SEAL_METRICS"): return None
        import ladder_inputs, v351_metrics
        return v351_metrics.build([str(r["ticker"]) for r in report["universe"]], index if index is not None else ladder_inputs.facts_index(SCRATCH, now), prices if vm_builder.quote_map(prices, [], now) is not None else None, now.date(), load=load, fund=fund if fund is not None else fundamentals_cache(now)) or None
    except Exception: return None
def nonus_lookup(report):
    try:
        import nonus_lookup_t13 as t13
        try: ident = _rj(SCRATCH / "data/cache/identity_shards_latest.json")
        except (OSError, ValueError): ident = None
        extra, use_num = [], False
        try:
            import active_pool
            if (pool := active_pool.load(SCRATCH)) is not None:
                use_num = True
                ev_day = date.fromisoformat(str(report["generated_at"])[:10]) if report.get("generated_at") else date.today()
                m_nonus = [str(m["symbol"]).upper() for m in pool.get("members") or () if isinstance(m, dict) and "." in str(m.get("symbol") or "")]
                ev_nonus = [s for s in sorted(active_pool.evicted(SCRATCH, ev_day)) if "." in s]
                seen_n = set(m_nonus) | set(ev_nonus)
                wait_bal = _interleave_by_suffix(s for s in active_pool.global_symbols(SCRATCH) if s not in seen_n)
                extra = [*m_nonus, *ev_nonus, *wait_bal]
        except Exception: pass
        return t13.build([str(r["ticker"]) for r in report["universe"]], ident, _rj(SCRATCH / "config/serenity-ticker-map-v1.json"), extra_symbols=extra or None, numeric_aliases=use_num)
    except Exception: return None
def evicted_rows(report):
    try:
        import active_pool, core_primitives as cp
        live = {str(x["ticker"]).upper() for x in report["universe"]}
        out = {}
        for s, r in active_pool.evicted(SCRATCH, date.fromisoformat(str(report["generated_at"])[:10])).items():
            if s in live: continue
            row = {"ev": r["evicted_on"], "rk": r.get("last_rank"), "v": r.get("last_score"), "n": str(r.get("name") or "")[:40]}
            if gr := (r.get("gate_reason") or r.get("reason")): row["rsn"] = ("PHASE_GATE_EXITED" if gr == "PHASE_BROKEN" else str(gr))[:40]
            if ec := r.get("equity_capture"): row["ec"] = str(ec)[:32]
            if ar := r.get("archetype"): row["ar"] = str(ar)[:40]
            if fl := r.get("falsifier"): row["fl"] = str(fl)[:80]
            for dk, sk in (("yoy", "yoy"), ("sy", "shares_yoy"), ("gm", "gross_margin")):
                if (fv := cp.finite_float(r.get(sk))) is not None and -100 < fv < 10_000: row[dk] = round(fv, 4)
            out[s] = row
        return out
    except Exception: return {}
_SR_SIG_ZH = {
    "OPERATING_LEVERAGE_CONFIRMED": "營業槓桿擴張", "FCF_POSITIVE_CONFIRMED": "自由現金流為正", "PREPAYMENT_RPO_CONFIRMED": "預收款與 RPO 支撐",
    "GROSS_MARGIN_EXPANDING": "毛利率擴張", "REVENUE_STEP_CHANGE": "單季營收跳躍變化", "GROSS_MARGIN_CONTRACTING": "毛利率收斂須觀察",
    "INVENTORY_OUTPACING_REVENUE": "庫存增速高於營收", "RECEIVABLES_OUTPACING_REVENUE": "應收增速高於營收", "CASH_CONVERSION_WEAK": "現金轉換待驗證",
    "EQUITY_CAPTURE_OVERHANG": "股權稀釋潛在壓抑", "ATM_CAPACITY_UNKNOWN": "ATM 額度未載明", "ATM_SALES_OVERHANG": "ATM 實際銷售壓抑",
    "AUDITOR_CHANGE_8K_401": "近期更換簽證會計師", "IMPAIRMENT_8K_206": "近期揭露重大減損",
    "ACQUISITION_UNQUANTIFIED": "近期重大併購待量化", "ACQUISITION_UNKNOWN": "併購揭露尚待釐清",
    "REVENUE_UNIT_NON_USD": "非美元營收基準",
    "LEAD_BULLWHIP_BLOCKED": "下游庫存偏高領先阻斷", "CURRENCY_SCALE_QUARANTINE": "報價幣別尺度待人工核對",
    "MA_INORGANIC_DISCOUNT": "高比重併購成長已折價", "MILESTONE_MIRAGE_CLAMP": "單季里程碑跳升已平滑",
    "GBX_TO_GBP_NORMALIZED": "倫敦便士報價已正規化",
}
_SR_FQ_ZH = {
    "SLOAN_ACCRUAL_HIGH": "應計比例偏高須檢視", "AR_DIVERGENCE": "應收增速背離", "INVENTORY_DIVERGENCE": "庫存增速背離",
    "MARGIN_ANOMALY": "毛利與應收須檢視", "INCREMENTAL_MARGIN_INFLECTION": "增量利益率改善",
    "GROSS_MARGIN_CONTRACTING": "毛利率收斂須觀察", "INVENTORY_OUTPACING_REVENUE": "庫存增速高於營收",
    "RECEIVABLES_OUTPACING_REVENUE": "應收增速高於營收", "CASH_CONVERSION_WEAK": "現金轉換待驗證",
    "AUDITOR_CHANGE_8K_401": "近期更換簽證會計師", "IMPAIRMENT_8K_206": "近期揭露重大減損",
    "LEAD_BULLWHIP_BLOCKED": "下游庫存偏高領先阻斷", "CURRENCY_SCALE_QUARANTINE": "報價幣別尺度待人工核對",
    "MA_INORGANIC_DISCOUNT": "高比重併購成長已折價", "MILESTONE_MIRAGE_CLAMP": "單季里程碑跳升已平滑",
}
_SR_DENY_PAT = r"成長分|機會分|評分|分數|爆發力|(?<!非)目標價|EPS\s*情境|[Mm]onopoly|2Y CAGR|(?<![A-Za-z_])[Ss]core(?![A-Za-z_])|target price|price target"
_SR_TIER3_RE = re.compile(r"tier[-\s_]?3|public_social_web|reddit|substack|hn_algolia|hacker\s*news|google_news|serenity_archive", re.I)
_SR_T3_TAGS = frozenset(("3", "tier3", "tier_3", "public_social_web"))
def _sr_is_t3(obj, txt=""):
    if isinstance(obj, dict) and (str(obj.get("tier") or "").lower() in _SR_T3_TAGS or str(obj.get("source_tier") or "").lower() in _SR_T3_TAGS): return True
    return bool(txt and _SR_TIER3_RE.search(txt))
def serenity_blocks(report):
    try:
        import active_pool; pool = active_pool.load(SCRATCH)
        if not pool: return None
        code_re, deny_re = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b"), re.compile(_SR_DENY_PAT)
        def clean(raw):
            if not isinstance(raw, str): return None
            s = re.sub(r"\s{2,}", " ", code_re.sub("", re.sub(r"[\r\n\t]+", " ", raw))).strip(" 、；;｜|：:,")
            return None if (not s or code_re.search(s) or deny_re.search(s)) else (s[:64].rstrip(" 、；;｜|：:,") or None)
        out = {}
        for m in (pool.get("members") or ())[:30]:
            if not isinstance(m, dict) or not m.get("symbol"): continue
            sym, au, ar = str(m["symbol"]).upper(), m.get("serenity_audit") or {}, str(m.get("archetype") or "")[:40]
            th, ec = str(au.get("thesis_type") or "")[:24], str(m.get("equity_capture") or au.get("equity_capture") or "NONE")[:32]
            if not (ar and th): continue
            op = [_SR_SIG_ZH.get(x, str(x))[:40] for x in (au.get("operating_signals") or ())[:4] if x]
            rf = [_SR_SIG_ZH.get(x, str(x))[:40] for x in (au.get("risk_flags") or ())[:4] if x]
            fl = [((f"{x.get('date', '')} {x.get('test', '')}".strip() if isinstance(x, dict) else str(x)))[:80] for x in (au.get("falsifiers") or ())[:2] if x]
            ue_raw = au.get("ue") or m.get("ue")
            if not ue_raw and (ud := au.get("unit_econ") or m.get("unit_econ")):
                ue_raw = ud if isinstance(ud, str) else (ud.get("summary_zh") or "、".join(f"{lbl} {v:.1f}%" for k, lbl in (("gross_margin_pct", "毛利率"), ("operating_margin_pct", "營益率"), ("incremental_margin_pct", "增量率")) if (v := finite_float(ud.get(k))) is not None) if isinstance(ud, dict) else None)
            if not ue_raw and op: ue_raw = "、".join(op[:3])
            fq_raw = au.get("fq") or m.get("fq")
            if not fq_raw and (fd := au.get("forensic") or m.get("forensic")):
                if isinstance(fd, str): fq_raw = fd
                elif isinstance(fd, dict):
                    ff = [str(x) for x in (fd.get("flags") or ()) if x]; neg = [x for x in ff if x != "INCREMENTAL_MARGIN_INFLECTION"]
                    if "MARGIN_ANOMALY" in neg or ("AR_DIVERGENCE" in neg and "GROSS_MARGIN_CONTRACTING" in (au.get("risk_flags") or ())): fq_raw = "毛利與應收須檢視"
                    elif neg: fq_raw = "、".join(_SR_FQ_ZH.get(x, _SR_SIG_ZH.get(x, x)) for x in neg[:2])
                    elif fd.get("sloan_accrual") is not None: fq_raw = "應計品質穩健、增量利益率改善" if "INCREMENTAL_MARGIN_INFLECTION" in ff else "應計品質穩健"
                    elif "INCREMENTAL_MARGIN_INFLECTION" in ff: fq_raw = "增量利益率改善"
            if not fq_raw and (rfs := [str(x) for x in (au.get("risk_flags") or ()) if str(x) in _SR_FQ_ZH]):
                fq_raw = "毛利與應收須檢視" if {"GROSS_MARGIN_CONTRACTING", "RECEIVABLES_OUTPACING_REVENUE"} <= set(rfs) else "、".join(_SR_FQ_ZH[x] for x in rfs[:2])
            lc_raw = None
            if isinstance(lc0 := au.get("lc") or m.get("lc"), str) and not (_sr_is_t3(au, lc0) or _sr_is_t3(m)): lc_raw = lc0
            elif isinstance(ld := au.get("lead") or m.get("lead") or au.get("supply_lead") or m.get("supply_lead") or au.get("lead_graph"), str) and not (_sr_is_t3(au, ld) or _sr_is_t3(m)): lc_raw = ld
            elif isinstance(ld, dict) and not _sr_is_t3(ld):
                raw_srcs = [s for s in (ld.get("sources") or ()) if isinstance(s, str) and s.strip()]
                srcs = [s.split("@", 1)[0].strip() for s in raw_srcs if not _SR_TIER3_RE.search(s)]
                if not (raw_srcs and not srcs):
                    if ld.get("bullwhip_blocked") or "LEAD_BULLWHIP_BLOCKED" in (ld.get("flags") or ()): lc_raw = "下游庫存增速偏高，領先訊號阻斷"
                    elif isinstance(ld.get("summary_zh"), str) and not _SR_TIER3_RE.search(ld["summary_zh"]): lc_raw = ld["summary_zh"]
                    elif (cf := finite_float(ld.get("lead_confidence"))) is not None and not isinstance(ld.get("lead_confidence"), bool):
                        lc_raw = (f"供應鏈領先正向（{'、'.join(srcs[:2])}）" if srcs else "供應鏈領先訊號正向") if cf > 0 else ((f"供應鏈上游轉弱（{'、'.join(srcs[:2])}）" if srcs else "供應鏈上游轉弱須留意") if cf < 0 else None)
            elif (cf := finite_float(au.get("lead_confidence") if au.get("lead_confidence") is not None else m.get("lead_confidence"))) is not None and not (_sr_is_t3(au) or _sr_is_t3(m)):
                lc_raw = "供應鏈領先訊號正向" if cf > 0 else ("供應鏈上游轉弱須留意" if cf < 0 else None)
            vg_raw = au.get("vg") or m.get("vg")
            if not vg_raw and isinstance(vd := au.get("valuation") or m.get("valuation") or au.get("multiples") or m.get("multiples"), dict):
                reg, ev_gp, ev_rev = str(vd.get("valuation_regime") or vd.get("mode") or ""), pos_float(vd.get("ev_ttm_gross_profit") or vd.get("ev_gp")), pos_float(vd.get("ev_ttm_revenue") or vd.get("ev_rev"))
                rw = finite_float(vd.get("runway_quarters") if vd.get("runway_quarters") is not None else (au.get("runway_quarters") if au.get("runway_quarters") is not None else m.get("runway_quarters")))
                vg_raw = f"EV/毛利 {ev_gp:.1f}倍｜歷史實績" if ev_gp else ((f"EV/營收 {ev_rev:.1f}倍｜無內在錨點（歷史實績）" if reg == "PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR" else f"EV/營收 {ev_rev:.1f}倍｜歷史實績") if ev_rev else ("EV/營收｜無內在錨點（歷史實績）" if reg == "PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR" else ("僅隱含預期反推｜歷史實績" if reg == "IMPLIED_EXPECTATION_ONLY" else (("現金流為正｜歷史實績" if rw >= 90 else f"現金跑道 {rw:.1f}季｜歷史實績") if rw is not None and rw >= 0 else None))))
            elif not vg_raw and (rw := finite_float(au.get("runway_quarters") if au.get("runway_quarters") is not None else m.get("runway_quarters"))) is not None and rw >= 0:
                vg_raw = "現金流為正｜歷史實績" if rw >= 90 else f"現金跑道 {rw:.1f}季｜歷史實績"
            rt_raw = au.get("rt") or m.get("rt") or au.get("next_check") or m.get("next_check") or (fl[0] if fl else None)
            extras = {k: cv for k, raw in (("ue", ue_raw), ("fq", fq_raw), ("lc", lc_raw), ("vg", vg_raw), ("rt", rt_raw)) if (cv := clean(raw))}
            out[sym] = {"ar": ar, "th": th, "ec": ec, **({"op": op} if op else {}), **({"rf": rf} if rf else {}), **({"fl": fl} if fl else {}), **extras}
        return out or None
    except Exception: return None
def view_model_lazy(report, option_bodies, ladders=None, extras=None, quotes=None, lookup=None, deep=None, badges=None, metrics=None, split=False, u4=None, serenity=None, deep_extra=None):
    try:
        zh = {}
        try:
            tickers = [str(r["ticker"]).upper() for r in report.get("universe", [])]
            zh = pub.build_zh_names.names_for(tickers, identity_path=SCRATCH / "data/cache/identity_shards_latest.json", names_path=SCRATCH / "data/cache/zh_names_latest.json", official_path=SCRATCH / "config/company-zh-names-v1.json")
            try: zh = vm_builder.english_name_fallback(zh, tickers, _rj(SCRATCH / "data/cache/identity_shards_latest.json"), pub.build_zh_names.listing_key, lookup)
            except (OSError, ValueError): pass
            try: zh = vm_builder.english_name_fallback(zh, tickers, None, pub.build_zh_names.listing_key, None, {str(v["ticker"]).upper(): str(v["title"]) for v in _rj(offslot.companyfacts_cache_dir(SCRATCH) / "company_tickers.json").values()})
            except (OSError, ValueError, KeyError, TypeError, AttributeError): pass
        except Exception: zh = {}
        return vm_builder.build_view_model_lazy(report, report_body=jd(report), option_lazy=option_bodies, zh_names=zh, ladders=ladders, extras=extras, quotes=quotes, lookup=lookup, deep=deep, badges=badges, metrics=metrics, split=split, u4=u4, evicted=evicted_rows(report), serenity=serenity, deep_extra=deep_extra)
    except Exception: return {}
def write_run(report, source_bytes, now_dt, lazy, salt=""):
    now = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"); pub.GENERATED_AT = pub.PUBLISHED_DATA_AS_OF = pub.PROMOTED_AT = pub.CLAIMED_AT = now
    tok = sha(source_bytes + salt.encode()); run_id = f"{now_dt:%Y%m%dT%H%M%SZ}-{tok[:12]}"; tx = tok[:32]; hold, macro = {"status": "INSUFFICIENT_EVIDENCE", "reason": "NO_QUALIFIED_LEGACY_PRICE_DATA"}, macro_body(now)
    bodies = {**{k: "[]" for k in ("v21:top20:latest", "source_views:latest", "source_plan:latest")}, "scores:latest": "{}", **{k: jd(hold) for k in ("reports:latest", "reports:morning:latest", "reports:evening:latest", "v213:source-federation:latest", "v213:source-independence:latest")},
              "last_successful_pipeline_timestamp": now, "v212:top20-report:latest": jd({**hold, "records": []}), "v213:top20-report:latest": jd(report), pub.MACRO_KEY: macro if macro is not None else jd(hold)}
    assert all(k in bodies for k in pub.OBJECT_KEYS if k != "v213:activation-claim")
    bodies["v213:activation-claim"] = jd({"schema_version": 1, "transaction_id": tx, "run_id": run_id, "payload_digests": {n: pub._sha(bodies[pub.PAYLOAD_OBJECT[n]]) for n in pub.PAYLOAD_NAMES}, "claimed_at": now})
    meta = {"run_id": run_id, "transaction_id": tx}; seal, sealdigest = pub.build_seal(bodies, meta, lazy or None); pointer = pub.pointer_text(meta, sealdigest)
    prefix, objects = f"snapshot:{run_id}:", {"blob:v1:" + pub._sha(b): b for b in (lazy or {}).values()}
    objects.update({prefix + k: bodies[k] for k in [*pub.OBJECT_KEYS, pub.MACRO_KEY]}); objects[prefix + pub.SEAL_KEY] = seal
    directory = SCRATCH / "data/v342-snapshots" / run_id
    if directory.exists(): raise RuntimeError("RUN_DIRECTORY_COLLISION")
    directory.mkdir(parents=True); (directory / "objects.json").write_text(jd(objects), encoding="utf-8"); (directory / "pointer.raw.json").write_text(pointer, encoding="utf-8")
    summary = {"schema": "V342_SEC_INSTALLED_SEAL_V1", "run_id": run_id, "object_count": len(objects), "eager_object_count": len(pub.OBJECT_KEYS) + 1, "option_blob_count": sum(1 for k in (lazy or {}) if k.startswith("v213:options")),
               "view_model_blob_count": sum(1 for k in (lazy or {}) if k.startswith("v213:vm:")), "seal_sha256": sealdigest, "macro_body_sealed": macro is not None, "macro_body_bytes": len(macro.encode("utf-8")) if macro is not None else 0,
               "report_sha256": sha(source_bytes), "real_kv_puts": 0, "real_cloudflare_calls": 0, "publish_authorized": False, "required_runtime_checks": "CADENCE_AND_ORIGINAL_SIGNED_ALLOWANCE_ACCOUNT_PUT_CAP"}
    (directory / "summary.json").write_text(jd(summary) + "\n", encoding="utf-8"); return directory, len(objects)
def main():
    source = OUT / "v342-sec-growth-report.json"; report = _rj(source)
    if report["schema"] != "V342_SEC_GROWTH_TOP20_V2" or report.get("published") is not True or len(report["ranks"]) != 20 or report.get("records") != report["ranks"]: raise ValueError("SEC_REPORT_INVALID")
    utc, data = datetime.now(timezone.utc).replace(microsecond=0), source.read_bytes(); opt_lazy, prices = option_lazy(report, utc), price_doc(utc); ext_on, px_on = cadence.v346_flag("V347_SEAL_EXTRAS"), cadence.v346_flag("V346_SEAL_PRICES")
    l13f, l13f_reason = blocks347.l13f(SCRATCH, utc) if ext_on else (None, "FLAG_OFF"); rot, rot_reason = blocks347.rotation(SCRATCH, utc) if ext_on else (None, "FLAG_OFF")
    try: import estimate_scorecard; sc, sc_reason = estimate_scorecard.summary(SCRATCH, utc), "OK"
    except Exception as error: sc, sc_reason = None, "SC_" + type(error).__name__
    import v352_r5_display as r5display; r5 = r5display.display(SCRATCH) if ext_on else None; gt20, gt20_reason = blocks347.global_top20(SCRATCH, utc) if ext_on else (None, "FLAG_OFF")
    extras = {k: v for k, v in (("l13f", l13f), ("rot", rot), ("sc", sc), ("r5", r5), ("gt20", gt20)) if v is not None}
    quotes, lookup, facts_mem, bars_cache = (vm_builder.quote_map(prices, [str(r["ticker"]) for r in report["universe"]], utc) if px_on else None), (nonus_lookup(report) if ext_on else None), {}, {}
    load_facts = lambda p: facts_mem.setdefault(str(p), _rj(p)); import ladder_inputs as _li; facts_idx = _li.facts_index(SCRATCH, utc); fund_map, tw_map = _nonsec_payload(utc)
    try: import v358_u4; quotes = v358_u4.add_yahoo_caps(quotes, prices, fund_map)
    except Exception: pass
    caps = {t: v["q"]["mc"] for t, v in (quotes or {}).items() if "mc" in v.get("q", {})}
    ev_map = evicted_rows(report)
    lk_rows = [r for r in (lookup or {}).get("rows", []) if str(r.get("s", "")).upper().endswith(yts.NON_SEC_SUFFIXES)]
    nonus_core = [s for s in sorted(ev_map or {}) if "." in s] + [str(r["s"]).upper() for r in lk_rows if r.get("src") in ("REVIEWED", "REVIEWED+ID_SHARD", "UNIVERSE", "ID_SHARD")]
    nonus_tail = _interleave_by_suffix(str(r["s"]).upper() for r in lk_rows)
    nonus_30 = list(dict.fromkeys([*nonus_core, *nonus_tail]))[:30]
    deep_tickers = list(dict.fromkeys([str(r["ticker"]).upper() for r in report["universe"]] + nonus_30))
    deep = blocks349.deep_cards(SCRATCH, utc, deep_tickers, caps, opt_lazy, hv_blocks(report, prices, bars_cache=bars_cache, tickers=deep_tickers)) if ext_on else None
    badges, metrics, split = {t: b for t, dc in (deep or {}).items() if (b := blocks349.badges(dc))}, metric_blocks(report, utc, prices, index=facts_idx, fund=fund_map, load=load_facts), cadence.v346_flag("V351_SPLIT_COMPANY")
    vm_lazy = view_model_lazy(report, opt_lazy, ladder_blocks(report, utc, prices, fund=fund_map, index=facts_idx, tw=tw_map, load=load_facts, bars_cache=bars_cache), extras, quotes, lookup, deep, badges, metrics, split, u4_blocks(report, utc, metrics, prices, index=facts_idx, fund=fund_map, tw=tw_map, load=load_facts), serenity=serenity_blocks(report) if ext_on else None, deep_extra=set(deep_tickers))
    lazy = {**opt_lazy, **vm_lazy, **(price_lazy(utc, doc=prices) if px_on else {})}; primary, count = write_run(report, data, utc, lazy)
    latest = {"local_seal_relative": str(primary.relative_to(SCRATCH)), "local_object_count": count, "real_puts": 0}
    if lazy: latest["fallback_seal_relative"] = str(write_run(report, data, utc, {}, salt="V343-NO-OPTIONS")[0].relative_to(SCRATCH))
    OUT.mkdir(parents=True, exist_ok=True); (OUT / "v342-seal-latest.json").write_text(jd(latest) + "\n", encoding="utf-8")
    print(json.dumps({"status": "SEALED_OFFLINE_HOLD", "eager": len(pub.OBJECT_KEYS) + 1, "local_objects": count, "option_keys": len(opt_lazy), "view_model_keys": len(vm_lazy), "l13f": l13f_reason, "rot": rot_reason, "sc": sc_reason, "r5": r5 is not None, "metrics": 0 if metrics is None else len(metrics), "split": split, "real_puts": 0}))
if __name__ == "__main__": main()
