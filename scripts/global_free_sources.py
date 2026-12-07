"""Free global data hub (Taiwan bulk, options on 6 venues, FX/macro): SSRF-allowlisted keyless HTTPS, TTL cache, fail closed."""
from __future__ import annotations

import csv, hashlib, html, http.cookiejar, io, ipaddress, json, re, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit

from core_primitives import NoRedirectHandler, atomic_write_bytes, check_https_url, finite_float, open_nasdaq, read_bounded_stream, sec_identity_headers, try_call

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "config/global-free-sources-v1.json").read_text("utf-8"))
SRC, TW_FIELDS, ALLOWED = CFG["sources"], CFG["taiwan_fields"], frozenset(CFG["allowed_hosts"])
OUT_FIELDS = [f for role in TW_FIELDS.values() for f in role if f[0] != "_"]
for _m in SRC.values():  # TAIFEX single-stock option codes (2330.TW -> CDO) from the exchange underlying list
    if "ids_file" in _m:
        _m["ids"].update({k + _m["ids_file_suffix"]: v for k, v in json.loads((ROOT / _m["ids_file"]).read_text("utf-8"))["single_stock_options"].items()})
ROUTES = {sfx: src for src, m in SRC.items() for sfx in m.get("suffixes", [])}
DEFAULT_CACHE = ROOT / CFG["default_cache_dir"]
_HEADERS = {"User-Agent": "InvestorIntelligence/6.0.1 (+public-research)", "Accept": "application/json,*/*"}
_YAHOO_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
_OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), NoRedirectHandler())

def _assert_allowed_host(url):
    host = (urlsplit(str(url)).hostname or "").lower()  # IP/localhost refused even if allowlisted
    if host == "localhost" or try_call(lambda: ipaddress.ip_address(host), None, ValueError) is not None:
        raise ValueError("URL_REFUSED:" + host)
    return check_https_url(url, allowed_hosts=ALLOWED).hostname

def _http_get(url):
    host = _assert_allowed_host(url)
    ua = {"User-Agent": CFG["user_agents"][host]} if host in CFG["user_agents"] else sec_identity_headers() if host == "www.sec.gov" else {"User-Agent": _YAHOO_UA} if host.endswith(".yahoo.com") else {}
    opener = open_nasdaq if host == "api.nasdaq.com" else _OPENER.open
    with opener(urllib.request.Request(url, headers={**_HEADERS, **ua}), timeout=90) as resp:
        return read_bounded_stream(resp, 16_000_000)  # HKEX report ~11.5 MB

def _get(src, fetch, cache_dir=None, key="chain", **fmt):
    url = SRC[src]["urls"][key].format(**fmt)
    _assert_allowed_host(url)
    path = cache_dir and Path(cache_dir) / (hashlib.sha256(url.encode()).hexdigest()[:32] + ".bin")
    if path and path.is_file() and time.time() - path.stat().st_mtime < SRC[src]["ttl_seconds"]:
        return path.read_bytes()
    raw = fetch(url)
    if path:
        atomic_write_bytes(path, raw)
    return raw

def _pmap(fn, items):
    with ThreadPoolExecutor(8) as pool:
        futures = [pool.submit(fn, item) for item in items]
    return [f.exception() or f.result() for f in futures]  # dead endpoint -> its exception

def _num(val):
    return finite_float(val.replace(",", "").strip() if isinstance(val, str) else val, allow_str=True)

def _day(val, fmt=None):
    return val and (datetime.strptime(val, fmt) if fmt else datetime.fromtimestamp(val, timezone.utc)).date().isoformat()

def _rows(raw):
    doc = json.loads(raw.decode("utf-8-sig"))  # TWSE rwd: {"fields", "data"}
    return [dict(zip(doc["fields"], r)) for r in doc.get("data") or []] if isinstance(doc, dict) else doc

def fetch_taiwan_full_market(cache_dir=DEFAULT_CACHE, fetch_fn=None) -> dict:
    """TWSE + TPEx bulk feeds merged per Yahoo symbol ({code}.TW / .TWO)."""
    jobs = [(s, role) for s in ("twse", "tpex") for role in SRC[s]["urls"]]
    results = list(zip(jobs, _pmap(lambda j: _rows(_get(j[0], fetch_fn or _http_get, cache_dir, j[1])), jobs)))
    failed = [j for j, rows in results if isinstance(rows, Exception)]
    out = {}
    for (src, role), rows in results:
        for row in [] if (src, role) in failed else rows:
            code = next((str(row[k]).strip() for k in CFG["taiwan_code_keys"] if row.get(k)), "")
            if not code:
                continue
            meta = {"source_id": src, "roles": [], "failed_roles": [r for s, r in failed if s == src]}
            rec = out.setdefault(code + SRC[src]["suffix"], {**dict.fromkeys(OUT_FIELDS), "source_meta": meta})
            rec["source_meta"]["roles"].append(role)
            for field, keys in TW_FIELDS[role].items():  # prefix match, first hit wins
                raw = next((v for want in keys for k, v in row.items() if str(k).strip().startswith(want)), None)
                val = (str(raw).strip() or None) if raw is not None and "name" in field else _num(raw)
                if val is not None:
                    rec[field] = val
    for rec in out.values():
        rev, name = rec.pop("_rev", None), rec.pop("_name", None)
        rec["name_zh"] = rec["name_zh"] or name
        for field, part in (("gm_pct", "_gp"), ("om_pct", "_op"), ("nm_pct", "_ni")):
            if (val := rec.pop(part, None)) is not None and rec[field] is None and rev and rev > 0:
                rec[field] = round(100 * val / rev, 2)  # from the filed income statement
    return out

def _opt(row, keys, cp, expiry=None, iv_div=1):
    """keys: fields for expiry strike price volume oi iv ('-' = none); price is last, or settle (HKEX)."""
    e, k, p, v, o, i = (row.get(x) for x in keys.split())
    k, p, i = _num(k), _num(p), _num(i)
    if (expiry or e) and k is not None and cp in ("C", "P"):
        return dict(expiry=str(expiry or e), strike=k, type=cp, price=p if p and p > 0 else None,
                    volume=_num(v), oi=_num(o), iv=i / iv_div if i and i > 0 else None)

def _ratio(cs, key):
    calls, puts = ([c[key] for c in cs if c["type"] == t and c[key] is not None] for t in "CP")
    return round(sum(calls) / sum(puts), 4) if calls and sum(puts) > 0 else None

def _chain(symbol, src, contracts=(), spot=None, currency=None, reason=None):
    m, cs, spot = SRC[src], [c for c in contracts if c], _num(spot)
    exps = sorted({c["expiry"] for c in cs})
    out = dict(ok=bool(cs) and not reason, symbol=symbol, market=m["market"], exchange=m["exchange"], source_id=src,
               currency=currency or m.get("currency"), delay_label=m["delay_label"], license=m["license"], expirations=exps,
               atm_iv=None, call_put_oi_ratio=_ratio(cs, "oi"), call_put_vol_ratio=_ratio(cs, "volume"),
               implied_move_pct=None, spot=spot, contracts=cs, reason=reason or (None if cs else "NO_CONTRACTS"))
    if cs and spot and spot > 0:  # ATM: strike nearest spot, nearest expiry
        near = [c for c in cs if c["expiry"] == exps[0]]
        k = min((c["strike"] for c in near), key=lambda x: abs(x - spot))
        atm = {c["type"]: c for c in near if c["strike"] == k}
        ivs = [c["iv"] for c in atm.values() if c["iv"]]
        out["atm_iv"] = round(sum(ivs) / len(ivs), 4) if ivs else None
        if all(atm.get(t) and atm[t]["price"] for t in "CP"):
            out["implied_move_pct"] = round(100 * (atm["C"]["price"] + atm["P"]["price"]) / spot, 2)
    return out

def parse_taifex(raw, contract):
    cp = {"買權": "C", "賣權": "P"}
    return [_opt(r, "ContractMonth(Week) StrikePrice Close Volume OpenInterest -", cp.get(r.get("CallPut")))
            for r in _rows(raw) if r.get("Contract") == contract and r.get("TradingSession") == "一般"], None

def parse_asx(raw, _=None):
    groups = [g for it in json.loads(raw)["data"]["expiryGroups"]["items"] for g in it.get("exerciseGroups") or []]
    return [_opt(s, "dateExpiry priceExercise priceLast volume openInterest -", str(s.get("chainType"))[:1])
            for g in groups for s in (g.get("call"), g.get("put")) if s], None

# HKEX row: EXPIRY STRIKE C/P OPEN HIGH LOW SETTLE CHG(may be N/A) IV% VOLUME OI CHG_OI
_HK_ROW = re.compile(r"^(\d\d[A-Z]{3}\d\d) +([\d.]+) +([CP])(?: +\S+){3} +([\d.]+) +\S+ +([\d.]+) +(\d+) +(\d+)", re.M)

def parse_hkex(raw, cls):
    m = re.search(rf"^CLASS {re.escape(cls)} - .*?HK\$ *([\d.,]+)(.*?)(?=^CLASS |\Z)", raw.decode("latin-1"), re.S | re.M)
    rows = [dict(zip("e k cp p iv v o".split(), t)) for t in _HK_ROW.findall(m[2])] if m else []
    return [_opt(r, "- k p v o iv", r["cp"], _day(r["e"], "%d%b%y"), 100) for r in rows], m and m[1]

def parse_tmx(raw, _=None):
    rows = [json.loads(html.unescape(b)) for b in re.findall(r"data-row='([^']+)'", raw.decode("utf-8", "replace"))]
    return [_opt(s, "expiry_date strike_price last_price volume open_interest volatility", cp, iv_div=100)
            for r in rows for cp, s in (("C", r.get("call")), ("P", r.get("put"))) if s], None

def parse_nordic(raw, _=None):
    out = []
    for r in json.loads(raw)["data"]["instrumentListing"]["rows"]:
        m = re.fullmatch(r"[A-Z0-9]{1,12} \d\d[A-Z]{3}\d\d (\d+(?:\.\d+)?)([CP])", str(r.get("fullName", "")).strip())
        if m and str(r.get("assetClass")).upper() == "OPTIONS":  # decimal comma
            last = str(r.get("lastPrice") or r.get("lastSalePrice") or "").replace(",", ".")
            out.append(_opt({**r, "_k": m[1], "_p": last}, "expirationDate _k _p volume openInterest -", m[2]))
    return out, None

def parse_yahoo(raw, _=None):
    res = json.loads(raw)["optionChain"]["result"][0]
    sides = [(cp, c) for b in res.get("options") or [] for cp, k in (("C", "calls"), ("P", "puts")) for c in b.get(k) or []]
    keys = "- strike lastPrice volume openInterest impliedVolatility"
    return [_opt(c, keys, cp, _day(c.get("expiration"))) for cp, c in sides], (res.get("quote") or {}).get("regularMarketPrice")

def parse_nasdaq_us(raw, _=None):
    data, out, group = json.loads(raw)["data"], [], None
    for r in data["table"]["rows"]:
        if r.get("expirygroup"):  # "December 11, 2026" header row
            group = _day(r["expirygroup"], "%B %d, %Y")
        else:
            out += [_opt(r, f"- strike {p}Last {p}Volume {p}Openinterest -", p[0].upper(), group) for p in ("c_", "p_")]
    spot = re.search(r"\$([\d,.]+)", str(data.get("lastTrade") or ""))
    return out, spot and spot[1]

PARSERS = dict(taifex_options=parse_taifex, asx_options=parse_asx, hkex_options=parse_hkex, tmx_options=parse_tmx,
               nordic_options=parse_nordic, yahoo_options=parse_yahoo, nasdaq_us_options=parse_nasdaq_us)

def _yahoo_chain(sym, fetch):
    for attempt in (0, 1):  # one retry on 401/403
        try_call(lambda: _get("yahoo_options", fetch, key="cookie"))  # 404 page, but sets the cookie
        crumb = _get("yahoo_options", fetch, key="crumb").decode().strip()
        try:
            return _get("yahoo_options", fetch, SYM=quote(sym), CRUMB=quote(crumb))
        except HTTPError as exc:
            if exc.code not in (401, 403) or attempt:
                raise

def _hkex_raw(get, asof):
    day = asof or datetime.now(timezone(timedelta(hours=8))).date()
    for _ in range(SRC["hkex_options"]["lookback_days"]):
        try:
            if day.weekday() < 5:
                return get(YYMMDD=day.strftime("%y%m%d"))
        except HTTPError as exc:
            if exc.code != 404:  # holiday or not yet published
                raise
        day -= timedelta(days=1)
    raise LookupError("HKEX_REPORT_NOT_FOUND")

def fetch_global_options_chain(symbol, *, fetch_fn=None, cache_dir=None, instrument_id=None, asof_date=None) -> dict:
    """Suffix-routed chain, else Yahoo then Nasdaq US; instrument_id = TAIFEX/HKEX/Nordic code. Fails closed (ok=False)."""
    sym, fetch = symbol.strip().upper(), fetch_fn or _http_get
    sfx = next((s for s in ROUTES if sym.endswith(s)), None)
    base, reasons = quote(sym[: -len(sfx)] if sfx and sfx[0] == "." else sym), []
    for src in [ROUTES[sfx]] if sfx else ["yahoo_options", "nasdaq_us_options"]:
        iid = instrument_id or SRC[src].get("ids", {}).get(sym)
        get = lambda **kw: _get(src, fetch, cache_dir, BASE=base, SYM=base, ID=quote(iid or ""), **kw)
        try:
            if SRC[src].get("needs_id") and not iid:
                raise LookupError("INSTRUMENT_ID_REQUIRED")
            raw = _hkex_raw(get, asof_date) if src == "hkex_options" else _yahoo_chain(sym, fetch) if src == "yahoo_options" else get()
            res = _chain(sym, src, *PARSERS[src](raw, iid), currency=SRC[src].get("currency_by_suffix", {}).get(sfx))
        except Exception as exc:
            res = _chain(sym, src, reason=repr(exc)[:200])
        if res["ok"]:
            return res
        reasons.append(f"{src}:{res['reason']}")
    return {**res, "reason": "; ".join(reasons)}

def _fred_last(raw):
    rows = [r for r in csv.reader(io.StringIO(raw.decode("utf-8-sig"))) if len(r) == 2 and _num(r[1]) is not None]
    return rows[-1][0], _num(rows[-1][1])  # IndexError if none

def _chart_last(raw):
    meta = json.loads(raw)["chart"]["result"][0]["meta"]
    if (px := _num(meta.get("regularMarketPrice"))) is None:
        raise ValueError("CHART_NO_PRICE")
    return _day(meta.get("regularMarketTime")), px

def fetch_fx_and_macro(cache_dir=DEFAULT_CACHE, fetch_fn=None) -> dict:
    """USD FX (Frankfurter + Yahoo CCY=X), FRED series, Yahoo ^IRX/^VIX/^TNX."""
    fetch, fred = fetch_fn or _http_get, SRC["fred"]["series"]
    keys = ["fx", *fred, *SRC["yahoo_macro"]["symbols"]]
    load = lambda k: (json.loads(_get("frankfurter_fx", fetch, cache_dir, "latest")) if k == "fx" else
                      _fred_last(_get("fred", fetch, cache_dir, "csv", ID=k)) if k in fred else
                      _chart_last(_get("yahoo_macro", fetch, cache_dir, "chart", SYM=quote(k))))
    got = dict(zip(keys, _pmap(load, keys)))
    errors = {k: repr(v)[:200] for k, v in got.items() if isinstance(v, Exception)}
    ok = {k: v for k, v in got.items() if k not in errors}
    fx, val = ok.pop("fx", {}), lambda *ks: next((ok[k][1] for k in ks if k in ok), None)
    rates = {"USD": 1.0, **(fx.get("rates") or {}), **{k[:3]: v[1] for k, v in ok.items() if k.endswith("=X")}}
    rf, dates = val("^IRX", "DTB3"), {**{k: v[0] for k, v in ok.items()}, "fx": fx.get("date")}
    return dict(fx_usd_rates=rates, fx_usd_per_unit={k: round(1.0 / v, 8) for k, v in rates.items() if v and v > 0}, risk_free_rate=rf and round(rf / 100, 6), vix=val("^VIX"), tnx_10y=val("^TNX", "DGS10"),
                hy_spread=val("BAMLH0A0HYM2"), yield_curve_2s10s=val("T10Y2Y"), asof=max(filter(None, dates.values()), default=None),
                source_meta=dict(dates=dates, errors=errors, units=CFG["macro_units"]))

def compute_adr_parity(local_px, local_ccy, adr_px, ratio, fx_rates) -> dict:
    """ratio = local shares per ADR; fx_rates = local units per USD; spread_pct > 0 = ADR rich."""
    ccy, px, adr, k = str(local_ccy).upper(), _num(local_px), _num(adr_px), _num(ratio)
    rate = 1.0 if ccy == "USD" else _num((fx_rates or {}).get(ccy))
    if not all(v and v > 0 for v in (px, adr, k, rate)):
        return dict(valid=False, implied_adr_usd=None, spread_pct=None, reason="MISSING_OR_NONPOSITIVE_INPUT")
    implied = px * k / rate
    return dict(valid=True, implied_adr_usd=round(implied, 4), spread_pct=round(100 * (adr / implied - 1), 4), reason=None)
