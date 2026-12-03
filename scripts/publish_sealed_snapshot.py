"""Seal manifest, pointer, and lazy market/options builders shared by v3.4.2+ snapshot sealers."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_v213_macro_industry_research as macro_builder  # noqa: E402
import build_zh_names  # noqa: E402
from v342_cadence import PRICE_MARKETS  # noqa: E402

MACRO_KEY = "v213:macro-industry:latest"
GENERATED_AT = "2026-09-15T12:00:00Z"
CLAIMED_AT = "2026-09-15T12:00:00Z"
PROMOTED_AT = "2026-09-15T13:00:00Z"
PUBLISHED_DATA_AS_OF = "2026-09-15T12:00:00Z"
CONTRACT_ID = "v213-stored-snapshot-v1"
SNAPSHOT_ROOT = ROOT / (os.environ.get("II_SNAPSHOT_ROOT", "").strip() or "state/v213-snapshots")

SEAL_KEY = "v213:snapshot-seal:v1"
LAZY_BLOB_PREFIX = "blob:v1:"
IDENTITY_SHARDS_PATH = ROOT / "data" / "cache" / "identity_shards_latest.json"
IDENTITY_MAX_AGE = timedelta(days=8)
BOTTLENECK_V3_PATH = ROOT / "data" / "cache" / "bottleneck_top20_v3.json"
BOTTLENECK_V3_KEY = "v213:bottleneck-top20:v3"
BOTTLENECK_V3_MAX_AGE = timedelta(hours=13)
MARKET_OBSERVATIONS_PATH = ROOT / "data" / "cache" / "market_quotes_options.json"
MARKET_OBSERVATIONS_MAX_AGE = timedelta(hours=5)
PRICE_SHARDS_PATH = ROOT / "data" / "cache" / "price_shards_latest.json"
PRICE_SHARD_MAX_AGE = timedelta(days=3)

OBJECT_KEYS = [
    "v21:top20:latest", "scores:latest", "source_views:latest", "source_plan:latest",
    "reports:latest", "reports:morning:latest", "reports:evening:latest",
    "last_successful_pipeline_timestamp", "v212:top20-report:latest",
    "v213:top20-report:latest", "v213:source-federation:latest",
    "v213:source-independence:latest", "v213:activation-claim",
]

PAYLOAD_NAMES = [
    "top20_json", "source_plan_json", "report_text", "v212_top20_report_json",
    "v213_top20_report_json", "source_federation_json", "source_independence_json",
]
PAYLOAD_OBJECT = {
    "top20_json": "v21:top20:latest",
    "source_plan_json": "source_plan:latest",
    "report_text": "reports:latest",
    "v212_top20_report_json": "v212:top20-report:latest",
    "v213_top20_report_json": "v213:top20-report:latest",
    "source_federation_json": "v213:source-federation:latest",
    "source_independence_json": "v213:source-independence:latest",
}


def _sha(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def lazy_identity_bodies(path: Path, now: datetime) -> "dict[str, str]":
    """Identity shards (scripts/build_identity_shards.py) as lazy bodies; none when missing, stale or malformed."""
    try:
        document = json.loads(path.read_bytes().decode("utf-8"))
        generated = datetime.strptime(document["generated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if document.get("schema") != "v213-identity-shard-v2" or not timedelta(0) <= now - generated <= IDENTITY_MAX_AGE:
            return {}
        bodies = {f"v213:identity:v2:sym:{bucket}": _dumps(shard) for bucket, shard in sorted(document["symbol_shards"].items())}
        bodies.update({f"v213:identity:v2:name:{bucket}": _dumps(shard) for bucket, shard in sorted(document["name_shards"].items())})
        token_shards = document.get("token_shards", {})
        if not set(token_shards) <= {str(bucket) for bucket in range(8)}:
            return {}
        bodies.update({f"v213:identity:v2:tok:{bucket}": _dumps(shard) for bucket, shard in sorted(token_shards.items())})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    if "v213:identity:v2:sym:A" not in bodies or any(len(body.encode("utf-8")) > 2_000_000 for body in bodies.values()):
        return {}
    return bodies


class CapturedInput:
    """Closed immutable byte operand for existing pure read/parsing adapters."""
    __slots__ = ("_raw",)

    def __init__(self, raw: bytes | None):
        if raw is not None and (type(raw) is not bytes or len(raw) > 16 * 1024 * 1024):
            raise ValueError("CAPTURED_INPUT_BOUND")
        object.__setattr__(self, "_raw", raw)

    def __setattr__(self, name, value):
        raise AttributeError("CAPTURED_INPUT_IMMUTABLE")

    def exists(self):
        return self._raw is not None

    def read_bytes(self):
        if self._raw is None:
            raise FileNotFoundError("CAPTURED_INPUT_ABSENT")
        return self._raw

    def read_text(self, encoding="utf-8"):
        if encoding not in ("utf-8", "utf-8-sig"):
            raise ValueError("CAPTURED_INPUT_ENCODING")
        return self.read_bytes().decode(encoding, "strict")

    def __str__(self):
        return "CAPTURED_INPUT"


class CapturedPublicationInputs:
    """Exact byte catalog consumed by ranking/publisher; data, NEVER authority."""
    __slots__ = ("_entries",)

    def __init__(self, entries: dict[str, bytes | None]):
        if type(entries) is not dict or not 1 <= len(entries) <= 1024:
            raise ValueError("CAPTURED_CATALOG_BOUND")
        object.__setattr__(self, "_entries", tuple((key, CapturedInput(value)) for key, value in sorted(entries.items())))

    def __setattr__(self, name, value):
        raise AttributeError("CAPTURED_CATALOG_IMMUTABLE")

    def operand(self, name):
        for key, value in self._entries:
            if key == name:
                return value
        raise ValueError("CAPTURED_INPUT_NOT_SELECTED")

    def manifest(self):
        return {name: hashlib.sha256(value.read_bytes()).hexdigest() if value.exists() else "ABSENT"
                for name, value in self._entries}


LAZY_BODY_MAX_BYTES = 1_900_000  # per lazy market body (quotes, options)
STAGE1F_HISTORY_KEYS = (
    "ticker", "currency", "hv20", "hv60", "observations",
    "start_date_20", "start_date_60", "asof_date", "source_url",
    "source_sha256", "price_basis",
)
STAGE1F_HISTORY_MARKER = "@"


def expand_sealed_cycle(cycle: dict, per_ticker_history: object = None) -> dict:
    """Losslessly expand a Stage1F per-ticker shared HV record."""
    if not isinstance(cycle, dict):
        return cycle
    raw = cycle.get("historical_volatility")
    if raw != STAGE1F_HISTORY_MARKER and not isinstance(raw, list):
        return cycle
    values = per_ticker_history if raw == STAGE1F_HISTORY_MARKER else raw
    if not isinstance(values, list) or len(values) != len(STAGE1F_HISTORY_KEYS):
        return cycle
    return {**cycle, "historical_volatility": dict(zip(STAGE1F_HISTORY_KEYS, values))}


def dedupe_sealed_history(options: dict) -> None:
    """Dedupe a ticker only when all period-level authenticated histories agree."""
    for _ticker, cycles in options.items():
        if not isinstance(cycles, dict):
            continue
        common = None
        conflict = False
        for period in ("weekly", "monthly"):
            cycle = cycles.get(period)
            if not isinstance(cycle, dict):
                continue
            raw = cycle.get("historical_volatility")
            if raw is None:
                continue
            if isinstance(raw, dict) and set(raw) == set(STAGE1F_HISTORY_KEYS):
                raw = [raw[key] for key in STAGE1F_HISTORY_KEYS]
                cycle["historical_volatility"] = raw
            if not isinstance(raw, list) or len(raw) != len(STAGE1F_HISTORY_KEYS):
                raise RuntimeError("STAGE1F_HISTORY_TRANSPORT_INVALID")
            if common is None:
                common = raw
            elif common != raw:
                conflict = True
        if conflict:
            cycles.pop("_hv", None)
            continue
        if common is not None:
            cycles["_hv"] = common
            for period in ("weekly", "monthly"):
                cycle = cycles.get(period)
                if isinstance(cycle, dict) and isinstance(cycle.get("historical_volatility"), list):
                    cycle["historical_volatility"] = STAGE1F_HISTORY_MARKER


def lazy_market_bodies(path: Path, now: datetime) -> "dict[str, str]":
    """Delayed quotes and covered-call suggestions (scripts/build_market_quotes_options.py) as two lazy bodies."""
    from validate_v213_market_products import MarketProductValidationError, degrade_bad_strategy_blocks, validate_covered_call_cycle
    import public_options_provider_gate as option_rights
    policy = option_rights.load_public_option_policy(ROOT, today=now.astimezone(timezone.utc).date())
    try:
        doc = json.loads(path.read_bytes().decode("utf-8"))
        generated = datetime.strptime(doc["generated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if doc.get("schema") != "v213-market-observations-v2" or not timedelta(0) <= now - generated <= MARKET_OBSERVATIONS_MAX_AGE:
            return {}
        options: dict = {}
        for ticker, cycles in doc["options"].items():
            if not isinstance(cycles, dict):
                continue
            options[ticker] = {}
            for cycle, value in cycles.items():
                try:
                    if isinstance(value, dict) and "unavailable" in value:
                        stripped = {"unavailable": str(value["unavailable"])[:200]}
                        reasons = value.get("strategy_reasons")
                        if (isinstance(reasons, dict) and set(reasons) == {"cc", "csp", "collar"}
                                and all(isinstance(reasons[k], str) and 0 < len(reasons[k]) <= 180 for k in ("cc", "csp", "collar"))):
                            stripped["strategy_reasons"] = {k: reasons[k] for k in ("cc", "csp", "collar")}
                        options[ticker][cycle] = stripped
                        continue
                    if isinstance(value, dict) and option_rights.public_option_cycle_admission(value, policy) is not None:
                        options[ticker][cycle] = {"unavailable": option_rights.OPTION_RIGHTS_UNAVAILABLE_ZH}
                        continue
                    value = degrade_bad_strategy_blocks(value)
                    validate_covered_call_cycle(value, evaluated_at=now, document_at=doc["generated_at"], period=cycle,
                                                allow_previous_session=True)
                    if (isinstance(value, dict)
                            and isinstance(value.get("delta_model"), str)
                            and value["delta_model"].startswith("E1|")
                            and isinstance(value.get("historical_volatility"), dict)):
                        evidence = value["historical_volatility"]
                        value = {**value, "historical_volatility": [evidence[key] for key in STAGE1F_HISTORY_KEYS]}
                    options[ticker][cycle] = value
                except MarketProductValidationError as error:
                    options[ticker][cycle] = {"unavailable": f"報價未通過驗證（{str(error)[:60]}）"}
        dedupe_sealed_history(options)
        quotes = {"schema": "v213-quotes-v1", "generated_at": doc["generated_at"], "quotes": doc["quotes"]}
        option_doc = {"schema": "v213-options-v2", "generated_at": doc["generated_at"], "options": options}
        bodies = {"v213:quotes:v1": json.dumps(quotes, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
                  "v213:options:v2": json.dumps(option_doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False)}
        final_size = len(bodies["v213:options:v2"].encode("utf-8"))
        if final_size > LAZY_BODY_MAX_BYTES:
            raise RuntimeError("STAGE1F_OPTIONS_CAP_EXCEEDED: " + str(final_size) + "/" + str(LAZY_BODY_MAX_BYTES))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    for key, body in bodies.items():
        size = len(body.encode("utf-8"))
        if size > LAZY_BODY_MAX_BYTES:
            raise RuntimeError("STAGE1F_LAZY_BODY_CAP_EXCEEDED: " + key + ":" + str(size))
    return bodies


COVERAGE_KEY = "v213:options-coverage:v1"
COVERAGE_NOTE_CODES = [
    "CATALOG_COUNT_IS_NOT_INDEPENDENT_CONFIRMATION", "DECLARED_IS_NOT_COLLECTED_OR_LIVE",
    "EOD_INDEX_AND_DELTA_NOT_ADMITTED_BY_THIS_VIEW", "NO_RAW_QUOTES_IN_THIS_OBJECT",
    "ORIGIN_LINEAGE_UNKNOWN_NO_CORROBORATION_METRIC", "UNCATALOGUED_JURISDICTIONS_ARE_NOT_COVERAGE",
]


def _coverage_observed(options_body: "str | None", policy: "object", now: datetime,
                       extra_bodies: "tuple[str, ...]" = ()) -> "tuple[list[dict], dict | None]":
    import public_options_provider_gate as option_rights
    from validate_v213_market_products import MarketProductValidationError, coverage_instant, validate_covered_call_cycle
    if options_body is None:
        return [], None
    link = {"key": "v213:options:v2", "sha256": _sha(options_body), "utf8_bytes": len(options_body.encode("utf-8"))}
    document = json.loads(options_body)
    if (not isinstance(document, dict) or document.get("schema") != "v213-options-v2" or not isinstance(document.get("options"), dict)
            or not coverage_instant(document.get("generated_at"))):
        return [], None
    for extra_body in extra_bodies:
        extra = json.loads(extra_body)
        if (not isinstance(extra, dict) or extra.get("schema") != "v213-options-v2" or not isinstance(extra.get("options"), dict)
                or extra.get("generated_at") != document["generated_at"]):
            return [], None
        document["options"] = {**extra["options"], **document["options"]}
    now_utc = now.astimezone(timezone.utc)
    age = (now_utc - datetime.strptime(document["generated_at"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)).total_seconds()
    if age < -300 or age > 6 * 3600:
        return [], None
    groups: dict = {}
    for ticker, cycles in document["options"].items():
        if not isinstance(cycles, dict):
            return [], None
        if re.fullmatch(r"[A-Z0-9.\- ]{1,16}", ticker) is None:
            continue
        for period in ("weekly", "monthly"):
            if period not in cycles:
                continue
            cycle = cycles[period]
            if isinstance(cycle, dict) and isinstance(cycle.get("unavailable"), str):
                continue
            try:
                expanded = expand_sealed_cycle(cycle, cycles.get("_hv"))
                validate_covered_call_cycle(expanded, evaluated_at=now_utc, document_at=document["generated_at"], period=period)
                if expanded.get("ticker") != ticker:
                    continue
            except (MarketProductValidationError, TypeError, ValueError, KeyError, AttributeError, OverflowError):
                continue
            if not coverage_instant(expanded["timestamp"]) or option_rights.public_option_cycle_admission(expanded, policy) is not None:
                continue
            identity = tuple(expanded[key] for key in ("provider_id", "jurisdiction", "venue", "instrument_kind", "quote_basis", "publication_scope"))
            stamp = datetime.strptime(expanded["timestamp"][:-1], "%Y-%m-%dT%H:%M:%S" + (".%f" if len(expanded["timestamp"]) == 24 else ""))
            group = groups.setdefault(identity, {"cycles": 0, "tickers": set(), "as_of": expanded["timestamp"], "stamp": stamp})
            group["cycles"] += 1
            group["tickers"].add(ticker)
            if stamp > group["stamp"]:
                group["stamp"], group["as_of"] = stamp, expanded["timestamp"]
    rows = [{"provider_id": key[0], "jurisdiction": key[1], "venue": key[2], "instrument_kind": key[3], "quote_basis": key[4],
             "publication_scope": key[5], "cycle_count": group["cycles"], "ticker_key_count": len(group["tickers"]),
             "quote_as_of_max": group["as_of"]} for key, group in sorted(groups.items(), key=lambda item: "|".join(item[0]))]
    return rows, link


def lazy_options_coverage_body(options_body: "str | None", now: datetime, extra_bodies: "tuple[str, ...]" = ()) -> "dict[str, str]":
    import public_options_provider_gate as option_rights
    from validate_v213_market_products import MAX_COVERAGE_BODY_BYTES, MarketProductValidationError, validate_options_coverage_document
    try:
        day = now.astimezone(timezone.utc).date()
        findings, _summary = option_rights.audit_public_options_providers(ROOT, today=day)
        if findings:
            return {}
        catalog_file = ROOT / "config" / "public-options-provider-candidates.json"
        catalog = option_rights._object(catalog_file)
        catalog_version = "sha256:" + hashlib.sha256(catalog_file.read_bytes()).hexdigest()
        policy = option_rights.load_public_option_policy(ROOT, today=day)
        admitted = set(policy.provider_ids())
        providers: list = []
        by_jurisdiction: dict = {}
        for provider in catalog["providers"]:
            provider_id = str(provider["id"])
            providers.append({"provider_id": provider_id, "name": provider["name"], "authority": provider["authority"],
                              "jurisdictions": list(provider["jurisdictions"]), "data_roles": list(provider["data_roles"]),
                              "rights_status": provider["rights_status"], "rights_reviewed_at": provider["rights_reviewed_at"],
                              "adapter_status": provider["adapter_status"], "runtime_enabled": provider["runtime_enabled"],
                              "line_quote_eligible": provider["line_quote_eligible"],
                              "public_admission": "ADMITTED" if provider_id in admitted else "NOT_ADMITTED",
                              "declared": "CATALOG_DECLARED_UNVERIFIED"})
            for code in provider["jurisdictions"]:
                by_jurisdiction.setdefault(str(code), []).append(provider_id)
        routing = json.loads((ROOT / "config" / "option-adr-map-v1.json").read_text(encoding="utf-8"))
        local = [{"market": market, "capability": "COVERED_CALL_DELAYED_LOCAL_CANDIDATE", "status": "LOCAL_UNADMITTED_NO_CATALOG_IDENTITY"}
                 for market in sorted(routing["covered_markets"])]
        observed, link = _coverage_observed(options_body, policy, now, tuple(extra_bodies))
        document = {
            "schema": "v213-options-coverage-v2", "catalog_version": catalog_version,
            "generated_at": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "purpose": "SOURCE_COVERAGE_METADATA_ONLY", "options_link": link,
            "catalog_summary": {"catalog_provider_count": len(providers), "public_admitted_provider_count": len(admitted),
                                "production_provider_selected": catalog["production_quote_provider_selected"]},
            "providers": providers,
            "jurisdictions": [{"code": code, "provider_ids": ids, "catalog_provider_count": len(ids)} for code, ids in sorted(by_jurisdiction.items())],
            "local_capabilities": local, "observed": observed, "data_completeness": "NOT_REAUDITED", "notes": list(COVERAGE_NOTE_CODES),
        }
        validate_options_coverage_document(document)
        body = json.dumps(document, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, MarketProductValidationError):
        return {}
    return {COVERAGE_KEY: body} if len(body.encode("utf-8")) <= MAX_COVERAGE_BODY_BYTES else {}


def build_seal(bodies: "dict[str, str]", meta: "dict", lazy: "dict[str, str] | None" = None) -> "tuple[str, str]":
    digest_rows = {key: {"sha256": _sha(bodies[key]), "utf8_bytes": len(bodies[key].encode("utf-8"))}
                   for key in [*OBJECT_KEYS, MACRO_KEY]}
    for key, body in sorted((lazy or {}).items()):
        digest_rows[key] = {"sha256": _sha(body), "utf8_bytes": len(body.encode("utf-8"))}
    manifest = {
        "schema_version": 1,
        "contract_id": CONTRACT_ID,
        "run_id": meta["run_id"],
        "transaction_id": meta["transaction_id"],
        "generated_at": GENERATED_AT,
        "public_data_as_of": PUBLISHED_DATA_AS_OF,
        "provider_scope": "public_only",
        "owner_watchlist_inherited": False,
        "objects": digest_rows,
    }
    text = _dumps(manifest)
    return text, _sha(text)


def pointer_text(meta, seal_sha: str) -> str:
    pointer = {
        "schema_version": 2,
        "run_id": meta["run_id"],
        "transaction_id": meta["transaction_id"],
        "seal_sha256": seal_sha,
        "public_data_as_of": PUBLISHED_DATA_AS_OF,
        "promoted_at": PROMOTED_AT,
        "provider_scope": "public_only",
        "owner_watchlist_inherited": False,
    }
    return _dumps(pointer)
