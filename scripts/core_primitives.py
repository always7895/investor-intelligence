"""Shared zero-dependency primitives for Investor Intelligence scripts."""
from __future__ import annotations

import email.utils, hashlib, json, math, os, re, ssl, stat, tempfile, threading, time, urllib.error, urllib.request
from contextlib import suppress
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import urlsplit

_UTC_Z_RE, _DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$"), re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MISSING = object()
_DAY_CACHE: dict[str, date | None] = {}
_ORD_CACHE: dict[str, int] = {}
_MAX_DAY_CACHE = 16384

def utc_now(*, floor_sec: bool = False) -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(microsecond=0) if floor_sec else now

def utc_iso(dt: datetime | None = None) -> str:
    return (dt or utc_now()).astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")

def parse_utc_iso(raw: Any, *, strict_z: bool = False) -> datetime | None:
    if not isinstance(raw, str): return None
    s = raw if strict_z else raw.strip()
    if not s or (strict_z and not _UTC_Z_RE.fullmatch(s)): return None
    try: dt = datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) if strict_z else datetime.fromisoformat(s.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError: return None
    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return dt if (not strict_z or utc_iso(dt) == s) else None

def parse_utc_flex(raw: Any) -> datetime | None:
    if (dt := parse_utc_iso(raw)) is not None or not isinstance(raw, str) or not raw.strip(): return dt
    with suppress(TypeError, ValueError, IndexError):
        dt = email.utils.parsedate_to_datetime(raw.strip())
        return (dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)) if dt else None
    return None

def _cache_day(val: str) -> date | None:
    if len(val) == 10 and val[4] == "-" and val[7] == "-" and val.isascii():
        y_s, m_s, d_s = val[:4], val[5:7], val[8:10]
        if y_s.isdigit() and m_s.isdigit() and d_s.isdigit():
            try:
                dt = date(int(y_s), int(m_s), int(d_s))
                if len(_DAY_CACHE) >= _MAX_DAY_CACHE:
                    _DAY_CACHE.clear(); _ORD_CACHE.clear()
                _DAY_CACHE[val] = dt; _ORD_CACHE[val] = dt.toordinal()
                return dt
            except ValueError: pass
    if len(_DAY_CACHE) >= _MAX_DAY_CACHE:
        _DAY_CACHE.clear(); _ORD_CACHE.clear()
    _DAY_CACHE[val] = None
    return None

def parse_iso_day(val: Any) -> date | None:
    if not isinstance(val, str): return None
    dt = _DAY_CACHE.get(val, _MISSING)
    if dt is not _MISSING: return dt  # type: ignore[return-value]
    return _cache_day(val)

def _day_ord(val: str) -> int:
    o = _ORD_CACHE.get(val)
    if o is not None: return o
    dt = parse_iso_day(val)
    return dt.toordinal() if dt is not None else date.fromisoformat(val).toordinal()

def canonical_day(val: Any) -> bool: return parse_iso_day(val) is not None

def finite_float(val: Any, *, allow_str: bool = False) -> float | None:
    tv = type(val)
    if tv is float: return val if math.isfinite(val) else None
    if tv is int: return float(val)
    if val is None or isinstance(val, bool) or (not allow_str and not isinstance(val, (int, float))): return None
    try: x = float(val)
    except (TypeError, ValueError, OverflowError): return None
    return x if math.isfinite(x) else None

def pos_float(val: Any, *, allow_str: bool = False) -> float | None:
    tv = type(val)
    if tv is float: return val if val > 0.0 and math.isfinite(val) else None
    if tv is int: return float(val) if val > 0 else None
    x = finite_float(val, allow_str=allow_str)
    return x if x is not None and x > 0 else None

def canon_bytes(val: Any, *, ensure_ascii: bool = False, indent: int | None = None, newline: bool = False, allow_nan: bool = False) -> bytes:
    text = json.dumps(val, ensure_ascii=ensure_ascii, sort_keys=True, separators=None if indent is not None else (",", ":"), indent=indent, allow_nan=allow_nan)
    return (text + ("\n" if newline else "")).encode("utf-8")

def sha256_hex(raw: bytes | str) -> str:
    return hashlib.sha256(raw if isinstance(raw, (bytes, bytearray)) else str(raw).encode("utf-8")).hexdigest()

def assert_no_reparse(path: Path, *, check_file: bool = True, err: str = "UNSAFE_PATH") -> None:
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    for item in reversed((path.absolute(), *path.absolute().parents)):
        with suppress(FileNotFoundError):
            meta = item.lstat()
            if stat.S_ISLNK(meta.st_mode) or (getattr(meta, "st_file_attributes", 0) & reparse): raise ValueError(err)
    if check_file and path.exists() and not path.is_file(): raise ValueError(err)

def assert_inside(root: Path, target: Path, *, err: str = "OFFSLOT_PATH_OUTSIDE_ROOT") -> Path:
    r, t = Path(root).resolve(), Path(target).resolve()
    if t != r and r not in t.parents: raise ValueError(err)
    return t

def _no_dup_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out: raise ValueError(f"DUPLICATE_KEY:{k}")
        out[k] = v
    return out

def read_bounded_bytes(path: Path, max_bytes: int, *, check_reparse: bool = False, err: str = "FILE_TOO_LARGE") -> bytes:
    if check_reparse: assert_no_reparse(path, err=err)
    if path.stat().st_size > max_bytes: raise ValueError(err)
    raw = path.read_bytes()
    if len(raw) > max_bytes: raise ValueError(err)
    return raw

def read_json(path: Path, *, max_bytes: int | None = None, strict_dup: bool = False, check_reparse: bool = False, err: str = "FILE_TOO_LARGE") -> Any:
    raw = read_bounded_bytes(path, max_bytes, check_reparse=check_reparse, err=err) if max_bytes is not None else path.read_bytes()
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dup_pairs if strict_dup else None)

def safe_read_json(path: Path, default: Any = None, *, encoding: str = "utf-8") -> Any:
    try: return json.loads(Path(path).read_text(encoding=encoding))
    except (OSError, ValueError, UnicodeError): return default

def atomic_write_bytes(path: Path, raw: bytes, *, fsync_dir: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True); tmp: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=str(path.parent), prefix=f".{path.name}.{os.getpid()}.{threading.get_ident()}.", suffix=".tmp", delete=False) as fh:
            tmp = fh.name; fh.write(raw); fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, path); tmp = None
        if fsync_dir and hasattr(os, "O_RDONLY"):
            with suppress(OSError):
                dfd = os.open(str(path.parent), os.O_RDONLY)
                try: os.fsync(dfd)
                finally: os.close(dfd)
    finally:
        if tmp is not None:
            with suppress(OSError): Path(tmp).unlink()

def atomic_write_json(path: Path, val: Any, *, ensure_ascii: bool = False, indent: int | None = None, newline: bool = False, allow_nan: bool = False, fsync_dir: bool = True) -> None:
    atomic_write_bytes(path, canon_bytes(val, ensure_ascii=ensure_ascii, indent=indent, newline=newline, allow_nan=allow_nan), fsync_dir=fsync_dir)

def check_https_url(url: str, *, allowed_hosts: Iterable[str] | None = None, allow_query: bool = True, err: str = "URL_REFUSED", exc_cls: type[Exception] = ValueError):
    parts = urlsplit(str(url or "").strip()); host = (parts.hostname or "").lower()
    hosts = {h.lower() for h in allowed_hosts} if allowed_hosts is not None else None
    if parts.scheme != "https" or not host or parts.username is not None or parts.password is not None or parts.port is not None or (hosts is not None and host not in hosts) or (not allow_query and parts.query):
        raise exc_cls(err)
    return parts

def read_bounded_stream(resp: Any, max_bytes: int, *, err: str = "PAYLOAD_TOO_LARGE", exc_cls: type[Exception] = ValueError) -> bytes:
    try: raw = resp.read(max_bytes + 1)
    except TypeError: raw = resp.read()
    if len(raw) > max_bytes: raise exc_cls(err)
    return raw

def make_https_getter(*, allowed_hosts: Iterable[str] | None = None, headers: Mapping[str, str] | None = None, timeout: float = 30.0, max_bytes: int = 12_000_000, allow_redirects: bool = False, allow_query: bool = True, no_proxy: bool = True, use_certifi: bool = False, err: str = "URL_REFUSED", exc_cls: type[Exception] = RuntimeError) -> Callable[..., bytes]:
    hosts = {h.lower() for h in allowed_hosts} if allowed_hosts is not None else None
    class _Guard(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl):
            if not allow_redirects: raise exc_cls(f"{err}:REDIRECT_{code}")
            check_https_url(newurl, allowed_hosts=hosts, allow_query=allow_query, err=err, exc_cls=exc_cls)
            return super().redirect_request(req, fp, code, msg, hdrs, newurl)
    cafile = None
    if use_certifi:
        with suppress(ImportError): import certifi; cafile = certifi.where()
    handlers: list[Any] = [urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=cafile)), _Guard()] + ([urllib.request.ProxyHandler({})] if no_proxy else [])
    opener, base_hdrs = urllib.request.build_opener(*handlers), dict(headers or {})
    def _fetch(url: str, *, extra_headers: Mapping[str, str] | None = None, data: bytes | None = None) -> bytes:
        check_https_url(url, allowed_hosts=hosts, allow_query=allow_query, err=err, exc_cls=exc_cls)
        with opener.open(urllib.request.Request(url, data=data, headers={**base_hdrs, **(extra_headers or {})}), timeout=timeout) as resp:
            return read_bounded_stream(resp, max_bytes, err="PAYLOAD_TOO_LARGE", exc_cls=exc_cls)
    return _fetch

class PaceLimiter:
    def __init__(self, *, max_rps: float | None = None, min_interval: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep) -> None:
        self.min_interval = float(min_interval if min_interval is not None else 1.0 / max(0.1, 4.0 if max_rps is None else float(max_rps)))
        self._clock, self._sleep, self._lock, self._next = clock_fn, sleep_fn, threading.Lock(), 0.0
    def wait(self) -> float:
        with self._lock:
            now = self._clock(); delay = max(0.0, self._next - now)
            if delay > 0: self._sleep(delay); now = self._clock()
            self._next = max(self._next, now) + self.min_interval
            return delay
    acquire = wait

def iter_sec_tickers(doc: Any) -> list[tuple[int, str, str, str]]:
    out: list[tuple[int, str, str, str]] = []
    if isinstance(doc, dict) and isinstance(doc.get("fields"), list) and isinstance(doc.get("data"), list):
        idx = {name: i for i, name in enumerate(doc["fields"]) if isinstance(name, str)}
        for row in doc["data"]:
            if isinstance(row, (list, tuple)):
                col = lambda k: row[idx[k]] if k in idx and idx[k] < len(row) else ""
                c, s = col("cik"), str(col("ticker") or "").strip().upper()
                if s and str(c or "").isdigit(): out.append((int(c), s, str(col("name") or col("title") or "").strip(), str(col("exchange") or "").strip()))
    elif isinstance(doc, dict):
        for row in doc.values():
            if isinstance(row, dict):
                c, s = row.get("cik_str", row.get("cik")), str(row.get("ticker") or "").strip().upper()
                if s and str(c or "").isdigit(): out.append((int(c), s, str(row.get("title") or row.get("name") or "").strip(), str(row.get("exchange") or "").strip()))
    return out

def fact_revision_key(row: Mapping[str, Any]) -> tuple[str, str]:
    return str(row.get("filed") or ""), json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True)

def fact_operand(row: Mapping[str, Any], unit: str) -> dict[str, Any]:
    return {k: row[k] for k in ("start", "end", "filed", "val")} | {"unit": unit}

def valid_filed_fact(row: Any) -> bool:
    if not isinstance(row, dict): return False
    end_s, filed_s = row.get("end"), row.get("filed")
    return isinstance(end_s, str) and isinstance(filed_s, str) and filed_s >= end_s and parse_iso_day(end_s) is not None and parse_iso_day(filed_s) is not None and finite_float(row.get("val")) is not None

def _sort_by_rev(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(rows) <= 1: return rows
    rows.sort(key=lambda r: str(r.get("filed") or ""))
    i, n = 0, len(rows)
    while i < n - 1:
        f_i = rows[i].get("filed") or ""
        if (rows[i + 1].get("filed") or "") == f_i:
            j = i + 2
            while j < n and (rows[j].get("filed") or "") == f_i: j += 1
            rows[i:j] = sorted(rows[i:j], key=fact_revision_key)
            i = j
        else: i += 1
    return rows

def latest_facts(rows: Iterable[dict[str, Any]], *, duration: bool, conflicted_ends: set[str] | None = None, sort_output: bool = True) -> list[dict[str, Any]]:
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    dcache, cday, ff, miss = _DAY_CACHE, _cache_day, finite_float, _MISSING
    for row in rows:
        if not isinstance(row, dict): continue
        end_s, filed_s = row.get("end"), row.get("filed")
        if not (isinstance(end_s, str) and isinstance(filed_s, str) and filed_s >= end_s): continue
        de = dcache.get(end_s, miss)
        if (cday(end_s) if de is miss else de) is None: continue
        df = dcache.get(filed_s, miss)
        if (cday(filed_s) if df is miss else df) is None: continue
        if ff(row.get("val")) is None: continue
        if duration:
            start_s = row.get("start")
            if not isinstance(start_s, str): continue
            ds = dcache.get(start_s, miss)
            if (cday(start_s) if ds is miss else ds) is None: continue
            key: tuple[str, ...] = (start_s, end_s)
        else:
            key = (end_s,)
        groups.setdefault(key, []).append(row)
    result: list[dict[str, Any]] = []
    append = result.append
    for group in groups.values():
        if len(group) == 1:
            append(group[0]); continue
        filed = max(r["filed"] for r in group)
        latest = [r for r in group if r["filed"] == filed]
        v0 = latest[0]["val"]
        if any(r["val"] != v0 for r in latest[1:]):
            if conflicted_ends is not None: conflicted_ends.add(latest[0]["end"])
        elif len(latest) == 1:
            append(latest[0])
        else:
            append(max(latest, key=fact_revision_key))
    return _sort_by_rev(result) if sort_output else result

def near_period(series: Mapping[str, dict[str, Any]], end: str, days: int, tol: int = 20) -> dict[str, Any] | None:
    if not series: return None
    ord_of = _day_ord
    target = ord_of(end) - days
    best_k, best_diff = None, tol + 1
    for k in series:
        diff = abs(ord_of(k) - target)
        if diff <= tol and diff < best_diff:
            best_k, best_diff = k, diff
    return series[best_k] if best_k is not None else None

def scan_unit_quarter_buckets(rows: Iterable[dict[str, Any]], unit: str):
    series, six_m, nine_m, annual, conflicted = {}, {}, {}, [], set()
    ord_of = _day_ord
    for row in latest_facts(rows, duration=True, conflicted_ends=conflicted, sort_output=False):
        end_s, start_s = row["end"], row["start"]
        days = ord_of(end_s) - ord_of(start_s)
        if 80 <= days <= 100:
            prev = series.get(end_s)
            if prev is None:
                series[end_s] = {**row, "unit": unit}
            else:
                rf, pf = row["filed"], prev["filed"]
                if rf > pf or (rf == pf and fact_revision_key(row) > fact_revision_key(prev)):
                    series[end_s] = {**row, "unit": unit}
        elif 170 <= days <= 195: six_m[(start_s, end_s)] = row
        elif 260 <= days <= 285: nine_m[(start_s, end_s)] = row
        elif 350 <= days <= 380: annual.append(row)
    return series, six_m, nine_m, annual, conflicted

def derive_q4_candidates(series: Mapping[str, dict[str, Any]], annual: Iterable[dict[str, Any]], nine_month: Mapping[tuple[str, str], dict[str, Any]], conflicted_ends: set[str], unit: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    ord_of, ann_list = _day_ord, _sort_by_rev(list(annual))
    for year in ann_list:
        y_start, y_end = year["start"], year["end"]
        y_end_ord = ord_of(y_end)
        cands = [r for r in nine_month.values() if r["start"] == y_start and 80 <= y_end_ord - ord_of(r["end"]) <= 100]
        if not cands: continue
        ytd = cands[0] if len(cands) == 1 else max(cands, key=fact_revision_key)
        if y_end not in conflicted_ends and (y_end not in series or series[y_end].get("derived") == "annual_minus_9m"):
            row = {**year, "val": year["val"] - ytd["val"], "unit": unit, "derived": "annual_minus_9m", "start": date.fromordinal(ord_of(ytd["end"]) + 1).isoformat(), "filed": max(year["filed"], ytd["filed"]), "operands": [fact_operand(year, unit), fact_operand(ytd, unit)]}
            if valid_filed_fact(row): out[y_end] = row
    return out

def derive_q1_candidates(series: Mapping[str, dict[str, Any]], six_month: Mapping[tuple[str, str], dict[str, Any]], conflicted_ends: set[str], unit: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    ord_of, six_list = _day_ord, _sort_by_rev(list(six_month.values()))
    for ytd6 in six_list:
        q2 = series.get(ytd6["end"])
        if not q2 or q2.get("derived") or not (80 <= ord_of(q2["end"]) - ord_of(q2["start"]) <= 100): continue
        q1_end_ord = ord_of(q2["start"]) - 1
        if not (80 <= q1_end_ord - ord_of(ytd6["start"]) <= 100): continue
        q1_end = date.fromordinal(q1_end_ord).isoformat()
        if q1_end not in conflicted_ends and (q1_end not in series or series[q1_end].get("derived") == "6m_minus_q2"):
            row = {**ytd6, "start": ytd6["start"], "end": q1_end, "filed": max(ytd6["filed"], q2["filed"]), "val": ytd6["val"] - q2["val"], "unit": unit, "derived": "6m_minus_q2", "operands": [fact_operand(ytd6, unit), fact_operand(q2, unit)]}
            if valid_filed_fact(row): out[q1_end] = row
    return out

def derive_q2_q3_candidates(series: Mapping[str, dict[str, Any]], six_month: Mapping[tuple[str, str], dict[str, Any]], nine_month: Mapping[tuple[str, str], dict[str, Any]], conflicted_ends: set[str], unit: str) -> dict[str, dict[str, Any]]:  # Q2 = 6M - Q1, Q3 = 9M - 6M: with Q4 = FY - 9M the quarters telescope back to FY
    out: dict[str, dict[str, Any]] = {}; o = _day_ord
    for kind, ytd, shorts in ((k, y, sh) for k, longs, sh in (("6m_minus_q1", six_month, list(series.values())), ("9m_minus_6m", nine_month, list(six_month.values()))) for y in _sort_by_rev(list(longs.values()))):
        if (e := ytd["end"]) not in conflicted_ends and (e not in series or series[e].get("derived")) and (b := next((r for r in shorts if abs(o(r["start"]) - o(ytd["start"])) <= 5 and 80 <= o(e) - o(r["end"]) <= 105), None)) and valid_filed_fact(row := {**ytd, "start": date.fromordinal(o(b["end"]) + 1).isoformat(), "val": ytd["val"] - b["val"], "unit": unit, "derived": kind, "filed": max(ytd["filed"], b["filed"]), "operands": [fact_operand(ytd, unit), fact_operand(b, unit)]}): out[e] = row
    return out

def ttm_sum(series: Mapping[str, Mapping[str, Any]]) -> float | None:
    keys = sorted(series)[-4:]
    return sum(float(series[k]["val"]) for k in keys) if len(keys) == 4 else None

def yoy_ratio(cur: Any, prior: Any) -> float | None:
    c, p = finite_float(cur), finite_float(prior)
    return (c / p - 1.0) if c is not None and p is not None and p > 0 else None

def gross_margin_from(rev: Any, gross: Any, cost: Any = None) -> float | None:
    r, g, c = finite_float(rev), finite_float(gross), finite_float(cost)
    gp = g if g is not None else ((r - c) if (r is not None and c is not None) else None)
    return (gp / r) if r is not None and r > 0 and gp is not None else None
