#!/usr/bin/env python3
"""Investor Intelligence v2.1.0 Serenity-first automatic public Top 20.

Design boundaries:
- Load and report the full 103-source authoritative catalog every run.
- Do not claim catalog membership is live activation.
- v2.1 reviewed source overlay: SEC EDGAR + World Bank only.
- yfinance is T3 local candidate discovery / public-market observation only.
- The Nasdaq US stock screener is the T3 seed fallback when every Yahoo screen
  gives no candidates; it is never issuer, listing or bottleneck authority.
- Serenity-first seven-factor score is project-authored operationalization.
- Leopold Aschenbrenner infrastructure context is a separate overlay and is
  never added to the Serenity score.
- Public outputs contain no portfolio, holding, cost, P&L, LINE ID, tenant ID,
  broker, or raw provider payload.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
import re
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
from http.cookiejar import DefaultCookiePolicy
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import requests
from requests.adapters import HTTPAdapter

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from adapters import parse_source_payload
from adapters.world_bank import AdapterError, US_REAL_GDP_URL, select_us_real_gdp_window
from authoritative_source_catalog import inventory, load_catalog
from report_source_acquisition import bind_company_receipt
from sec_contact_headers import CONTACT_RE, SecContactError, sec_identity_headers

POLICY_PATH = ROOT / "config" / "v21-serenity-policy.json"
ACTIVATION_PATH = ROOT / "config" / "v21-source-activation.json"
CACHE_ROOT = ROOT / "data" / "cache" / "v21"
PUBLIC_ROOT = ROOT / "data" / "cache"
REPORT_ROOT = ROOT / "reports"

TOP20_PATH = PUBLIC_ROOT / "top20_public_latest.json"
PLAN_PATH = PUBLIC_ROOT / "source_plan_public_latest.json"
METADATA_PATH = PUBLIC_ROOT / "public_snapshot_metadata.json"
REPORT_PATH = REPORT_ROOT / "public_briefing_latest.md"

TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.-]{0,14}$")
AI_WORDS = {
    "artificial intelligence", "ai infrastructure", "data center", "datacenter",
    "gpu", "accelerator", "asic", "semiconductor", "optical", "photonics",
    "laser", "ethernet", "networking", "interconnect", "hbm", "memory",
    "foundry", "wafer", "advanced packaging", "power", "grid", "transformer",
    "switchgear", "cooling", "natural gas", "nuclear", "cloud", "neocloud",
}
CHOKE_WORDS = {
    "optical", "photonics", "laser", "hbm", "memory", "foundry", "wafer",
    "advanced packaging", "substrate", "transformer", "switchgear", "grid",
    "interconnect", "cooling", "power",
}
DOMAIN_A = {"power", "grid", "transformer", "switchgear", "cooling", "energy", "natural gas", "nuclear", "datacenter", "data center"}
DOMAIN_B = {"gpu", "accelerator", "asic", "compute", "cloud", "neocloud", "ethernet", "network", "interconnect"}
DOMAIN_C = {"hbm", "memory", "optical", "photonics", "laser", "fiber", "foundry", "wafer", "packaging", "substrate"}

LOGGER = logging.getLogger("v21-serenity")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

def sec_headers() -> dict[str, str]:
    try:
        headers = sec_identity_headers()
    except SecContactError as exc:
        raise PipelineError(str(exc)) from None
    headers["Accept"] = "application/json"
    headers["Accept-Encoding"] = "gzip, deflate"
    return headers


class PipelineError(RuntimeError):
    pass


@dataclass(frozen=True)
class Evidence:
    source_id: str
    tier: str
    claim_type: str
    title: str
    url: str
    as_of: str


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def load_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PipelineError(f"Invalid JSON: {path}") from exc
    if not isinstance(value, dict):
        raise PipelineError(f"Expected JSON object: {path}")
    return value


def atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="\n", delete=False,
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp",
    ) as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
        handle.write("\n")
        temp = Path(handle.name)
    os.replace(temp, path)


def atomic_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="\n", delete=False,
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp",
    ) as handle:
        handle.write(value)
        if not value.endswith("\n"):
            handle.write("\n")
        temp = Path(handle.name)
    os.replace(temp, path)


def finite(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def ratio(value: Any) -> float | None:
    parsed = finite(value)
    if parsed is None:
        return None
    return parsed / 100.0 if abs(parsed) > 10 else parsed


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def ticker(value: Any) -> str:
    text = str(value or "").strip().upper()
    if not TICKER_RE.fullmatch(text) or ".." in text or text.endswith((".", "-")):
        return ""
    return text


class _NoPublicCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False


def session() -> requests.Session:
    # These three reviewed public JSON callers need no cookies, proxy/netrc
    # credentials, ambient headers or transport retries. LINE is separate.
    value = requests.Session()
    value.trust_env = False
    value.headers.clear()
    value.cookies.set_policy(_NoPublicCookies())
    value.mount('https://', HTTPAdapter(max_retries=0))
    value._public_json_blocked_sources = set()
    return value


def nasdaq_session():
    """api.nasdaq.com 403s the requests/urllib TLS fingerprint; a curl_cffi Session (chrome impersonation) has the same get/cookies interface."""
    from curl_cffi import requests as curl_requests
    return curl_requests.Session(impersonate="chrome", trust_env=False)


def cached(path: Path, hours: int) -> Any | None:
    if not path.is_file():
        return None
    modified = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    if utc_now() - modified > timedelta(hours=max(0, hours)):
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


PUBLIC_JSON_MAX_BYTES = 20_000_000
SEC_REFERENCE_URL = 'https://www.sec.gov/files/company_tickers_exchange.json'
WORLD_BANK_JSON_URL = US_REAL_GDP_URL
YAHOO_SOURCE_ID = 'yahoo_finance_public_unofficial'
NASDAQ_SCREENER_SOURCE_ID = 'nasdaq_us_stock_screener'
NASDAQ_SCREENER_URL = 'https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true'
NASDAQ_USER_AGENT = 'Mozilla/5.0 (InvestorIntelligence public observation)'
# Seed-list market keys a Nasdaq slice may sort by (Yahoo-shaped, so validate_candidates and prelim read them unchanged).
NASDAQ_SORT_FIELDS = {'marketCap': 'marketCap', 'volume': 'regularMarketVolume', 'pctchange': 'regularMarketChangePercent'}


def public_json_cache_path(path: Path) -> Path:
    # Keep legacy raw caches untouched for compatibility/history. Their mtime
    # alone cannot authenticate which URL/body was obtained, or a failed refresh.
    return path.with_name(path.name + '.source-v1.json')


def _json_source(url: str) -> str:
    if url == SEC_REFERENCE_URL:
        return 'sec'
    match = re.fullmatch(r'https://data\.sec\.gov/api/xbrl/companyfacts/CIK([0-9]{10})\.json', url) if isinstance(url, str) else None
    if match and int(match[1]) != 0:
        return 'sec'
    if url == WORLD_BANK_JSON_URL:
        return 'world_bank'
    raise PipelineError('PUBLIC_JSON_URL_UNADMITTED')


def _strict_public_json(body: bytes) -> Any:
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError()
            value[key] = item
        return value
    def constant(_):
        raise ValueError()
    def integer(token):
        if len(token) > 1024:
            raise ValueError()
        return int(token)  # Exact; field-specific safe-value bounds remain downstream.
    def number(token):
        if len(token) > 1024:
            raise ValueError()
        parsed = float(token)
        if not math.isfinite(parsed):
            raise ValueError()
        # Check the original decimal numeric value before losing its spelling.
        # Decimal construction/comparison is exact, not binary-float expansion;
        # 0.1/0.1000/1e-1 agree, while 1e-400 must not silently become zero.
        # Invalid extreme exponents may signal: confine flags/traps locally.
        with localcontext() as context:
            context.traps[InvalidOperation] = True
            try:
                if Decimal(token) != Decimal(str(parsed)):
                    raise PipelineError('PUBLIC_JSON_NUMBER_PRECISION_LOSS')
            except InvalidOperation:
                raise ValueError() from None
        return parsed
    try:
        value = json.loads(body.decode('utf-8-sig'), object_pairs_hook=pairs, parse_constant=constant,
                           parse_int=integer, parse_float=number)
        json.dumps(value, allow_nan=False)
        if not isinstance(value, (dict, list)):
            raise ValueError()
        return value
    except (ValueError, UnicodeError, RecursionError):
        raise PipelineError('PUBLIC_JSON_PAYLOAD_INVALID') from None


def _source_time(text):
    try:
        if not isinstance(text, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z', text):
            raise ValueError()
        return datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        raise PipelineError('PUBLIC_JSON_CACHE_INVALID') from None


def _source_cache(path: Path, url: str, hours: int):
    if not path.exists():
        return None, None
    try:
        if not path.is_file() or path.stat().st_size > PUBLIC_JSON_MAX_BYTES * 2 + 8192:
            raise ValueError()
        doc = _strict_public_json(path.read_bytes())
        if (not isinstance(doc, dict) or set(doc) != {'schema_version', 'url', 'attempt', 'last_success'}
                or type(doc['schema_version']) is not int or doc['schema_version'] != 1 or doc['url'] != url):
            raise ValueError()
        attempt, success = doc['attempt'], doc['last_success']
        if (not isinstance(attempt, dict) or set(attempt) != {'status', 'at', 'failure_code'}
                or attempt['status'] not in ('PENDING', 'AVAILABLE', 'FAILED')):
            raise ValueError()
        stamp = _source_time(attempt['at']); now = utc_now()
        if stamp > now:
            raise ValueError()
        code = attempt['failure_code']
        if (attempt['status'] == 'FAILED' and (not isinstance(code, str) or not re.fullmatch(r'PUBLIC_JSON_[A-Z0-9_]{1,60}', code))
                or attempt['status'] != 'FAILED' and code is not None):
            raise ValueError()
        value = None
        if success is not None:
            if (not isinstance(success, dict) or set(success) != {'retrieved_at', 'body_sha256', 'body_utf8'}
                    or not isinstance(success['body_utf8'], str)):
                raise ValueError()
            raw = success['body_utf8'].encode('utf-8'); retrieved = _source_time(success['retrieved_at'])
            if not 0 < len(raw) <= PUBLIC_JSON_MAX_BYTES or hashlib.sha256(raw).hexdigest() != success['body_sha256'] or retrieved > stamp:
                raise ValueError()
            value = _strict_public_json(raw)
        if attempt['status'] == 'AVAILABLE':
            if success is None or success['retrieved_at'] != attempt['at']:
                raise ValueError()
            if hours > 0 and 0 <= (now - stamp).total_seconds() <= hours * 3600:
                return doc, value
        # Pending/failed attempts never reuse the retained older success.
        return doc, None
    except (OSError, ValueError, TypeError, KeyError, PipelineError):
        raise PipelineError('PUBLIC_JSON_CACHE_INVALID') from None


def _save_source_cache(path: Path, value: dict) -> None:
    try:
        atomic_json(path, value)
        if _strict_public_json(path.read_bytes()) != value:
            raise ValueError()
    except (OSError, ValueError, PipelineError):
        raise PipelineError('PUBLIC_JSON_CACHE_WRITE_FAILED') from None


def _public_request_headers(source: str, headers: Mapping[str, str]) -> dict[str, str]:
    allowed = {'User-Agent', 'Accept', 'Accept-Encoding'} | ({'From'} if source == 'sec' else set())
    if (not isinstance(headers, Mapping) or not set(headers) <= allowed
            or not isinstance(headers.get('User-Agent'), str) or not headers['User-Agent']
            or any(not isinstance(v, str) or not 0 < len(v) <= 512 or re.search(r'[^\x20-\x7e]', v) for v in headers.values())):
        raise PipelineError('PUBLIC_JSON_HEADERS_UNADMITTED')
    if source == 'sec':
        contact = headers.get('From', '')
        if not CONTACT_RE.fullmatch(contact) or contact not in headers['User-Agent']:
            raise PipelineError('PUBLIC_JSON_SEC_CONTACT_REQUIRED')
    return dict(headers)


def _companyfacts_has_no_skipped_observations(value: Any) -> bool:
    """Reject shapes the compatibility adapter would silently skip, not certify facts."""
    if not isinstance(value, dict) or not isinstance(value.get('facts'), dict):
        return False
    for taxonomy in value['facts'].values():
        if not isinstance(taxonomy, dict):
            return False
        for fact in taxonomy.values():
            if not isinstance(fact, dict) or not isinstance(fact.get('units'), dict):
                return False
            for observations in fact['units'].values():
                if not isinstance(observations, list):
                    return False
                for observation in observations:
                    if not isinstance(observation, dict) or any(
                        not isinstance(observation.get(key), str) or not observation[key].strip()
                        for key in ('filed', 'end', 'accn', 'form')
                    ):
                        return False
    return True


def _public_payload(value, raw: bytes, url: str, contact: str) -> None:
    if contact and (contact.casefold() in raw.decode('utf-8-sig').casefold()
                    or contact.casefold() in json.dumps(value, ensure_ascii=False).casefold()):
        raise PipelineError('PUBLIC_JSON_SENSITIVE_RESPONSE')
    if url == SEC_REFERENCE_URL:
        valid = (isinstance(value, dict) and set(value) == {'fields', 'data'}
                 and value['fields'] == ['cik', 'name', 'ticker', 'exchange'] and isinstance(value['data'], list))
    elif url == WORLD_BANK_JSON_URL:
        try:
            select_us_real_gdp_window(value, as_of_day=datetime.now(timezone.utc).date().isoformat())
            valid = True
        except AdapterError:
            valid = False
    else:
        cik = value.get('cik') if isinstance(value, dict) else None
        valid = (isinstance(value, dict) and set(value) == {'cik', 'entityName', 'facts'}
                 and type(cik) in (str, int) and bool(re.fullmatch(r'[0-9]{1,10}', str(cik)))
                 and str(cik).zfill(10) == url.rsplit('CIK', 1)[1][:-5]
                 and isinstance(value['entityName'], str) and _companyfacts_has_no_skipped_observations(value))
    if not valid:
        raise PipelineError('PUBLIC_JSON_SOURCE_SHAPE_INVALID')


def get_json(
    http: requests.Session,
    url: str,
    *,
    headers: Mapping[str, str],
    cache_path: Path,
    cache_hours: int,
    minimum_delay: float = 0.0,
    receipt_sink: dict | None = None,
) -> Any:
    if receipt_sink is not None:
        if type(receipt_sink) is not dict:
            raise PipelineError('PUBLIC_JSON_RECEIPT_SINK_INVALID')
        receipt_sink.clear()
    source = _json_source(url)
    outgoing = _public_request_headers(source, headers)
    if (http.trust_env is not False or http.verify is not True or http.auth is not None
            or http.proxies or http.headers or not isinstance(http.cookies.get_policy(), _NoPublicCookies)
            or http.get_adapter(url).max_retries.total != 0
            or type(getattr(http, '_public_json_blocked_sources', None)) is not set):
        raise PipelineError('PUBLIC_JSON_SESSION_UNSAFE')
    if source in http._public_json_blocked_sources:
        raise PipelineError('PUBLIC_JSON_SOURCE_BLOCKED')
    if (type(cache_hours) is not int or not 0 <= cache_hours <= 168
            or type(minimum_delay) not in (int, float) or not 0 <= minimum_delay <= 10):
        raise PipelineError('PUBLIC_JSON_POLICY_INVALID')
    bound_path = public_json_cache_path(cache_path)
    prior, value = _source_cache(bound_path, url, cache_hours)
    if prior and prior['last_success']:
        previous_raw = prior['last_success']['body_utf8'].encode('utf-8')
        _public_payload(_strict_public_json(previous_raw), previous_raw, url, outgoing.get('From', ''))
    if value is not None:
        if receipt_sink is not None:
            receipt_sink.update(schema_version=1, request_url=url,
                                body_sha256=prior['last_success']['body_sha256'],
                                retrieved_at=prior['last_success']['retrieved_at'], retrieval_mode='BOUND_CACHE')
        return value
    if minimum_delay:
        time.sleep(minimum_delay)
    envelope = {'schema_version': 1, 'url': url,
                'attempt': {'status': 'PENDING', 'at': iso_now(), 'failure_code': None},
                'last_success': prior['last_success'] if prior else None}
    # One mutable local envelope: pending before HTTP, available only after a
    # successful bounded response. It is not a sealed/publication transaction.
    _save_source_cache(bound_path, envelope)
    response = None
    http.cookies.clear()
    try:
        response = http.get(url, headers=outgoing, timeout=(5, 20), allow_redirects=False, stream=True)
        status = response.status_code
        if type(status) is not int or not 100 <= status <= 599:
            raise PipelineError('PUBLIC_JSON_HTTP_INVALID')
        if status != 200:
            if status in (403, 429):
                http._public_json_blocked_sources.add(source)
            raise PipelineError(f'PUBLIC_JSON_HTTP_{status}')
        if response.url != url or response.history:
            raise PipelineError('PUBLIC_JSON_REDIRECT_REJECTED')
        if response.headers.get('Content-Type', '').split(';', 1)[0].strip().lower() != 'application/json':
            raise PipelineError('PUBLIC_JSON_CONTENT_TYPE_INVALID')
        body = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            if type(chunk) is not bytes:
                raise PipelineError('PUBLIC_JSON_BODY_INVALID')
            if len(body) + len(chunk) > PUBLIC_JSON_MAX_BYTES:
                raise PipelineError('PUBLIC_JSON_TOO_LARGE')
            body.extend(chunk)
        raw = bytes(body)
        if not raw:
            raise PipelineError('PUBLIC_JSON_EMPTY')
        value = _strict_public_json(raw)
        _public_payload(value, raw, url, outgoing.get('From', ''))
        received = iso_now()
        envelope.update(attempt={'status': 'AVAILABLE', 'at': received, 'failure_code': None},
                        last_success={'retrieved_at': received, 'body_sha256': hashlib.sha256(raw).hexdigest(), 'body_utf8': raw.decode('utf-8')})
        _save_source_cache(bound_path, envelope)
        if receipt_sink is not None:
            receipt_sink.update(schema_version=1, request_url=url,
                                body_sha256=envelope['last_success']['body_sha256'],
                                retrieved_at=received, retrieval_mode='DIRECT_HTTP')
        return value
    except Exception as error:
        known = {'PUBLIC_JSON_HTTP_INVALID', 'PUBLIC_JSON_REDIRECT_REJECTED',
                 'PUBLIC_JSON_CONTENT_TYPE_INVALID', 'PUBLIC_JSON_BODY_INVALID', 'PUBLIC_JSON_TOO_LARGE',
                 'PUBLIC_JSON_EMPTY', 'PUBLIC_JSON_PAYLOAD_INVALID', 'PUBLIC_JSON_NUMBER_PRECISION_LOSS',
                 'PUBLIC_JSON_SENSITIVE_RESPONSE', 'PUBLIC_JSON_SOURCE_SHAPE_INVALID', 'PUBLIC_JSON_CACHE_WRITE_FAILED'}
        candidate = error.args[0] if isinstance(error, PipelineError) and error.args else None
        is_http = isinstance(candidate, str) and bool(re.fullmatch(r'PUBLIC_JSON_HTTP_[1-5][0-9]{2}', candidate))
        code = candidate if isinstance(candidate, str) and (candidate in known or is_http) else 'PUBLIC_JSON_REQUEST_FAILED'
        if code == 'PUBLIC_JSON_CACHE_WRITE_FAILED':
            http._public_json_blocked_sources.add(source)
        # Retain the prior success only as history, never as this attempt's value.
        failed = {'schema_version': 1, 'url': url,
                  'attempt': {'status': 'FAILED', 'at': iso_now(), 'failure_code': code},
                  'last_success': prior['last_success'] if prior else None}
        try:
            _save_source_cache(bound_path, failed)
        except PipelineError:
            pass  # Do not mask the primary failure with a cache-write error.
        raise PipelineError(code) from None
    finally:
        outgoing.clear()
        http.cookies.clear()
        if response is not None:
            try:
                response.close()
            except Exception:
                pass


def validate_policy() -> tuple[dict[str, Any], dict[str, Any]]:
    policy = load_object(POLICY_PATH)
    activation = load_object(ACTIVATION_PATH)

    weights = policy.get("factor_weights")
    expected = {
        "demand_wave",
        "chokepoint",
        "pricing_power",
        "replacement_friction",
        "tam_capture",
        "valuation_expectations",
        "evidence_quality",
    }
    if not isinstance(weights, dict) or set(weights) != expected or sum(int(v) for v in weights.values()) != 100:
        raise PipelineError("Serenity factor policy must contain seven factors totaling 100")

    if (
        activation.get("automatic_activation") is not False
        or activation.get("free_only") is not True
        or activation.get("public_data_only") is not True
    ):
        raise PipelineError("Source activation policy is not fail-closed")

    selected = activation.get("selected_sources")
    required_selected = {"sec_edgar", "world_bank_indicators"}
    if not isinstance(selected, dict) or not required_selected.issubset(selected):
        raise PipelineError("Reviewed source overlay must include SEC EDGAR and World Bank")
    for source_id, row in selected.items():
        if (
            not isinstance(row, dict)
            or row.get("runtime_enabled") is not True
            or not str(row.get("rights_status", "")).startswith("reviewed_public_access")
            or row.get("adapter_status") != "adapter_reviewed"
            or not isinstance(row.get("gates"), dict)
            or not all(row["gates"].values())
        ):
            raise PipelineError(f"Incomplete reviewed activation: {source_id}")

    yahoo = activation.get("discovery_only_sources", {}).get("yahoo_finance_public_unofficial")
    if (
        not isinstance(yahoo, dict)
        or yahoo.get("runtime_enabled") not in {True, False}
        or yahoo.get("authoritative") is not False
        or yahoo.get("raw_payload_redistribution") is not False
    ):
        raise PipelineError("yfinance boundary must remain T3 discovery-only")
    return policy, activation


def source_plan(policy: Mapping[str, Any], activation: Mapping[str, Any]) -> dict[str, Any]:
    _manifest, sources, warnings = load_catalog()
    required = int(policy["required_catalog_count"])
    if len(sources) != required:
        raise PipelineError(f"Catalog count changed: {len(sources)} != {required}")

    by_id = {source.id: source for source in sources}
    selected = set(activation["selected_sources"])
    discovery = set(activation["discovery_only_sources"])
    if not selected.issubset(by_id) or not discovery.issubset(by_id):
        raise PipelineError("Activation references unknown catalog source IDs")

    members = []
    for source in sorted(sources, key=lambda item: item.id):
        if source.id in selected:
            state = "v21_reviewed_live_overlay"
        elif source.id in discovery:
            state = "t3_local_discovery_only"
        else:
            state = "deferred_catalog_member"
        members.append(
            {
                "source_id": source.id,
                "display_name": source.display_name,
                "tier": source.evidence_tier,
                "role": source.evidence_role,
                "topics": list(source.topics),
                "catalog_runtime_enabled": source.runtime_enabled,
                "v21_state": state,
            }
        )
    return {
        "schema_version": 1,
        "catalog_count": len(sources),
        "catalog_source_count_snapshot_is_not_a_limit": True,
        "automatic_activation": False,
        "selected_reviewed_sources": sorted(selected),
        "discovery_only_sources": sorted(discovery),
        "deferred_count": len(sources) - len(selected) - len(discovery),
        "inventory": inventory(sources),
        "warnings": warnings,
        "members": members,
        "line_public_eligible": True,
        "provider_scope": "public_only",
        "owner_watchlist_inherited": False,
    }


def discovery_cache_path(policy: Mapping[str, Any]) -> Path:
    # Never reuse a prior sector-biased seed list after changing discovery policy.
    # Preserve legacy cache files; this is policy isolation, not source qualification.
    basis = {"schema_version": 1, "candidate_screeners": policy["candidate_screeners"],
             "per_screener_count": policy["per_screener_count"], "candidate_seed_limit": policy["candidate_seed_limit"]}
    digest = hashlib.sha256(json.dumps(basis, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
    return CACHE_ROOT / f"candidate_seed.{digest}.json"


def fallback_seed_screen(policy: Mapping[str, Any]) -> dict[str, Any] | None:
    """The reviewed Nasdaq seed fallback, or None while its activation is off; a malformed spec fails the run."""
    spec = policy.get("fallback_seed_screen")
    slices = spec.get("slices") if isinstance(spec, dict) else None
    if (not isinstance(spec, dict) or set(spec) != {"source_id", "slices"} or spec["source_id"] != NASDAQ_SCREENER_SOURCE_ID
            or not isinstance(slices, list) or not slices
            or any(not isinstance(row, dict) or set(row) != {"name", "sort_field", "weight"}
                   or not isinstance(row["name"], str) or not re.fullmatch(r"nasdaq_[a-z0-9_]{1,60}", row["name"])
                   or row["sort_field"] not in NASDAQ_SORT_FIELDS
                   or type(row["weight"]) not in (int, float) or not math.isfinite(row["weight"]) or row["weight"] <= 0
                   for row in slices)
            or len({row["name"] for row in slices}) != len(slices)):
        raise PipelineError("FALLBACK_SEED_SCREEN_POLICY_INVALID")
    row = load_object(ACTIVATION_PATH).get("discovery_only_sources", {}).get(NASDAQ_SCREENER_SOURCE_ID)
    if (not isinstance(row, dict) or row.get("runtime_enabled") not in {True, False}
            or row.get("authoritative") is not False or row.get("raw_payload_redistribution") is not False):
        raise PipelineError("The Nasdaq stock screener must remain T3 discovery-only")
    return dict(spec) if row["runtime_enabled"] is True else None


def fallback_cache_path(policy: Mapping[str, Any], spec: Mapping[str, Any]) -> Path:
    # A Nasdaq-seeded list is bound to its own slices and the same seed bounds; it never overwrites the Yahoo-policy list.
    basis = {"schema_version": 1, "fallback_seed_screen": dict(spec), "per_screener_count": policy["per_screener_count"],
             "candidate_seed_limit": policy["candidate_seed_limit"]}
    digest = hashlib.sha256(json.dumps(basis, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
    return CACHE_ROOT / f"candidate_seed.{digest}.json"


def _nasdaq_number(value: Any) -> float | None:
    # The screener spells numbers for display ("$175.55", "49492610320.00", "-0.058%"); anything else counts as absent.
    text = str(value if isinstance(value, (str, int, float)) and not isinstance(value, bool) else "").strip()
    text = text.replace("$", "").replace(",", "").removesuffix("%")
    return finite(text) if re.fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]{1,8})?", text) else None


def nasdaq_screener_rows(http: requests.Session) -> list[dict[str, Any]]:
    """One bounded GET of the public Nasdaq US stock screener: no cookies, retries or redirects; JSON only."""
    response = None
    http.cookies.clear()
    try:
        response = http.get(NASDAQ_SCREENER_URL, headers={"User-Agent": NASDAQ_USER_AGENT, "Accept": "application/json"},
                            timeout=(5, 30), allow_redirects=False, stream=True)
        if response.status_code != 200:
            raise PipelineError(f"NASDAQ_SCREENER_HTTP_{response.status_code}")
        if response.history:
            raise PipelineError("NASDAQ_SCREENER_REDIRECT_REJECTED")
        if response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise PipelineError("NASDAQ_SCREENER_CONTENT_TYPE_INVALID")
        body = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            body.extend(chunk)
            if len(body) > PUBLIC_JSON_MAX_BYTES:
                raise PipelineError("NASDAQ_SCREENER_TOO_LARGE")
        value = _strict_public_json(bytes(body))
    finally:
        http.cookies.clear()
        if response is not None:
            response.close()
    data = value.get("data") if isinstance(value, dict) else None
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise PipelineError("NASDAQ_SCREENER_SHAPE_INVALID")
    return [row for row in rows if isinstance(row, dict)]


def nasdaq_seed_candidates(policy: Mapping[str, Any], spec: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    # Rows already below the policy price, size or volume floors cannot fill a slice; day volume stands in for average volume,
    # as validate_candidates reads it when no average is present. Seeds stay T3: SEC identity and evidence decide later.
    eligible = []
    for raw in rows:
        symbol = ticker(str(raw.get("symbol") or "").strip().replace("/", "-"))
        price, cap, volume = (_nasdaq_number(raw.get(name)) for name in ("lastsale", "marketCap", "volume"))
        if (not symbol or price is None or cap is None or volume is None or price < float(policy["minimum_price"])
                or cap < float(policy["minimum_market_cap"]) or volume < float(policy["minimum_average_volume"])):
            continue
        eligible.append({"symbol": symbol, "longName": str(raw.get("name") or "").strip(),
                         "sector": str(raw.get("sector") or "").strip(), "industry": str(raw.get("industry") or "").strip(),
                         "regularMarketPrice": price, "marketCap": cap, "regularMarketVolume": volume,
                         "regularMarketChangePercent": _nasdaq_number(raw.get("pctchange"))})
    merged: dict[str, dict[str, Any]] = {}
    for row in spec["slices"]:
        field = NASDAQ_SORT_FIELDS[row["sort_field"]]
        ranked = sorted((item for item in eligible if item[field] is not None), key=lambda item: (-item[field], item["symbol"]))
        for market in ranked[: int(policy["per_screener_count"])]:
            entry = merged.setdefault(market["symbol"], {"ticker": market["symbol"], "screen_weight": 0.0, "screeners": [],
                                                         "market": dict(market), "seed_source": NASDAQ_SCREENER_SOURCE_ID})
            entry["screen_weight"] += float(row["weight"])
            entry["screeners"].append(row["name"])
    return merged


def _written(path: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    except OSError:
        return None


def discover_candidates(policy: Mapping[str, Any]) -> list[dict[str, Any]]:
    cache_path = discovery_cache_path(policy)
    fallback = fallback_seed_screen(policy)
    try:
        import yfinance as yf
    except ImportError as exc:
        raise PipelineError("Verified runtime lacks yfinance") from exc

    merged: dict[str, dict[str, Any]] = {}
    failures: list[str] = []
    for spec in policy["candidate_screeners"]:
        name = str(spec["name"])
        weight = float(spec["weight"])
        try:
            payload = yf.screen(name, count=int(policy["per_screener_count"]))
            quotes = payload.get("quotes") if isinstance(payload, dict) else None
            if not isinstance(quotes, list):
                raise ValueError("no quotes")
        except Exception as exc:
            failures.append(f"{name}:{type(exc).__name__}")
            continue
        if not quotes:
            # An answered screen with no rows (V15: every Yahoo screen since 2026-10-16 evening) is named, not silent.
            failures.append(f"{name}:EMPTY")
            continue
        for raw in quotes:
            if not isinstance(raw, dict):
                continue
            symbol = ticker(raw.get("symbol"))
            if not symbol:
                continue
            entry = merged.setdefault(
                symbol,
                {"ticker": symbol, "screen_weight": 0.0, "screeners": [], "market": {}},
            )
            entry["screen_weight"] += weight
            entry["screeners"].append(name)
            if len(raw) > len(entry["market"]):
                entry["market"] = dict(raw)

    write_path = cache_path
    if not merged and fallback is None:
        failures.append(f"{NASDAQ_SCREENER_SOURCE_ID}:DISABLED")
    elif not merged:
        # Second T3 seed source (V15): the Nasdaq US stock screener, tried only when every Yahoo screen gave nothing.
        try:
            with nasdaq_session() as http:
                rows = nasdaq_screener_rows(http)
            merged = nasdaq_seed_candidates(policy, fallback, rows)
        except Exception as exc:
            failures.append(f"{NASDAQ_SCREENER_SOURCE_ID}:{exc.args[0] if isinstance(exc, PipelineError) and exc.args else type(exc).__name__}")
        else:
            if merged:
                LOGGER.warning("T3 Yahoo screens gave no candidates (%s); the Nasdaq US stock screener seeded %s",
                               ", ".join(failures), len(merged))
                write_path = fallback_cache_path(policy, fallback)
            else:
                failures.append(f"{NASDAQ_SCREENER_SOURCE_ID}:EMPTY")

    if not merged:
        # candidate_cache_hours bridges an outage of both seed sources with the newest bound seed list (the screens only
        # seed discovery; scores and record dates come from first-party evidence). Past that bound the run fails.
        hours = int(policy["candidate_cache_hours"])
        paths = [cache_path] + ([fallback_cache_path(policy, fallback)] if fallback is not None else [])
        bridges = []
        for path in paths:
            value = cached(path, hours)
            if isinstance(value, list) and value:
                bridges.append((_written(path) or datetime.min.replace(tzinfo=timezone.utc), path, value))
        if bridges:
            written, path, value = max(bridges, key=lambda item: item[0])
            age = (f"written {written.isoformat(timespec='seconds')}, {(utc_now() - written).total_seconds() / 3600:.1f} h old"
                   if written.year > 1 else "write time unreadable")
            LOGGER.warning("T3 seed sources gave no candidates (%s); reusing the %s seed list (%s, bound %s h)",
                           ", ".join(failures), "Yahoo" if path == cache_path else "Nasdaq", age, hours)
            return [item for item in value if isinstance(item, dict)]
        raise PipelineError("All T3 candidate screeners failed: " + ", ".join(failures))

    ranked = sorted(
        merged.values(),
        key=lambda item: (-float(item["screen_weight"]), str(item["ticker"])),
    )
    ranked = ranked[: int(policy["candidate_seed_limit"])]
    atomic_json(write_path, ranked)
    return ranked


def sec_reference(policy: Mapping[str, Any], http: requests.Session, headers: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    url = str(policy["sec_ticker_exchange_url"])
    raw = get_json(
        http,
        url,
        headers=headers,
        cache_path=CACHE_ROOT / "sec_company_tickers_exchange.json",
        cache_hours=24,
        minimum_delay=0.12,
    )
    if not isinstance(raw, dict) or not isinstance(raw.get("fields"), list) or not isinstance(raw.get("data"), list):
        raise PipelineError("SEC ticker exchange JSON shape changed")
    fields = [str(x) for x in raw["fields"]]
    result: dict[str, dict[str, Any]] = {}
    for row in raw["data"]:
        if not isinstance(row, list) or len(row) != len(fields):
            continue
        item = dict(zip(fields, row))
        symbol = ticker(item.get("ticker"))
        if not symbol:
            continue
        result[symbol] = {
            "ticker": symbol,
            "cik": str(item.get("cik") or "").zfill(10),
            "name": str(item.get("name") or symbol).strip(),
            "exchange": str(item.get("exchange") or "").strip(),
        }
    if not result:
        raise PipelineError("SEC ticker reference contains no usable records")
    return result


def market_value(record: Mapping[str, Any], *names: str) -> float | None:
    for name in names:
        value = finite(record.get(name))
        if value is not None:
            return value
    return None


def prelim(seed: Mapping[str, Any]) -> float:
    market = seed.get("market") if isinstance(seed.get("market"), dict) else {}
    cap = market_value(market, "marketCap") or 1.0
    volume = market_value(market, "averageDailyVolume3Month", "regularMarketVolume") or 1.0
    return (
        float(seed.get("screen_weight") or 0.0) * 10
        + clamp(math.log10(cap) - 8, 0, 4) * 3
        + clamp(math.log10(volume) - 5, 0, 3) * 2
    )


def validate_candidates(
    seeds: Sequence[Mapping[str, Any]],
    reference: Mapping[str, Mapping[str, Any]],
    policy: Mapping[str, Any],
) -> list[dict[str, Any]]:
    allowed = {str(x).casefold() for x in policy["allowed_exchanges"]}
    result = []
    for seed in seeds:
        symbol = ticker(seed.get("ticker"))
        official = reference.get(symbol)
        if not official or str(official["exchange"]).casefold() not in allowed:
            continue
        market = seed.get("market") if isinstance(seed.get("market"), dict) else {}
        price = market_value(market, "regularMarketPrice", "regularMarketPreviousClose")
        cap = market_value(market, "marketCap")
        volume = market_value(market, "averageDailyVolume3Month", "regularMarketVolume")
        if price is not None and price < float(policy["minimum_price"]):
            continue
        if cap is not None and cap < float(policy["minimum_market_cap"]):
            continue
        if volume is not None and volume < float(policy["minimum_average_volume"]):
            continue
        result.append({**dict(seed), "official": dict(official), "preliminary": prelim(seed)})
    result.sort(key=lambda item: (-float(item["preliminary"]), str(item["ticker"])))
    result = result[: int(policy["sec_candidate_limit"])]
    if len(result) < int(policy["top_count"]):
        raise PipelineError(f"Only {len(result)} SEC-validated candidates remain")
    return result


def validate_sec_adapter(raw: Any, url: str) -> list[dict[str, Any]]:
    # The generic replay adapter stays compatible; this financial caller cannot
    # turn an omitted malformed latest observation into an older valid cohort.
    if not _companyfacts_has_no_skipped_observations(raw):
        raise PipelineError('PUBLIC_JSON_SOURCE_SHAPE_INVALID')
    payload = (
        json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode("utf-8")
    batch = parse_source_payload(
        "sec_edgar",
        payload,
        content_type="application/json",
        retrieved_at=iso_now(),
        context={"request_url": url},
    )
    records = [dict(x) for x in batch.records]
    for row in records:
        if row.get('record_type') != 'company_fact':
            continue
        # The shared adapter emits canonical UTC-midnight instants from SEC's
        # date-only wire values. Restore those dates at this metric boundary,
        # not by clipping arbitrary timestamps or weakening the metric guard.
        for field in ('start', 'end', 'filed'):
            value = row.get(field)
            if field == 'start' and value is None:
                continue
            if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T00:00:00\+00:00', value):
                raise PipelineError('SEC_ADAPTER_METRIC_DATE_INVALID')
            row[field] = value.removesuffix('T00:00:00+00:00')
        # A Companyfacts URL is a collection, not one document: repeated
        # periods in different accessions must not collapse to a false filing-
        # date conflict. Keep source_request_url (the actual API) unchanged.
        cik, accession = row.get('cik'), row.get('accession_number')
        if (not isinstance(cik, str) or not re.fullmatch(r'[0-9]{10}', cik) or int(cik) == 0
                or not isinstance(accession, str) or not re.fullmatch(r'[0-9]{10}-[0-9]{2}-[0-9]{6}', accession)):
            raise PipelineError('SEC_ADAPTER_METRIC_LOCATOR_INVALID')
        row['record_url'] = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"
    return records


def sec_companyfacts(
    candidate: Mapping[str, Any],
    policy: Mapping[str, Any],
    http: requests.Session,
    headers: Mapping[str, str],
    *, receipt_sink: dict | None = None,
) -> list[dict[str, Any]]:
    if receipt_sink is not None:
        if type(receipt_sink) is not dict:
            raise PipelineError('PUBLIC_JSON_RECEIPT_SINK_INVALID')
        receipt_sink.clear()
    received: dict[str, Any] = {}
    cik = str(candidate["official"]["cik"])
    url = str(policy["sec_companyfacts_url"]).format(cik=cik)
    raw = get_json(
        http,
        url,
        headers=headers,
        cache_path=CACHE_ROOT / "companyfacts" / f"CIK{cik}.json",
        cache_hours=int(policy.get("sec_cache_hours", 2)),
        minimum_delay=float(policy["sec_minimum_interval_seconds"]),
        receipt_sink=received,
    )
    if not isinstance(raw, dict):
        raise PipelineError(f"SEC companyfacts invalid for {candidate['ticker']}")
    records = validate_sec_adapter(raw, url)
    if receipt_sink is not None and received:
        receipt_sink.update(bind_company_receipt(received, cik=cik, records=records))
    return records


def latest_records(records: Sequence[Mapping[str, Any]], tag_names: Sequence[str]) -> list[dict[str, Any]]:
    wanted = set(tag_names)
    values = [
        dict(item)
        for item in records
        if item.get("record_type") == "company_fact"
        and item.get("taxonomy") == "us-gaap"
        and item.get("tag") in wanted
        and item.get("form") in {"10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "40-F"}
    ]
    values.sort(
        key=lambda item: (
            str(item.get("end") or ""),
            str(item.get("filed") or ""),
            str(item.get("accession_number") or ""),
        ),
        reverse=True,
    )
    return values


def latest_value(records: Sequence[Mapping[str, Any]], tags: Sequence[str], *, duration: bool) -> dict[str, Any] | None:
    for item in latest_records(records, tags):
        has_start = bool(item.get("start"))
        if has_start == duration:
            return item
    return None


def annual_values(records: Sequence[Mapping[str, Any]], tags: Sequence[str]) -> list[dict[str, Any]]:
    by_year: dict[int, dict[str, Any]] = {}
    for item in latest_records(records, tags):
        if item.get("form") not in {"10-K", "10-K/A", "20-F", "40-F"}:
            continue
        try:
            year = int(item.get("fiscal_year"))
        except (TypeError, ValueError):
            continue
        prior = by_year.get(year)
        if prior is None or str(item.get("filed") or "") > str(prior.get("filed") or ""):
            by_year[year] = dict(item)
    return [by_year[year] for year in sorted(by_year, reverse=True)]


def metrics(records: Sequence[Mapping[str, Any]]) -> tuple[dict[str, float | None], list[Evidence]]:
    revenue_tags = (
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
    )
    revenue_annual = annual_values(records, revenue_tags)
    revenue_growth = None
    if len(revenue_annual) >= 2:
        current = finite(revenue_annual[0].get("value"))
        previous = finite(revenue_annual[1].get("value"))
        if current is not None and previous is not None and previous > 0:
            revenue_growth = current / previous - 1

    revenue = latest_value(records, revenue_tags, duration=True)
    gross = latest_value(records, ("GrossProfit",), duration=True)
    operating = latest_value(records, ("OperatingIncomeLoss",), duration=True)
    net = latest_value(records, ("NetIncomeLoss", "ProfitLoss"), duration=True)
    equity = latest_value(
        records,
        ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
        duration=False,
    )

    revenue_value = finite(revenue.get("value")) if revenue else None
    gross_margin = (
        finite(gross.get("value")) / revenue_value
        if gross and revenue_value and revenue_value > 0 and finite(gross.get("value")) is not None
        else None
    )
    operating_margin = (
        finite(operating.get("value")) / revenue_value
        if operating and revenue_value and revenue_value > 0 and finite(operating.get("value")) is not None
        else None
    )
    net_margin = (
        finite(net.get("value")) / revenue_value
        if net and revenue_value and revenue_value > 0 and finite(net.get("value")) is not None
        else None
    )

    debt_items = latest_records(
        records,
        ("LongTermDebtCurrent", "LongTermDebtNoncurrent", "LongTermDebt"),
    )
    debt = finite(debt_items[0].get("value")) if debt_items else None
    equity_value = finite(equity.get("value")) if equity else None
    debt_to_equity = debt / equity_value if debt is not None and equity_value and equity_value > 0 else None

    evidence: list[Evidence] = []
    seen = set()
    for item in [*(revenue_annual[:2]), revenue, gross, operating, net, equity]:
        if not isinstance(item, dict):
            continue
        identity = (str(item.get("tag")), str(item.get("end")), str(item.get("accession_number")))
        if identity in seen:
            continue
        seen.add(identity)
        evidence.append(
            Evidence(
                source_id="sec_edgar",
                tier="T0",
                claim_type="xbrl_fact",
                title=f"SEC XBRL {item.get('tag')} ({item.get('form')}, {str(item.get('end'))[:10]})",
                url=str(item.get("record_url") or "https://data.sec.gov/api/xbrl/companyfacts/"),
                as_of=str(item.get("end") or iso_now()),
            )
        )
        if len(evidence) >= 5:
            break

    return {
        "revenue_growth": revenue_growth,
        "gross_margin": gross_margin,
        "operating_margin": operating_margin,
        "net_margin": net_margin,
        "debt_to_equity": debt_to_equity,
    }, evidence


def keywords(market: Mapping[str, Any]) -> str:
    return " ".join(
        str(market.get(name) or "")
        for name in ("sector", "industry", "shortName", "longName", "displayName")
    ).casefold()


def contains(text: str, words: Iterable[str]) -> bool:
    return any(word.casefold() in text for word in words)


def score_candidate(candidate: Mapping[str, Any], official_metrics: Mapping[str, Any], evidence: Sequence[Evidence], policy: Mapping[str, Any]) -> dict[str, Any]:
    weights = policy["factor_weights"]
    market = candidate.get("market") if isinstance(candidate.get("market"), dict) else {}
    text = keywords(market)

    rev = finite(official_metrics.get("revenue_growth"))
    gross = finite(official_metrics.get("gross_margin"))
    operating = finite(official_metrics.get("operating_margin"))
    net = finite(official_metrics.get("net_margin"))
    debt_equity = finite(official_metrics.get("debt_to_equity"))

    pe = market_value(market, "forwardPE")
    ps = market_value(market, "priceToSalesTrailing12Months")
    beta = market_value(market, "beta")
    short_float = ratio(market.get("shortPercentOfFloat"))

    # Discovery labels and an author's regime thesis cannot supply company
    # evidence. Keep the existing revenue contribution, without a theme bonus.
    demand_fraction = 0.0
    if rev is not None:
        demand_fraction += clamp((rev + 0.05) / 0.55, 0, 0.75)
    demand = round(int(weights["demand_wave"]) * clamp(demand_fraction, 0, 1))

    # This provisional caller has no admitted dependency/qualification graph.
    # Margin and keyword proxies cannot establish scarcity before shortlisting.
    chokepoint = 0

    pricing_fraction = 0.0
    if gross is not None:
        pricing_fraction += clamp((gross - 0.15) / 0.55, 0, 0.65)
    if operating is not None:
        pricing_fraction += clamp((operating + 0.05) / 0.40, 0, 0.35)
    pricing = round(int(weights["pricing_power"]) * clamp(pricing_fraction, 0, 1))

    # Repetition and profitability are not switching/qualification evidence.
    friction = 0

    capture_fraction = clamp(((rev or -0.05) + 0.05) / 0.55, 0, 1)
    tam = round(int(weights["tam_capture"]) * capture_fraction)

    valuation_fraction = 0.0
    if ps is not None and ps > 0:
        valuation_fraction += 0.5 if ps <= 5 else 0.35 if ps <= 10 else 0.18 if ps <= 15 else 0.05
    if pe is not None and pe > 0:
        valuation_fraction += 0.4 if pe <= 20 else 0.3 if pe <= 35 else 0.15 if pe <= 60 else 0.03
    if rev is not None and rev > 0.30:
        valuation_fraction += 0.10
    valuation = round(int(weights["valuation_expectations"]) * clamp(valuation_fraction, 0, 1))

    completeness = [rev, gross, operating, net, debt_equity, pe, ps, beta, short_float]
    available = sum(value is not None for value in completeness)
    quality = clamp((available / len(completeness)) * 0.65 + min(len(evidence), 4) / 4 * 0.35, 0, 1)
    evidence_score = round(int(weights["evidence_quality"]) * quality)

    factors = {
        "demand_wave": demand,
        "chokepoint": chokepoint,
        "pricing_power": pricing,
        "replacement_friction": friction,
        "tam_capture": tam,
        "valuation_expectations": valuation,
        "evidence_quality": evidence_score,
    }

    risks = []
    penalty = 0
    if rev is not None and rev < 0:
        penalty += 5
        risks.append("negative_revenue_growth")
    if net is not None and net < -0.10:
        penalty += 4
        risks.append("deep_negative_net_margin")
    if debt_equity is not None and debt_equity > 2:
        penalty += 4
        risks.append("high_debt_to_equity")
    if beta is not None and beta > 2.5:
        penalty += 3
        risks.append("high_beta")
    if short_float is not None and short_float > 0.20:
        penalty += 3
        risks.append("high_short_interest")
    penalty = min(int(policy["maximum_risk_penalty"]), penalty)

    raw = sum(factors.values())
    serenity = int(clamp(raw - penalty, 0, 100))

    domains = {
        "A": sum(word in text for word in DOMAIN_A),
        "B": sum(word in text for word in DOMAIN_B),
        "C": sum(word in text for word in DOMAIN_C),
    }
    domain = max(domains, key=lambda key: (domains[key], key)) if any(domains.values()) else None
    overlay = {
        "domain": domain,
        "fit_score": min(100, max(domains.values(), default=0) * 20),
        "included_in_serenity_score": False,
        "attribution": "system_operationalization_not_aschenbrenner_stock_score",
        "status": "DISCOVERY_ONLY",
        "company_fact_authority": False,
        "current_holdings_verified": False,
        "thesis_published_at": None,
        "scenario_adjustment": "UNAVAILABLE",
    }

    return {
        "ticker": candidate["ticker"],
        "name": candidate["official"]["name"],
        "serenity_score": serenity,
        "serenity_raw_score": raw,
        "risk_penalty": penalty,
        "data_quality": round(quality, 4),
        "rating": "S" if serenity >= 85 else "A" if serenity >= 75 else "B" if serenity >= 65 else "C" if serenity >= 55 else "D" if serenity >= 45 else "F",
        "category": str(market.get("industry") or market.get("sector") or "Public equity"),
        "serenity_factors": factors,
        "risk_flags": sorted(set(risks)),
        "aschenbrenner_overlay": overlay,
        "evidence": [asdict(x) for x in evidence],
        "evidence_count": len(evidence),
        "source_count": len({x.source_id for x in evidence} | {str(candidate.get("seed_source") or YAHOO_SOURCE_ID)}),
        "scoring_version": "serenity-first-v2.1.0",
        "line_public_eligible": True,
        "provider_scope": "public_only",
        "owner_watchlist_inherited": False,
    }


def synthetic_candidates() -> list[tuple[dict[str, Any], dict[str, Any], list[Evidence]]]:
    result = []
    categories = (
        "Semiconductors optical networking",
        "Grid transformer power infrastructure",
        "Cloud AI compute networking",
        "Advanced packaging memory HBM",
    )
    for index in range(30):
        symbol = f"T{index:02d}"
        market = {
            "industry": categories[index % len(categories)],
            "marketCap": 2_000_000_000 + index * 900_000_000,
            "averageDailyVolume3Month": 900_000 + index * 30_000,
            "forwardPE": 15 + index,
            "priceToSalesTrailing12Months": 2.5 + index * 0.2,
            "beta": 1.0 + index * 0.03,
            "shortPercentOfFloat": 0.03 + index * 0.002,
        }
        candidate = {
            "ticker": symbol,
            "official": {"name": f"Synthetic Company {index}"},
            "market": market,
        }
        metrics_value = {
            "revenue_growth": 0.60 - index * 0.012,
            "gross_margin": 0.50 - (index % 5) * 0.025,
            "operating_margin": 0.18 - (index % 4) * 0.02,
            "net_margin": 0.12 - (index % 4) * 0.015,
            "debt_to_equity": 0.4 + index * 0.02,
        }
        evidence = [
            Evidence(
                "sec_edgar",
                "T0",
                "xbrl_fact",
                f"Synthetic SEC fact {symbol}",
                f"https://www.sec.gov/Archives/edgar/data/{1000000 + index}/synthetic.htm",
                "2026-06-30T00:00:00+00:00",
            )
            for _ in range(4)
        ]
        result.append((candidate, metrics_value, evidence))
    return result


def world_bank_context(policy: Mapping[str, Any], http: requests.Session, *, cache_path: Path | None = None) -> dict[str, Any]:
    url = str(policy['world_bank_url'])
    scope = {'schema_version': 1, 'source_id': 'world_bank_indicators', 'provider_scope': 'public_only',
             'publication_eligible': False, 'source_lineage': 'world_bank_wdi_national_accounts_compilation'}
    receipt = {}
    try:
        raw = get_json(http, url, headers={'User-Agent': 'Investor Intelligence 2.1 public research'},
                       cache_path=cache_path if cache_path is not None else CACHE_ROOT / 'world_bank_gdp_growth.json',
                       cache_hours=24, receipt_sink=receipt)
        selected = select_us_real_gdp_window(raw, as_of_day=datetime.now(timezone.utc).date().isoformat())
    except (PipelineError, AdapterError) as error:
        code = error.args[0] if error.args else None
        safe = code if isinstance(code, str) and re.fullmatch(r'(?:PUBLIC_JSON_[A-Z0-9_]{1,60}|WORLD_BANK_US_GDP_WINDOW_INVALID)', code) else 'WORLD_BANK_CONTEXT_INVALID'
        return {**scope, 'status': 'DEGRADED', 'failure_code': safe}
    return {**scope, **selected, 'status': 'HEALTHY' if selected['value'] is not None else 'DEGRADED',
            'url': url, 'source_acquisition': receipt}



def build_report(records: Sequence[Mapping[str, Any]], plan: Mapping[str, Any], macro: Mapping[str, Any], generated: str) -> str:
    lines = [
        "<!-- line-public-eligible: true -->",
        "<!-- provider-scope: public_only -->",
        "<!-- owner-watchlist-inherited: false -->",
        "# Investor Intelligence v2.1.0 — Serenity-first 公開 Top 20",
        "",
        f"生成時間：{generated}",
        "",
        "> 此排名為專案自訂 Serenity-first operationalization，不是 Serenity 本人公布公式、背書、個人化投資建議或報酬保證。Aschenbrenner A/B/C 為獨立 overlay，不加入 Serenity 分數。",
        "",
        f"{plan['catalog_count']}-source planner：catalog={plan['catalog_count']}；reviewed live overlay={','.join(plan['selected_reviewed_sources'])}；T3 discovery={','.join(plan['discovery_only_sources'])}；deferred={plan['deferred_count']}。",
        f"World Bank macro context：{macro.get('status', 'DEGRADED')}",
        "",
        "## Top 20",
        "",
    ]
    for item in records:
        f = item["serenity_factors"]
        lines.extend(
            [
                f"{item['rank']}. **{item['ticker']}**｜{item['serenity_score']}/100｜品質 {round(item['data_quality'] * 100)}%｜{item['rating']}",
                f"   - {item['name']}｜{item['category']}",
                f"   - 需求 {f['demand_wave']}｜瓶頸 {f['chokepoint']}｜定價 {f['pricing_power']}｜替代摩擦 {f['replacement_friction']}｜TAM {f['tam_capture']}｜估值 {f['valuation_expectations']}｜證據 {f['evidence_quality']}",
                f"   - 風險扣分 {item['risk_penalty']}｜Aschenbrenner Domain {item['aschenbrenner_overlay']['domain'] or 'N/A'} fit {item['aschenbrenner_overlay']['fit_score']}（不計入主分）",
            ]
        )
    lines.extend(
        [
            "",
            "## Public-only boundary",
            "",
            "- 不讀取持股、成本、損益、券商帳戶、私人訊息或 owner watchlist。",
            "- yfinance 僅為 T3 候選發現／市場觀察，不算 authoritative evidence；Yahoo 篩選全無候選時由 Nasdaq 美股篩選器補位，同屬 T3。",
            "- SEC XBRL 是本輪公司層級主要 evidence；World Bank 提供官方宏觀 context。",
        ]
    )
    return "\n".join(lines) + "\n"


def _top20_sort_key(item: Mapping[str, Any]) -> tuple[float, float, str]:
    score = item.get("serenity_score")
    quality = item.get("data_quality")
    if type(score) is bool or type(quality) is bool:
        raise PipelineError("TOP20_SCORE_OR_QUALITY_INVALID")
    if not isinstance(score, (int, float)) or not isinstance(quality, (int, float)):
        raise PipelineError("TOP20_SCORE_OR_QUALITY_INVALID")
    if not (0 <= score <= 100) or not (0 <= quality <= 1):
        raise PipelineError("TOP20_SCORE_OR_QUALITY_INVALID")
    score_f = float(score)
    quality_f = float(quality)
    if not math.isfinite(score_f) or not math.isfinite(quality_f):
        raise PipelineError("TOP20_SCORE_OR_QUALITY_INVALID")
    return (-score_f, -quality_f, str(item["ticker"]))


def validate_top20(records: Sequence[Mapping[str, Any]]) -> None:
    if len(records) != 20:
        raise PipelineError(f"Expected exactly 20 records, found {len(records)}")
    if [int(item["rank"]) for item in records] != list(range(1, 21)):
        raise PipelineError("Ranks must be exactly 1..20")
    if len({str(item["ticker"]) for item in records}) != 20:
        raise PipelineError("Duplicate ticker in Top 20")
    expected = sorted(
        records,
        key=_top20_sort_key,
    )
    if list(records) != expected:
        raise PipelineError("Top 20 order is not deterministic")
    serialized = json.dumps(records, ensure_ascii=False).casefold()
    for forbidden in (
        '"account"', '"portfolio"', '"position"', '"holding"', '"cost_basis"',
        '"pnl"', '"line_user_id"', '"tenant_id"', '"messages"',
    ):
        if forbidden in serialized:
            raise PipelineError(f"Forbidden public field: {forbidden}")


def public_output_paths(*, synthetic: bool, output_root: Path | None = None) -> dict[str, Path]:
    defaults = {'top20': TOP20_PATH, 'plan': PLAN_PATH, 'metadata': METADATA_PATH, 'report': REPORT_PATH}
    if synthetic and output_root is None:
        raise PipelineError('SYNTHETIC_OUTPUT_ROOT_REQUIRED')
    if not synthetic and output_root is not None:
        raise PipelineError('OUTPUT_ROOT_ONLY_FOR_SYNTHETIC')
    if output_root is None:
        return defaults
    root = Path(output_root).resolve()
    targets = {key: root / path.name for key, path in defaults.items()}
    if any(target.resolve() == original.resolve() for target in targets.values() for original in defaults.values()):
        raise PipelineError('SYNTHETIC_DEFAULT_OUTPUT_FORBIDDEN')
    return targets


def run(*, synthetic: bool, output_root: Path | None = None) -> dict[str, Any]:
    paths = public_output_paths(synthetic=synthetic, output_root=output_root)
    policy, activation = validate_policy()
    plan = source_plan(policy, activation)
    generated = iso_now()
    http = session()
    macro = {"source_id": "world_bank_indicators", "status": "SYNTHETIC"}

    scored = []
    if synthetic:
        bundles = synthetic_candidates()
    else:
        headers = sec_headers()
        seeds = discover_candidates(policy)
        reference = sec_reference(policy, http, headers)
        candidates = validate_candidates(seeds, reference, policy)
        bundles = []
        for index, candidate in enumerate(candidates):
            try:
                records = sec_companyfacts(candidate, policy, http, headers)
                metric, evidence = metrics(records)
            except Exception as exc:
                LOGGER.warning("SEC facts failed for %s: %s", candidate["ticker"], type(exc).__name__)
                metric, evidence = {}, [
                    Evidence(
                        "sec_edgar",
                        "T0",
                        "legal_entity_reference",
                        f"SEC ticker reference for {candidate['ticker']}",
                        str(policy["sec_ticker_exchange_url"]),
                        generated,
                    )
                ]
            bundles.append((candidate, metric, evidence))
            if index + 1 >= int(policy["sec_candidate_limit"]):
                break
        macro = world_bank_context(policy, http)

    for candidate, metric, evidence in bundles:
        scored.append(score_candidate(candidate, metric, evidence, policy))

    scored.sort(
        key=_top20_sort_key
    )
    if len(scored) < int(policy["top_count"]):
        raise PipelineError(f"Only {len(scored)} scored candidates; 20 required")
    top20 = scored[: int(policy["top_count"])]
    for rank, item in enumerate(top20, start=1):
        item["rank"] = rank
        item["generated_at"] = generated
        item["as_of"] = max(
            (str(e["as_of"]) for e in item["evidence"]),
            default=generated,
        )
    validate_top20(top20)

    metadata = {
        "schema_version": 1,
        "line_public_eligible": True,
        "provider_scope": "public_only",
        "owner_watchlist_inherited": False,
        "last_successful_pipeline_timestamp": generated,
    }
    report = build_report(top20, plan, macro, generated)

    atomic_json(paths['top20'], top20)
    atomic_json(paths['plan'], plan)
    atomic_json(paths['metadata'], metadata)
    atomic_text(paths['report'], report)

    return {
        "top20_count": len(top20),
        "catalog_count": plan["catalog_count"],
        "top20_path": str(paths['top20']),
        "source_plan_path": str(paths['plan']),
        "report_path": str(paths['report']),
        "macro_status": macro.get("status"),
    }


def self_test() -> None:
    with tempfile.TemporaryDirectory(prefix='ii-v21-self-test-') as temporary:
        output = run(synthetic=True, output_root=Path(temporary))
        if output["top20_count"] != 20 or output["catalog_count"] != 103:
            raise PipelineError("Synthetic acceptance failed")
        top = json.loads(Path(output['top20_path']).read_text(encoding="utf-8"))
        if any(item["aschenbrenner_overlay"]["included_in_serenity_score"] for item in top):
            raise PipelineError("Aschenbrenner overlay leaked into Serenity score")
    print("V21_SERENITY_ENGINE_SELF_TEST = PASS")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--output-root", type=Path, help="Required non-default output directory for synthetic data only")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    try:
        if args.self_test:
            self_test()
        else:
            print(json.dumps(run(synthetic=args.synthetic, output_root=args.output_root), ensure_ascii=False, indent=2))
        return 0
    except (PipelineError, OSError, ValueError, requests.RequestException) as exc:
        LOGGER.error("V2.1 Serenity engine failed: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
