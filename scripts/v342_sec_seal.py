#!/usr/bin/env python3
from __future__ import annotations
import functools, json, re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from core_primitives import finite_float, parse_utc_iso, pos_float, sha256_hex as sha
import publish_sealed_snapshot as pub, v342_cadence as cadence, v345_collect as offslot, v345_view_models as vm_builder, v347_seal_blocks as blocks347, v349_seal_blocks as blocks349, yahoo_timeseries as yts
SCRATCH = Path(__file__).resolve().parents[1]; OUT = SCRATCH / "data/v342-sec-core/output"; OPTIONS_FILE, OPTIONS_FILTERED = SCRATCH / "data/v342-options/market_quotes_options.json", OUT / "v342-options-filtered.json"; PRICE_CACHE_FILE, PRICE_BLOB_MAX_BYTES, OPTION_BLOB_MAX_BYTES, MACRO_BODY_MAX_BYTES = SCRATCH / "data/cache/prices/latest.json", 100_000, 100_000, 100_000; OPTION_KEYS, OPTION_SHARD_KEYS = ("v213:options:v2", "v213:options-coverage:v1"), ("v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2"); jd, _rj = lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False), lambda p: json.loads(Path(p).read_text(encoding="utf-8"))
def _try(fn, default=None, exc=Exception):
    try: return fn()
    except exc: return default() if callable(default) else default
def _safe(default=None):
    def _d(fn):
        @functools.wraps(fn)
        def _w(*a, **kw): return _try(lambda: fn(*a, **kw), default)
        return _w
    return _d
def _req(ok, msg="INVALID", cls=ValueError):
    if not ok: raise cls(msg)
def _ev_day(report): return date.fromisoformat(str(report["generated_at"])[:10]) if report.get("generated_at") else date.today()
def _priority_nonus(report):
    seen, out = set(), []
    def _add(sym):
        if (s := str(sym or "").strip().upper()) and "." in s and s not in seen: seen.add(s); out.append(s)
    for r in report.get("universe") or (): _add(r.get("ticker"))
    _try(lambda: [_add((it or {}).get("symbol")) for sec in ("cashtags", "names") for it in (_rj(SCRATCH / "config/serenity-ticker-map-v1.json").get(sec) or {}).values()], exc=(OSError, ValueError, TypeError, AttributeError))
    def _ap():
        import active_pool; [_add(s) for s in (*sorted(active_pool.evicted(SCRATCH, _ev_day(report))), *active_pool.global_symbols(SCRATCH))]
    _try(_ap); return out
def _interleave_by_suffix(symbols):
    buckets, suf_map = {}, {".TWO": ".TW", ".KQ": ".KS", ".DE": ".EU", ".PA": ".EU", ".AS": ".EU", ".MI": ".EU", ".BR": ".EU"}
    for raw in symbols:
        if "." in (s := str(raw or "").strip().upper()): suf = "." + s.rsplit(".", 1)[1]; buckets.setdefault(suf_map.get(suf, suf), []).append(s)
    return [b[i] for i in range(max((len(v) for v in buckets.values()), default=0)) for b in buckets.values() if i < len(b)]
def option_scope(report):
    keep = {r["ticker"].upper() for r in report["universe"]} | _try(lambda: {str(r["adr"]).upper() for r in _rj(SCRATCH / "config/option-adr-map-v1.json")["listings"].values()}, set, (OSError, ValueError, KeyError, TypeError))
    def _ap():
        import active_pool; return {s for s in sorted(active_pool.evicted(SCRATCH, _ev_day(report))) if "." not in s}
    return keep | _try(_ap, set)
def option_priority(report, keys): order, cohort, p_nonus = {r["ticker"].upper(): i for i, r in enumerate(report["ranks"])}, {r["ticker"].upper() for r in report["universe"]}, {s: i for i, s in enumerate(_priority_nonus(report))}; return sorted(keys, key=lambda k: ((0, order[u]) if (u := str(k).upper()) in order else (1, 0) if "." not in u else (2, 0) if u in cohort else (3, p_nonus[u]) if u in p_nonus else (4, 0), str(k)))
@_safe(dict)
def option_lazy(report, now):
    doc, keep = _rj(OPTIONS_FILE), option_scope(report); all_opts = {k: v for k, v in doc["options"].items() if str(k).upper() in keep or str(k).upper().endswith(".ST")}; rem, lazy = option_priority(report, all_opts), {}; OUT.mkdir(parents=True, exist_ok=True)
    def _fit(ks):
        if not ks: return None
        doc["options"] = {x: all_opts[x] for x in ks}; OPTIONS_FILTERED.write_text(jd(doc), encoding="utf-8"); return b if (b := pub.lazy_market_bodies(OPTIONS_FILTERED, now).get("v213:options:v2")) and len(b.encode("utf-8")) <= OPTION_BLOB_MAX_BYTES else None
    for idx, sk in enumerate(OPTION_SHARD_KEYS):
        if not rem: break
        body = _fit(rem)
        if body is None and len(rem) > 1:
            doc["options"] = {x: all_opts[x] for x in rem}; OPTIONS_FILTERED.write_text(jd(doc), encoding="utf-8")
            if pub.lazy_market_bodies(OPTIONS_FILTERED, now).get("v213:options:v2"):
                lo, hi, best = 1, len(rem) - 1, None
                while lo <= hi:
                    if (got := _fit(rem[:(mid := (lo + hi) // 2)])) is not None: best, lo = got, mid + 1
                    else: hi = mid - 1
                body = best
        if not body:
            if idx == 0: return {}
            break
        lazy[sk] = body; kept = set(json.loads(body)["options"]); rem = [k for k in rem if k not in kept]
    lazy.update(pub.lazy_options_coverage_body(lazy["v213:options:v2"], now, tuple(lazy[k] for k in OPTION_SHARD_KEYS[1:] if k in lazy))); cov = lazy.get("v213:options-coverage:v1"); return {} if (cov is None or len(cov.encode("utf-8")) > OPTION_BLOB_MAX_BYTES or any(len(b.encode("utf-8")) > OPTION_BLOB_MAX_BYTES for b in lazy.values())) else lazy
@_safe(dict)
def hv_blocks(report, prices, bars_cache=None, tickers=None):
    import v358_u4
    return v358_u4.hv_blocks(SCRATCH, prices, list(dict.fromkeys([*(str(r["ticker"]) for r in report["universe"]), *(str(t).upper() for t in (tickers or ()))])), bars_cache=bars_cache)
@_safe()
def price_doc(now, path=None): import build_t05_prices_fx as t05, public_prices_provider_gate as pgate; tgt = Path(path) if path is not None else PRICE_CACHE_FILE; return _rj(tgt) if pgate.price_provider_admitted(t05.PROVIDER_ID, SCRATCH, today=now.astimezone(timezone.utc).date()) and tgt.is_file() else None
@_safe(dict)
def price_lazy(now, path=None, doc=None):
    import build_t05_prices_fx as t05
    if (doc := doc if doc is not None else price_doc(now, path)) is None: return {}
    shards, _ = t05.build_sealed_price_shards(doc, now, max_bytes=PRICE_BLOB_MAX_BYTES); return {} if any(len(b.encode("utf-8")) > PRICE_BLOB_MAX_BYTES for b in shards.values()) else shards
macro_file = lambda: SCRATCH / "data/v342-macro/industry_rotation_latest.json"
@_safe()
def macro_body(now_stamp):
    builder, now_dt = pub.macro_builder, parse_utc_iso(now_stamp); cached = offslot.load_fresh_cache(SCRATCH, "macro_industry", now_dt)
    if cached is not None and isinstance(cached.get("payload"), dict): (tp := OUT / "v345-macro-cached-rotation.json").parent.mkdir(parents=True, exist_ok=True); tp.write_text(jd(cached["payload"]), encoding="utf-8"); cands, deep, rot = builder.load_rotation_candidates(tp)
    else: cands, deep, rot = builder.load_rotation_candidates(macro_file())
    if rot is None: return None
    scoped, (qual, disq) = {k: v for k, v in rot.items() if k != "company_ranking"}, builder.evaluate_candidates(cands); import macro_top5_history; hist = macro_top5_history.update(SCRATCH / "data/v342-macro/top5_history.json", [{"id": c["industry_id"], "name": c["industry_name"]} for c in qual[:5]], scoped.get("industries") or [], (now_dt + timedelta(hours=8)).strftime("%Y-%m-%d"), {c["industry_id"] for c in qual}); return next((body for rows, analyses in ((qual, deep), (qual, {c["industry_id"]: deep[c["industry_id"]] for c in qual[:5] if c["industry_id"] in deep}), (qual, {}), (qual[:5], {})) if len((body := jd(builder.build_macro_overview_output(rows, disq, deep_analyses=analyses, rotation=scoped, generated_at=now_stamp, rotation_history=hist))).encode("utf-8")) <= MACRO_BODY_MAX_BYTES), None)
@_safe(lambda: (None, {}))
def _nonsec_payload(now): doc = offslot.load_fresh_cache(SCRATCH, "nonsec_fundamentals", now, max_age_hours=96.0); p = doc["payload"] if doc else {}; return ({str(s).upper(): v for s, v in (p.get("symbols") or {}).items()} if doc else None), {str(s).upper(): v for s, v in (p.get("tw") or {}).items()}
fundamentals_cache = lambda now: _nonsec_payload(now)[0]
@_safe(dict)
def ladder_blocks(report, now, prices=None, fund=None, index=None, tw=None, load=None, bars_cache=None):
    if not cadence.v346_flag("V346_SEAL_LADDERS"): return {}
    import estimate_ladders as ladders, estimate_scorecard, ladder_inputs; return estimate_scorecard.attach(ladders.build_all(ladder_inputs.build_inputs(report, SCRATCH, now, prices, fund if fund is not None else fundamentals_cache(now), index=index, tw=tw, load=load, bars_cache=bars_cache), now.date())["blocks"], SCRATCH, now)
@_safe()
def u4_blocks(report, now, metrics, prices=None, index=None, fund=None, tw=None, load=None):
    import ladder_inputs, v358_u4
    if fund is None and tw is None: fund, tw = _nonsec_payload(now)
    return v358_u4.build(report["universe"], index if index is not None else ladder_inputs.facts_index(SCRATCH, now), metrics, fund or {}, tw or {}, now.date(), load, v358_u4.adr_parents(SCRATCH), ((prices or {}).get("fx") or {}).get("rates")) or None
@_safe()
def metric_blocks(report, now, prices, index=None, fund=None, load=None):
    if not cadence.v346_flag("V351_SEAL_METRICS"): return None
    import v351_metrics
    import ladder_inputs
    return v351_metrics.build([str(r["ticker"]) for r in report["universe"]], index if index is not None else ladder_inputs.facts_index(SCRATCH, now), prices if vm_builder.quote_map(prices, [], now) is not None else None, now.date(), load=load, fund=fund if fund is not None else fundamentals_cache(now)) or None
@_safe()
def nonus_lookup(report):
    import nonus_lookup_t13 as t13; ident = _try(lambda: _rj(SCRATCH / "data/cache/identity_shards_latest.json"), exc=(OSError, ValueError))
    def _ap():
        import active_pool
        if (pool := active_pool.load(SCRATCH)) is None: return [], False
        m_n = [str(m["symbol"]).upper() for m in pool.get("members") or () if isinstance(m, dict) and "." in str(m.get("symbol") or "")]; ev_n = [s for s in sorted(active_pool.evicted(SCRATCH, _ev_day(report))) if "." in s]; sn = set(m_n) | set(ev_n); return [*m_n, *ev_n, *_interleave_by_suffix(s for s in active_pool.global_symbols(SCRATCH) if s not in sn)], True
    extra, use_num = _try(_ap, ([], False)); return t13.build([str(r["ticker"]) for r in report["universe"]], ident, _rj(SCRATCH / "config/serenity-ticker-map-v1.json"), extra_symbols=extra or None, numeric_aliases=use_num)
@_safe(dict)
def evicted_rows(report):
    import active_pool, core_primitives as cp; live, out = {str(x["ticker"]).upper() for x in report["universe"]}, {}
    for s, r in active_pool.evicted(SCRATCH, date.fromisoformat(str(report["generated_at"])[:10])).items():
        if s in live: continue
        row = {"ev": r["evicted_on"], "rk": r.get("last_rank"), "v": r.get("last_score"), "n": str(r.get("name") or "")[:40]}
        if gr := (r.get("gate_reason") or r.get("reason")): row["rsn"] = ("PHASE_GATE_EXITED" if gr == "PHASE_BROKEN" else str(gr))[:40]
        for dk, sk, lim in (("ec", "equity_capture", 32), ("ar", "archetype", 40), ("fl", "falsifier", 80)):
            if v := r.get(sk): row[dk] = str(v)[:lim]
        for dk, sk in (("yoy", "yoy"), ("sy", "shares_yoy"), ("gm", "gross_margin")):
            if (fv := cp.finite_float(r.get(sk))) is not None and -100 < fv < 10_000: row[dk] = round(fv, 4)
        out[s] = row
    return out
_SR_SIG_ZH = {"OPERATING_LEVERAGE_CONFIRMED": "營業槓桿擴張", "FCF_POSITIVE_CONFIRMED": "自由現金流為正", "PREPAYMENT_RPO_CONFIRMED": "預收款與 RPO 支撐", "GROSS_MARGIN_EXPANDING": "毛利率擴張", "REVENUE_STEP_CHANGE": "單季營收跳躍變化", "GROSS_MARGIN_CONTRACTING": "毛利率收斂須觀察", "INVENTORY_OUTPACING_REVENUE": "庫存增速高於營收", "RECEIVABLES_OUTPACING_REVENUE": "應收增速高於營收", "CASH_CONVERSION_WEAK": "現金轉換待驗證", "EQUITY_CAPTURE_OVERHANG": "股權稀釋潛在壓抑", "ATM_CAPACITY_UNKNOWN": "ATM 額度未載明", "ATM_SALES_OVERHANG": "ATM 實際銷售壓抑", "AUDITOR_CHANGE_8K_401": "近期更換簽證會計師", "IMPAIRMENT_8K_206": "近期揭露重大減損", "ACQUISITION_UNQUANTIFIED": "近期重大併購待量化", "ACQUISITION_UNKNOWN": "併購揭露尚待釐清", "REVENUE_UNIT_NON_USD": "非美元營收基準", "LEAD_BULLWHIP_BLOCKED": "下游庫存偏高領先阻斷", "CURRENCY_SCALE_QUARANTINE": "報價幣別尺度待人工核對", "MA_INORGANIC_DISCOUNT": "高比重併購成長已折價", "MILESTONE_MIRAGE_CLAMP": "單季里程碑跳升已平滑", "GBX_TO_GBP_NORMALIZED": "倫敦便士報價已正規化"}; _SR_FQ_ZH = {**{k: _SR_SIG_ZH[k] for k in ("GROSS_MARGIN_CONTRACTING", "INVENTORY_OUTPACING_REVENUE", "RECEIVABLES_OUTPACING_REVENUE", "CASH_CONVERSION_WEAK", "AUDITOR_CHANGE_8K_401", "IMPAIRMENT_8K_206", "LEAD_BULLWHIP_BLOCKED", "CURRENCY_SCALE_QUARANTINE", "MA_INORGANIC_DISCOUNT", "MILESTONE_MIRAGE_CLAMP")}, "SLOAN_ACCRUAL_HIGH": "應計比例偏高須檢視", "AR_DIVERGENCE": "應收增速背離", "INVENTORY_DIVERGENCE": "庫存增速背離", "MARGIN_ANOMALY": "毛利與應收須檢視", "INCREMENTAL_MARGIN_INFLECTION": "增量利益率改善"}
_SR_DENY_PAT, _SR_TIER3_RE, _SR_T3_TAGS = r"成長分|機會分|評分|分數|爆發力|(?<!非)目標價|EPS\s*情境|[Mm]onopoly|2Y CAGR|(?<![A-Za-z_])[Ss]core(?![A-Za-z_])|target price|price target", re.compile(r"tier[-\s_]?3|public_social_web|reddit|substack|hn_algolia|hacker\s*news|google_news|serenity_archive", re.I), frozenset(("3", "tier3", "tier_3", "public_social_web")); _sr_is_t3 = lambda obj, txt="": (isinstance(obj, dict) and (str(obj.get("tier") or "").lower() in _SR_T3_TAGS or str(obj.get("source_tier") or "").lower() in _SR_T3_TAGS)) or bool(txt and _SR_TIER3_RE.search(txt))
@_safe()
def serenity_blocks(report):
    import active_pool
    if not (pool := active_pool.load(SCRATCH)): return None
    code_re, deny_re, out = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b"), re.compile(_SR_DENY_PAT), {}; clean = lambda raw: (lambda s: None if (not s or code_re.search(s) or deny_re.search(s)) else (s[:64].rstrip(" 、；;｜|：:,") or None))(re.sub(r"\s{2,}", " ", code_re.sub("", re.sub(r"[\r\n\t]+", " ", raw))).strip(" 、；;｜|：:,")) if isinstance(raw, str) else None; rway = lambda rw: ("現金流為正｜歷史實績" if rw >= 90 else f"現金跑道 {rw:.1f}季｜歷史實績") if rw is not None and rw >= 0 else None
    for m in (pool.get("members") or ())[:30]:
        if not isinstance(m, dict) or not m.get("symbol"): continue
        sym, au, ar = str(m["symbol"]).upper(), m.get("serenity_audit") or {}, str(m.get("archetype") or "")[:40]; th, ec = str(au.get("thesis_type") or "")[:24], str(m.get("equity_capture") or au.get("equity_capture") or "NONE")[:32]
        if not (ar and th): continue
        op, rf = [_SR_SIG_ZH.get(x, str(x))[:40] for x in (au.get("operating_signals") or ())[:4] if x], [_SR_SIG_ZH.get(x, str(x))[:40] for x in (au.get("risk_flags") or ())[:4] if x]; fl = [((f"{x.get('date', '')} {x.get('test', '')}".strip() if isinstance(x, dict) else str(x)))[:80] for x in (au.get("falsifiers") or ())[:2] if x]; ue_raw = au.get("ue") or m.get("ue")
        if not ue_raw and (ud := au.get("unit_econ") or m.get("unit_econ")): ue_raw = ud if isinstance(ud, str) else (ud.get("summary_zh") or "、".join(f"{lbl} {v:.1f}%" for k, lbl in (("gross_margin_pct", "毛利率"), ("operating_margin_pct", "營益率"), ("incremental_margin_pct", "增量率")) if (v := finite_float(ud.get(k))) is not None) if isinstance(ud, dict) else None)
        if not ue_raw and op: ue_raw = "、".join(op[:3])
        fq_raw = au.get("fq") or m.get("fq")
        if not fq_raw and (fd := au.get("forensic") or m.get("forensic")):
            if isinstance(fd, str): fq_raw = fd
            elif isinstance(fd, dict): ff = [str(x) for x in (fd.get("flags") or ()) if x]; neg = [x for x in ff if x != "INCREMENTAL_MARGIN_INFLECTION"]; inc = "INCREMENTAL_MARGIN_INFLECTION" in ff; fq_raw = "毛利與應收須檢視" if ("MARGIN_ANOMALY" in neg or ("AR_DIVERGENCE" in neg and "GROSS_MARGIN_CONTRACTING" in (au.get("risk_flags") or ()))) else "、".join(_SR_FQ_ZH.get(x, _SR_SIG_ZH.get(x, x)) for x in neg[:2]) if neg else (("應計品質穩健、增量利益率改善" if inc else "應計品質穩健") if fd.get("sloan_accrual") is not None else ("增量利益率改善" if inc else None))
        if not fq_raw and (rfs := [str(x) for x in (au.get("risk_flags") or ()) if str(x) in _SR_FQ_ZH]): fq_raw = "毛利與應收須檢視" if {"GROSS_MARGIN_CONTRACTING", "RECEIVABLES_OUTPACING_REVENUE"} <= set(rfs) else "、".join(_SR_FQ_ZH[x] for x in rfs[:2])
        lc_raw = None
        if isinstance(lc0 := au.get("lc") or m.get("lc"), str) and not (_sr_is_t3(au, lc0) or _sr_is_t3(m)): lc_raw = lc0
        elif isinstance(ld := au.get("lead") or m.get("lead") or au.get("supply_lead") or m.get("supply_lead") or au.get("lead_graph"), str) and not (_sr_is_t3(au, ld) or _sr_is_t3(m)): lc_raw = ld
        elif isinstance(ld, dict) and not _sr_is_t3(ld):
            raw_srcs = [s for s in (ld.get("sources") or ()) if isinstance(s, str) and s.strip()]; srcs = [s.split("@", 1)[0].strip() for s in raw_srcs if not _SR_TIER3_RE.search(s)]
            if not (raw_srcs and not srcs):
                if ld.get("bullwhip_blocked") or "LEAD_BULLWHIP_BLOCKED" in (ld.get("flags") or ()): lc_raw = "下游庫存增速偏高，領先訊號阻斷"
                elif isinstance(ld.get("summary_zh"), str) and not _SR_TIER3_RE.search(ld["summary_zh"]): lc_raw = ld["summary_zh"]
                elif (cf := finite_float(ld.get("lead_confidence"))) is not None and not isinstance(ld.get("lead_confidence"), bool) and cf != 0: lc_raw = (f"供應鏈領先正向（{'、'.join(srcs[:2])}）" if srcs else "供應鏈領先訊號正向") if cf > 0 else (f"供應鏈上游轉弱（{'、'.join(srcs[:2])}）" if srcs else "供應鏈上游轉弱須留意")
        elif (cf := finite_float(au.get("lead_confidence") if au.get("lead_confidence") is not None else m.get("lead_confidence"))) is not None and not (_sr_is_t3(au) or _sr_is_t3(m)) and cf != 0: lc_raw = "供應鏈領先訊號正向" if cf > 0 else "供應鏈上游轉弱須留意"
        vg_raw, rw_raw = au.get("vg") or m.get("vg"), (au.get("runway_quarters") if au.get("runway_quarters") is not None else m.get("runway_quarters"))
        if not vg_raw and isinstance(vd := au.get("valuation") or m.get("valuation") or au.get("multiples") or m.get("multiples"), dict): reg, ev_gp, ev_rev, rw = str(vd.get("valuation_regime") or vd.get("mode") or ""), pos_float(vd.get("ev_ttm_gross_profit") or vd.get("ev_gp")), pos_float(vd.get("ev_ttm_revenue") or vd.get("ev_rev")), finite_float(vd.get("runway_quarters") if vd.get("runway_quarters") is not None else rw_raw); vg_raw = f"EV/毛利 {ev_gp:.1f}倍｜歷史實績" if ev_gp else ((f"EV/營收 {ev_rev:.1f}倍｜無內在錨點（歷史實績）" if reg == "PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR" else f"EV/營收 {ev_rev:.1f}倍｜歷史實績") if ev_rev else ("EV/營收｜無內在錨點（歷史實績）" if reg == "PRE_COMMERCIAL_NO_FUNDAMENTAL_ANCHOR" else ("僅隱含預期反推｜歷史實績" if reg == "IMPLIED_EXPECTATION_ONLY" else rway(rw))))
        elif not vg_raw: vg_raw = rway(finite_float(rw_raw))
        rt_raw = au.get("rt") or m.get("rt") or au.get("next_check") or m.get("next_check") or (fl[0] if fl else None); out[sym] = {"ar": ar, "th": th, "ec": ec, **({"op": op} if op else {}), **({"rf": rf} if rf else {}), **({"fl": fl} if fl else {}), **{k: cv for k, raw in (("ue", ue_raw), ("fq", fq_raw), ("lc", lc_raw), ("vg", vg_raw), ("rt", rt_raw)) if (cv := clean(raw))}}
    return out or None
@_safe(dict)
def view_model_lazy(report, option_bodies, ladders=None, extras=None, quotes=None, lookup=None, deep=None, badges=None, metrics=None, split=False, u4=None, serenity=None, deep_extra=None):
    def _zh(): tickers = [str(r["ticker"]).upper() for r in report.get("universe", [])]; zh = pub.build_zh_names.names_for(tickers, identity_path=SCRATCH / "data/cache/identity_shards_latest.json", names_path=SCRATCH / "data/cache/zh_names_latest.json", official_path=SCRATCH / "config/company-zh-names-v1.json"); zh = _try(lambda: vm_builder.english_name_fallback(zh, tickers, _rj(SCRATCH / "data/cache/identity_shards_latest.json"), pub.build_zh_names.listing_key, lookup), zh, (OSError, ValueError)); return _try(lambda: vm_builder.english_name_fallback(zh, tickers, None, pub.build_zh_names.listing_key, None, {str(v["ticker"]).upper(): str(v["title"]) for v in _rj(offslot.companyfacts_cache_dir(SCRATCH) / "company_tickers.json").values()}), zh, (OSError, ValueError, KeyError, TypeError, AttributeError))
    return vm_builder.build_view_model_lazy(report, report_body=jd(report), option_lazy=option_bodies, zh_names=_try(_zh, dict), ladders=ladders, extras=extras, quotes=quotes, lookup=lookup, deep=deep, badges=badges, metrics=metrics, split=split, u4=u4, evicted=evicted_rows(report), serenity=serenity, deep_extra=deep_extra)
def write_run(report, source_bytes, now_dt, lazy, salt=""):
    now = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"); pub.GENERATED_AT = pub.PUBLISHED_DATA_AS_OF = pub.PROMOTED_AT = pub.CLAIMED_AT = now; tok = sha(source_bytes + salt.encode()); run_id, tx, hold, macro = f"{now_dt:%Y%m%dT%H%M%SZ}-{tok[:12]}", tok[:32], {"status": "INSUFFICIENT_EVIDENCE", "reason": "NO_QUALIFIED_LEGACY_PRICE_DATA"}, macro_body(now); bodies = {**{k: "[]" for k in ("v21:top20:latest", "source_views:latest", "source_plan:latest")}, "scores:latest": "{}", **{k: jd(hold) for k in ("reports:latest", "reports:morning:latest", "reports:evening:latest", "v213:source-federation:latest", "v213:source-independence:latest")}, "last_successful_pipeline_timestamp": now, "v212:top20-report:latest": jd({**hold, "records": []}), "v213:top20-report:latest": jd(report), pub.MACRO_KEY: macro if macro is not None else jd(hold)}; assert all(k in bodies for k in pub.OBJECT_KEYS if k != "v213:activation-claim"); bodies["v213:activation-claim"] = jd({"schema_version": 1, "transaction_id": tx, "run_id": run_id, "payload_digests": {n: pub._sha(bodies[pub.PAYLOAD_OBJECT[n]]) for n in pub.PAYLOAD_NAMES}, "claimed_at": now}); meta = {"run_id": run_id, "transaction_id": tx}; seal, sealdigest = pub.build_seal(bodies, meta, lazy or None); pointer = pub.pointer_text(meta, sealdigest); prefix, objects = f"snapshot:{run_id}:", {"blob:v1:" + pub._sha(b): b for b in (lazy or {}).values()}; objects.update({prefix + k: bodies[k] for k in [*pub.OBJECT_KEYS, pub.MACRO_KEY]}); objects[prefix + pub.SEAL_KEY] = seal; directory = SCRATCH / "data/v342-snapshots" / run_id; _req(not directory.exists(), "RUN_DIRECTORY_COLLISION", RuntimeError); directory.mkdir(parents=True); (directory / "objects.json").write_text(jd(objects), encoding="utf-8"); (directory / "pointer.raw.json").write_text(pointer, encoding="utf-8"); summary = {"schema": "V342_SEC_INSTALLED_SEAL_V1", "run_id": run_id, "object_count": len(objects), "eager_object_count": len(pub.OBJECT_KEYS) + 1, "option_blob_count": sum(1 for k in (lazy or {}) if k.startswith("v213:options")), "view_model_blob_count": sum(1 for k in (lazy or {}) if k.startswith("v213:vm:")), "seal_sha256": sealdigest, "macro_body_sealed": macro is not None, "macro_body_bytes": len(macro.encode("utf-8")) if macro is not None else 0, "report_sha256": sha(source_bytes), "real_kv_puts": 0, "real_cloudflare_calls": 0, "publish_authorized": False, "required_runtime_checks": "CADENCE_AND_ORIGINAL_SIGNED_ALLOWANCE_ACCOUNT_PUT_CAP"}; (directory / "summary.json").write_text(jd(summary) + "\n", encoding="utf-8"); return directory, len(objects)
def main():
    source = OUT / "v342-sec-growth-report.json"; report = _rj(source); _req(report["schema"] == "V342_SEC_GROWTH_TOP20_V2" and report.get("published") is True and len(report["ranks"]) == 20 and report.get("records") == report["ranks"], "SEC_REPORT_INVALID"); utc, data = datetime.now(timezone.utc).replace(microsecond=0), source.read_bytes(); opt_lazy, prices = option_lazy(report, utc), price_doc(utc); ext_on, px_on = cadence.v346_flag("V347_SEAL_EXTRAS"), cadence.v346_flag("V346_SEAL_PRICES"); l13f, l13f_reason = blocks347.l13f(SCRATCH, utc) if ext_on else (None, "FLAG_OFF"); rot, rot_reason = blocks347.rotation(SCRATCH, utc) if ext_on else (None, "FLAG_OFF")
    try: import estimate_scorecard; sc, sc_reason = estimate_scorecard.summary(SCRATCH, utc), "OK"
    except Exception as error: sc, sc_reason = None, "SC_" + type(error).__name__
    import v352_r5_display as r5display; r5 = r5display.display(SCRATCH) if ext_on else None; gt20, gt20_reason = blocks347.global_top20(SCRATCH, utc) if ext_on else (None, "FLAG_OFF"); extras = {k: v for k, v in (("l13f", l13f), ("rot", rot), ("sc", sc), ("r5", r5), ("gt20", gt20)) if v is not None}; quotes, lookup, facts_mem, bars_cache = (vm_builder.quote_map(prices, [str(r["ticker"]) for r in report["universe"]], utc) if px_on else None), (nonus_lookup(report) if ext_on else None), {}, {}; load_facts = lambda p: facts_mem.setdefault(str(p), _rj(p)); import ladder_inputs as _li; facts_idx = _li.facts_index(SCRATCH, utc); fund_map, tw_map = _nonsec_payload(utc)
    try: import v358_u4; quotes = v358_u4.add_yahoo_caps(quotes, prices, fund_map)
    except Exception: pass
    caps = {t: v["q"]["mc"] for t, v in (quotes or {}).items() if "mc" in v.get("q", {})}; ev_map, lk_rows = evicted_rows(report), [r for r in (lookup or {}).get("rows", []) if str(r.get("s", "")).upper().endswith(yts.NON_SEC_SUFFIXES)]; nonus_core = [s for s in sorted(ev_map or {}) if "." in s] + [str(r["s"]).upper() for r in lk_rows if r.get("src") in ("REVIEWED", "REVIEWED+ID_SHARD", "UNIVERSE", "ID_SHARD")]; nonus_30 = list(dict.fromkeys([*nonus_core, *_interleave_by_suffix(str(r["s"]).upper() for r in lk_rows)]))[:30]; deep_tickers = list(dict.fromkeys([str(r["ticker"]).upper() for r in report["universe"]] + nonus_30)); deep = blocks349.deep_cards(SCRATCH, utc, deep_tickers, caps, opt_lazy, hv_blocks(report, prices, bars_cache=bars_cache, tickers=deep_tickers)) if ext_on else None; badges, metrics, split = {t: b for t, dc in (deep or {}).items() if (b := blocks349.badges(dc))}, metric_blocks(report, utc, prices, index=facts_idx, fund=fund_map, load=load_facts), cadence.v346_flag("V351_SPLIT_COMPANY"); vm_lazy = view_model_lazy(report, opt_lazy, ladder_blocks(report, utc, prices, fund=fund_map, index=facts_idx, tw=tw_map, load=load_facts, bars_cache=bars_cache), extras, quotes, lookup, deep, badges, metrics, split, u4_blocks(report, utc, metrics, prices, index=facts_idx, fund=fund_map, tw=tw_map, load=load_facts), serenity=serenity_blocks(report) if ext_on else None, deep_extra=set(deep_tickers)); lazy = {**opt_lazy, **vm_lazy, **(price_lazy(utc, doc=prices) if px_on else {})}; primary, count = write_run(report, data, utc, lazy); latest = {"local_seal_relative": str(primary.relative_to(SCRATCH)), "local_object_count": count, "real_puts": 0}
    if lazy: latest["fallback_seal_relative"] = str(write_run(report, data, utc, {}, salt="V343-NO-OPTIONS")[0].relative_to(SCRATCH))
    OUT.mkdir(parents=True, exist_ok=True); (OUT / "v342-seal-latest.json").write_text(jd(latest) + "\n", encoding="utf-8"); print(json.dumps({"status": "SEALED_OFFLINE_HOLD", "eager": len(pub.OBJECT_KEYS) + 1, "local_objects": count, "option_keys": len(opt_lazy), "view_model_keys": len(vm_lazy), "l13f": l13f_reason, "rot": rot_reason, "sc": sc_reason, "r5": r5 is not None, "metrics": 0 if metrics is None else len(metrics), "split": split, "real_puts": 0}))
if __name__ == "__main__": main()
