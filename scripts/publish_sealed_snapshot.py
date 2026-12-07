from __future__ import annotations; import argparse, hashlib, json, math, os, re, statistics, sys; from datetime import date, datetime, timedelta, timezone; from pathlib import Path; from typing import Any; ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import build_identity_shards as build_zh_names, core_primitives as cp  # noqa: E402
from v342_cadence import PRICE_MARKETS  # noqa: E402
MACRO_KEY, CONTRACT_ID, GENERATED_AT, CLAIMED_AT, PUBLISHED_DATA_AS_OF, PROMOTED_AT = "v213:macro-industry:latest", "v213-stored-snapshot-v1", "2026-09-15T12:00:00Z", "2026-09-15T12:00:00Z", "2026-09-15T12:00:00Z", "2026-09-15T13:00:00Z"
SNAPSHOT_ROOT = ROOT / (os.environ.get("II_SNAPSHOT_ROOT", "").strip() or "state/v213-snapshots")
SEAL_KEY, COVERAGE_KEY, STAGE1F_HISTORY_MARKER = "v213:snapshot-seal:v1", "v213:options-coverage:v1", "@"
IDENTITY_MAX_AGE = timedelta(days=8)
MARKET_OBSERVATIONS_MAX_AGE, PRICE_SHARD_MAX_AGE, LAZY_BODY_MAX_BYTES = timedelta(hours=5), timedelta(days=3), 1_900_000
OBJECT_KEYS = ["v21:top20:latest", "scores:latest", "source_views:latest", "source_plan:latest", "reports:latest", "reports:morning:latest", "reports:evening:latest", "last_successful_pipeline_timestamp", "v212:top20-report:latest", "v213:top20-report:latest", "v213:source-federation:latest", "v213:source-independence:latest", "v213:activation-claim"]
PAYLOAD_NAMES = ["top20_json", "source_plan_json", "report_text", "v212_top20_report_json", "v213_top20_report_json", "source_federation_json", "source_independence_json"]
PAYLOAD_OBJECT = dict(zip(PAYLOAD_NAMES, ["v21:top20:latest", "source_plan:latest", "reports:latest", "v212:top20-report:latest", "v213:top20-report:latest", "v213:source-federation:latest", "v213:source-independence:latest"]))
STAGE1F_HISTORY_KEYS = ("ticker", "currency", "hv20", "hv60", "observations", "start_date_20", "start_date_60", "asof_date", "source_url", "source_sha256", "price_basis")
COVERAGE_NOTE_CODES = ["CATALOG_COUNT_IS_NOT_INDEPENDENT_CONFIRMATION", "DECLARED_IS_NOT_COLLECTED_OR_LIVE", "EOD_INDEX_AND_DELTA_NOT_ADMITTED_BY_THIS_VIEW", "NO_RAW_QUOTES_IN_THIS_OBJECT", "ORIGIN_LINEAGE_UNKNOWN_NO_CORROBORATION_METRIC", "UNCATALOGUED_JURISDICTIONS_ARE_NOT_COVERAGE"]
_req, _sha, _sha256, _try, _u4_try = cp.req, cp.sha256_hex, cp.sha256_hex, cp.try_call, cp.try_call
_dumps = lambda obj, nan=True: json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=nan)
_jd, _utc, _num, _d, _u4_num, _num_cell = (lambda obj: _dumps(obj, False)), (lambda s: datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)), (lambda v: cp.finite_float(v) is not None), date.fromisoformat, cp.pos_float, (lambda v: isinstance(v, (int, float)) and not isinstance(v, bool))
def lazy_identity_bodies(path: Path, now: datetime) -> "dict[str, str]":
    try:
        doc = json.loads(path.read_bytes().decode("utf-8"))
        if doc.get("schema") != "v213-identity-shard-v2" or not timedelta(0) <= now - _utc(doc["generated_at"]) <= IDENTITY_MAX_AGE or not set(tok := doc.get("token_shards", {})) <= {str(b) for b in range(8)}: return {}
        bodies = {f"v213:identity:v2:{pfx}:{b}": _dumps(s) for pfx, src in (("sym", doc["symbol_shards"]), ("name", doc["name_shards"]), ("tok", tok)) for b, s in sorted(src.items())}
    except (OSError, ValueError, KeyError, TypeError, AttributeError): return {}
    return {} if ("v213:identity:v2:sym:A" not in bodies or any(len(b.encode("utf-8")) > 2_000_000 for b in bodies.values())) else bodies
class CapturedInput:
    __slots__ = ("_raw",)
    def __init__(self, raw: bytes | None): _req(raw is None or (type(raw) is bytes and len(raw) <= 16 * 1024 * 1024), "CAPTURED_INPUT_BOUND"); object.__setattr__(self, "_raw", raw)
    def __setattr__(self, name, value): raise AttributeError("CAPTURED_INPUT_IMMUTABLE")
    exists, __str__, read_bytes, read_text = (lambda self: self._raw is not None), (lambda self: "CAPTURED_INPUT"), (lambda self: self._raw if self._raw is not None else (_ for _ in ()).throw(FileNotFoundError("CAPTURED_INPUT_ABSENT"))), (lambda self, encoding="utf-8": (_req(encoding in ("utf-8", "utf-8-sig"), "CAPTURED_INPUT_ENCODING"), self.read_bytes().decode(encoding, "strict"))[1])
class CapturedPublicationInputs:
    __slots__ = ("_entries",)
    def __init__(self, entries: dict[str, bytes | None]): _req(type(entries) is dict and 1 <= len(entries) <= 1024, "CAPTURED_CATALOG_BOUND"); object.__setattr__(self, "_entries", tuple((k, CapturedInput(v)) for k, v in sorted(entries.items())))
    def __setattr__(self, name, value): raise AttributeError("CAPTURED_CATALOG_IMMUTABLE")
    manifest = lambda self: {n: hashlib.sha256(v.read_bytes()).hexdigest() if v.exists() else "ABSENT" for n, v in self._entries}
    def operand(self, name):
        try: return next(v for k, v in self._entries if k == name)
        except StopIteration: raise ValueError("CAPTURED_INPUT_NOT_SELECTED") from None
def expand_sealed_cycle(cycle: dict, per_ticker_history: object = None) -> dict:
    if not isinstance(cycle, dict) or ((raw := cycle.get("historical_volatility")) != STAGE1F_HISTORY_MARKER and not isinstance(raw, list)): return cycle
    vals = per_ticker_history if raw == STAGE1F_HISTORY_MARKER else raw; return {**cycle, "historical_volatility": dict(zip(STAGE1F_HISTORY_KEYS, vals))} if isinstance(vals, list) and len(vals) == len(STAGE1F_HISTORY_KEYS) else cycle
def dedupe_sealed_history(options: dict) -> None:
    for cycles in (c for c in options.values() if isinstance(c, dict)):
        common, conflict = None, False
        for period in ("weekly", "monthly"):
            if not isinstance(c := cycles.get(period), dict) or (raw := c.get("historical_volatility")) is None: continue
            if isinstance(raw, dict) and set(raw) == set(STAGE1F_HISTORY_KEYS): raw = c["historical_volatility"] = [raw[k] for k in STAGE1F_HISTORY_KEYS]
            if not isinstance(raw, list) or len(raw) != len(STAGE1F_HISTORY_KEYS): raise RuntimeError("STAGE1F_HISTORY_TRANSPORT_INVALID")
            if common is None: common = raw
            elif common != raw: conflict = True
        if conflict: cycles.pop("_hv", None)
        elif common is not None: cycles["_hv"] = common; [cycles[p].__setitem__("historical_volatility", STAGE1F_HISTORY_MARKER) for p in ("weekly", "monthly") if isinstance(cycles.get(p), dict) and isinstance(cycles[p].get("historical_volatility"), list)]
def lazy_market_bodies(path: Path, now: datetime) -> "dict[str, str]":
    import public_options_provider_gate as option_rights
    from public_options_provider_gate import MarketProductValidationError, degrade_bad_strategy_blocks, validate_covered_call_cycle; policy = option_rights.load_public_option_policy(ROOT, today=now.astimezone(timezone.utc).date())
    try:
        doc = json.loads(path.read_bytes().decode("utf-8"))
        if doc.get("schema") != "v213-market-observations-v2" or not timedelta(0) <= now - _utc(doc["generated_at"]) <= MARKET_OBSERVATIONS_MAX_AGE: return {}
        options: dict = {}
        for ticker, cycles in ((t, cs) for t, cs in doc["options"].items() if isinstance(cs, dict)):
            options[ticker] = {}
            for cycle, val in cycles.items():
                try:
                    if isinstance(val, dict) and "unavailable" in val: options[ticker][cycle] = {"unavailable": str(val["unavailable"])[:200], **({"strategy_reasons": {k: r[k] for k in ("cc", "csp", "collar")}} if isinstance(r := val.get("strategy_reasons"), dict) and set(r) == {"cc", "csp", "collar"} and all(isinstance(r[k], str) and 0 < len(r[k]) <= 180 for k in r) else {})}; continue
                    if isinstance(val, dict) and option_rights.public_option_cycle_admission(val, policy) is not None: options[ticker][cycle] = {"unavailable": option_rights.OPTION_RIGHTS_UNAVAILABLE_ZH}; continue
                    val = degrade_bad_strategy_blocks(val); validate_covered_call_cycle(val, evaluated_at=now, document_at=doc["generated_at"], period=cycle, allow_previous_session=True)
                    if isinstance(val, dict) and isinstance(val.get("delta_model"), str) and val["delta_model"].startswith("E1|") and isinstance(val.get("historical_volatility"), dict): val = {**val, "historical_volatility": [val["historical_volatility"][k] for k in STAGE1F_HISTORY_KEYS]}
                    options[ticker][cycle] = val
                except MarketProductValidationError as err: options[ticker][cycle] = {"unavailable": f"報價未通過驗證（{str(err)[:60]}）"}
        dedupe_sealed_history(options); bodies = {k: _jd(v) for k, v in (("v213:quotes:v1", {"schema": "v213-quotes-v1", "generated_at": doc["generated_at"], "quotes": doc["quotes"]}), ("v213:options:v2", {"schema": "v213-options-v2", "generated_at": doc["generated_at"], "options": options}))}; _req((sz := len(bodies["v213:options:v2"].encode("utf-8"))) <= LAZY_BODY_MAX_BYTES, f"STAGE1F_OPTIONS_CAP_EXCEEDED: {sz}/{LAZY_BODY_MAX_BYTES}", RuntimeError)
    except (OSError, ValueError, KeyError, TypeError, AttributeError): return {}
    for k, b in bodies.items(): _req((sz := len(b.encode("utf-8"))) <= LAZY_BODY_MAX_BYTES, f"STAGE1F_LAZY_BODY_CAP_EXCEEDED: {k}:{sz}", RuntimeError)
    return bodies
def _coverage_observed(options_body: "str | None", policy: "object", now: datetime, extra_bodies: "tuple[str, ...]" = ()) -> "tuple[list[dict], dict | None]":
    import public_options_provider_gate as option_rights
    from public_options_provider_gate import MarketProductValidationError, coverage_instant, validate_covered_call_cycle
    if options_body is None: return [], None
    link, doc = {"key": "v213:options:v2", "sha256": _sha(options_body), "utf8_bytes": len(options_body.encode("utf-8"))}, json.loads(options_body)
    if not isinstance(doc, dict) or doc.get("schema") != "v213-options-v2" or not isinstance(doc.get("options"), dict) or not coverage_instant(doc.get("generated_at")): return [], None
    for eb in extra_bodies:
        ex = json.loads(eb)
        if not isinstance(ex, dict) or ex.get("schema") != "v213-options-v2" or not isinstance(ex.get("options"), dict) or ex.get("generated_at") != doc["generated_at"]: return [], None
        doc["options"] = {**ex["options"], **doc["options"]}
    now_utc = now.astimezone(timezone.utc)
    if not -300 <= (now_utc - _utc(doc["generated_at"][:19] + "Z")).total_seconds() <= 6 * 3600: return [], None
    groups: dict = {}
    for ticker, cycles in doc["options"].items():
        if not isinstance(cycles, dict): return [], None
        if re.fullmatch(r"[A-Z0-9.\- ]{1,16}", ticker) is None: continue
        for period in ("weekly", "monthly"):
            if period not in cycles or (isinstance(c := cycles[period], dict) and isinstance(c.get("unavailable"), str)): continue
            try:
                exp = expand_sealed_cycle(c, cycles.get("_hv")); validate_covered_call_cycle(exp, evaluated_at=now_utc, document_at=doc["generated_at"], period=period, allow_previous_session=True)
                if exp.get("ticker") != ticker: continue
            except (MarketProductValidationError, TypeError, ValueError, KeyError, AttributeError, OverflowError): continue
            if not coverage_instant(exp["timestamp"]) or option_rights.public_option_cycle_admission(exp, policy) is not None: continue
            ident = tuple(exp[k] for k in ("provider_id", "jurisdiction", "venue", "instrument_kind", "quote_basis", "publication_scope")); stamp = datetime.strptime(exp["timestamp"][:-1], "%Y-%m-%dT%H:%M:%S" + (".%f" if len(exp["timestamp"]) == 24 else "")); g = groups.setdefault(ident, {"cycles": 0, "tickers": set(), "as_of": exp["timestamp"], "stamp": stamp}); g["cycles"] += 1; g["tickers"].add(ticker)
            if stamp > g["stamp"]: g["stamp"], g["as_of"] = stamp, exp["timestamp"]
    return [{**dict(zip(("provider_id", "jurisdiction", "venue", "instrument_kind", "quote_basis", "publication_scope"), k)), "cycle_count": g["cycles"], "ticker_key_count": len(g["tickers"]), "quote_as_of_max": g["as_of"]} for k, g in sorted(groups.items(), key=lambda it: "|".join(it[0]))], link
def lazy_options_coverage_body(options_body: "str | None", now: datetime, extra_bodies: "tuple[str, ...]" = ()) -> "dict[str, str]":
    import public_options_provider_gate as option_rights
    from public_options_provider_gate import MAX_COVERAGE_BODY_BYTES, MarketProductValidationError, validate_options_coverage_document
    try:
        day = now.astimezone(timezone.utc).date()
        if option_rights.audit_public_options_providers(ROOT, today=day)[0]: return {}
        cat_f, policy = ROOT / "config/public-options-provider-candidates.json", option_rights.load_public_option_policy(ROOT, today=day); cat, admitted, providers, by_jur = option_rights._object(cat_f), set(policy.provider_ids()), [], {}
        for p in cat["providers"]:
            pid = str(p["id"]); providers.append({**{k: p[k] for k in ("name", "authority", "rights_status", "rights_reviewed_at", "adapter_status", "runtime_enabled", "line_quote_eligible")}, "provider_id": pid, "jurisdictions": list(p["jurisdictions"]), "data_roles": list(p["data_roles"]), "public_admission": "ADMITTED" if pid in admitted else "NOT_ADMITTED", "declared": "CATALOG_DECLARED_UNVERIFIED"})
            for code in p["jurisdictions"]: by_jur.setdefault(str(code), []).append(pid)
        routing, (observed, link) = json.loads((ROOT / "config/option-adr-map-v1.json").read_text(encoding="utf-8")), _coverage_observed(options_body, policy, now, tuple(extra_bodies)); doc = {"schema": "v213-options-coverage-v2", "catalog_version": "sha256:" + hashlib.sha256(cat_f.read_bytes()).hexdigest(), "generated_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "purpose": "SOURCE_COVERAGE_METADATA_ONLY", "options_link": link, "catalog_summary": {"catalog_provider_count": len(providers), "public_admitted_provider_count": len(admitted), "production_provider_selected": cat["production_quote_provider_selected"]}, "providers": providers, "jurisdictions": [{"code": c, "provider_ids": ids, "catalog_provider_count": len(ids)} for c, ids in sorted(by_jur.items())], "local_capabilities": [{"market": m, "capability": "COVERED_CALL_DELAYED_LOCAL_CANDIDATE", "status": "LOCAL_UNADMITTED_NO_CATALOG_IDENTITY"} for m in sorted(routing["covered_markets"])], "observed": observed, "data_completeness": "NOT_REAUDITED", "notes": list(COVERAGE_NOTE_CODES)}; validate_options_coverage_document(doc); body = _jd(doc)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, MarketProductValidationError): return {}
    return {COVERAGE_KEY: body} if len(body.encode("utf-8")) <= MAX_COVERAGE_BODY_BYTES else {}
def build_seal(bodies: "dict[str, str]", meta: "dict", lazy: "dict[str, str] | None" = None) -> "tuple[str, str]": rows = {**{k: {"sha256": _sha(bodies[k]), "utf8_bytes": len(bodies[k].encode("utf-8"))} for k in [*OBJECT_KEYS, MACRO_KEY]}, **{k: {"sha256": _sha(b), "utf8_bytes": len(b.encode("utf-8"))} for k, b in sorted((lazy or {}).items())}}; text = _dumps({"schema_version": 1, "contract_id": CONTRACT_ID, "run_id": meta["run_id"], "transaction_id": meta["transaction_id"], "generated_at": GENERATED_AT, "public_data_as_of": PUBLISHED_DATA_AS_OF, "provider_scope": "public_only", "owner_watchlist_inherited": False, "objects": rows}); return text, _sha(text)
pointer_text = lambda meta, seal_sha: _dumps({"schema_version": 2, "run_id": meta["run_id"], "transaction_id": meta["transaction_id"], "seal_sha256": seal_sha, "public_data_as_of": PUBLISHED_DATA_AS_OF, "promoted_at": PROMOTED_AT, "provider_scope": "public_only", "owner_watchlist_inherited": False})
DEFAULT_POLICY_PATH = ROOT / "config" / "v213-macro-industry-policy-v1.json"
SYNTHETIC_UNIVERSE_PATH, load_policy = ROOT / "tests/fixtures/synthetic-macro-universe-v1.json", (lambda p: json.loads(p.read_text(encoding="utf-8")) if p.exists() else {})
def __getattr__(name: str) -> Any:  # PEP 562: the ~20 KB synthetic contract universe is read only for --synthetic-fixture
    if name != "SYNTHETIC_FIVE_QUALIFIED": raise AttributeError(name)
    return [json.loads(SYNTHETIC_UNIVERSE_PATH.read_text(encoding="utf-8"))[i] for i in (0, 2, 3, 4, 5)]
validate_candidate = lambda c: (False, "GROWTH_RATE_MISSING_UNAVAILABLE") if not (g := c.get("growth")) else (False, "COMPANY_COUNT_PERCENTAGE_CANNOT_BE_MARKET_GROWTH") if any((t in str(g.get("units", "")).lower() or t in str(g.get("raw_passage", "")).lower() for t in ("company", "companies", "ticker", "家數", "候選家數", "candidates percentage"))) else (False, "INVALID_NUMERIC_GROWTH_RATE") if not isinstance(g.get("rate_pct"), (int, float)) else (False, "INCOMPLETE_GROWTH_METADATA") if not all((g.get(k) for k in ("units", "period", "publisher", "date"))) else (True, "QUALIFIED") if g.get("source_id") else (False, "UNADMITTED_GROWTH_SOURCE")
calculate_opportunity_score = lambda c: sum(min(cap, max(0, int(c.get("scores", {}).get(k, 0)))) for k, cap in (("demand", 25), ("chokepoint", 25), ("pricing", 20), ("value_chain", 15), ("catalysts", 15)))
def evaluate_candidates(candidates: list[dict]) -> tuple[list[dict], list[dict]]:
    qual, disq = [], []
    for cand in candidates:
        ok, reason = validate_candidate(cand); c = json.loads(json.dumps(cand)); c["opportunity_score"] = int(c["data_strength"]) if "data_strength" in c else calculate_opportunity_score(c)
        if ok: c["admission_status"] = "ADMITTED"; qual.append(c)
        else: c.update({"admission_status": "NOT_PUBLICATION_QUALIFIED", "disqualification_reason": reason, "rank": None, "growth": None}); disq.append(c)
    qual.sort(key=lambda c: (-c["opportunity_score"], c.get("rotation_rank", 0))); [c.__setitem__("rank", idx) for idx, c in enumerate(qual, 1)]; return qual, disq
def load_rotation_candidates(path: Path | None = None) -> tuple[list[dict], dict, dict | None]:
    import industry_rotation
    if not (doc := industry_rotation.load_rotation(path or industry_rotation.OUTPUT_PATH)): return [], {}, None
    cands, deep = list(doc.get("macro_candidates", [])), dict(doc.get("deep_analyses", {})); seen, cfg = {c.get("industry_id") for c in cands if isinstance(c, dict)}, None
    for row in doc.get("emerging_clusters") or ():
        if not isinstance(row, dict) or not row.get("industry_id") or row["industry_id"] in seen: continue
        cfg = cfg or industry_rotation.load_config(); card = row if "growth" in row and "opportunity_score" in row else industry_rotation.to_macro_card(row, None, cfg); cands.append({**card, "emerging": True}); seen.add(row["industry_id"]); (deep.__setitem__(row["industry_id"], industry_rotation.to_deep_analysis(row, cfg)) if row["industry_id"] not in deep and "revenue" in row else None)
    return cands, deep, doc
def potential_ranking(rotation: dict | None) -> dict | None:
    if not rotation or not rotation.get("company_ranking"): return None
    import revenue_consensus_quarterly as company_deep_report; fields = ("rank", "ticker", "name", "industry_name", "phase", "strength", "revenue_yoy_pct", "rpo_yoy_pct", "gross_margin_change_pp", "operating_margin_change_pp", "dilution_yoy_pct", "next_review_at"); records = [{k: row.get(k) for k in fields} for row in rotation["company_ranking"]]; reports = company_deep_report.load_reports(tickers=[r["ticker"] for r in records]); [rec.__setitem__("orders", orders) for rec in records if (orders := (reports.get(rec["ticker"]) or {}).get("orders"))]; return {"as_of": rotation.get("as_of"), "quarter": rotation.get("quarter"), "records": records, "method": "members of admitted industries; phase gate, confirmed tier first, published strength, at most five per industry", "reports": reports}
def validated_phase_knowledge_withheld(rotation):
    if not isinstance(rotation, dict) or "phase_knowledge_withheld" not in rotation: return None
    v = rotation["phase_knowledge_withheld"]; _req(isinstance(v, dict) and set(v) == {"affected_industries", "signals"}, "INVALID_PHASE_KNOWLEDGE_WITHHELD"); a, s = v["affected_industries"], v["signals"]; _req(not any(type(n) is not int or not 0 <= n <= 9007199254740991 for n in (a, s)) and (a == 0) == (s == 0) and a <= s, "INVALID_PHASE_KNOWLEDGE_WITHHELD"); return {"affected_industries": a, "signals": s}
def validate_overview_rows(qualified: list[dict]) -> None: seen: set[str] = set(); [(_req(isinstance(rid := row.get("industry_id") if isinstance(row, dict) else None, str) and rid.strip(), "OVERVIEW_INDUSTRY_ID_INVALID"), _req((k := rid.strip()) not in seen, "OVERVIEW_INDUSTRY_ID_DUPLICATE"), seen.add(k)) for row in qualified]
def build_macro_overview_output(qualified: list[dict], disqualified: list[dict], is_synthetic=False, deep_analyses: dict | None = None, rotation: dict | None = None, *, generated_at: str | None = None, rotation_history: dict | None = None) -> dict:
    stamp = generated_at if generated_at is not None else cp.utc_iso(); validate_overview_rows(qualified); visible, overflow = qualified[:5], qualified[5:20]; [_req(row.get("admission_status") == "ADMITTED" and not isinstance(rk := row.get("rank"), bool) and isinstance(rk, int) and rk == pos, "OVERVIEW_VISIBLE_RANK_INVALID") for pos, row in enumerate(visible + overflow, 1)]; qc = len(visible); shortfall = max(0, 5 - qc); top5 = shortfall == 0 and qc >= 5; em_raw = ((rotation or {}).get("emerging_clusters") if isinstance(rotation, dict) else None) or [c for c in qualified if c.get("emerging") or str(c.get("industry_id") or "").startswith("emerging_sic_")]; return {"schema_version": 1, "title": "TOP5產業總覽", "generated_at": stamp, "horizon": "12-36M", "qualified_count": qc, "shortfall": shortfall, "status": "ADMITTED_TOP5" if top5 else "SHORTFALL_NOT_QUALIFIED", "publication_qualified": top5 and not is_synthetic, "synthetic_contract_fixture": is_synthetic, "candidate_pool_size": len(qualified) + len(disqualified), "industries": visible, **({"overflow_industries": overflow} if overflow else {}), "deep_analyses": {c["industry_id"]: (deep_analyses or {})[c["industry_id"]] for c in visible + overflow if c.get("industry_id") in (deep_analyses or {})}, "data_basis": {"method": rotation.get("method"), "as_of": rotation.get("as_of"), "quarter": rotation.get("quarter"), "receipt_count": len(rotation.get("receipts", []))} if rotation else None, "potential_ranking": potential_ranking(rotation), "excluded_candidates": [{"industry_id": c.get("industry_id"), "industry_name": c.get("industry_name"), "reason": c.get("disqualification_reason")} for c in disqualified], **({"shortfall_report": f"短缺通報：符合完整可查證成長率、供給瓶頸與價值鏈證據之合格產業僅 {qc} 個，距 TOP5 門檻尚缺 {shortfall} 個。依規範拒絕湊數假裝滿額。"} if shortfall > 0 else {}), **({"emerging_clusters": [{"industry_id": e.get("industry_id"), "sic": e.get("sic"), "discovery_track": e.get("discovery_track"), "phase": e["phase"]["phase"] if isinstance(e.get("phase"), dict) else e.get("phase"), "z_score": e.get("z_score"), "breadth": e.get("breadth"), "top1_share": e.get("top1_share"), "evidence_families": e.get("evidence_families"), "data_strength": e.get("strength", e.get("data_strength"))} for e in em_raw[:5] if isinstance(e, dict)]} if em_raw else {}), **({"phase_knowledge_withheld": kw} if (kw := validated_phase_knowledge_withheld(rotation)) is not None else {}), **({"rotation_history": rotation_history} if rotation_history is not None else {})}
def main():
    ap = argparse.ArgumentParser(description="v2.1.3 Macro Industry Research Builder"); ap.add_argument("--input", type=str); ap.add_argument("--output", type=str); ap.add_argument("--policy", type=str, default=str(DEFAULT_POLICY_PATH)); ap.add_argument("--synthetic-fixture", action="store_true"); args = ap.parse_args(); deep, rotation, is_syn = {}, None, bool(args.synthetic_fixture); candidates = __getattr__("SYNTHETIC_FIVE_QUALIFIED") if is_syn else (json.loads(Path(args.input).read_text(encoding="utf-8")) if args.input else None)
    if candidates is None: candidates, deep, rotation = load_rotation_candidates()
    qual, disq = evaluate_candidates(candidates); out = json.dumps(build_macro_overview_output(qual, disq, is_synthetic=is_syn, deep_analyses=deep, rotation=rotation), ensure_ascii=False, indent=2); (Path(args.output).parent.mkdir(parents=True, exist_ok=True), Path(args.output).write_text(out, encoding="utf-8"), print(f"Wrote output to {args.output}")) if args.output else print(out)
VM_TOP20_KEY, VM_COMPANY_KEY, VM_COMPANY_DEEP_KEY, VM_TOP20_SCHEMA, VM_COMPANY_SCHEMA, VM_COMPANY_DEEP_SCHEMA = "v213:vm:top20:v1", "v213:vm:company:v1", "v213:vm:company-deep:v1", "V345_TOP20_VIEW_MODEL_V1", "V345_COMPANY_VIEW_MODEL_V1", "V351_COMPANY_DEEP_VIEW_MODEL_V1"; VM_COMPANY_SHARD_KEYS = ("v213:vm:company:v1", "v213:vm:company:v1:s1", "v213:vm:company:v1:s2", "v213:vm:company:v1:s3", "v213:vm:company:v1:s4"); ROW_METRICS, VM_BLOB_MAX_BYTES, COMPANY_SHARD_MAX_BYTES, COMPANY_SHARDS, COMPANY_ROUTE, COMPANY_SHARD_SAFE_PREFLIGHT_BYTES, COMPANY_SHARD_HARD_LIMIT_BYTES, COMPANY_SHARDS_MAX = ("roic", "dr", "fm", "r2", "pc"), 100_000, 60_000, 3, "fnv1a32", 58_500, 59_500, 3; OPTION_SHARD_KEYS, PX_WITHDRAWN, QUOTE_MAX_AGE, QUOTE_ROW_MAX_AGE = ("v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2", "v213:options:v2:s3", "v213:options:v2:s4"), "模型試算暫停：未通過橫斷面校準", timedelta(days=4), timedelta(days=7)
def company_shard_of(symbol: str, shard_count: int) -> int:
    h = 0x811C9DC5
    for byte in symbol.upper().encode("utf-8"): h = ((h ^ byte) * 0x01000193) & 0xFFFFFFFF
    return (h >> 16) % shard_count
def option_shard_index(option_lazy: dict[str, str] | None) -> dict[str, str]:
    index: dict[str, str] = {}
    for sk in (OPTION_SHARD_KEYS if isinstance(option_lazy, dict) else ()):
        if isinstance(body := option_lazy.get(sk), str) and body and isinstance(doc := _try(lambda: json.loads(body)), dict) and isinstance(opts := doc.get("options"), dict):
            for t, cycles in opts.items():
                if (up := str(t).upper()) not in index and isinstance(cycles, dict) and any(isinstance(cycles.get(p), dict) and "unavailable" not in cycles[p] for p in ("weekly", "monthly")): index[up] = sk
    return index
_clean_zh = lambda e: [e[0], e[1]] if isinstance(e, (list, tuple)) and len(e) == 2 and all(isinstance(x, str) for x in e) and 0 < len(e[0]) <= 40 and 0 < len(e[1]) <= 24 else None
def english_name_fallback(zh: dict[str, list[str]], tickers: list[str], identity: Any, key_of, lookup: Any = None, sec_titles: dict[str, str] | None = None) -> dict[str, list[str]]:
    out, up_tickers, ok = dict(zh), {x.upper() for x in tickers}, (lambda n: isinstance(n, str) and 0 < len(n.strip()) <= 40)
    try:
        want = {key_of(t): t.upper() for t in tickers if t.upper() not in out}
        for shard in identity["symbol_shards"].values():
            for row in shard["rows"]:
                if (t := want.get(f"{row[2]}:{row[0]}")) and t not in out and ok(row[4]): out[t] = [row[4].strip(), "EN"]
    except (KeyError, TypeError, AttributeError, IndexError): pass
    try:
        for row in lookup["rows"]:
            if (t := str(row["s"]).upper()) in up_tickers and t not in out and ok(row.get("n")): out[t] = [row["n"].strip(), "EN"]
    except (KeyError, TypeError, AttributeError): pass
    for t in (x.upper() for x in tickers):
        if t not in out and ok(name := (sec_titles or {}).get(t)): out[t] = [name.strip().title() if name.strip().isupper() else name.strip(), "EN"]
    return out
_slim = lambda part: part if not isinstance(part, dict) else {k: int(v) if k in ("m12", "m6") and isinstance(v, float) and v.is_integer() and abs(v) < 1e15 else v for k, v in part.items() if k != "tried" and not (k == "m6_note" and v is None)}; card_block = lambda b: b if not isinstance(b, dict) or not isinstance(b.get("px"), dict) else {**b, "rev": _slim(b.get("rev")), "ord": _slim(b.get("ord")), "px": {"v": None, "reason": PX_WITHDRAWN}, **({"cov": {**cov, "px": [0, cov["px"][1]]}} if isinstance(cov := b.get("cov"), dict) and isinstance(cov.get("px"), list) and len(cov["px"]) == 2 else {})}; _pg_ok = lambda pg: isinstance(pg, list) and len(pg) in (4, 5) and pg[0] in ("A", "B") and _num(pg[1]) and -100 < pg[1] < 100_000 and (len(pg) == 4 or pg[4] == "V") and all(x is None or (_num(x) and -100 < x < 100_000) for x in pg[2:4]) and (pg[2] is None) == (pg[3] is None) and (pg[2] is None or pg[2] <= pg[1] <= pg[3])
def compact_estimate(block: dict[str, Any]) -> dict[str, Any] | None:
    block = card_block(block); rev, order = block.get("rev") or {}, block.get("ord") or {}; fy, pp, pg, pot, ph = rev.get("fy"), block.get("pp"), block.get("pg"), block.get("pot"), block.get("ph")
    try: return {"rev": [rev["lv"], rev["ccy"], rev["m12"]] if rev.get("lv") else None, "ord": [order["lv"], order["ccy"], order["m12"]] if order.get("lv") else None, "px": None, **({"rg": rev["g12"]} if rev.get("lv") and _num(rev.get("g12")) and abs(rev["g12"]) < 100_000 else {}), **({"fy": [fy[0], fy[1], fy[2]]} if not rev.get("lv") and isinstance(fy, list) and len(fy) == 3 and _num(fy[0]) and abs(fy[0]) < 100_000 and fy[1] in ("T", "Q", "Y", "X", "M", "C") and fy[2] in ("CAP", "INV", "MEM", "STALE") else {}), **({"pp": pp[0]} if isinstance(pp, list) and len(pp) == 2 and _num(pp[0]) and 0 <= pp[0] <= 100 else {}), **({"pk": 1} if block.get("pk") == 1 and isinstance(pp, list) and len(pp) == 2 else {}), **({"pw": pp[1]} if isinstance(pp, list) and len(pp) == 2 and type(pp[1]) is int and 1 <= pp[1] < 100 else {}), **({"pg": list(pg)} if _pg_ok(pg) else {}), **({"ph": [ph[0], ph[1]]} if isinstance(ph, list) and len(ph) == 2 and ph[0] in ("CAP", "INV", "MEM") and _num(ph[1]) and -100 < ph[1] < 100_000 and _pg_ok(pg) else {}), **({"pt": [pot[0], pot[1]]} if isinstance(pot, list) and len(pot) == 2 and all(isinstance(x, str) for x in pot) else {}), **({"oc": {"CAP": 1, "INV": 2, "MEM": 3}[order["hd"]]} if order.get("cap") is True and order.get("lv") and order.get("hd") in ("CAP", "INV", "MEM") else {})}
    except (KeyError, IndexError, TypeError): return None
compact_quote = lambda row: _try(lambda: None if row.get("price_state") != "QUOTED" or not float(row["price"]) > 0 else {"p": float(f"{float(row['price']):.6g}"), "c": str(row["currency"]), "d": str(row["asof"]), **{k: round(v) if k == "mc" else round(v * 100, 1) for k, f in (("mc", "market_cap_usd"), ("r6", "ret_6m"), ("r1", "ret_1y")) if (v := cp.finite_float(row.get(f))) is not None}, **({"on": row["outlier_note"]} if isinstance(row.get("outlier_note"), str) and 0 < len(row["outlier_note"]) <= 60 else {})})
def quote_map(price_doc: dict[str, Any] | None, tickers: list[str], now: datetime) -> dict[str, dict[str, Any]] | None:
    if not isinstance(price_doc, dict) or not isinstance(price_doc.get("symbols"), dict) or (ts := cp.parse_utc_iso(str(price_doc.get("generated_at") or ""), strict_z=True)) is None or not timedelta(minutes=-5) <= (now - ts) <= QUOTE_MAX_AGE: return None
    out: dict[str, dict[str, Any]] = {}
    for t in tickers: up = t.upper(); row = price_doc["symbols"].get(up); q = compact_quote(row); d = cp.parse_iso_day(q["d"]) if q else None; q = q if d else None; out[up] = {"nq": "QUOTE_STALE"} if (q and (now - datetime.combine(d, datetime.min.time(), tzinfo=ts.tzinfo)) > QUOTE_ROW_MAX_AGE) else ({"q": q} if q else {"nq": (str(row.get("reason") or row.get("status") or "NO_QUOTE") if isinstance(row, dict) else "NOT_IN_PRICE_CACHE")[:40]})
    return out
def row_mx(card_mx: dict[str, Any] | None) -> dict[str, Any]:
    out = {k: (v[0] if isinstance(v, list) else v) for k in ROW_METRICS if isinstance((v := (card_mx or {}).get(k)), (list, str))}
    if isinstance(since := (card_mx or {}).get("r2s"), list) and len(since) == 3 and (days := _try(lambda: (_d(since[1]) - _d(since[2])).days)) is not None: out["r2s"] = [since[0], days]
    return out
build_top20_view_model = lambda report, *, report_sha256, option_index, zh_names=None, ladders=None, quotes=None, badges=None, metrics=None: {"schema": VM_TOP20_SCHEMA, "generated_at": str(report["generated_at"]), "report_sha256": report_sha256, "price_state": "NO_QUOTE", "coverage": {**{k: int(report["coverage"][k]) for k in ("frozen_industry_layer_count", "screened_symbol_count", "sec_listing_identity_count", "annual_two_period_sec_bound_count")}, **{k: str(report["coverage"][k]) for k in ("latest_annual_filed_at", "latest_annual_period_end", "sec_identity_retrieved_at", "sec_annual_retrieved_at")}}, "rows": [{"rank": int(r["rank"]), "ticker": (t := str(r["ticker"]).upper()), "score": float(r["score"]), "original_layer": str(r["original_layer"]), "revenue_yoy": float(r["revenue_yoy"]), "net_income_margin": None if r.get("net_income_margin") is None else float(r["net_income_margin"]), "annual_revenue_usd": float(r["annual_revenue_usd"]), "prior_annual_revenue_usd": float(r["prior_annual_revenue_usd"]), "filed": str(r["filed"]), "period_end": str(r["period_end"]), "price_state": "NO_QUOTE", "has_option_card": (sh := option_index.get(t)) is not None, "option_shard": sh, "name_zh": _clean_zh((zh_names or {}).get(t)), **(quotes or {}).get(t, {}), **({"bd": (badges or {})[t]} if (badges or {}).get(t) else {}), **({"mx": rmx} if (rmx := row_mx((metrics or {}).get(t))) else {}), **({"est": est} if isinstance((ladders or {}).get(t), dict) and (est := compact_estimate(ladders[t])) is not None else {})} for r in report["ranks"]]}
def _company_card_entry(row: dict[str, Any], rr: dict[str, Any] | None, option_index: dict[str, str], zm: dict[str, list[str]], quotes: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]: t = str(row["ticker"]).upper(); sh = option_index.get(t); return {"ticker": t, "state": str(row["state"]), "price_state": "NO_QUOTE", "has_option_card": sh is not None, "option_shard": sh, "name_zh": _clean_zh(zm.get(t)), "rank": int(rr["rank"]) if rr else None, "score": float(rr["score"]) if rr else None, "original_layer": str(rr["original_layer"]) if rr else None, "annual_revenue_usd": float(rr["annual_revenue_usd"]) if rr else None, "prior_annual_revenue_usd": float(rr["prior_annual_revenue_usd"]) if rr else None, **(quotes or {}).get(t, {}), **({"exchange": str(row["exchange"])} if row.get("exchange") else {}), **({"revenue_yoy": float(row["revenue_yoy"]), "net_income_margin": None if row.get("net_income_margin") is None else float(row["net_income_margin"]), "filed": str(row["filed"]), "period_end": str(row["period_end"])} if row["state"] == "SEC_10K_TWO_YEAR_BOUND" else {})}
def _trim_lookup(lookup: dict[str, Any] | None, limit: int) -> dict[str, Any] | None:
    if not isinstance(lookup, dict) or not isinstance(lookup.get("rows"), list) or len(lookup["rows"]) <= limit: return lookup
    rows, buckets = [r for r in lookup["rows"] if isinstance(r, dict)], {}; is_pri = lambda r: r.get("cv") or str(r.get("src") or "").startswith(("REVIEWED", "UNIVERSE", "ID_SHARD")); kept = [r for r in rows if is_pri(r)][:limit]; [buckets.setdefault(str(r.get("k") or ""), []).append(r) for r in rows if not is_pri(r)]
    while len(kept) < limit and any(buckets.values()): [((kept.append(buckets[mkt].pop(0)) if buckets[mkt] and len(kept) < limit else None), (buckets.pop(mkt, None) if not buckets[mkt] else None)) for mkt in list(buckets)]
    return {**lookup, "rows": sorted(kept, key=lambda r: str(r.get("s") or ""))}
_strip_sr = lambda cards, keys: [((c.__setitem__("sr", {k: v for k, v in sr.items() if k not in keys})), (None if c["sr"] else c.pop("sr", None))) for c in cards.values() if isinstance(sr := c.get("sr"), dict)]
def _set_shard_lk(shards: dict[str, dict[str, Any]], lookup: dict[str, Any] | None, shard_count: int = COMPANY_SHARDS) -> None:
    for idx, k in enumerate(VM_COMPANY_SHARD_KEYS[:shard_count]):
        shards[k].pop("lk", None)
        if idx == 0 and lookup: shards[k]["lk"] = lookup
        elif idx and (own := [r for r in (lookup or {}).get("rows", []) if company_shard_of(str(r.get("s", "")), shard_count) == idx]): shards[k]["lk"] = {**lookup, "rows": own}
def _shard_dicts(meta_base: dict[str, Any], all_cards: dict[str, Any], lookup: dict[str, Any] | None, evicted: dict[str, dict[str, Any]] | None, shard_count: int = COMPANY_SHARDS) -> dict[str, dict[str, Any]]: groups: list[dict[str, Any]] = [{} for _ in range(shard_count)]; [groups[company_shard_of(t, shard_count)].__setitem__(t, {**c, **({"sr": dict(c["sr"])} if isinstance(c.get("sr"), dict) else {})}) for t, c in all_cards.items()]; out = {VM_COMPANY_SHARD_KEYS[idx]: {**meta_base, "route": COMPANY_ROUTE, "shard_index": idx, "shard_count": shard_count, "cards": cards, "evicted": {s: r for s, r in (evicted or {}).items() if company_shard_of(s, shard_count) == idx}} for idx, cards in enumerate(groups)}; _set_shard_lk(out, lookup, shard_count); return out
def build_company_view_models(report: dict[str, Any], *, report_sha256: str, option_index: dict[str, str], zh_names: dict[str, list[str]] | None = None, ladders: dict[str, Any] | None = None, quotes: dict[str, dict[str, Any]] | None = None, lookup: dict[str, Any] | None = None, deep: dict[str, dict[str, Any]] | None = None, metrics: dict[str, dict[str, Any]] | None = None, u4: dict[str, dict[str, Any]] | None = None, evicted: dict[str, dict[str, Any]] | None = None, serenity: dict[str, dict[str, Any]] | None = None) -> dict[str, str]: kw = dict(report_sha256=report_sha256, option_index=option_index, zh_names=zh_names, evicted=evicted); _req(plain := _company_blobs(report, **kw), "COMPANY_SHARD_SIZE_EXCEEDED"); trials = ((ladders, quotes, lookup, deep, metrics, serenity), (ladders, quotes, lookup, None, metrics, serenity), (ladders, quotes, lookup, None, metrics, None), (ladders, quotes, None, None, metrics, serenity), (ladders, quotes, None, None, metrics, None), (ladders, quotes, lookup, None, None, None), (ladders, quotes, None, None, None, None), (ladders, None, None, None, None, None), (None, quotes, None, None, None, None)); return next((rich for rl, rq, rlk, rd, rmx, rsr in trials if (rl or rq or rlk or rd or rmx or rsr) and (rich := _company_blobs(report, **kw, ladders=rl, quotes=rq, lookup=rlk, deep=rd, metrics=rmx, u4=u4 if rmx else None, serenity=rsr))), plain)
def build_company_deep(report: dict[str, Any], deep: dict[str, dict[str, Any]] | None, extra_tickers: set[str] | None = None) -> str: known = {str(r["ticker"]).upper() for r in report["universe"]} | {t.upper() for t in (extra_tickers or ())}; cards = {t.upper(): dc for t, dc in sorted((deep or {}).items()) if t.upper() in known and isinstance(dc, dict) and dc}; body = _jd({"schema": VM_COMPANY_DEEP_SCHEMA, "as_of": str(report["generated_at"])[:10], "cards": cards}) if cards else ""; return body if body and len(body.encode("utf-8")) <= VM_BLOB_MAX_BYTES else ""
def _company_blobs(report: dict[str, Any], *, report_sha256: str, option_index: dict[str, str], zh_names: dict[str, list[str]] | None = None, ladders: dict[str, Any] | None = None, quotes: dict[str, dict[str, Any]] | None = None, lookup: dict[str, Any] | None = None, deep: dict[str, dict[str, Any]] | None = None, metrics: dict[str, dict[str, Any]] | None = None, u4: dict[str, dict[str, Any]] | None = None, evicted: dict[str, dict[str, Any]] | None = None, serenity: dict[str, dict[str, Any]] | None = None, raise_on_exceed: bool = False) -> dict[str, str]:
    zm, ranks = zh_names or {}, {str(r["ticker"]).upper(): r for r in report["ranks"]}; all_cards = {str(r["ticker"]).upper(): _company_card_entry(r, ranks.get(str(r["ticker"]).upper()), option_index, zm, quotes) for r in sorted(report["universe"], key=lambda it: str(it["ticker"]).upper())}; [all_cards[t.upper()].__setitem__(field, xf(v) if xf else v) for field, src, xf in (("estimate_ladders", ladders, card_block), ("dc", deep, None), ("mx", metrics, None), ("u4", u4, None), ("sr", serenity, None)) for t, v in (src or {}).items() if t.upper() in all_cards and isinstance(v, dict) and (field == "estimate_ladders" or v)]; meta_base = {"schema": VM_COMPANY_SCHEMA, "generated_at": str(report["generated_at"]), "report_sha256": report_sha256, "price_state": "NO_QUOTE", "sec_annual_retrieved_at": str(report["coverage"]["sec_annual_retrieved_at"])}; single = _jd({**meta_base, **({"lk": lookup} if lookup else {}), "shard_index": 0, "shard_count": 1, "cards": all_cards, **({"evicted": evicted} if evicted else {})})
    if len(single.encode("utf-8")) <= COMPANY_SHARD_SAFE_PREFLIGHT_BYTES: return {VM_COMPANY_KEY: single}
    over = lambda b, lim=COMPANY_SHARD_SAFE_PREFLIGHT_BYTES: [k for k, v in b.items() if len(v.encode("utf-8")) > lim]
    for n_shards in dict.fromkeys((COMPANY_SHARDS, COMPANY_SHARDS_MAX)):
        shards = _shard_dicts(meta_base, all_cards, lookup, evicted, n_shards); bodies = {k: _jd(m) for k, m in shards.items()}
        for stage in (("rt", "vg", "lc"), ("fq", "ue")): [(_strip_sr(shards[k]["cards"], stage), bodies.__setitem__(k, _jd(shards[k]))) for k in over(bodies)]
        if over(bodies) and isinstance(lookup, dict) and isinstance(lookup.get("rows"), list):
            for cap in (120, 80, 50):
                if len(lookup["rows"]) > cap:
                    _set_shard_lk(shards, _trim_lookup(lookup, cap), n_shards); bodies = {k: _jd(m) for k, m in shards.items()}
                    if not over(bodies): break
        if not over(bodies, COMPANY_SHARD_HARD_LIMIT_BYTES): return bodies
    cp.req(not raise_on_exceed, "COMPANY_SHARD_SIZE_EXCEEDED"); return {}
def build_view_model_lazy(report: dict[str, Any], *, report_body: str, option_lazy: dict[str, str] | None = None, zh_names: dict[str, list[str]] | None = None, ladders: dict[str, Any] | None = None, extras: dict[str, Any] | None = None, quotes: dict[str, dict[str, Any]] | None = None, lookup: dict[str, Any] | None = None, deep: dict[str, dict[str, Any]] | None = None, badges: dict[str, list[str]] | None = None, metrics: dict[str, dict[str, Any]] | None = None, split: bool = False, u4: dict[str, dict[str, Any]] | None = None, evicted: dict[str, dict[str, Any]] | None = None, serenity: dict[str, dict[str, Any]] | None = None, deep_extra: set[str] | None = None) -> dict[str, str]:
    try:
        rsha, opt_idx = _sha256(report_body), option_shard_index(option_lazy)
        if not (cblobs := build_company_view_models(report, report_sha256=rsha, option_index=opt_idx, zh_names=zh_names, ladders=ladders, quotes=quotes, lookup=lookup, deep=None if split else deep, metrics=metrics, u4=u4, evicted=evicted, serenity=serenity)): return {}
        if split and (deep_body := build_company_deep(report, deep, extra_tickers=deep_extra)): cblobs[VM_COMPANY_DEEP_KEY] = deep_body
        bdg = None if deep and (not split or not cblobs.get(VM_COMPANY_DEEP_KEY)) and not any('"dc":' in b for b in cblobs.values()) else badges; return next(({VM_TOP20_KEY: top, **cblobs} for rl, rex, rq, rb, rmx in ((ladders, extras, quotes, bdg, metrics), (ladders, {"gt20": extras["gt20"]} if isinstance(extras, dict) and "gt20" in extras else None, quotes, bdg, metrics), (ladders, None, quotes, bdg, metrics), (ladders, None, quotes, None, metrics), (None, None, quotes, None, metrics), (None, None, quotes, None, None), (None, None, None, None, None)) if len((top := _jd({**build_top20_view_model(report, report_sha256=rsha, option_index=opt_idx, zh_names=zh_names, ladders=rl, quotes=rq, badges=rb, metrics=rmx), **(rex or {})})).encode("utf-8")) <= VM_BLOB_MAX_BYTES), {})
    except Exception: return {}
HV_DAYS, HV_WEEKS, WEEKLY_HORIZON, MONTHLY_HORIZON, STALE_MAX_DAYS = 21, 26, 7, 30, 900; RECEIVABLE_TAGS = (("us-gaap", ("AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsReceivableNet")), ("ifrs-full", ("CurrentTradeReceivables", "TradeAndOtherCurrentReceivables"))); EXTRA_COST_TAG = "CostOfGoodsAndServiceExcludingDepreciationDepletionAndAmortization"; hv_from_closes = lambda closes, per_year, n: None if len(xs := [_u4_num(c) for c in closes[-(n + 1):]]) < n + 1 or any(x is None for x in xs) else round(statistics.stdev([math.log(b / a) for a, b in zip(xs, xs[1:])]) * math.sqrt(per_year) * 100, 1)
def daily_closes(root: Path, symbol: str, *, cache: dict[str, list[Any]] | None = None) -> list[float]:
    up = symbol.upper(); rows = cache[up] if cache is not None and up in cache else _u4_try(lambda: json.loads((Path(root) / "data/cache/universe_prices/bars" / cp.bar_cache_name(up)).read_text(encoding="utf-8")), ())
    if cache is not None and up not in cache and isinstance(rows, list): cache[up] = rows
    return [r[1] for r in rows if isinstance(r, list) and len(r) >= 2] if isinstance(rows, list) else []
def quote_currency(symbol: str, row_ccy: Any = None, shards: dict[str, Any] | None = None) -> tuple[str, float] | None:
    """Native quote currency of a listing and the factor to its major unit: quote row, then the global price shard row, then the listing suffix (Yahoo quotes London in pence). A non-US listing never falls back to USD."""
    import build_price_shards as yts
    up = symbol.upper(); sfx = "." + up.rsplit(".", 1)[1] if "." in up else ""; mkt, ccy = yts.SUFFIX_MARKET_CURRENCY.get(sfx, (None, None)) if sfx else ("US", "USD"); code, rows = up.rsplit(".", 1)[0], (((shards or {}).get(mkt) or {}).get("rows") or {}) if sfx else {}
    shard = next((r[3] for k in (code, code.replace("-", " ")) if isinstance(r := rows.get(k), list) and len(r) > 3 and r[3]), None) or next((r[3] for k, r in rows.items() if mkt == "EUROPE" and k.endswith("|" + code) and isinstance(r, list) and len(r) > 3 and r[3]), None)
    raw = str(row_ccy or shard or ("GBX" if sfx == ".L" else ccy) or "").strip()
    return ("GBP", 0.01) if raw in ("GBp", "GBX", "GBx") else (raw.upper(), 1.0) if len(raw) == 3 and raw.isalpha() else None
def hv_blocks(root: Path, prices: dict[str, Any] | None, tickers: list[str], *, bars_cache: dict[str, list[Any]] | None = None) -> dict[str, dict[str, Any]]:
    out, syms, shards = {}, (prices or {}).get("symbols") or {}, _u4_try(lambda: json.loads((Path(root) / "data/cache/price_shards_latest.json").read_text(encoding="utf-8"))["shards"], {})
    for t in (x.upper() for x in tickers):
        try:
            row, daily = (syms.get(t) if isinstance(syms.get(t), dict) else {}), daily_closes(root, t, cache=bars_cache); hv, basis, spot = hv_from_closes(daily, 252, HV_DAYS), "D", _u4_num(daily[-1]) if daily else None
            if hv is None and _u4_num(row.get("hv30")): hv = round(float(row["hv30"]), 1)
            if hv is None: hv, basis = hv_from_closes([c for _, c in row.get("closes_w") or []], 52, HV_WEEKS), "W"
            if hv is None: continue
            if row.get("price_state") == "QUOTED" and _u4_num(row.get("price")): spot = _u4_num(row["price"])
            elif spot is None and row.get("closes_w"): spot = _u4_num(row["closes_w"][-1][1])
            if spot is not None and (qc := quote_currency(t, row.get("currency"), shards)): out[t] = {"hv": hv, "b": basis, "p": float(f"{spot * qc[1]:.6g}"), "c": qc[0]}
        except Exception: continue
    return out
hv_cycle = lambda block, days: None if not block else ["hv", days, block["hv"], block["p"], block["c"], float(f"{block['p'] * math.exp(-(m := block['hv'] / 100 * math.sqrt(days / 365))):.5g}"), float(f"{block['p'] * math.exp(m):.5g}"), block["b"]]
def yoy_pick(fy: list[tuple[str, float]], q: list[tuple[str, float]], today: date) -> list[Any] | None:
    fy, q, found = sorted({(e, v) for e, v in fy if v > 0}), sorted({(e, v) for e, v in q if v > 0}), []
    if q and (prev := next((v for e, v in q if 350 <= (_d(q[-1][0]) - _d(e)).days <= 380), None)): found.append([round((q[-1][1] / prev - 1) * 100, 1), "Q", q[-1][0]])
    if len(fy) >= 2 and 350 <= (_d(fy[-1][0]) - _d(fy[-2][0])).days <= 380: found.append([round((fy[-1][1] / fy[-2][1] - 1) * 100, 1), "A", fy[-1][0]])
    if fy and len(last4 := q[-4:]) == 4 and all(75 <= (_d(b[0]) - _d(a[0])).days <= 110 for a, b in zip(last4, last4[1:])) and _d(last4[-1][0]) > _d(fy[-1][0]): found.append([round((sum(v for _, v in last4) / fy[-1][1] - 1) * 100, 1), "T", last4[-1][0]])
    return max(found, key=lambda g: (g[2], "TAQ".index(g[1]))) if found else None
tw_yoy = lambda rec: _u4_try(lambda: next(([round(float(rec[k]) * 100, 1), kind, str(rec["latest_month"])] for k, kind in (("monthly_yoy", "M"), ("ytd_yoy", "C")) if _num_cell(rec.get(k)) and abs(rec[k]) < 100_000), None)); _row_pt = lambda r: _u4_try(lambda: (str(r["asOfDate"]), float(r["reportedValue"]["raw"]))); _rows = lambda series, key: sorted(x for r in (series or {}).get(key) or [] if (x := _row_pt(r)) is not None)
def yahoo_u4(series: dict[str, Any], today: date) -> dict[str, Any]:
    out, q, a = {}, _rows(series, "quarterlyTotalRevenue"), _rows(series, "annualTotalRevenue")
    if got := yoy_pick(a, q, today): out["y"] = got
    ar, aa = _rows(series, "quarterlyAccountsReceivable"), _rows(series, "annualAccountsReceivable")
    if ar and q and (dict(q).get(ar[-1][0]) or 0) > 0: out["d"] = [round(ar[-1][1] / (dict(q)[ar[-1][0]] * 4) * 365, 1), "Q", ar[-1][0]]
    elif aa and a and (dict(a).get(aa[-1][0]) or 0) > 0: out["d"] = [round(aa[-1][1] / dict(a)[aa[-1][0]] * 365, 1), "A", aa[-1][0]]
    ocf, capex, ends = dict(_rows(series, "quarterlyOperatingCashFlow")), dict(_rows(series, "quarterlyCapitalExpenditure")), [e for e, _ in q[-4:]]
    if len(ends) == 4 and all(e in ocf and e in capex for e in ends) and sum(v for _, v in q[-4:]) > 0: out["f"] = [round(sum(ocf[e] + capex[e] for e in ends) / sum(v for _, v in q[-4:]) * 100, 1), "Q", ends[-1]]
    elif a and a[-1][0] in (fcf_a := dict(_rows(series, "annualFreeCashFlow"))) and a[-1][1] > 0: out["f"] = [round(fcf_a[a[-1][0]] / a[-1][1] * 100, 1), "Y", a[-1][0]]
    oi, eq, cash, debt = _rows(series, "quarterlyOperatingIncome"), dict(_rows(series, "quarterlyStockholdersEquity")), dict(_rows(series, "quarterlyCashAndCashEquivalents")), _rows(series, "quarterlyTotalDebt")
    if len(oi_e := [e for e, _ in oi[-4:]]) == 4 and oi_e[-1] in eq and oi_e[-1] in cash and debt and debt[-1][0] < oi_e[-1] and (_d(oi_e[-1]) - _d(debt[-1][0])).days <= 400 and (ic := debt[-1][1] + eq[oi_e[-1]] - cash[oi_e[-1]]) > 0: out["r"] = [round(sum(v for _, v in oi[-4:]) * 0.79 / ic * 100, 1), "D", oi_e[-1]]
    return out
def _tagged(facts: dict[str, Any], tags: tuple[tuple[str, tuple[str, ...]], ...], unit: str, duration: bool) -> list[list[dict[str, Any]]]:
    import revenue_consensus_quarterly as m; out = []
    for tax, names in tags:
        for tag in names:
            got: dict[tuple[str, str], dict[str, Any]] = {}; [got.__setitem__(k, r) for r in ((((facts.get("facts") or {}).get(tax) or {}).get(tag) or {}).get("units") or {}).get(unit) or [] if isinstance(r, dict) and r.get("form") in m.FORMS and r.get("end") and isinstance(r.get("val"), (int, float)) and ("start" in r) == duration and ((k := (r.get("start", ""), r["end"])) not in got or str(r.get("filed")) >= str(got[k].get("filed")))]
            if got: out.append(list(got.values()))
    return sorted(out, key=lambda rs: max(r["end"] for r in rs), reverse=True)
def sec_annual(facts: dict[str, Any] | None) -> dict[str, Any] | None:
    import revenue_consensus_quarterly as m; best = max((("".join(()), fy[-1][0], {"end": fy[-1][0], "revenue": fy[-1][1], "prior": fy[-2][1]}) for rs in (m._cands(facts, "rev", True) if facts else ()) if len(fy := sorted((r["end"], r["val"]) for r in rs if m._fy(r) and r["val"] > 0)) >= 2 and 350 <= (_d(fy[-1][0]) - _d(fy[-2][0])).days <= 380), key=lambda it: it[1], default=None); return {**best[2], "ccy": m.unit_of(facts)} if best and facts else None
def sec_yoy(facts: dict[str, Any] | None, today: date) -> list[Any] | None:
    import revenue_consensus_quarterly as m; rows = (m._cands(facts, "rev", True) or [[]])[0] if facts else []; y = yoy_pick([(r["end"], r["val"]) for r in rows if m._fy(r)], [(r["end"], r["val"]) for r in rows if 80 <= (_d(r["end"]) - _d(r["start"])).days <= 100], today) if rows else None; return y if y and (today - _d(y[2])).days <= STALE_MAX_DAYS else None
yoy_alt = lambda facts, series, tw_rec, today: tw_yoy(tw_rec) or sec_yoy(facts, today) or (yahoo_u4(series, today).get("y") if series else None)
def sec_u4(facts: dict[str, Any] | None, mx: dict[str, Any] | None, today: date, *, unit: str | None = None) -> dict[str, Any]:
    import revenue_consensus_quarterly as m; out: dict[str, Any] = {}
    if not facts or not ((facts.get("facts") or {}).get("us-gaap") or (facts.get("facts") or {}).get("ifrs-full")): return out
    mx, unit = mx or {}, (unit if unit is not None else m.unit_of(facts)); rev_c = m._cands(facts, "rev", True, unit=unit); rows = rev_c[0] if rev_c else []; fy, qs = [(r["end"], r["val"]) for r in rows if m._fy(r)], [(r["end"], r["val"]) for r in rows if 80 <= (_d(r["end"]) - _d(r["start"])).days <= 100]
    if (y := yoy_pick(fy, qs, today)) and (today - _d(y[2])).days <= STALE_MAX_DAYS: out["y"] = y
    if (rev_t := next((t for rs in rev_c if (t := m._ttm(rs)) is not None), None)) and rev_t[0] > 0:
        end = rev_t[1]; near = lambda t: t is not None and abs((_d(t[1]) - _d(end)).days) <= m.TTM_SAME_PERIOD_DAYS
        if ni := next((t for rs in m._cands(facts, "ni", True, unit=unit) if near(t := m._ttm(rs))), None): out["n"] = [round(ni[0] / rev_t[0] * 100, 1), "T", end]
        elif (fy_rev := {r["end"]: r["val"] for rs in reversed(rev_c) for r in reversed(rs) if m._fy(r) and r["val"] > 0}) and (fy_ni := {r["end"]: r["val"] for rs in m._cands(facts, "ni", True, unit=unit) for r in rs if m._fy(r) and r["end"] in fy_rev}): e = max(fy_ni); out["n"] = [round(fy_ni[e] / fy_rev[e] * 100, 1), "A", e]
        if not isinstance(mx.get("gm"), list):
            cost, oi, pre = next((t for rs in _tagged(facts, (("us-gaap", (EXTRA_COST_TAG,)),), unit, True) if near(t := m._ttm(rs))), None), next((t for rs in m._cands(facts, "oi", True, unit=unit) if near(t := m._ttm(rs))), None), next((t for rs in m._cands(facts, "pre", True, unit=unit) if near(t := m._ttm(rs))), None)
            if g := next(([round(v / rev_t[0] * 100, 1), k, end] for v, k in ((rev_t[0] - cost[0] if cost else None, "X"), (oi[0] if oi else None, "O"), (pre[0] if pre else None, "P")) if v is not None), None): out["g"] = g
        if not isinstance(mx.get("roic"), list) and (assets := next(iter(m._cands(facts, "assets", False, unit=unit)), None)):
            day = (top := max(assets, key=lambda r: r["end"]))["end"]; at_u = lambda k: next((r["val"] for rs in m._cands(facts, k, False, unit=unit) for r in rs if r["end"] == day), None); ttm_u = lambda k: next((t for rs in m._cands(facts, k, True, unit=unit) if (t := m._ttm(rs)) is not None and abs((_d(t[1]) - _d(day)).days) <= m.TTM_ALIGN_DAYS), None); eq, cash, lt = at_u("eq"), at_u("cash") or 0.0, at_u("debt_lt"); debt = (at_u("debt_cur") or 0.0) + lt if lt is not None else (at_u("debt_tot") or 0.0); oi, pre, ic = ttm_u("oi"), ttm_u("pre"), None if eq is None else debt + eq - cash
            if oi is None and pre is not None and ic and ic > 0: out["r"] = [round(pre[0] * (1 - m.TAX_DEFAULT) / ic * 100, 1), "E", day]
            elif oi is not None and ic is not None and ic <= 0 and top["val"] > 0: out["r"] = [round(oi[0] * (1 - m.TAX_DEFAULT) / top["val"] * 100, 1), "S", day]
    if not isinstance(mx.get("fm"), list) and (cfo_fy := sorted((r for r in next(iter(m._cands(facts, "cfo", True, unit=unit)), []) if m._fy(r)), key=lambda r: r["end"])) and (cap := next((r for r in next(iter(m._cands(facts, "capex", True, unit=unit)), []) if m._fy(r) and r["end"] == cfo_fy[-1]["end"]), None)) and (rv := next((v for e, v in fy if e == cfo_fy[-1]["end"]), None)) and rv > 0 and (today - _d(cfo_fy[-1]["end"])).days <= STALE_MAX_DAYS: out["f"] = [round((cfo_fy[-1]["val"] - cap["val"]) / rv * 100, 1), "Y", cfo_fy[-1]["end"]]
    if not isinstance(mx.get("pc"), list) and (ar := _tagged(facts, RECEIVABLE_TAGS, unit, False)) and rev_t and rev_t[0] > 0 and (rv := next((t for rs in rev_c if (t := m._ttm(rs, (top := max(ar[0], key=lambda r: r["end"]))["end"])) is not None), None)) and rv[0] > 0 and top["val"] >= 0 and abs((_d(rv[1]) - _d(top["end"])).days) <= 100: out["d"] = [round(top["val"] / rv[0] * 365, 1), "T", top["end"]]
    return out
def add_yahoo_caps(quotes: dict[str, dict[str, Any]] | None, prices: dict[str, Any] | None, fund: dict[str, Any] | None) -> dict[str, dict[str, Any]] | None:
    for t, v in (quotes or {}).items():
        q, series, row = (v.get("q") if isinstance(v, dict) else None), (fund or {}).get(t), ((prices or {}).get("symbols") or {}).get(t)
        if q and "mc" not in q and series and isinstance(row, dict) and (newest := max(((rs[-1][0], rs[-1][1]) for rs in (_rows(series, "quarterlyOrdinarySharesNumber"), _rows(series, "annualOrdinarySharesNumber")) if rs and rs[-1][1] > 0), default=None)) and (usd := _u4_num(row.get("price_usd"))): q["mc"], q["ms"] = round(usd * newest[1]), "Y"
    return quotes
adr_parents = lambda root: _u4_try(lambda: {str(v["adr"]).upper(): str(k).upper() for k, v in json.loads((Path(root) / "config/option-adr-map-v1.json").read_text(encoding="utf-8"))["listings"].items() if str(k).upper().endswith((".TW", ".TWO"))}, {})
def build(universe: list[dict[str, Any]], index: dict[str, tuple[str, Any]], mx_all: dict[str, dict[str, Any]] | None, fund: dict[str, Any] | None, tw: dict[str, Any] | None, today: date, load=None, parents: dict[str, str] | None = None, fx: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    import revenue_consensus_quarterly as m; out = {}
    for row in universe:
        sym = str(row["ticker"]).upper()
        try:
            mx = (mx_all or {}).get(sym) or {}; xs = mx.get("xs") if isinstance(mx.get("xs"), list) and len(mx["xs"]) == 7 else None; bound, (_cik, p) = row.get("state") == "SEC_10K_TWO_YEAR_BOUND", index.get(sym, (None, None)); facts = _u4_try(lambda: (load or (lambda fp: json.loads(fp.read_text(encoding="utf-8"))))(p) if p and p.is_file() else None); u = m.unit_of(facts) if facts else "USD"; got = {**(yahoo_u4(fund[sym], today) if (fund or {}).get(sym) else {}), **(sec_u4(facts, mx, today, unit=u) if facts else {})}
            if (t := tw_yoy((tw or {}).get(sym) or (tw or {}).get((parents or {}).get(sym, "")))) is not None: got["y"] = t
            have = {"y": bound or (xs is not None and _num_cell(xs[5])), "n": (bound and row.get("net_income_margin") is not None) or (xs is not None and _num_cell(xs[6])), "g": isinstance(mx.get("gm"), list) or (xs is not None and _num_cell(xs[4])), "r": isinstance(mx.get("roic"), list) or (xs is not None and _num_cell(xs[0])), "f": isinstance(mx.get("fm"), list) or (xs is not None and _num_cell(xs[3])), "d": isinstance(mx.get("pc"), list)}; u4 = {k: v for k, v in got.items() if not have.get(k)}
            if facts and isinstance(mx.get("fcf"), list) and u != "USD" and isinstance((rate := (fx or {}).get(u) or {}).get("usd_per_unit"), (int, float)) and rate.get("as_of"): u4["x"] = [u, rate["usd_per_unit"], str(rate["as_of"])[:10], str(rate.get("source") or "")[:40]]
            if u4: out[sym] = u4
        except Exception: continue
    return out
macro_builder = sys.modules[__name__]
