"""Seal manifest, pointer, and lazy market/options builders shared by v3.4.2+ snapshot sealers."""
from __future__ import annotations
import hashlib, json, os, re, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import build_v213_macro_industry_research as macro_builder, build_zh_names  # noqa: E402
from v342_cadence import PRICE_MARKETS  # noqa: E402

MACRO_KEY, CONTRACT_ID = "v213:macro-industry:latest", "v213-stored-snapshot-v1"
GENERATED_AT = CLAIMED_AT = PUBLISHED_DATA_AS_OF = "2026-09-15T12:00:00Z"; PROMOTED_AT = "2026-09-15T13:00:00Z"
SNAPSHOT_ROOT = ROOT / (os.environ.get("II_SNAPSHOT_ROOT", "").strip() or "state/v213-snapshots")
SEAL_KEY, LAZY_BLOB_PREFIX, COVERAGE_KEY, STAGE1F_HISTORY_MARKER = "v213:snapshot-seal:v1", "blob:v1:", "v213:options-coverage:v1", "@"
IDENTITY_SHARDS_PATH, IDENTITY_MAX_AGE = ROOT / "data/cache/identity_shards_latest.json", timedelta(days=8)
BOTTLENECK_V3_PATH, BOTTLENECK_V3_KEY, BOTTLENECK_V3_MAX_AGE = ROOT / "data/cache/bottleneck_top20_v3.json", "v213:bottleneck-top20:v3", timedelta(hours=13)
MARKET_OBSERVATIONS_PATH, MARKET_OBSERVATIONS_MAX_AGE = ROOT / "data/cache/market_quotes_options.json", timedelta(hours=5)
PRICE_SHARDS_PATH, PRICE_SHARD_MAX_AGE, LAZY_BODY_MAX_BYTES = ROOT / "data/cache/price_shards_latest.json", timedelta(days=3), 1_900_000
OBJECT_KEYS = ["v21:top20:latest", "scores:latest", "source_views:latest", "source_plan:latest", "reports:latest", "reports:morning:latest", "reports:evening:latest", "last_successful_pipeline_timestamp", "v212:top20-report:latest", "v213:top20-report:latest", "v213:source-federation:latest", "v213:source-independence:latest", "v213:activation-claim"]
PAYLOAD_NAMES = ["top20_json", "source_plan_json", "report_text", "v212_top20_report_json", "v213_top20_report_json", "source_federation_json", "source_independence_json"]
PAYLOAD_OBJECT = dict(zip(PAYLOAD_NAMES, ["v21:top20:latest", "source_plan:latest", "reports:latest", "v212:top20-report:latest", "v213:top20-report:latest", "v213:source-federation:latest", "v213:source-independence:latest"]))
STAGE1F_HISTORY_KEYS = ("ticker", "currency", "hv20", "hv60", "observations", "start_date_20", "start_date_60", "asof_date", "source_url", "source_sha256", "price_basis")
COVERAGE_NOTE_CODES = ["CATALOG_COUNT_IS_NOT_INDEPENDENT_CONFIRMATION", "DECLARED_IS_NOT_COLLECTED_OR_LIVE", "EOD_INDEX_AND_DELTA_NOT_ADMITTED_BY_THIS_VIEW", "NO_RAW_QUOTES_IN_THIS_OBJECT", "ORIGIN_LINEAGE_UNKNOWN_NO_CORROBORATION_METRIC", "UNCATALOGUED_JURISDICTIONS_ARE_NOT_COVERAGE"]
_sha = lambda raw: hashlib.sha256(raw.encode("utf-8")).hexdigest()
_dumps = lambda obj: json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
_utc = lambda s: datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)

def lazy_identity_bodies(path: Path, now: datetime) -> "dict[str, str]":
    try:
        doc = json.loads(path.read_bytes().decode("utf-8"))
        if doc.get("schema") != "v213-identity-shard-v2" or not timedelta(0) <= now - _utc(doc["generated_at"]) <= IDENTITY_MAX_AGE: return {}
        if not set(tok := doc.get("token_shards", {})) <= {str(b) for b in range(8)}: return {}
        bodies = {f"v213:identity:v2:{pfx}:{b}": _dumps(s) for pfx, src in (("sym", doc["symbol_shards"]), ("name", doc["name_shards"]), ("tok", tok)) for b, s in sorted(src.items())}
    except (OSError, ValueError, KeyError, TypeError, AttributeError): return {}
    return {} if ("v213:identity:v2:sym:A" not in bodies or any(len(b.encode("utf-8")) > 2_000_000 for b in bodies.values())) else bodies

class CapturedInput:
    __slots__ = ("_raw",)
    def __init__(self, raw: bytes | None):
        if raw is not None and (type(raw) is not bytes or len(raw) > 16 * 1024 * 1024): raise ValueError("CAPTURED_INPUT_BOUND")
        object.__setattr__(self, "_raw", raw)
    def __setattr__(self, name, value): raise AttributeError("CAPTURED_INPUT_IMMUTABLE")
    exists = lambda self: self._raw is not None
    def read_bytes(self):
        if self._raw is None: raise FileNotFoundError("CAPTURED_INPUT_ABSENT")
        return self._raw
    def read_text(self, encoding="utf-8"):
        if encoding not in ("utf-8", "utf-8-sig"): raise ValueError("CAPTURED_INPUT_ENCODING")
        return self.read_bytes().decode(encoding, "strict")
    __str__ = lambda self: "CAPTURED_INPUT"

class CapturedPublicationInputs:
    __slots__ = ("_entries",)
    def __init__(self, entries: dict[str, bytes | None]):
        if type(entries) is not dict or not 1 <= len(entries) <= 1024: raise ValueError("CAPTURED_CATALOG_BOUND")
        object.__setattr__(self, "_entries", tuple((k, CapturedInput(v)) for k, v in sorted(entries.items())))
    def __setattr__(self, name, value): raise AttributeError("CAPTURED_CATALOG_IMMUTABLE")
    def operand(self, name):
        try: return next(v for k, v in self._entries if k == name)
        except StopIteration: raise ValueError("CAPTURED_INPUT_NOT_SELECTED") from None
    manifest = lambda self: {n: hashlib.sha256(v.read_bytes()).hexdigest() if v.exists() else "ABSENT" for n, v in self._entries}

def expand_sealed_cycle(cycle: dict, per_ticker_history: object = None) -> dict:
    if not isinstance(cycle, dict) or ((raw := cycle.get("historical_volatility")) != STAGE1F_HISTORY_MARKER and not isinstance(raw, list)): return cycle
    vals = per_ticker_history if raw == STAGE1F_HISTORY_MARKER else raw
    return {**cycle, "historical_volatility": dict(zip(STAGE1F_HISTORY_KEYS, vals))} if isinstance(vals, list) and len(vals) == len(STAGE1F_HISTORY_KEYS) else cycle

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
        elif common is not None:
            cycles["_hv"] = common
            for p in ("weekly", "monthly"):
                if isinstance(c := cycles.get(p), dict) and isinstance(c.get("historical_volatility"), list): c["historical_volatility"] = STAGE1F_HISTORY_MARKER

def lazy_market_bodies(path: Path, now: datetime) -> "dict[str, str]":
    from validate_v213_market_products import MarketProductValidationError, degrade_bad_strategy_blocks, validate_covered_call_cycle
    import public_options_provider_gate as option_rights
    policy = option_rights.load_public_option_policy(ROOT, today=now.astimezone(timezone.utc).date())
    try:
        doc = json.loads(path.read_bytes().decode("utf-8"))
        if doc.get("schema") != "v213-market-observations-v2" or not timedelta(0) <= now - _utc(doc["generated_at"]) <= MARKET_OBSERVATIONS_MAX_AGE: return {}
        options: dict = {}
        for ticker, cycles in ((t, cs) for t, cs in doc["options"].items() if isinstance(cs, dict)):
            options[ticker] = {}
            for cycle, val in cycles.items():
                try:
                    if isinstance(val, dict) and "unavailable" in val:
                        st, r = {"unavailable": str(val["unavailable"])[:200]}, val.get("strategy_reasons")
                        if isinstance(r, dict) and set(r) == {"cc", "csp", "collar"} and all(isinstance(r[k], str) and 0 < len(r[k]) <= 180 for k in r):
                            st["strategy_reasons"] = {k: r[k] for k in ("cc", "csp", "collar")}
                        options[ticker][cycle] = st; continue
                    if isinstance(val, dict) and option_rights.public_option_cycle_admission(val, policy) is not None:
                        options[ticker][cycle] = {"unavailable": option_rights.OPTION_RIGHTS_UNAVAILABLE_ZH}; continue
                    val = degrade_bad_strategy_blocks(val); validate_covered_call_cycle(val, evaluated_at=now, document_at=doc["generated_at"], period=cycle, allow_previous_session=True)
                    if isinstance(val, dict) and isinstance(val.get("delta_model"), str) and val["delta_model"].startswith("E1|") and isinstance(val.get("historical_volatility"), dict):
                        val = {**val, "historical_volatility": [val["historical_volatility"][k] for k in STAGE1F_HISTORY_KEYS]}
                    options[ticker][cycle] = val
                except MarketProductValidationError as err: options[ticker][cycle] = {"unavailable": f"報價未通過驗證（{str(err)[:60]}）"}
        dedupe_sealed_history(options)
        bodies = {k: json.dumps(v, ensure_ascii=False, separators=(",", ":"), allow_nan=False) for k, v in (
            ("v213:quotes:v1", {"schema": "v213-quotes-v1", "generated_at": doc["generated_at"], "quotes": doc["quotes"]}),
            ("v213:options:v2", {"schema": "v213-options-v2", "generated_at": doc["generated_at"], "options": options}))}
        if (sz := len(bodies["v213:options:v2"].encode("utf-8"))) > LAZY_BODY_MAX_BYTES: raise RuntimeError(f"STAGE1F_OPTIONS_CAP_EXCEEDED: {sz}/{LAZY_BODY_MAX_BYTES}")
    except (OSError, ValueError, KeyError, TypeError, AttributeError): return {}
    for k, b in bodies.items():
        if (sz := len(b.encode("utf-8"))) > LAZY_BODY_MAX_BYTES: raise RuntimeError(f"STAGE1F_LAZY_BODY_CAP_EXCEEDED: {k}:{sz}")
    return bodies

def _coverage_observed(options_body: "str | None", policy: "object", now: datetime, extra_bodies: "tuple[str, ...]" = ()) -> "tuple[list[dict], dict | None]":
    import public_options_provider_gate as option_rights
    from validate_v213_market_products import MarketProductValidationError, coverage_instant, validate_covered_call_cycle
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
                exp = expand_sealed_cycle(c, cycles.get("_hv")); validate_covered_call_cycle(exp, evaluated_at=now_utc, document_at=doc["generated_at"], period=period)
                if exp.get("ticker") != ticker: continue
            except (MarketProductValidationError, TypeError, ValueError, KeyError, AttributeError, OverflowError): continue
            if not coverage_instant(exp["timestamp"]) or option_rights.public_option_cycle_admission(exp, policy) is not None: continue
            ident = tuple(exp[k] for k in ("provider_id", "jurisdiction", "venue", "instrument_kind", "quote_basis", "publication_scope"))
            stamp = datetime.strptime(exp["timestamp"][:-1], "%Y-%m-%dT%H:%M:%S" + (".%f" if len(exp["timestamp"]) == 24 else ""))
            g = groups.setdefault(ident, {"cycles": 0, "tickers": set(), "as_of": exp["timestamp"], "stamp": stamp}); g["cycles"] += 1; g["tickers"].add(ticker)
            if stamp > g["stamp"]: g["stamp"], g["as_of"] = stamp, exp["timestamp"]
    return [{"provider_id": k[0], "jurisdiction": k[1], "venue": k[2], "instrument_kind": k[3], "quote_basis": k[4], "publication_scope": k[5],
             "cycle_count": g["cycles"], "ticker_key_count": len(g["tickers"]), "quote_as_of_max": g["as_of"]}
            for k, g in sorted(groups.items(), key=lambda it: "|".join(it[0]))], link

def lazy_options_coverage_body(options_body: "str | None", now: datetime, extra_bodies: "tuple[str, ...]" = ()) -> "dict[str, str]":
    import public_options_provider_gate as option_rights
    from validate_v213_market_products import MAX_COVERAGE_BODY_BYTES, MarketProductValidationError, validate_options_coverage_document
    try:
        day = now.astimezone(timezone.utc).date()
        if option_rights.audit_public_options_providers(ROOT, today=day)[0]: return {}
        cat_f, policy = ROOT / "config/public-options-provider-candidates.json", option_rights.load_public_option_policy(ROOT, today=day)
        cat, admitted, providers, by_jur = option_rights._object(cat_f), set(policy.provider_ids()), [], {}
        for p in cat["providers"]:
            pid = str(p["id"])
            providers.append({**{k: p[k] for k in ("name", "authority", "rights_status", "rights_reviewed_at", "adapter_status", "runtime_enabled", "line_quote_eligible")},
                              "provider_id": pid, "jurisdictions": list(p["jurisdictions"]), "data_roles": list(p["data_roles"]),
                              "public_admission": "ADMITTED" if pid in admitted else "NOT_ADMITTED", "declared": "CATALOG_DECLARED_UNVERIFIED"})
            for code in p["jurisdictions"]: by_jur.setdefault(str(code), []).append(pid)
        routing, (observed, link) = json.loads((ROOT / "config/option-adr-map-v1.json").read_text(encoding="utf-8")), _coverage_observed(options_body, policy, now, tuple(extra_bodies))
        doc = {"schema": "v213-options-coverage-v2", "catalog_version": "sha256:" + hashlib.sha256(cat_f.read_bytes()).hexdigest(),
               "generated_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "purpose": "SOURCE_COVERAGE_METADATA_ONLY", "options_link": link,
               "catalog_summary": {"catalog_provider_count": len(providers), "public_admitted_provider_count": len(admitted), "production_provider_selected": cat["production_quote_provider_selected"]},
               "providers": providers, "jurisdictions": [{"code": c, "provider_ids": ids, "catalog_provider_count": len(ids)} for c, ids in sorted(by_jur.items())],
               "local_capabilities": [{"market": m, "capability": "COVERED_CALL_DELAYED_LOCAL_CANDIDATE", "status": "LOCAL_UNADMITTED_NO_CATALOG_IDENTITY"} for m in sorted(routing["covered_markets"])],
               "observed": observed, "data_completeness": "NOT_REAUDITED", "notes": list(COVERAGE_NOTE_CODES)}
        validate_options_coverage_document(doc); body = json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, MarketProductValidationError): return {}
    return {COVERAGE_KEY: body} if len(body.encode("utf-8")) <= MAX_COVERAGE_BODY_BYTES else {}

def build_seal(bodies: "dict[str, str]", meta: "dict", lazy: "dict[str, str] | None" = None) -> "tuple[str, str]":
    rows = {k: {"sha256": _sha(bodies[k]), "utf8_bytes": len(bodies[k].encode("utf-8"))} for k in [*OBJECT_KEYS, MACRO_KEY]}
    for k, b in sorted((lazy or {}).items()): rows[k] = {"sha256": _sha(b), "utf8_bytes": len(b.encode("utf-8"))}
    text = _dumps({"schema_version": 1, "contract_id": CONTRACT_ID, "run_id": meta["run_id"], "transaction_id": meta["transaction_id"], "generated_at": GENERATED_AT, "public_data_as_of": PUBLISHED_DATA_AS_OF, "provider_scope": "public_only", "owner_watchlist_inherited": False, "objects": rows})
    return text, _sha(text)
pointer_text = lambda meta, seal_sha: _dumps({"schema_version": 2, "run_id": meta["run_id"], "transaction_id": meta["transaction_id"], "seal_sha256": seal_sha, "public_data_as_of": PUBLISHED_DATA_AS_OF, "promoted_at": PROMOTED_AT, "provider_scope": "public_only", "owner_watchlist_inherited": False})
