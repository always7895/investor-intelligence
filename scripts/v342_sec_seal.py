#!/usr/bin/env python3
"""Local-only SEC growth snapshot, using original pinned v213 seal math without any KV PUT."""
from __future__ import annotations
import hashlib,json,os,sys
from datetime import datetime,timedelta,timezone
from pathlib import Path
SCRATCH=Path(__file__).resolve().parents[1]  # installed runtime root
OUT=SCRATCH/"data/v342-sec-core/output"
import publish_sealed_snapshot as pub
import v345_collect as offslot
import v345_view_models as vm_builder
import v342_cadence as cadence
import v347_seal_blocks as blocks347
import v349_seal_blocks as blocks349
def sha(data:bytes):return hashlib.sha256(data).hexdigest()
def jd(x):return json.dumps(x,ensure_ascii=False,separators=(",",":"),allow_nan=False)
OPTIONS_FILE=SCRATCH/"data/v342-options/market_quotes_options.json"
OPTIONS_FILTERED=OUT/"v342-options-filtered.json"
PRICE_CACHE_FILE=SCRATCH/"data/cache/prices/latest.json"
PRICE_BLOB_MAX_BYTES=100_000           # T05: each sealed price shard stays at or below 100 KB
OPTION_KEYS=("v213:options:v2","v213:options-coverage:v1")
def option_scope(report):
    """Option keys kept in the sealed document: the 61 SEC cohort tickers, every Stockholm (.ST) key and the ADR map."""
    keep={row["ticker"].upper() for row in report["universe"]}
    try:
        keep|={str(row["adr"]).upper() for row in json.loads((SCRATCH/"config/option-adr-map-v1.json").read_text(encoding="utf-8"))["listings"].values()}
    except (OSError,ValueError,KeyError,TypeError):pass
    return keep
OPTION_BLOB_MAX_BYTES=100_000          # V343: each sealed option blob body stays at or below 100 KB
def option_priority(report,keys):
    """v3.5.8 U1: the US Top20 ranks in order, then every other US name (and the ADR names), then the non-US names of the cohort, then the rest of the Stockholm (.ST) keys: ~69 .ST names must never crowd out a US name."""
    order={row["ticker"].upper():i for i,row in enumerate(report["ranks"])}
    cohort={row["ticker"].upper() for row in report["universe"]}
    def rank(key):
        up=str(key).upper()
        return (0,order[up]) if up in order else (1,0) if "." not in up else (2,0) if up in cohort else (3,0)
    return sorted(keys,key=lambda k:(rank(k),str(k)))
OPTION_SHARD_KEYS=("v213:options:v2","v213:options:v2:s1","v213:options:v2:s2")
def option_lazy(report,now):
    """{logical key: body} for the option keys, or {} (never raises: Top20 must not depend on options).

    v213:quotes:v1 is deliberately NOT sealed (price stays NO_QUOTE). Observations older than 5 h or failing the
    shared validators/rights admission yield no body (publish_sealed_snapshot.lazy_market_bodies). The options document
    is split in priority order into at most three shards (v213:options:v2, :s1, :s2), each body <= OPTION_BLOB_MAX_BYTES; a
    ticker that fits no shard is dropped (the Worker answers it with a reasoned "not covered this round" message). The coverage
    object links shard 0 and counts the observed rows of every shard. No shard 0 = no option keys."""
    try:
        doc=json.loads(OPTIONS_FILE.read_text(encoding="utf-8"))
        keep=option_scope(report)
        all_options={k:v for k,v in doc["options"].items() if str(k).upper() in keep or str(k).upper().endswith(".ST")}
        remaining=option_priority(report,all_options)
        OUT.mkdir(parents=True,exist_ok=True)
        lazy={}
        for index,shard_key in enumerate(OPTION_SHARD_KEYS):
            if not remaining:break
            def _try_prefix(k):
                if k<=0:return None
                doc["options"]={x:all_options[x] for x in remaining[:k]}
                OPTIONS_FILTERED.write_text(jd(doc),encoding="utf-8")
                b=pub.lazy_market_bodies(OPTIONS_FILTERED,now).get("v213:options:v2")
                return b if b and len(b.encode("utf-8"))<=OPTION_BLOB_MAX_BYTES else None
            body=_try_prefix(len(remaining))
            if body is None and len(remaining)>1:
                doc["options"]={x:all_options[x] for x in remaining}
                OPTIONS_FILTERED.write_text(jd(doc),encoding="utf-8")
                probe=pub.lazy_market_bodies(OPTIONS_FILTERED,now).get("v213:options:v2")
                if probe:
                    lo,hi,best=1,len(remaining)-1,None
                    while lo<=hi:
                        mid=(lo+hi)//2
                        got=_try_prefix(mid)
                        if got is not None:
                            best,lo=got,mid+1
                        else:
                            hi=mid-1
                    body=best
            if not body:
                if index==0:return {}
                break
            lazy[shard_key]=body
            kept=set(json.loads(body)["options"])
            remaining=[k for k in remaining if k not in kept]
            if not remaining:break
        lazy.update(pub.lazy_options_coverage_body(lazy["v213:options:v2"],now,tuple(lazy[k] for k in OPTION_SHARD_KEYS[1:] if k in lazy)))
        coverage=lazy.get("v213:options-coverage:v1")
        if coverage is None or len(coverage.encode("utf-8"))>OPTION_BLOB_MAX_BYTES or any(len(b.encode("utf-8"))>OPTION_BLOB_MAX_BYTES for b in lazy.values()):return {}
        return lazy
    except Exception:
        return {}
def hv_blocks(report,prices,bars_cache=None):
    """v3.5.8 U1: {ticker: HV30 block} for the option substitute (scripts/v358_u4.py); {} when it fails. Never raises."""
    try:
        import v358_u4
        return v358_u4.hv_blocks(SCRATCH,prices,[str(row["ticker"]) for row in report["universe"]],bars_cache=bars_cache)
    except Exception:
        return {}
def price_doc(now,path=None):
    """T05 cache document when the provider is admitted and the file exists, else None. Reads only the off-slot file (no network, never raises)."""
    try:
        import build_t05_prices_fx as t05
        import public_prices_provider_gate as pgate
        if not pgate.price_provider_admitted(t05.PROVIDER_ID,SCRATCH,today=now.astimezone(timezone.utc).date()):
            return None
        target=Path(path) if path is not None else PRICE_CACHE_FILE
        return json.loads(target.read_text(encoding="utf-8")) if target.is_file() else None
    except Exception:
        return None
def price_lazy(now,path=None,doc=None):
    """T05: {logical key: body} for v213:prices:v1:<MARKET> lazy shards (<= 100 KB each), or {}. Never raises, never blocks SEC seal."""
    try:
        import build_t05_prices_fx as t05
        doc=doc if doc is not None else price_doc(now,path)
        if doc is None:return {}
        shards,_=t05.build_sealed_price_shards(doc,now,max_bytes=PRICE_BLOB_MAX_BYTES)
        if any(len(b.encode("utf-8"))>PRICE_BLOB_MAX_BYTES for b in shards.values()):return {}
        return shards
    except Exception:
        return {}
def macro_file():
    """Industry rotation document written by v342_cycle.real_macro (BLS PPI + SEC XBRL + TWSE/TPEx), inside the runtime root."""
    return SCRATCH/"data/v342-macro/industry_rotation_latest.json"
MACRO_BODY_MAX_BYTES=100_000           # V344: the sealed macro industry body stays at or below 100 KB
def macro_body(now_stamp):
    """Real macro industry body (the v3.4.0 builder over the fresh rotation file), or None. NEVER raises: the SEC core must not
    depend on it, and None seals the honest hold object instead (the Worker then shows the honest macro card).

    Prefers the fresh off-slot cache (data/cache/macro_industry/latest.json) when present and within its max age,
    falling back to macro_file() (data/v342-macro/industry_rotation_latest.json).
    The rotation's company ranking is left out (the v3.4.0 potential ranking is a later wave), so no potential_ranking is sealed.
    A body above the limit first drops the deep analyses; still above = None. Same object key, so the eager count stays 14."""
    try:
        builder=pub.macro_builder
        now_dt=datetime.strptime(now_stamp,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        cached=offslot.load_fresh_cache(SCRATCH,"macro_industry",now_dt)
        if cached is not None and isinstance(cached.get("payload"),dict):
            temp_path=OUT/"v345-macro-cached-rotation.json"
            temp_path.parent.mkdir(parents=True,exist_ok=True)
            temp_path.write_text(jd(cached["payload"]),encoding="utf-8")
            candidates,deep,rotation=builder.load_rotation_candidates(temp_path)
        else:
            candidates,deep,rotation=builder.load_rotation_candidates(macro_file())
        if rotation is None:return None
        scoped={k:v for k,v in rotation.items() if k!="company_ranking"}
        qualified,disqualified=builder.evaluate_candidates(candidates)
        import macro_top5_history   # v3.5.2: the last TOP5 change rides in this blob; update() never raises
        history=macro_top5_history.update(SCRATCH/"data/v342-macro/top5_history.json",
            [{"id":c["industry_id"],"name":c["industry_name"]} for c in qualified[:5]],scoped.get("industries") or [],(now_dt+timedelta(hours=8)).strftime("%Y-%m-%d"),{c["industry_id"] for c in qualified})   # Taipei calendar day, like 上次重算
        for analyses in (deep,{}):
            doc=builder.build_macro_overview_output(qualified,disqualified,deep_analyses=analyses,rotation=scoped,generated_at=now_stamp,rotation_history=history)
            body=jd(doc)
            if len(body.encode("utf-8"))<=MACRO_BODY_MAX_BYTES:return body
        return None
    except Exception:
        return None
def ladder_blocks(report,now,prices=None,fund=None,index=None,tw=None,load=None,bars_cache=None):
    """v3.4.6: {ticker: estimate_ladders block} built in the slot from already-held data (ladder_inputs), or {} when V346_SEAL_LADDERS=0. Never raises."""
    try:
        if not cadence.v346_flag("V346_SEAL_LADDERS"):return {}
        import estimate_ladders as ladders
        import ladder_inputs
        import estimate_scorecard
        f_map=fund if fund is not None else fundamentals_cache(now)
        return estimate_scorecard.attach(ladders.build_all(ladder_inputs.build_inputs(report,SCRATCH,now,prices,f_map,index=index,tw=tw,load=load,bars_cache=bars_cache),now.date())["blocks"],SCRATCH,now)   # v3.5.0 T16: scored past estimates ride in the block (`sc`)
    except Exception:
        return {}
def fundamentals_cache(now):
    """v3.5.7: {symbol: Yahoo timeseries} of the non-SEC names from the stamped `nonsec_fundamentals` cache (S25), or None when it is absent or older than 4 days. Never raises."""
    try:
        doc=offslot.load_fresh_cache(SCRATCH,"nonsec_fundamentals",now,max_age_hours=96.0)
        return {str(s).upper():v for s,v in doc["payload"]["symbols"].items()} if doc else None
    except Exception:
        return None
def _nonsec_payload(now):
    try:
        doc=offslot.load_fresh_cache(SCRATCH,"nonsec_fundamentals",now,max_age_hours=96.0)
        payload=doc["payload"] if doc else {}
        return ({str(s).upper():v for s,v in (payload.get("symbols") or {}).items()} if doc else None),{str(s).upper():v for s,v in (payload.get("tw") or {}).items()}
    except Exception:
        return None,{}
def u4_blocks(report,now,metrics,prices=None,index=None,fund=None,tw=None,load=None):
    """v3.5.8 U4: {ticker: u4} substitute numbers (scripts/v358_u4.py) for the fields a card has no real figure for; None when it fails. Never raises."""
    try:
        import ladder_inputs
        import v358_u4
        if fund is None and tw is None:
            fund,tw=_nonsec_payload(now)
        idx=index if index is not None else ladder_inputs.facts_index(SCRATCH,now)
        return v358_u4.build(report["universe"],idx,metrics,fund or {},tw or {},now.date(),load,v358_u4.adr_parents(SCRATCH),((prices or {}).get("fx") or {}).get("rates")) or None
    except Exception:
        return None
def metric_blocks(report,now,prices,index=None,fund=None,load=None):
    """v3.5.1 (M1): {ticker: mx} from the companyfacts cache and the fresh T05 price row (v351_metrics, read only), or None when V351_SEAL_METRICS=0 or it fails. Never raises."""
    try:
        if not cadence.v346_flag("V351_SEAL_METRICS"):return None
        import ladder_inputs
        import v351_metrics
        fresh=prices if vm_builder.quote_map(prices,[],now) is not None else None   # the same age limit as the sealed quotes
        idx=index if index is not None else ladder_inputs.facts_index(SCRATCH,now)
        f_map=fund if fund is not None else fundamentals_cache(now)
        return v351_metrics.build([str(row["ticker"]) for row in report["universe"]],idx,fresh,now.date(),load=load,fund=f_map) or None
    except Exception:
        return None
def nonus_lookup(report):
    """T13 reviewed non-US identity rows (scripts/nonus_lookup_t13.py), enriched from the identity shards when present. Never raises."""
    try:
        import nonus_lookup_t13 as t13
        try:identity=json.loads((SCRATCH/"data/cache/identity_shards_latest.json").read_text(encoding="utf-8"))
        except (OSError,ValueError):identity=None
        return t13.build([str(row["ticker"]) for row in report["universe"]],identity,json.loads((SCRATCH/"config/serenity-ticker-map-v1.json").read_text(encoding="utf-8")))
    except Exception:
        return None
def evicted_rows(report):
    """v3.5.9: {SYMBOL: {ev, rk, v, n}} of the names that left the dynamic pool within 14 days (data/cache/active_pool.json evicted[]); {} without a pool. Never raises."""
    try:
        import active_pool
        from datetime import date as _date
        live={str(x["ticker"]).upper() for x in report["universe"]}
        return {s:{"ev":r["evicted_on"],"rk":r.get("last_rank"),"v":r.get("last_score"),"n":str(r.get("name") or "")[:40]}
                for s,r in active_pool.evicted(SCRATCH,_date.fromisoformat(str(report["generated_at"])[:10])).items() if s not in live}
    except Exception:
        return {}
def view_model_lazy(report,option_bodies,ladders=None,extras=None,quotes=None,lookup=None,deep=None,badges=None,metrics=None,split=False,u4=None):
    """Seal-time pre-joined Top20 + company card view models (<= 100 KB each), or {} (never blocks SEC core)."""
    try:
        zh={}
        try:
            tickers=[str(row["ticker"]).upper() for row in report.get("universe",[])]
            zh=pub.build_zh_names.names_for(
                tickers,
                identity_path=SCRATCH/"data/cache/identity_shards_latest.json",
                names_path=SCRATCH/"data/cache/zh_names_latest.json",
                official_path=SCRATCH/"config/company-zh-names-v1.json",
            )
            try:zh=vm_builder.english_name_fallback(zh,tickers,json.loads((SCRATCH/"data/cache/identity_shards_latest.json").read_bytes().decode("utf-8")),pub.build_zh_names.listing_key,lookup)   # v3.5.7 N7
            except (OSError,ValueError):pass
            try:   # v3.5.8 U10: the SEC company_tickers title is the last English fallback
                titles={str(v["ticker"]).upper():str(v["title"]) for v in json.loads((offslot.companyfacts_cache_dir(SCRATCH)/"company_tickers.json").read_bytes().decode("utf-8")).values()}
                zh=vm_builder.english_name_fallback(zh,tickers,None,pub.build_zh_names.listing_key,None,titles)
            except (OSError,ValueError,KeyError,TypeError,AttributeError):pass
        except Exception:
            zh={}
        return vm_builder.build_view_model_lazy(
            report,
            report_body=jd(report),
            option_lazy=option_bodies,
            zh_names=zh,
            ladders=ladders,
            extras=extras,
            quotes=quotes,
            lookup=lookup,
            deep=deep,
            badges=badges,
            metrics=metrics,
            split=split,
            u4=u4,
            evicted=evicted_rows(report),
        )
    except Exception:
        return {}
def write_run(report,source_bytes,now_dt,lazy,salt=""):
    now=now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    pub.GENERATED_AT=now
    pub.PUBLISHED_DATA_AS_OF=now
    pub.PROMOTED_AT=now
    pub.CLAIMED_AT=now
    token=sha(source_bytes+salt.encode())
    run_id=now_dt.strftime("%Y%m%dT%H%M%SZ")+"-"+token[:12]
    tx=token[:32]
    hold={"status":"INSUFFICIENT_EVIDENCE","reason":"NO_QUALIFIED_LEGACY_PRICE_DATA"}
    macro=macro_body(now)
    bodies={
        "v21:top20:latest":"[]",
        "scores:latest":"{}",
        "source_views:latest":"[]",
        "source_plan:latest":"[]",
        "reports:latest":jd(hold),
        "reports:morning:latest":jd(hold),
        "reports:evening:latest":jd(hold),
        "last_successful_pipeline_timestamp":now,
        "v212:top20-report:latest":jd({**hold,"records":[]}),
        "v213:top20-report:latest":jd(report),
        "v213:source-federation:latest":jd(hold),
        "v213:source-independence:latest":jd(hold),
        pub.MACRO_KEY:macro if macro is not None else jd(hold)}
    assert all(key in bodies for key in pub.OBJECT_KEYS if key!="v213:activation-claim")
    claim={"schema_version":1,"transaction_id":tx,"run_id":run_id,
           "payload_digests":{name:pub._sha(bodies[pub.PAYLOAD_OBJECT[name]]) for name in pub.PAYLOAD_NAMES},
           "claimed_at":now}
    bodies["v213:activation-claim"]=jd(claim)
    metadata={"run_id":run_id,"transaction_id":tx}
    seal,sealdigest=pub.build_seal(bodies,metadata,lazy or None)
    pointer=pub.pointer_text(metadata,sealdigest)
    prefix="snapshot:"+run_id+":"
    # Option blobs FIRST: the cycle uploads them before any eager object and may drop them.
    objects={"blob:v1:"+pub._sha(body):body for body in (lazy or {}).values()}
    objects.update({prefix+key:bodies[key] for key in [*pub.OBJECT_KEYS,pub.MACRO_KEY]})
    objects[prefix+pub.SEAL_KEY]=seal
    directory=SCRATCH/"data/v342-snapshots"/run_id
    if directory.exists():raise RuntimeError("RUN_DIRECTORY_COLLISION")
    directory.mkdir(parents=True)
    (directory/"objects.json").write_text(jd(objects),encoding="utf-8")
    (directory/"pointer.raw.json").write_text(pointer,encoding="utf-8")
    summary={"schema":"V342_SEC_INSTALLED_SEAL_V1","run_id":run_id,"object_count":len(objects),
             "eager_object_count":len(pub.OBJECT_KEYS)+1,"option_blob_count":sum(1 for k in (lazy or {}) if k.startswith("v213:options")),
             "view_model_blob_count":sum(1 for k in (lazy or {}) if k.startswith("v213:vm:")),"seal_sha256":sealdigest,
             "macro_body_sealed":macro is not None,"macro_body_bytes":len(macro.encode("utf-8")) if macro is not None else 0,
             "report_sha256":sha(source_bytes),"real_kv_puts":0,
             "real_cloudflare_calls":0,"publish_authorized":False,
             "required_runtime_checks":"CADENCE_AND_ORIGINAL_SIGNED_ALLOWANCE_ACCOUNT_PUT_CAP"}
    (directory/"summary.json").write_text(jd(summary)+chr(10),encoding="utf-8")
    return directory,len(objects)
def main():
    source=OUT/"v342-sec-growth-report.json"
    report=json.loads(source.read_text(encoding="utf-8"))
    if report["schema"]!="V342_SEC_GROWTH_TOP20_V2" or report.get("published") is not True or len(report["ranks"])!=20 or report.get("records")!=report["ranks"]:
        raise ValueError("SEC_REPORT_INVALID")
    # ASSEMBLY clock is independent of immutable annual filing/as-of evidence
    utc=datetime.now(timezone.utc).replace(microsecond=0)
    data=source.read_bytes()
    opt_lazy=option_lazy(report,utc)
    prices=price_doc(utc)
    l13f,l13f_reason=blocks347.l13f(SCRATCH,utc) if cadence.v346_flag("V347_SEAL_EXTRAS") else (None,"FLAG_OFF")   # v3.4.7: additive 13F block inside the Top20 view model (no new blob); never raises
    rot,rot_reason=blocks347.rotation(SCRATCH,utc) if cadence.v346_flag("V347_SEAL_EXTRAS") else (None,"FLAG_OFF")   # v3.4.8: T11b rotation reasons (additive, same blob, dropped before the row estimates)
    try:
        import estimate_scorecard
        sc,sc_reason=estimate_scorecard.summary(SCRATCH,utc),"OK"   # v3.5.0 T16: one Top20 line of the estimate scorecard (None until a scored.json exists)
    except Exception as error:   # v3.5.0-r1 F7: a scorecard defect never fails the seal
        sc,sc_reason=None,"SC_"+type(error).__name__
    import v352_r5_display as r5display
    r5=r5display.display(SCRATCH) if cadence.v346_flag("V347_SEAL_EXTRAS") else None   # v3.5.2 B4: the r5 receipt's cover figure and potential pills (None until a real r5 receipt with KEPT rules exists: nothing is sealed, nothing is shown)
    gt20,gt20_reason=blocks347.global_top20(SCRATCH,utc) if cadence.v346_flag("V347_SEAL_EXTRAS") else (None,"FLAG_OFF")   # additive global Top20 Serenity summary inside the existing Top20 blob (zero new KV blobs)
    extras={**({} if l13f is None else {"l13f":l13f}),**({} if rot is None else {"rot":rot}),**({} if sc is None else {"sc":sc}),**({} if r5 is None else {"r5":r5}),**({} if gt20 is None else {"gt20":gt20})}
    quotes=vm_builder.quote_map(prices,[str(row["ticker"]) for row in report["universe"]],utc) if cadence.v346_flag("V346_SEAL_PRICES") else None   # v3.4.8: sealed T05 quote per Top20 row and company card (additive; a v3.4.7 Worker ignores it and shows NO_QUOTE)
    lookup=nonus_lookup(report) if cadence.v346_flag("V347_SEAL_EXTRAS") else None   # v3.4.8 T13: reviewed non-US identity rows inside the company blob (no new blob)
    facts_mem={};bars_cache={}
    def load_facts(p):
        k=str(p)
        if k not in facts_mem:facts_mem[k]=json.loads(Path(p).read_text(encoding="utf-8"))
        return facts_mem[k]
    import ladder_inputs as _li
    facts_idx=_li.facts_index(SCRATCH,utc)
    fund_map,tw_map=_nonsec_payload(utc)
    try:
        import v358_u4
        quotes=v358_u4.add_yahoo_caps(quotes,prices,fund_map)   # v3.5.8 (Neon R1 F4): market cap of a name with no SEC share count from Yahoo OrdinarySharesNumber
    except Exception:pass
    caps={t:v["q"]["mc"] for t,v in (quotes or {}).items() if "mc" in v.get("q",{})}
    deep=blocks349.deep_cards(SCRATCH,utc,[str(row["ticker"]) for row in report["universe"]],caps,opt_lazy,hv_blocks(report,prices,bars_cache=bars_cache)) if cadence.v346_flag("V347_SEAL_EXTRAS") else None   # v3.4.9 T12: sourced deep-card block per company (additive, same blob, dropped first)
    badges={t:b for t,dc in (deep or {}).items() if (b:=blocks349.badges(dc))}   # v3.4.9 (13): 13F / ATM / MA / ORD markers of the Top20 rows (same blob, small)
    metrics=metric_blocks(report,utc,prices,index=facts_idx,fund=fund_map,load=load_facts)   # v3.5.1 M1: ROIC / debt ratio / FCF / 2Y per name, inside the existing core blob and Top20 rows (no new blob)
    split=cadence.v346_flag("V351_SPLIT_COMPANY")   # v3.5.1 M2: the deep blocks as the own company-deep blob; =0 (local runs, L1) seals the old single blob; production keeps it on
    vm_lazy=view_model_lazy(report,opt_lazy,ladder_blocks(report,utc,prices,fund=fund_map,index=facts_idx,tw=tw_map,load=load_facts,bars_cache=bars_cache),extras,quotes,lookup,deep,badges,metrics,split,u4_blocks(report,utc,metrics,prices,index=facts_idx,fund=fund_map,tw=tw_map,load=load_facts))
    price_blobs=price_lazy(utc,doc=prices) if cadence.v346_flag("V346_SEAL_PRICES") else {}
    lazy={**opt_lazy,**vm_lazy,**price_blobs}
    primary,count=write_run(report,data,utc,lazy)
    latest={"local_seal_relative":str(primary.relative_to(SCRATCH)),"local_object_count":count,"real_puts":0}
    if lazy:
        # SEC-only fallback seal (15 objects) used when lazy blobs cannot be uploaded; own run id.
        fallback,_=write_run(report,data,utc,{},salt="V343-NO-OPTIONS")
        latest["fallback_seal_relative"]=str(fallback.relative_to(SCRATCH))
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/"v342-seal-latest.json").write_text(jd(latest)+chr(10),encoding="utf-8")
    print(json.dumps({"status":"SEALED_OFFLINE_HOLD","eager":len(pub.OBJECT_KEYS)+1,
                      "local_objects":count,"option_keys":len(opt_lazy),"view_model_keys":len(vm_lazy),"l13f":l13f_reason,"rot":rot_reason,"sc":sc_reason,"r5":r5 is not None,"metrics":0 if metrics is None else len(metrics),"split":split,"real_puts":0}))
if __name__=="__main__":main()
