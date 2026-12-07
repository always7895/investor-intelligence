"""Shared zero-dependency primitives for Investor Intelligence scripts."""; from __future__ import annotations; import calendar, email.utils, gzip, hashlib, json, math, os, re, ssl, stat, tempfile, threading, time, urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree as ET, zlib; from contextlib import suppress; from datetime import date, datetime, timedelta, timezone; from pathlib import Path; from typing import Any, Callable, Iterable, Mapping; from urllib.parse import urlsplit; _UTC_Z_RE, _DAY_RE, _DTD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"), re.compile(r"^\d{4}-\d{2}-\d{2}$"), re.compile(r"<!\s*(?:DOCTYPE|ENTITY)", re.I); _MISSING, _DAY_CACHE, _ORD_CACHE, _MAX_DAY_CACHE, NASDAQ_MAX_BYTES = object(), {}, {}, 16384, 16 * 1024 * 1024; req = _req = lambda cond, msg="INVALID", exc_cls=ValueError: None if cond else (_ for _ in ()).throw(exc_cls(msg))
# --- merged from sec_contact_headers.py
CONTACT_RE, CONTROL_CHARS_RE, _PRINTABLE_ASCII_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$"), re.compile(r"[\x00-\x1f\x7f-\x9f]"), re.compile(r"^[\x20-\x7e]+$")
DEFAULT_PRODUCT = "Investor Intelligence/2.1"
_MISSING_CONTACT_MESSAGE, _OVERRIDE_MESSAGE = "SEC_CONTACT_EMAIL must be configured locally as a valid contact address", "SEC_USER_AGENT must include SEC_CONTACT_EMAIL"
_CONTROL_MESSAGE, _PRODUCT_MESSAGE, _UNADMITTED_MESSAGE = "SEC contact or User-Agent must not contain control characters", "product label must be a non-empty visible label", "SEC_IDENTITY_HEADERS_UNADMITTED"
class SecContactError(RuntimeError): pass
_contains_control = lambda value: CONTROL_CHARS_RE.search(value) is not None
_transport_admitted = lambda value: 1 <= len(value) <= 512 and _PRINTABLE_ASCII_RE.fullmatch(value) is not None
def sec_identity_headers(product: str = DEFAULT_PRODUCT) -> dict[str, str]:
    raw_contact = os.getenv("SEC_CONTACT_EMAIL", "")
    if _contains_control(raw_contact): raise SecContactError(_CONTROL_MESSAGE)
    if not CONTACT_RE.fullmatch(contact := raw_contact.strip()): raise SecContactError(_MISSING_CONTACT_MESSAGE)
    if _contains_control(product) or not (label := product.strip()): raise SecContactError(_PRODUCT_MESSAGE)
    raw_override = os.getenv("SEC_USER_AGENT", None)
    if raw_override is not None and _contains_control(raw_override): raise SecContactError(_CONTROL_MESSAGE)
    value = f"{label} {contact}" if raw_override is None else raw_override.strip()
    if _contains_control(value): raise SecContactError(_CONTROL_MESSAGE)
    if contact not in value: raise SecContactError(_OVERRIDE_MESSAGE)
    if not _transport_admitted(contact) or not _transport_admitted(value): raise SecContactError(_UNADMITTED_MESSAGE)
    return {"User-Agent": value, "From": contact}
def try_call(fn: Callable[[], Any], default: Any = None, exc: Any = Exception) -> Any:
    try: return fn()
    except exc: return default
def try_do(fn: Callable[[], Any], default: Any = None, exc: Any = Exception) -> Any:
    try: return fn()
    except exc: return default() if callable(default) else default
_try, rjson = try_call, (lambda path, enc="utf-8": json.loads(Path(path).read_text(encoding=enc))); compact_json = lambda val, *, allow_nan=False, ensure_ascii=False: json.dumps(val, ensure_ascii=ensure_ascii, separators=(",", ":"), allow_nan=allow_nan); utc_now = lambda *, floor_sec=False: datetime.now(timezone.utc).replace(microsecond=0) if floor_sec else datetime.now(timezone.utc); utc_iso = lambda dt=None: (dt or utc_now()).astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
def parse_utc_iso(raw: Any, *, strict_z: bool = False) -> datetime | None:
    if not isinstance(raw, str) or not (s := raw if strict_z else raw.strip()) or (strict_z and not _UTC_Z_RE.fullmatch(s)): return None
    try: dt = datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) if strict_z else datetime.fromisoformat(s.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError: return None
    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc); return dt if (not strict_z or utc_iso(dt) == s) else None
def parse_utc_flex(raw: Any) -> datetime | None:
    if (dt := parse_utc_iso(raw)) is not None or not isinstance(raw, str) or not raw.strip(): return dt
    with suppress(TypeError, ValueError, IndexError): dt = email.utils.parsedate_to_datetime(raw.strip()); return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)) if dt else None
    return None
def _cache_day(val: str) -> date | None:
    if len(val) == 10 and val[4] == "-" and val[7] == "-" and val.isascii() and val[:4].isdigit() and val[5:7].isdigit() and val[8:10].isdigit():
        with suppress(ValueError): dt = date(int(val[:4]), int(val[5:7]), int(val[8:10])); (len(_DAY_CACHE) >= _MAX_DAY_CACHE and (_DAY_CACHE.clear(), _ORD_CACHE.clear())); _DAY_CACHE[val], _ORD_CACHE[val] = dt, dt.toordinal(); return dt
    (len(_DAY_CACHE) >= _MAX_DAY_CACHE and (_DAY_CACHE.clear(), _ORD_CACHE.clear())); _DAY_CACHE[val] = None; return None
parse_iso_day, _day_ord, canonical_day = (lambda val: None if not isinstance(val, str) else (_cache_day(val) if (dt := _DAY_CACHE.get(val, _MISSING)) is _MISSING else dt)), (lambda val: o if (o := _ORD_CACHE.get(val)) is not None else (dt.toordinal() if (dt := parse_iso_day(val)) is not None else date.fromisoformat(val).toordinal())), (lambda val: parse_iso_day(val) is not None)
def finite_float(val: Any, *, allow_str: bool = False) -> float | None:
    if (tv := type(val)) is float: return val if math.isfinite(val) else None
    if tv is int: return float(val)
    if val is None or isinstance(val, bool) or (not allow_str and not isinstance(val, (int, float))): return None
    try: x = float(val); return x if math.isfinite(x) else None
    except (TypeError, ValueError, OverflowError): return None
pos_float, canon_bytes, sha256_hex = (lambda val, *, allow_str=False: (val if val > 0.0 and math.isfinite(val) else None) if type(val) is float else (float(val) if val > 0 else None) if type(val) is int else (x if (x := finite_float(val, allow_str=allow_str)) is not None and x > 0 else None)), (lambda val, *, ensure_ascii=False, indent=None, newline=False, allow_nan=False: (json.dumps(val, ensure_ascii=ensure_ascii, sort_keys=True, separators=None if indent is not None else (",", ":"), indent=indent, allow_nan=allow_nan) + ("\n" if newline else "")).encode("utf-8")), (lambda raw: hashlib.sha256(raw if isinstance(raw, (bytes, bytearray)) else str(raw).encode("utf-8")).hexdigest())
_WIN_RESERVED_STEMS = frozenset(("CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))))
bar_cache_name = lambda sym: f"_{sym}.json" if str(sym).upper().split(".", 1)[0] in _WIN_RESERVED_STEMS else f"{sym}.json"
bar_cache_sym = lambda name: (stem[1:] if stem.startswith("_") and stem[1:].upper().split(".", 1)[0] in _WIN_RESERVED_STEMS else stem) if (stem := name[:-5] if name.endswith(".json") else "") else ""
def assert_no_reparse(path: Path, *, check_file: bool = True, err: str = "UNSAFE_PATH") -> None:
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    for item in reversed((path.absolute(), *path.absolute().parents)):
        with suppress(FileNotFoundError): meta = item.lstat(); req(not (stat.S_ISLNK(meta.st_mode) or (getattr(meta, "st_file_attributes", 0) & reparse)), err)
    req(not (check_file and path.exists() and not path.is_file()), err)
assert_inside = lambda root, target, *, err="OFFSLOT_PATH_OUTSIDE_ROOT": (r := Path(root).resolve(), t := Path(target).resolve(), req(t == r or r in t.parents, err), t)[3]; _no_dup_pairs = lambda pairs: (out := {}, [((req(k not in out, f"DUPLICATE_KEY:{k}"), out.__setitem__(k, v))) for k, v in pairs], out)[2]; read_bounded_bytes = lambda path, max_bytes, *, check_reparse=False, err="FILE_TOO_LARGE": (assert_no_reparse(path, err=err) if check_reparse else None, req(path.stat().st_size <= max_bytes and len(raw := path.read_bytes()) <= max_bytes, err), raw)[2]; read_json = lambda path, *, max_bytes=None, strict_dup=False, check_reparse=False, err="FILE_TOO_LARGE": json.loads((read_bounded_bytes(path, max_bytes, check_reparse=check_reparse, err=err) if max_bytes is not None else path.read_bytes()).decode("utf-8"), object_pairs_hook=_no_dup_pairs if strict_dup else None); safe_read_json = lambda path, default=None, *, encoding="utf-8": try_call(lambda: json.loads(Path(path).read_text(encoding=encoding)), default, (OSError, ValueError, UnicodeError))
def stat_memo(path: Path, cache: dict[tuple[str, int, int], Any], cap: int, load: Callable[[Path], Any], default: Any = None) -> Any:
    try: st = path.stat(); key = (str(path), st.st_mtime_ns, st.st_size)
    except OSError: return default
    if (hit := cache.get(key)) is not None: return hit
    res = load(path); (len(cache) >= cap and cache.clear()); cache[key] = res; return res
def atomic_write_bytes(path: Path, raw: bytes, *, fsync_dir: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True); tmp: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=str(path.parent), prefix=f".{path.name}.{os.getpid()}.{threading.get_ident()}.", suffix=".tmp", delete=False) as fh: tmp = fh.name; fh.write(raw); fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, path); tmp = None
        if fsync_dir and hasattr(os, "O_RDONLY"):
            with suppress(OSError):
                dfd = os.open(str(path.parent), os.O_RDONLY)
                try: os.fsync(dfd)
                finally: os.close(dfd)
    finally: (try_call(lambda: Path(tmp).unlink(), None, OSError) if tmp is not None else None)
atomic_write_json, atomic_write_gzip_json = (lambda path, val, *, ensure_ascii=False, indent=None, newline=False, allow_nan=False, fsync_dir=True: atomic_write_bytes(path, canon_bytes(val, ensure_ascii=ensure_ascii, indent=indent, newline=newline, allow_nan=allow_nan), fsync_dir=fsync_dir)), (lambda path, val, *, compresslevel=6, mtime=0, ensure_ascii=False, allow_nan=False, fsync_dir=False: atomic_write_bytes(path, gzip.compress(json.dumps(val, separators=(",", ":"), ensure_ascii=ensure_ascii, allow_nan=allow_nan).encode("utf-8"), compresslevel, mtime=mtime), fsync_dir=fsync_dir))
safe_read_gzip_json = lambda path, default=None: try_call(lambda: json.loads(gzip.decompress(Path(path).read_bytes()).decode("utf-8")), default, (OSError, ValueError, EOFError, UnicodeError, zlib.error))
safe_parse_xml = lambda raw, *, err="XML_DTD_REFUSED", exc_cls=ValueError: (text := raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw), req(not _DTD_RE.search(re.sub(r"<!--.*?-->|<\?.*?\?>|<!\[CDATA\[.*?\]\]>", "", text, flags=re.S)), err, exc_cls), ET.fromstring(text))[2]
check_https_url = lambda url, *, allowed_hosts=None, allow_query=True, err="URL_REFUSED", exc_cls=ValueError: (parts := urlsplit(str(url or "").strip()), host := (parts.hostname or "").lower(), hosts := ({h.lower() for h in allowed_hosts} if allowed_hosts is not None else None), req(not (parts.scheme != "https" or not host or parts.username is not None or parts.password is not None or parts.port is not None or (hosts is not None and host not in hosts) or (not allow_query and parts.query)), err, exc_cls), parts)[4]
NoRedirectHandler = type("NoRedirectHandler", (urllib.request.HTTPRedirectHandler,), {"redirect_request": lambda *a, **k: None})
def read_bounded_stream(resp: Any, max_bytes: int, *, err: str = "PAYLOAD_TOO_LARGE", exc_cls: type[Exception] = ValueError) -> bytes:
    try: raw = resp.read(max_bytes + 1)
    except TypeError: raw = resp.read()
    req(len(raw) <= max_bytes, err, exc_cls); return raw
def make_https_getter(*, allowed_hosts: Iterable[str] | None = None, headers: Mapping[str, str] | None = None, timeout: float = 30.0, max_bytes: int = 12_000_000, allow_redirects: bool = False, allow_query: bool = True, no_proxy: bool = True, use_certifi: bool = False, err: str = "URL_REFUSED", exc_cls: type[Exception] = RuntimeError) -> Callable[..., bytes]:
    hosts, cafile = ({h.lower() for h in allowed_hosts} if allowed_hosts is not None else None), None
    class _Guard(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, r, fp, code, msg, hdrs, newurl): req(allow_redirects, f"{err}:REDIRECT_{code}", exc_cls); check_https_url(newurl, allowed_hosts=hosts, allow_query=allow_query, err=err, exc_cls=exc_cls); return super().redirect_request(r, fp, code, msg, hdrs, newurl)
    if use_certifi:
        with suppress(ImportError): import certifi; cafile = certifi.where()
    opener, base_hdrs = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=cafile)), _Guard(), *([urllib.request.ProxyHandler({})] if no_proxy else [])), dict(headers or {})
    def _fetch(url: str, *, extra_headers: Mapping[str, str] | None = None, data: bytes | None = None) -> bytes:
        check_https_url(url, allowed_hosts=hosts, allow_query=allow_query, err=err, exc_cls=exc_cls)
        with opener.open(urllib.request.Request(url, data=data, headers={**base_hdrs, **(extra_headers or {})}), timeout=timeout) as resp: return read_bounded_stream(resp, max_bytes, err="PAYLOAD_TOO_LARGE", exc_cls=exc_cls)
    return _fetch
def https_fetch_retry(fetcher: Callable[[str], Any], url: str, *, pauses: tuple[float, ...] = (1.0, 2.0, 4.0), retry_codes: tuple[int, ...] = (429, 500, 502, 503, 504), retry_exc: Any = (OSError, TimeoutError, urllib.error.URLError), sleep_fn: Callable[[float], None] = time.sleep) -> Any:
    for att in range(len(pauses) + 1):
        try: return fetcher(url)
        except urllib.error.HTTPError as err:
            if err.code not in retry_codes or att >= len(pauses): raise
        except retry_exc:
            if att >= len(pauses): raise
        sleep_fn(pauses[att])
class _NasdaqBody:
    def __init__(self, data: bytes) -> None: self._data = data
    __enter__, __exit__ = (lambda self: self), (lambda self, *exc: False)
    def read(self, size: int = -1) -> bytes: data, self._data = self._data, b""; return data
def open_nasdaq(request: urllib.request.Request, timeout: float | None = None, max_bytes: int = NASDAQ_MAX_BYTES) -> _NasdaqBody:
    from curl_cffi import requests as curl_requests; resp = curl_requests.get(request.full_url, impersonate="chrome", timeout=timeout, allow_redirects=False, stream=True, headers=dict(request.header_items()))
    try:
        if resp.status_code >= 300: raise urllib.error.HTTPError(request.full_url, resp.status_code, "HTTP error", None, None)
        body = bytearray()
        for chunk in resp.iter_content(chunk_size=65536): body += chunk; req(len(body) <= max_bytes, "PUBLIC_RESPONSE_SIZE_LIMIT")
        return _NasdaqBody(bytes(body))
    finally: resp.close()
opener_for, LSE_API, LSE_COMPONENT = (lambda url: open_nasdaq if urllib.parse.urlsplit(url).hostname == "api.nasdaq.com" else urllib.request.urlopen), "https://api.londonstockexchange.com/api/v1/components/refresh", "block_content:9524a5dd-7053-4f7a-ac75-71d12db796b4"
def lse_post(url: str, user_agent: str, *, timeout: float = 120.0) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(LSE_API, data=json.dumps({"path": "live-markets/market-data-dashboard/price-explorer", "parameters": "", "components": [{"componentId": LSE_COMPONENT, "parameters": f"markets={url.split('#markets=', 1)[1]}&categories=EQUITY&page=0&size=3000"}]}).encode("utf-8"), method="POST", headers={"User-Agent": user_agent, "Content-Type": "application/json", "Accept": "application/json"}), timeout=timeout) as r: return r.read()
def lse_rows(raw: bytes) -> list[dict[str, Any]]: rows = next((list(it["value"]["content"]) for comp in json.loads(raw.decode("utf-8")) for it in comp.get("content") or [] if it.get("name") == "priceexplorersearch"), None); req(rows is not None, "LSE_PRICE_EXPLORER_MISSING"); return rows
class PaceLimiter:
    def __init__(self, *, max_rps: float | None = None, min_interval: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep) -> None: self.min_interval, self._clock, self._sleep, self._lock, self._next = float(min_interval if min_interval is not None else 1.0 / max(0.1, 4.0 if max_rps is None else float(max_rps))), clock_fn, sleep_fn, threading.Lock(), 0.0
    def wait(self) -> float:
        with self._lock:
            now = self._clock(); delay = max(0.0, self._next - now)
            if delay > 0: self._sleep(delay); now = self._clock()
            self._next = max(self._next, now) + self.min_interval; return delay
    acquire = wait
def iter_sec_tickers(doc: Any) -> list[tuple[int, str, str, str]]:
    if isinstance(doc, dict) and isinstance(doc.get("fields"), list) and isinstance(doc.get("data"), list): idx = {name: i for i, name in enumerate(doc["fields"]) if isinstance(name, str)}; col = lambda row, k: row[idx[k]] if k in idx and idx[k] < len(row) else ""; return [(int(c), s, str(col(row, "name") or col(row, "title") or "").strip(), str(col(row, "exchange") or "").strip()) for row in doc["data"] if isinstance(row, (list, tuple)) and (s := str(col(row, "ticker") or "").strip().upper()) and str((c := col(row, "cik")) or "").isdigit()]
    return [(int(c), s, str(row.get("title") or row.get("name") or "").strip(), str(row.get("exchange") or "").strip()) for row in doc.values() if isinstance(row, dict) and (s := str(row.get("ticker") or "").strip().upper()) and str((c := row.get("cik_str", row.get("cik"))) or "").isdigit()] if isinstance(doc, dict) else []
fact_revision_key, fact_operand = (lambda row: (str(row.get("filed") or ""), json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True))), (lambda row, unit: {k: row[k] for k in ("start", "end", "filed", "val")} | {"unit": unit}); valid_filed_fact = lambda row: isinstance(row, dict) and isinstance(end_s := row.get("end"), str) and isinstance(filed_s := row.get("filed"), str) and filed_s >= end_s and parse_iso_day(end_s) is not None and parse_iso_day(filed_s) is not None and finite_float(row.get("val")) is not None
def _sort_by_rev(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(rows) <= 1: return rows
    rows.sort(key=lambda r: str(r.get("filed") or "")); i, n = 0, len(rows)
    while i < n - 1:
        if (rows[i + 1].get("filed") or "") == (f_i := rows[i].get("filed") or ""):
            j = i + 2
            while j < n and (rows[j].get("filed") or "") == f_i: j += 1
            rows[i:j], i = sorted(rows[i:j], key=fact_revision_key), j
        else: i += 1
    return rows
def latest_facts(rows: Iterable[dict[str, Any]], *, duration: bool, conflicted_ends: set[str] | None = None, sort_output: bool = True) -> list[dict[str, Any]]:
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}; dcache, cday, ff, miss = _DAY_CACHE, _cache_day, finite_float, _MISSING
    for row in rows:
        if not isinstance(row, dict) or not (isinstance(end_s := row.get("end"), str) and isinstance(filed_s := row.get("filed"), str) and filed_s >= end_s): continue
        if (cday(end_s) if (de := dcache.get(end_s, miss)) is miss else de) is None or (cday(filed_s) if (df := dcache.get(filed_s, miss)) is miss else df) is None or ff(row.get("val")) is None or (duration and (not isinstance(start_s := row.get("start"), str) or (cday(start_s) if (ds := dcache.get(start_s, miss)) is miss else ds) is None)): continue
        groups.setdefault((start_s, end_s) if duration else (end_s,), []).append(row)
    result: list[dict[str, Any]] = []
    for group in groups.values():
        if len(group) == 1: result.append(group[0]); continue
        filed = max(r["filed"] for r in group); latest = [r for r in group if r["filed"] == filed]; v0 = latest[0]["val"]
        if any(r["val"] != v0 for r in latest[1:]): (conflicted_ends.add(latest[0]["end"]) if conflicted_ends is not None else None)
        else: result.append(latest[0] if len(latest) == 1 else max(latest, key=fact_revision_key))
    return _sort_by_rev(result) if sort_output else result
near_period = lambda series, end, days, tol=20: None if not series else (lambda best: series[best[1]] if best else None)(min(((diff, k) for k in series if (diff := abs(_day_ord(k) - (_day_ord(end) - days))) <= tol), default=None, key=lambda x: x[0]))
def scan_unit_quarter_buckets(rows: Iterable[dict[str, Any]], unit: str):
    series, six_m, nine_m, annual, conflicted, ord_of = {}, {}, {}, [], set(), _day_ord
    for row in latest_facts(rows, duration=True, conflicted_ends=conflicted, sort_output=False):
        end_s, start_s = row["end"], row["start"]; days = ord_of(end_s) - ord_of(start_s)
        if 80 <= days <= 105 and ((prev := series.get(end_s)) is None or (row["filed"], fact_revision_key(row)) > (prev["filed"], fact_revision_key(prev))): series[end_s] = {**row, "unit": unit}
        elif 170 <= days <= 195: six_m[(start_s, end_s)] = row
        elif 260 <= days <= 285: nine_m[(start_s, end_s)] = row
        elif 350 <= days <= 385: annual.append(row)
    return series, six_m, nine_m, annual, conflicted
derive_q4_candidates = lambda series, annual, nine_month, conflicted_ends, unit: {year["end"]: row for o in (_day_ord,) for year in _sort_by_rev(list(annual)) if (cands := [r for r in nine_month.values() if r["end"] not in conflicted_ends and abs(o(r["start"]) - o(year["start"])) <= 5 and 81 <= o(year["end"]) - o(r["end"]) <= 105]) and year["end"] not in conflicted_ends and (year["end"] not in series or series[year["end"]].get("derived") == "annual_minus_9m") and valid_filed_fact(row := {**year, "val": year["val"] - (ytd := cands[0] if len(cands) == 1 else max(cands, key=lambda r: (r["start"] == year["start"], fact_revision_key(r))))["val"], "unit": unit, "derived": "annual_minus_9m", "start": date.fromordinal(o(ytd["end"]) + 1).isoformat(), "filed": max(year["filed"], ytd["filed"]), "operands": [fact_operand(year, unit), fact_operand(ytd, unit)]})}
derive_q1_candidates = lambda series, six_month, conflicted_ends, unit: {q1_end: row for o in (_day_ord,) for ytd6 in _sort_by_rev(list(six_month.values())) if ytd6["end"] not in conflicted_ends and (q2 := series.get(ytd6["end"])) and not q2.get("derived") and 80 <= o(q2["end"]) - o(q2["start"]) <= 105 and 80 <= (q1_end_ord := o(q2["start"]) - 1) - o(ytd6["start"]) <= 105 and (q1_end := date.fromordinal(q1_end_ord).isoformat()) not in conflicted_ends and (q1_end not in series or series[q1_end].get("derived") == "6m_minus_q2") and valid_filed_fact(row := {**ytd6, "start": ytd6["start"], "end": q1_end, "filed": max(ytd6["filed"], q2["filed"]), "val": ytd6["val"] - q2["val"], "unit": unit, "derived": "6m_minus_q2", "operands": [fact_operand(ytd6, unit), fact_operand(q2, unit)]})}
derive_q2_q3_candidates = lambda series, six_month, nine_month, conflicted_ends, unit: {ytd["end"]: row for o in (_day_ord,) for kind, ytd, shorts in ((k, y, sh) for k, longs, sh in (("6m_minus_q1", six_month, list(series.values())), ("9m_minus_6m", nine_month, list(six_month.values()))) for y in _sort_by_rev(list(longs.values()))) if (e := ytd["end"]) not in conflicted_ends and (e not in series or series[e].get("derived")) and (cands := [r for r in shorts if not r.get("derived") and r["end"] not in conflicted_ends and abs(o(r["start"]) - o(ytd["start"])) <= 5 and 81 <= o(e) - o(r["end"]) <= 105]) and valid_filed_fact(row := {**ytd, "start": date.fromordinal(o((b := max(cands, key=lambda r: (r["start"] == ytd["start"], fact_revision_key(r))))["end"]) + 1).isoformat(), "val": ytd["val"] - b["val"], "unit": unit, "derived": kind, "filed": max(ytd["filed"], b["filed"]), "operands": [fact_operand(ytd, unit), fact_operand(b, unit)]})}
ttm_sum = lambda series, upto=None, max_lag_days=None: sum(float(series[k]["val"]) for k in keys) if len(keys := sorted(e for e in series if upto is None or e <= upto)[-4:]) == 4 and (max_lag_days is None or upto is None or _day_ord(upto) - _day_ord(keys[-1]) <= max_lag_days) and all(65 <= _day_ord(b) - _day_ord(a) <= 125 for a, b in zip(keys, keys[1:])) else None
yoy_ratio = lambda cur, prior: (c / p - 1.0) if (c := finite_float(cur)) is not None and (p := finite_float(prior)) is not None and p > 0 else None
gross_margin_from = lambda rev, gross, cost=None: (gp / r) if (r := finite_float(rev)) is not None and r > 0 and (gp := g if (g := finite_float(gross)) is not None else ((r - c) if (c := finite_float(cost)) is not None else None)) is not None else None
REVENUE_TAGS, GROSS_TAGS, COST_TAGS, RPO_TAGS, SHARES_TAGS, DILUTED_SHARES_TAG = [("us-gaap", "Revenues"), ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"), ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"), ("us-gaap", "SalesRevenueNet"), ("ifrs-full", "Revenue"), ("ifrs-full", "RevenueFromContractsWithCustomers"), *(("us-gaap", t) for t in ("SalesRevenueGoodsNet", "ElectricUtilityRevenue", "RegulatedAndUnregulatedOperatingRevenue", "RealEstateRevenueNet", "OperatingLeaseLeaseIncome", "RevenuesNetOfInterestExpense")), ("ifrs-full", "RevenueFromSaleOfGoods")], [("us-gaap", "GrossProfit"), ("ifrs-full", "GrossProfit")], [("us-gaap", "CostOfRevenue"), ("us-gaap", "CostOfGoodsAndServicesSold"), ("ifrs-full", "CostOfSales")], [("us-gaap", "RevenueRemainingPerformanceObligation")], [("dei", "EntityCommonStockSharesOutstanding")], ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding")
ACQUIREE_TAG, ACQ_SPEND_TAGS = ("us-gaap", "BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual"), (("us-gaap", "PaymentsToAcquireBusinessesNetOfCashAcquired"), ("us-gaap", "BusinessCombinationConsiderationTransferred1"))
NI_TAGS, OI_TAGS, CFO_TAGS, CAPEX_TAGS = [("us-gaap", "NetIncomeLoss"), ("ifrs-full", "ProfitLoss")], [("us-gaap", "OperatingIncomeLoss"), ("ifrs-full", "ProfitLossFromOperatingActivities")], [("us-gaap", "NetCashProvidedByUsedInOperatingActivities"), ("ifrs-full", "CashFlowsFromUsedInOperatingActivities")], [("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"), ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities")]
CASH_TAGS, AR_TAGS, INV_TAGS = [("us-gaap", "CashAndCashEquivalentsAtCarryingValue"), ("us-gaap", "CashCashEquivalentsAndShortTermInvestments"), ("ifrs-full", "CashAndCashEquivalents")], [("us-gaap", "AccountsReceivableNetCurrent"), ("ifrs-full", "TradeAndOtherCurrentReceivables")], [("us-gaap", "InventoryNet"), ("ifrs-full", "Inventories")]
IE_TAGS, STD_TAGS, LTD_TAGS, LTD_TOTAL_TAGS = [("us-gaap", "InterestExpense"), ("us-gaap", "InterestExpenseNonoperating"), ("us-gaap", "InterestExpenseDebt"), ("ifrs-full", "InterestExpense"), ("ifrs-full", "FinanceCosts")], [("us-gaap", "DebtCurrent"), ("us-gaap", "LongTermDebtCurrent"), ("us-gaap", "ShortTermBorrowings"), ("ifrs-full", "CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings"), ("ifrs-full", "ShorttermBorrowings")], [("us-gaap", "LongTermDebtNoncurrent"), ("ifrs-full", "LongtermBorrowings"), *(("us-gaap", t) for t in ("ConvertibleDebtNoncurrent", "ConvertibleNotesPayable", "ConvertibleDebt", "SeniorNotes", "NotesPayable"))], [("us-gaap", "LongTermDebt")]
# LongTermDebt (total) carries the current portion STD_TAGS already holds: used only without a noncurrent tag, net of any current debt
ltd_resolve = lambda noncurrent, total, std: noncurrent if noncurrent is not None else None if total is None else max(0.0, total - (std or 0.0))
STI_TAGS, RCF_TAGS, GW_TAGS, TA_TAGS = [("us-gaap", "ShortTermInvestments"), ("us-gaap", "MarketableSecuritiesCurrent"), ("us-gaap", "AvailableForSaleSecuritiesDebtSecuritiesCurrent")], [("us-gaap", "LineOfCreditFacilityRemainingBorrowingCapacity")], [("us-gaap", "Goodwill"), ("ifrs-full", "Goodwill")], [("us-gaap", "Assets"), ("ifrs-full", "Assets")]
SBC_TAGS, AMORT_TAGS = [("us-gaap", "ShareBasedCompensation"), ("us-gaap", "AllocatedShareBasedCompensationExpense"), ("ifrs-full", "AdjustmentsForSharebasedPayments")], [("us-gaap", "AmortizationOfIntangibleAssets"), ("us-gaap", "AdjustmentForAmortization"), ("us-gaap", "AmortizationOfAcquiredIntangibleAssets"), ("ifrs-full", "AmortisationIntangibleAssets")]
DA_TAGS = [("us-gaap", "DepreciationDepletionAndAmortization"), ("us-gaap", "DepreciationAndAmortization"), ("us-gaap", "DepreciationAmortizationAndAccretionNet"), ("ifrs-full", "DepreciationAndAmortisationExpense"), *AMORT_TAGS]
DR_TAGS, EQ_TAGS, INTANG_TAGS = [("us-gaap", "ContractWithCustomerLiability"), ("us-gaap", "ContractWithCustomerLiabilityCurrent"), ("us-gaap", "DeferredRevenue"), ("us-gaap", "DeferredRevenueCurrent"), ("ifrs-full", "ContractLiabilities")], [("us-gaap", "StockholdersEquity"), ("ifrs-full", "EquityAttributableToOwnersOfParent"), ("ifrs-full", "Equity")], [("us-gaap", "IntangibleAssetsNetExcludingGoodwill"), ("us-gaap", "FiniteLivedIntangibleAssetsNet"), ("ifrs-full", "IntangibleAssetsOtherThanGoodwill")]
QUALITY_TAGS = tuple(REVENUE_TAGS + GROSS_TAGS + NI_TAGS + [ACQUIREE_TAG, *ACQ_SPEND_TAGS] + OI_TAGS + CFO_TAGS + CAPEX_TAGS + CASH_TAGS + AR_TAGS + INV_TAGS + IE_TAGS + STD_TAGS + LTD_TAGS + LTD_TOTAL_TAGS + STI_TAGS + RCF_TAGS + GW_TAGS + TA_TAGS + SBC_TAGS + DA_TAGS + DR_TAGS + EQ_TAGS + INTANG_TAGS)
PIT_CONCEPTS = frozenset([("us-gaap", t) for t in "Revenues RevenueFromContractWithCustomerExcludingAssessedTax RevenueFromContractWithCustomerIncludingAssessedTax SalesRevenueNet SalesRevenueGoodsNet GrossProfit CostOfRevenue CostOfGoodsAndServicesSold ResearchAndDevelopmentExpense ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost RevenueRemainingPerformanceObligation WeightedAverageNumberOfDilutedSharesOutstanding BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual PaymentsToAcquireBusinessesNetOfCashAcquired BusinessCombinationConsiderationTransferred1 ContractWithCustomerLiability ContractWithCustomerLiabilityCurrent ContractWithCustomerLiabilityNoncurrent DeferredRevenue DeferredRevenueCurrent DeferredRevenueNoncurrent CustomerDepositsCurrent CustomerDepositsNoncurrent InventoryNet AccountsReceivableNetCurrent Liabilities Assets StockholdersEquity StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest NetIncomeLoss ProfitLoss NetCashProvidedByUsedInOperatingActivities PaymentsToAcquirePropertyPlantAndEquipment PaymentsToAcquireProductiveAssets PaymentsForCapitalImprovements PaymentsToAcquireOtherPropertyPlantAndEquipment OperatingIncomeLoss DepreciationDepletionAndAmortization DepreciationAndAmortization DepreciationAmortizationAndAccretionNet IncomeTaxExpenseBenefit IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest CashAndCashEquivalentsAtCarryingValue CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents ShortTermInvestments MarketableSecuritiesCurrent CashCashEquivalentsAndShortTermInvestments Goodwill ShareBasedCompensation AllocatedShareBasedCompensationExpense InterestExpense InterestExpenseNonoperating InterestExpenseDebt LineOfCreditFacilityRemainingBorrowingCapacity LongTermDebt LongTermDebtNoncurrent LongTermDebtCurrent DebtCurrent ShortTermBorrowings ConvertibleNotesPayable ConvertibleDebt ConvertibleDebtNoncurrent SeniorNotes NotesPayable AvailableForSaleSecuritiesDebtSecuritiesCurrent AmortizationOfIntangibleAssets AdjustmentForAmortization AmortizationOfAcquiredIntangibleAssets IntangibleAssetsNetExcludingGoodwill FiniteLivedIntangibleAssetsNet ElectricUtilityRevenue RegulatedAndUnregulatedOperatingRevenue RealEstateRevenueNet OperatingLeaseLeaseIncome RevenuesNetOfInterestExpense".split()] + [("dei", "EntityCommonStockSharesOutstanding"), ("dei", "EntityPublicFloat")] + [("ifrs-full", t) for t in "Revenue RevenueFromContractsWithCustomers GrossProfit CostOfSales Assets Liabilities Equity EquityAttributableToOwnersOfParent ProfitLoss ProfitLossBeforeTax ProfitLossAttributableToOwnersOfParent ProfitLossFromOperatingActivities CashFlowsFromUsedInOperatingActivities CashFlowsFromUsedInOperatingActivitiesContinuingOperations PurchaseOfPropertyPlantAndEquipment PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities IssuedCapital WeightedAverageShares DepreciationAndAmortisationExpense CashAndCashEquivalents Borrowings NoncurrentPortionOfNoncurrentBondsIssued NoncurrentPortionOfNoncurrentLoansReceived NoncurrentPortionOfNoncurrentNotesAndDebenturesIssued IncomeTaxExpenseContinuingOperations ContractLiabilities CurrentTradeReceivables TradeAndOtherCurrentReceivables Inventories CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings ShorttermBorrowings LongtermBorrowings FinanceCosts InterestExpense Goodwill ExpenseFromSharebasedPaymentTransactionsWithEmployees AdjustmentsForSharebasedPayments AmortisationIntangibleAssets IntangibleAssetsOtherThanGoodwill RevenueFromSaleOfGoods".split()])
SCHEMA, METHOD, GROWTH_FLOOR, GROWTH_CAP, YOY_FAULT, MAX_ANCHOR_DAYS, QUARTERS, QUARTER_GAP_DAYS, Q4_NEIGHBOUR_BOUNDS = "revenue-trend-v1", "TREND_YOY_V1", -0.5, 1.0, 3.0, 200, 4, (76, 106), (0.5, 2.0)
CURRENCY, SHA256_RE, BASIS_KEYS, FACT_KEYS, _num = re.compile(r"^[A-Z]{3}$"), re.compile(r"^[0-9a-f]{64}$"), frozenset(("quarter_end", "yoy", "yoy_prev", "revenue_quarters", "operands", "source_sha256")), frozenset(("start", "end", "filed", "val", "unit")), finite_float
_day = lambda value: d if (d := parse_iso_day(value)) is not None and 1990 <= d.year <= 2100 else None
window_end = lambda anchor, months: (lambda s: (lambda idx: date(s.year + idx // 12, idx % 12 + 1, min(s.day, calendar.monthrange(s.year + idx // 12, idx % 12 + 1)[1])) - timedelta(days=1))(s.month - 1 + months))(anchor + timedelta(days=1))
def quarters_of(series: Mapping[Any, Any], latest_end: Any) -> list[dict[str, Any]] | None:
    iso_s = lambda v: v if isinstance(v, str) else getattr(v, "isoformat", lambda: None)(); values = {t[:10]: amt for k, v in series.items() if isinstance(t := iso_s(k), str) and _day(t[:10]) is not None and (amt := _num(v)) is not None}; latest = t[:10] if isinstance(t := iso_s(latest_end), str) else None
    if _day(latest) is None or latest not in values: return None
    ends = sorted(e for e in values if e <= latest)[-QUARTERS:]; return None if len(ends) != QUARTERS or ends[-1] != latest or any((not QUARTER_GAP_DAYS[0] <= (_day(b) - _day(a)).days <= QUARTER_GAP_DAYS[1] for a, b in zip(ends, ends[1:]))) else [{'end': e, 'revenue': values[e]} for e in ends]
_middle, _parse_quarters = (lambda values: (lambda s, n: s[(n - 1) // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2)(sorted(values), len(values))), (lambda raw, anchor, *, exact_keys: None if not isinstance(raw, list) or len(raw) != QUARTERS or any(not isinstance(row, Mapping) or (exact_keys and set(row.keys()) != {"end", "revenue"}) or _day(row.get("end")) is None or (rev := _num(row.get("revenue"))) is None or rev <= 0 for row in raw) else (quarters := [{"end": row["end"], "revenue": _num(row["revenue"])} for row in raw], ends := [_day(q["end"]) for q in quarters], quarters if ends[-1] == anchor and all(QUARTER_GAP_DAYS[0] <= (b - a).days <= QUARTER_GAP_DAYS[1] for a, b in zip(ends, ends[1:])) else None)[2])
def validate_basis(basis: Any, report_day: date | None = None) -> dict[str, Any] | None:
    if not isinstance(basis, Mapping) or set(basis.keys()) != BASIS_KEYS or (anchor := _day(anchor_text := basis.get("quarter_end"))) is None or not isinstance(sha256 := basis.get("source_sha256"), str) or not SHA256_RE.fullmatch(sha256): return None
    yoy_raw, prev_raw = basis.get("yoy"), basis.get("yoy_prev"); yoy, yoy_prev = (None if yoy_raw is None else _num(yoy_raw)), (None if prev_raw is None else _num(prev_raw))
    if (yoy_raw is not None and yoy is None) or (prev_raw is not None and yoy_prev is None) or (quarters := _parse_quarters(basis.get("revenue_quarters"), anchor, exact_keys=True)) is None or not isinstance(raw_ops := basis.get("operands"), list) or len(raw_ops) != QUARTERS: return None
    currency, operands = None, []
    for idx, (q, op_rows) in enumerate(zip(quarters, raw_ops)):
        if not isinstance(op_rows, list) or not 1 <= len(op_rows) <= 2: return None
        clean = []
        for f in op_rows:
            if not isinstance(f, Mapping) or set(f.keys()) != FACT_KEYS: return None
            fs, fe, ff, fv, fu = _day(f.get("start")), _day(f.get("end")), _day(f.get("filed")), _num(f.get("val")), f.get("unit")
            if None in (fs, fe, ff, fv) or fs > fe or ff < fe or (report_day is not None and ff > report_day) or not isinstance(fu, str) or not CURRENCY.fullmatch(fu) or (currency is not None and fu != currency): return None
            currency = fu; clean.append({"start": f["start"], "end": f["end"], "filed": f["filed"], "val": fv, "unit": fu})
        if len(clean) == 1:
            if clean[0]["end"] != q["end"] or not 80 <= (_day(clean[0]["end"]) - _day(clean[0]["start"])).days <= 105 or not math.isclose(clean[0]["val"], q["revenue"], rel_tol=1e-9, abs_tol=1e-6): return None
        else:
            op0, op1 = clean; s0, s1 = (_day(op0["end"]) - _day(op0["start"])).days, (_day(op1["end"]) - _day(op1["start"])).days; ytd = op0["start"] == op1["start"] and op0["end"] == q["end"] and 81 <= (_day(op0["end"]) - _day(op1["end"])).days <= 105; is_q4, is_q23 = ytd and 350 <= s0 <= 385 and 260 <= s1 <= 285, ytd and ((170 <= s0 <= 195 and 80 <= s1 <= 105) or (260 <= s0 <= 285 and 170 <= s1 <= 195)); q1_end = (_day(op1["start"]) - timedelta(days=1)).isoformat() if op1["start"] > op0["start"] else None; is_q1 = q1_end == q["end"] and op0["end"] == op1["end"] and 170 <= s0 <= 195 and 80 <= s1 <= 105 and 80 <= (_day(q1_end) - _day(op0["start"])).days <= 105; computed = op0["val"] - op1["val"]
            if not (is_q4 or is_q1 or is_q23) or not math.isfinite(computed) or computed <= 0 or not math.isclose(computed, q["revenue"], rel_tol=1e-9, abs_tol=1e-6) or ((idx > 0 or is_q1 or is_q23) and (nbs := ([quarters[idx - 1]["revenue"]] if idx > 0 else []) + ([quarters[idx + 1]["revenue"]] if idx + 1 < QUARTERS else [])) and all(not Q4_NEIGHBOUR_BOUNDS[0] * nb <= computed <= Q4_NEIGHBOUR_BOUNDS[1] * nb for nb in nbs)): return None
        operands.append(clean)
    return {"quarter_end": anchor_text, "yoy": yoy, "yoy_prev": yoy_prev, "revenue_quarters": quarters, "operands": operands, "source_sha256": sha256} if currency else None
basis_currency = lambda basis: u if isinstance(ops := (basis.get("operands") if isinstance(basis, Mapping) else None), list) and ops and isinstance(ops[0], list) and ops[0] and isinstance(ops[0][0], Mapping) and isinstance((u := ops[0][0].get("unit")), str) and CURRENCY.fullmatch(u) else None
def build(fund: Mapping[str, Any] | None, report_day: date, basis: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    if not isinstance(fund, Mapping): return None
    raw_basis = basis if basis is not None else fund.get("revenue_trend_basis")
    if raw_basis is not None:
        if (clean := validate_basis(raw_basis, report_day)) is None: return None
        raw, currency, anchor_text, rate_inputs = clean["revenue_quarters"], basis_currency(clean), clean["quarter_end"], (("latest", clean["yoy"]), ("previous", clean["yoy_prev"]))
    else: raw, currency, anchor_text, rate_inputs = fund.get("revenue_quarters"), fund.get("revenue_unit"), fund.get("quarter_end"), (("latest", fund.get("revenue_yoy")), ("previous", fund.get("revenue_yoy_prev")))
    if (anchor := _day(anchor_text)) is None or not isinstance(currency, str) or not CURRENCY.fullmatch(currency) or (quarters := _parse_quarters(raw, anchor, exact_keys=False)) is None or not 0 <= (report_day - anchor).days <= MAX_ANCHOR_DAYS: return None
    source, source_url = fund.get("source"), fund.get("source_url")
    if not isinstance(source, str) or not source or len(source) > 80 or not isinstance(source_url, str) or not source_url.startswith("https://") or len(source_url) > 400: return None
    rates, growth_raw, growth, capped, tier_b_reason, tier = [{"label": lbl, "value": r} for lbl, raw_r in rate_inputs if (r := _num(raw_r)) is not None], None, None, None, None, "B"
    if not rates: tier_b_reason = "NO_ALIGNED_YOY"
    elif abs(growth_raw := _middle([r["value"] for r in rates])) > YOY_FAULT: tier_b_reason = "YOY_OUT_OF_RANGE"
    else: tier, growth = "A", min(GROWTH_CAP, max(GROWTH_FLOOR, growth_raw)); capped = "UPPER" if growth_raw > GROWTH_CAP else "LOWER" if growth_raw < GROWTH_FLOOR else None
    revs = [q["revenue"] for q in quarters]; fwd = [r * (1 + growth) if tier == "A" else revs[3] for r in revs]; base, a6, a12 = sum(revs), fwd[0] + fwd[1], sum(fwd); ttm6 = revs[2] + revs[3] + a6
    if not all(math.isfinite(v) and v > 0 for v in (*fwd, base, a6, a12, ttm6)): return None
    start = anchor + timedelta(days=1); return {"schema": SCHEMA, "method": METHOD, "currency": currency, "anchor": anchor_text, "tier": tier, "quarters": quarters, "rates": rates, "growth_raw": growth_raw, "growth": growth, "capped": capped, "tier_b_reason": tier_b_reason, "baseline": base, "m6": {"start": start.isoformat(), "end": window_end(anchor, 6).isoformat(), "amount": a6, "change": ttm6 / base - 1}, "m12": {"start": start.isoformat(), "end": window_end(anchor, 12).isoformat(), "amount": a12, "change": a12 / base - 1}, "source": source, "source_url": source_url}
# --- merged from active_pool.py
POOL_REL, LAYERS_REL = Path("data") / "cache" / "active_pool.json", Path("config") / "bottleneck-layers-v3.json"
def _rj(path: Path, default: Any = None) -> Any:
    try: return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError): return default
load = lambda root: doc if isinstance(doc := _rj(Path(root) / POOL_REL), dict) and isinstance(doc.get("members"), list) and doc["members"] else None
_static = lambda root, layers_path=None: _rj(layers_path or Path(root) / LAYERS_REL, {"layers": []})
symbols = lambda root, layers_path=None: list(dict.fromkeys(str(c["symbol"]).strip().upper() for lay in _static(root, layers_path).get("layers", []) for c in lay.get("capturers", []))) if (pool := load(root)) is None else [str(m["symbol"]).upper() for m in sorted(pool["members"], key=lambda m: m["rank"])]
layers_doc = lambda root, layers_path=None: apply_pool(root, _static(root, layers_path))
def apply_pool(root: Path, static: dict[str, Any]) -> dict[str, Any]:
    if (pool := load(root)) is None: return static
    where, layers, ordered_rows = {str(c["symbol"]).upper(): (lay, c) for lay in static.get("layers", []) for c in lay.get("capturers", [])}, {}, sorted(pool["members"], key=lambda m: m["rank"]); seen_syms = {str(m["symbol"]).upper() for m in ordered_rows}
    for res in pool.get("sec_core_reserve") or ():
        if (sym_r := str(res.get("symbol") or "").upper()) and sym_r not in seen_syms and len(ordered_rows) < 60: ordered_rows.append(res); seen_syms.add(sym_r)
    for member in ordered_rows:
        sym = str(member["symbol"]).upper()
        if sym in where: lay, cap = where[sym]; lid = lay["id"]; layers.setdefault(lid, {**{k: v for k, v in lay.items() if k != "capturers"}, "name_zh": member.get("industry") or lay.get("name_zh") or "其他細分產業", "chain_rank": 1, "capturers": []})["capturers"].append(cap)
        else: lid = f"sic-{member.get('sic') or 'other'}"; layers.setdefault(lid, {"id": lid, "name_zh": member.get("industry") or "其他細分產業", "chain": "pool", "chain_rank": 1, "leopold_constraint": "", "leopold_constraint_zh": "", "filing_terms": [], "capturers": []})["capturers"].append({"symbol": sym, "role": "dynamic pool member", "role_zh": "動態觀察池成員", "source_url": None, "source_date": None})
    return {**{k: v for k, v in static.items() if k != "layers"}, "layers": list(layers.values())}
def evicted(root: Path, today: date) -> dict[str, dict[str, Any]]:
    pool = load(root); keep, out = int((pool or {}).get("evicted_keep_days") or 14), {}
    for row in (pool or {}).get("evicted", []):
        try:
            if today - date.fromisoformat(row["evicted_on"]) <= timedelta(days=keep): out[str(row["symbol"]).upper()] = row
        except (KeyError, ValueError, TypeError): continue
    return out
tw_symbols = lambda root: [] if (pool := load(root)) is None else list(dict.fromkeys(s for s in [str(m["symbol"]).upper() for m in pool["members"]] + [str(s).upper() for s in pool.get("waiting_tw", [])] if s.endswith((".TW", ".TWO"))))
global_symbols = lambda root: [s for s in symbols(root) if "." in s] if (pool := load(root)) is None else list(dict.fromkeys(s for s in [str(m["symbol"]).upper() for m in sorted(pool["members"], key=lambda m: m["rank"])] + [str(r.get("symbol")).upper() for r in pool.get("discovery_radar") or () if isinstance(r, dict)] + [str(s).upper() for s in pool.get("waiting_global", [])] + [str(s).upper() for s in pool.get("waiting_tw", [])] if "." in s))
