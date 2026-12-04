"""Public filing/notice EVENT discovery, not a news sentiment score."""
from __future__ import annotations

import argparse, html, json, re, time, urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
import core_primitives as cp

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_UNIVERSE, DEFAULT_TICKERS = ROOT / "config" / "bottleneck-layers-v3.json", ROOT / "data" / "cache" / "v21" / "company_tickers_exchange.json"
DEFAULT_CACHE = ROOT / "data" / "cache" / "public_event_research_latest.json"
SCHEMA, SEC_FORMS, EVENT_LIMIT_PER_SYMBOL = "public-events-r2b-v1", frozenset(("8-K", "8-K/A", "425", "S-4", "S-4/A")), 5
SYMBOL, DATE = re.compile(r"^[A-Z0-9][A-Z0-9.-]{0,15}$"), re.compile(r"^20[0-9]{2}-[01][0-9]-[0-3][0-9]$")
SEC_ARCHIVES = "https://www.sec.gov/Archives/edgar/data/"
SUPPORTED_ORIGINS = {"US": ("www.sec.gov", "data.sec.gov"), "TW": ("mops.twse.com.tw", "mopsov.twse.com.tw", "www.twse.com.tw", "openapi.twse.com.tw", "www.tpex.org.tw"), "KR": ("dart.fss.or.kr", "englishdart.fss.or.kr", "kind.krx.co.kr")}
TW_NOTICE_URLS = ("https://openapi.twse.com.tw/v1/opendata/t187ap04_L", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O")
DART_RSS_URL, BODY_LIMIT = "https://dart.fss.or.kr/api/todayRSS.xml", 12 * 1024 * 1024
METADATA_LABELS = {"US": "SEC 公告（內容待查）", "TW": "交易所公告（內容待查）", "KR": "交易所公告（內容待查）"}

_source_status = lambda source, status, reason, **extra: {"source": source, "status": status, "reason_zh": reason, **extra}

def _payload(fetch: Any, url: str) -> bytes:
    raw = fetch(url)
    if type(raw) is not bytes or not raw or len(raw) > BODY_LIMIT: raise ValueError("PUBLIC_EVENT_PAYLOAD_INVALID")
    return raw

_day = lambda value: cp.parse_iso_day(value) if isinstance(value, str) and DATE.fullmatch(value) else None

def _url(raw: Any, market: str) -> bool:
    if not isinstance(raw, str) or len(raw) > 500: return False
    try: u = urlparse(raw); return u.scheme == "https" and u.hostname in SUPPORTED_ORIGINS.get(market, ()) and u.port in (None, 443) and u.username is None and u.password is None and not u.fragment
    except ValueError: return False

def sec_daily_index_events(raw: bytes, *, cik_map: dict[str, int], cutoff: date) -> list[dict[str, Any]]:
    text = raw.decode("utf-8-sig")
    if "CIK|Company Name|Form Type|Date Filed|Filename" not in text: raise ValueError("SEC_DAILY_INDEX_INVALID")
    by_cik: dict[int, list[str]] = {}
    for sym, cik in cik_map.items():
        if SYMBOL.fullmatch(sym) and type(cik) is int and cik > 0: by_cik.setdefault(cik, []).append(sym)
    events = []
    for line in text.splitlines():
        parts = line.split("|")
        if len(parts) < 3 or parts[2] not in SEC_FORMS: continue
        if len(parts) != 5: raise ValueError("SEC_DAILY_INDEX_ROW_INVALID")
        cik, _, form, filed, fname = parts; when, m = _day(filed), re.fullmatch(r"edgar/data/(\d+)/(\d{10}-\d{2}-\d{6})\.txt", fname)
        if not (cik.isdigit() and m and int(cik) == int(m[1]) and when and when <= cutoff): raise ValueError("SEC_DAILY_INDEX_ROW_INVALID")
        events.extend({"symbol": sym, "market": "US", "form": form, "published_on": filed, "source_url": "https://www.sec.gov/Archives/" + fname, "headline_zh": METADATA_LABELS["US"], "status": "PRIMARY_METADATA_ONLY", "rights": "PUBLIC_RESEARCH_ONLY"} for sym in by_cik.get(int(cik), []))
    return events

def twse_notice_events(raw: bytes, *, source_url: str, cutoff: date) -> list[dict[str, Any]]:
    if source_url not in TW_NOTICE_URLS: raise ValueError("TW_NOTICE_SOURCE_INVALID")
    rows = json.loads(raw)
    if not isinstance(rows, list): raise ValueError("TW_NOTICE_SHAPE")
    result, suffix = [], ".TW" if source_url == TW_NOTICE_URLS[0] else ".TWO"
    for row in rows:
        if not isinstance(row, dict): raise ValueError("TW_NOTICE_ROW_INVALID")
        code, filed = row.get("公司代號") or row.get("SecuritiesCompanyCode"), str(row.get("發言日期", ""))
        if not isinstance(code, str) or not re.fullmatch(r"\d{4,6}", code) or not re.fullmatch(r"\d{7}", filed): raise ValueError("TW_NOTICE_IDENTITY_DATE_MISSING")
        when = _day(f"{int(filed[:3]) + 1911:04d}-{filed[3:5]}-{filed[5:]}")
        if when is None: raise ValueError("TW_NOTICE_DATE_INVALID")
        if when <= cutoff: result.append({"symbol": code + suffix, "market": "TW", "form": "MOPS_NOTICE", "published_on": when.isoformat(), "source_url": source_url, "headline_zh": METADATA_LABELS["TW"], "status": "PRIMARY_METADATA_ONLY", "rights": "PUBLIC_RESEARCH_ONLY", "source_record_sha256": cp.sha256_hex(json.dumps(row, sort_keys=True, ensure_ascii=False))})
    return result

def dart_rss_notices(raw: bytes, *, cutoff: date) -> list[dict[str, Any]]:
    root = ET.fromstring(raw)
    if root.tag != "rss" or root.find("channel") is None: raise ValueError("DART_RSS_INVALID")
    result = []
    for item in root.findall("./channel/item"):
        url = item.findtext("link", "")
        if not re.fullmatch(r"https://dart\.fss\.or\.kr/api/link\.jsp\?rcpNo=\d{14}", url): raise ValueError("DART_RECEIPT_INVALID")
        if (pub := cp.parse_utc_flex(item.findtext("pubDate", ""))) is None: raise ValueError("DART_DATE_INVALID")
        if (when := pub.date()) <= cutoff: result.append({"market": "KR", "published_on": when.isoformat(), "source_url": url, "status": "ISSUER_IDENTITY_UNVERIFIED", "rights": "PUBLIC_RESEARCH_ONLY", "reason_zh": "免費 DART 公開快訊未提供股票代號；未核對官方身分前不建立股票候選。"})
    return result

def refresh_public_discovery(*, cutoff: date, cik_map: dict[str, int], fetch: Any, sec_fetch: Any | None = None, lookback_days: int = 7) -> dict[str, Any]:
    if not 1 <= lookback_days <= 31: raise ValueError("DISCOVERY_LOOKBACK_BOUND")
    events, statuses, unresolved = [], [], []
    for offset in range(lookback_days):
        day = cutoff - timedelta(days=offset)
        if day.weekday() >= 5: continue
        url = f"https://www.sec.gov/Archives/edgar/daily-index/{day.year}/QTR{(day.month - 1) // 3 + 1}/master.{day:%Y%m%d}.idx"
        try: raw = _payload(sec_fetch or fetch, url); found = sec_daily_index_events(raw, cik_map=cik_map, cutoff=cutoff); events.extend(found); statuses.append(_source_status(url, "RETRIEVED_METADATA", "僅有申報索引，公告內容及公司資格仍待核實。", source_sha256=cp.sha256_hex(raw), count=len(found)))
        except (ValueError, TypeError, KeyError): statuses.append(_source_status(url, "INVALID_SOURCE", "免費 SEC 索引格式、日期或證券身分不一致；事件覆蓋範圍未驗證。"))
        except OSError: statuses.append(_source_status(url, "UNAVAILABLE", "免費 SEC 當日索引尚未公布或無法取得；不可宣稱完整或新鮮。"))
    for url in TW_NOTICE_URLS:
        try: raw = _payload(fetch, url); found = twse_notice_events(raw, source_url=url, cutoff=cutoff); events.extend(found); statuses.append(_source_status(url, "RETRIEVED_METADATA", "已取得交易所公開重大訊息；內容、權利及公司資格仍須獨立審核。", source_sha256=cp.sha256_hex(raw), count=len(found)))
        except (OSError, ValueError, TypeError, KeyError): statuses.append(_source_status(url, "UNAVAILABLE", "免費 MOPS／交易所重大訊息無法取得；不改用未授權鏡像。"))
    try: raw = _payload(fetch, DART_RSS_URL); unresolved = dart_rss_notices(raw, cutoff=cutoff); statuses.append(_source_status(DART_RSS_URL, "IDENTITY_UNVERIFIED", "DART 免費快訊缺股票代號；完整 API 需另行核准憑證，不猜身分或繞過限制。", source_sha256=cp.sha256_hex(raw), count=len(unresolved)))
    except (OSError, ValueError, TypeError, KeyError, ET.ParseError): statuses.append(_source_status(DART_RSS_URL, "UNAVAILABLE", "免費 DART 快訊無法取得；韓國事件維持未驗證。"))
    cands = [{"symbol": r["symbol"], "market": r["market"], "observed_on": r["published_on"], "source_url": r["source_url"]} for r in events]
    return {"events": events, "discovered_candidates": open_discovery(cands, cutoff=cutoff), "unresolved_notices": unresolved, "source_status": statuses, "refresh_status": "PARTIAL", "freshness_status": "NOT_FULLY_VERIFIED", "coverage_zh": "僅涵蓋指定 SEC 索引日期及交易所即日快訊；非完整歷史或全市場即時事件。"}

def _bounded_fetcher(allow_fn, redir_err: str, url_err: str, size_err: str, headers: dict[str, str], pace: float = 0.0):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, hdrs, newurl): raise ValueError(redir_err)
    opener = urllib.request.build_opener(NoRedirect)
    def fetch(url: str) -> bytes:
        if not allow_fn(url): raise ValueError(url_err)
        if pace: time.sleep(pace)
        with opener.open(urllib.request.Request(url, headers=headers), timeout=35) as stream: raw = stream.read(BODY_LIMIT + 1)
        if len(raw) > BODY_LIMIT: raise ValueError(size_err)
        return raw
    return fetch

public_notice_fetcher = lambda: _bounded_fetcher(lambda u: u in (*TW_NOTICE_URLS, DART_RSS_URL), "PUBLIC_NOTICE_REDIRECT_REFUSED", "PUBLIC_NOTICE_URL_REFUSED", "PUBLIC_NOTICE_PAYLOAD_LIMIT", {"User-Agent": "PublicResearch/1.0"})

def sec_public_fetcher() -> Any:
    from sec_contact_headers import sec_identity_headers
    _ok = lambda url: (p := urlparse(url)).scheme == "https" and ((p.hostname == "data.sec.gov" and p.path.startswith("/submissions/")) or (p.hostname == "www.sec.gov" and p.path.startswith("/Archives/edgar/"))) and not p.username and not p.password and not p.fragment and not p.query and p.port in (None, 443)
    return _bounded_fetcher(_ok, "SEC_EVENT_REDIRECT_REFUSED", "SEC_EVENT_URL_REFUSED", "SEC_EVENT_PAYLOAD_LIMIT", sec_identity_headers(), pace=0.15)

def bind_primary_body_review(event: dict[str, Any], body: bytes, *, excerpt: str, reviewed_on: date) -> dict[str, Any]:
    if event.get("reviewed") is not True or event.get("rights") != "PUBLIC_RESEARCH_ONLY" or not _url(event.get("source_url"), event.get("market")) or type(body) is not bytes or not body or len(body) > BODY_LIMIT:
        raise ValueError("PRIMARY_BODY_REVIEW_REQUIRED")
    plain, quote = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", body.decode("utf-8", errors="replace"))).split()), " ".join(excerpt.split())
    if len(quote) < 20 or quote not in plain: raise ValueError("PRIMARY_BODY_CLAUSE_MISSING")
    return {**event, "primary_body": {"sha256": cp.sha256_hex(body), "excerpt_sha256": cp.sha256_hex(quote), "source_url": event["source_url"], "claim_reviewed": True, "reviewed_on": reviewed_on.isoformat()}}

def _body_reviewed(event: dict[str, Any], *, cutoff: date) -> bool:
    if not isinstance(proof := event.get("primary_body"), dict): return False
    rev = _day(proof.get("reviewed_on"))
    return bool(rev and rev <= cutoff and rev >= (_day(event.get("published_on")) or cutoff) and proof.get("claim_reviewed") is True and proof.get("source_url") == event.get("source_url") and all(isinstance(proof.get(k), str) and re.fullmatch(r"[a-f0-9]{64}", proof[k]) for k in ("sha256", "excerpt_sha256")))

def sec_submission_events(symbol: str, raw: dict[str, Any], *, cutoff: date) -> list[dict[str, Any]]:
    if not SYMBOL.fullmatch(symbol): raise ValueError("EVENT_SYMBOL_INVALID")
    filings, keys = raw.get("filings", {}).get("recent", {}), ("form", "filingDate", "accessionNumber", "primaryDocument")
    if not all(isinstance(filings.get(k), list) for k in keys): raise ValueError("SEC_SUBMISSION_SHAPE")
    if len({len(filings[k]) for k in keys}) != 1: raise ValueError("SEC_SUBMISSION_LENGTH")
    if type(cik := raw.get("cik")) is not int or cik <= 0: raise ValueError("SEC_ISSUER_INVALID")
    res = [{"symbol": symbol, "market": "US", "form": form, "published_on": filed, "source_url": f"{SEC_ARCHIVES}{cik}/{acc.replace('-', '')}/{doc}", "headline_zh": METADATA_LABELS["US"], "status": "PRIMARY_METADATA_ONLY", "rights": "PUBLIC_RESEARCH_ONLY"}
           for form, filed, acc, doc in zip(*(filings[k] for k in keys)) if form in SEC_FORMS and (w := _day(filed)) and w <= cutoff and isinstance(acc, str) and re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", acc) and isinstance(doc, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,200}", doc)]
    return sorted(res, key=lambda x: (x["published_on"], x["source_url"]), reverse=True)[:EVENT_LIMIT_PER_SYMBOL]

def exchange_notice_events(market: str, symbol: str, raw: list[dict[str, Any]], *, cutoff: date) -> list[dict[str, Any]]:
    if market not in ("TW", "KR") or not SYMBOL.fullmatch(symbol): raise ValueError("EXCHANGE_EVENT_SCOPE")
    res = [{"symbol": symbol, "market": market, "form": "EXCHANGE_NOTICE", "published_on": d.isoformat(), "source_url": it.get("source_url"), "headline_zh": METADATA_LABELS[market], "status": "PRIMARY_METADATA_ONLY", "rights": "PUBLIC_RESEARCH_ONLY"}
           for it in raw if isinstance(it, dict) and it.get("symbol") == symbol and (d := _day(it.get("published_on"))) and d <= cutoff and _url(it.get("source_url"), market)]
    return sorted(res, key=lambda x: (x["published_on"], x["source_url"]), reverse=True)[:EVENT_LIMIT_PER_SYMBOL]

def refresh_sec_events(*, symbols: list[str], cik_map: dict[str, int], cutoff: date, fetch: Any) -> list[dict[str, Any]]:
    if len(symbols) > 100 or len(set(symbols)) != len(symbols): raise ValueError("SEC_EVENT_UNIVERSE_BOUND")
    res: list[dict[str, Any]] = []
    for sym in symbols:
        if type(cik := cik_map.get(sym)) is not int or cik <= 0: continue
        raw = fetch(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
        if type(raw) is not bytes or len(raw) > BODY_LIMIT: raise ValueError("SEC_EVENT_BYTES")
        doc = json.loads(raw)
        if doc.get("cik") != cik: raise ValueError("SEC_EVENT_ISSUER_MISMATCH")
        res.extend(sec_submission_events(sym, doc, cutoff=cutoff))
    return res

def official_ticker_map(raw: dict[str, Any]) -> dict[str, int]:
    fields, rows = (raw.get("fields"), raw.get("data")) if type(raw) is dict else (None, None)
    if not isinstance(fields, list) or not isinstance(rows, list) or "ticker" not in fields or "cik" not in fields: raise ValueError("SEC_TICKER_MAP_INVALID")
    t, c, res = fields.index("ticker"), fields.index("cik"), {}
    for row in rows:
        if isinstance(row, list) and len(row) > max(t, c) and isinstance(sym := row[t], str) and SYMBOL.fullmatch(sym) and type(cik := row[c]) is int and cik > 0:
            if sym in res and res[sym] != cik: raise ValueError("SEC_TICKER_MAP_AMBIGUOUS")
            res[sym] = cik
    return res

registered_us_symbols = lambda layers: sorted({r.get("symbol") for l in layers.get("layers", []) for r in l.get("capturers", []) if isinstance(r.get("symbol"), str) and "." not in r["symbol"] and SYMBOL.fullmatch(r["symbol"])})

def curated_company_event(event: dict[str, Any], *, cutoff: date) -> dict[str, Any] | None:
    if not isinstance(event, dict): return None
    pub, mkt, hl = _day(event.get("published_on")), event.get("market"), event.get("headline_zh")
    if pub and pub <= cutoff and mkt in SUPPORTED_ORIGINS and _url(event.get("source_url"), mkt) and isinstance(hl, str) and 1 <= len(hl) <= 70 and "\n" not in hl and event.get("reviewed") is True and event.get("rights") == "PUBLIC_RESEARCH_ONLY" and _body_reviewed(event, cutoff=cutoff):
        return {"published_on": pub.isoformat(), "source_url": event["source_url"], "headline_zh": hl, "status": "PRIMARY_REVIEWED"}
    return None

def validate_latest_event(raw: Any, *, cutoff: date, symbol: str | None = None, reviewed_events: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or (symbol and raw.get("symbol", symbol) != symbol): return None
    when, mkt = _day(raw.get("published_on")), next((m for m in SUPPORTED_ORIGINS if _url(raw.get("source_url"), m)), None)
    if when is None or when > cutoff or mkt is None: return None
    if raw.get("status") == "PRIMARY_METADATA_ONLY": return {k: raw[k] for k in ("published_on", "source_url", "headline_zh", "status")} if raw.get("headline_zh") == METADATA_LABELS[mkt] else None
    if raw.get("status") != "PRIMARY_REVIEWED" or not isinstance(reviewed_events, list): return None
    proj = {k: raw.get(k) for k in ("published_on", "source_url", "headline_zh", "status")}
    return proj if any(isinstance(e, dict) and (not symbol or e.get("symbol") == symbol) and curated_company_event(e, cutoff=cutoff) == proj for e in reviewed_events) else None

def latest_event(events: list[dict[str, Any]], *, symbol: str, cutoff: date, reviewed_events: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    cands = [ch for e in events if isinstance(e, dict) and e.get("symbol") == symbol and (ch := validate_latest_event(c if (c := curated_company_event(e, cutoff=cutoff)) is not None else e, cutoff=cutoff, symbol=symbol, reviewed_events=reviewed_events)) is not None]
    return max(cands, key=lambda x: (x["published_on"], x["status"] == "PRIMARY_REVIEWED")) if cands else None

def open_discovery(candidates: list[dict[str, Any]], *, cutoff: date) -> list[dict[str, Any]]:
    acc = {(r.get("market"), r.get("symbol")): {"market": r["market"], "symbol": r["symbol"], "observed_on": d.isoformat(), "source_url": r["source_url"], "admission": "DISCOVERED_UNVERIFIED"}
           for r in candidates if isinstance(r, dict) and r.get("market") in SUPPORTED_ORIGINS and isinstance(r.get("symbol"), str) and SYMBOL.fullmatch(r["symbol"]) and (d := _day(r.get("observed_on"))) and d <= cutoff and _url(r.get("source_url"), r["market"])}
    return [acc[k] for k in sorted(acc)]

def admitted_candidate_rows(rows: list[dict[str, Any]], *, cutoff: date, layer_ids: set[str]) -> list[dict[str, Any]]:
    if not isinstance(rows, list) or len(rows) > 100: raise ValueError("DYNAMIC_ADMISSION_BOUND")
    accepted, seen = [], set()
    for row in rows:
        if not isinstance(row, dict): continue
        sym, layer, role, role_zh, day, ev = row.get("symbol"), row.get("layer_id"), row.get("role"), row.get("role_zh"), _day(row.get("source_date")), row.get("evidence")
        if not (row.get("reviewed") is True and row.get("admission") == "REVIEWED_PRIMARY" and row.get("market") == "US" and isinstance(sym, str) and SYMBOL.fullmatch(sym) and sym not in seen and layer in layer_ids and isinstance(role, str) and 1 <= len(role) <= 160 and isinstance(role_zh, str) and 1 <= len(role_zh) <= 160 and day and day <= cutoff and isinstance(ev, list) and len(ev) == 2):
            continue
        ciks = []
        for idx, p in enumerate(ev):
            if (not isinstance(p, dict) or p.get("reviewed") is not True or p.get("rights") != "PUBLIC_RESEARCH_ONLY" or not _body_reviewed(p, cutoff=cutoff) or p.get("role") != ("ISSUER" if idx == 0 else "COUNTERPARTY") or not (fd := _day(p.get("published_on"))) or fd > cutoff or not isinstance(url := p.get("source_url"), str) or not (m := re.fullmatch(r"https://www\.sec\.gov/Archives/edgar/data/(\d{1,12})/\d{18}/[A-Za-z0-9._-]{1,200}", url)) or p.get("issuer_cik") != int(m.group(1)) or (idx == 0 and p.get("symbol") != sym)):
                break
            ciks.append(int(m.group(1)))
        if len(ciks) == 2 and ciks[0] != ciks[1]:
            seen.add(sym)
            accepted.append({"symbol": sym, "layer_id": layer, "role": role, "role_zh": role_zh, "source_date": day.isoformat(), "source_url": ev[0]["source_url"], "counterparty_source_url": ev[1]["source_url"], "admission": "REVIEWED_PRIMARY", "reviewed": True, "market": "US", "evidence": ev})
    return sorted(accepted, key=lambda x: x["symbol"])

def build(event_rows: list[dict[str, Any]], *, cutoff: date, universe: list[dict[str, Any]] | None = None, admissions: list[dict[str, Any]] | None = None, layer_ids: set[str] | None = None) -> dict[str, Any]:
    clean = []
    for e in event_rows:
        if not isinstance(e, dict) or not isinstance(sym := e.get("symbol"), str) or not SYMBOL.fullmatch(sym): continue
        if (ch := curated_company_event(e, cutoff=cutoff)) is not None: clean.append({**{k: e[k] for k in ("market", "reviewed", "rights", "primary_body")}, "symbol": sym, **ch})
        elif e.get("status") == "PRIMARY_METADATA_ONLY" and e.get("market") in SUPPORTED_ORIGINS:
            d, exp = _day(e.get("published_on")), METADATA_LABELS[e["market"]]
            if d and d <= cutoff and _url(e.get("source_url"), e["market"]) and e.get("headline_zh") == exp and e.get("rights") == "PUBLIC_RESEARCH_ONLY":
                clean.append({k: e[k] for k in ("symbol", "market", "published_on", "source_url", "headline_zh", "status", "rights")})
    clean.sort(key=lambda x: (x["symbol"], x["published_on"], x["source_url"]))
    return {"schema": SCHEMA, "generated_for": cutoff.isoformat(), "events": clean, "source_status": [], "refresh_status": "UNVERIFIED_INPUT", "freshness_status": "NOT_FULLY_VERIFIED", "discovered_candidates": open_discovery(universe or [], cutoff=cutoff), "admitted_candidates": admitted_candidate_rows(admissions or [], cutoff=cutoff, layer_ids=layer_ids or set()), "score_authority": "NONE", "requires_independent_company_admission": True}

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__); src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--events", type=Path); src.add_argument("--refresh-sec", action="store_true")
    for fl, kw in (("--universe", {"type": Path}), ("--ticker-map", {"type": Path, "default": DEFAULT_TICKERS}), ("--layers", {"type": Path, "default": DEFAULT_UNIVERSE}), ("--exchange-notices", {"type": Path}), ("--reviewed-events", {"type": Path, "default": ROOT / "config" / "public-reviewed-events-v1.json"}), ("--admissions", {"type": Path, "default": ROOT / "config" / "reviewed-open-candidates-v1.json"}), ("--output", {"type": Path, "default": DEFAULT_CACHE}), ("--as-of", {"type": str, "default": cp.utc_now().date().isoformat()}), ("--if-older-than-hours", {"type": float, "default": 0.0})):
        ap.add_argument(fl, **kw)
    args = ap.parse_args(argv); cutoff = _day(args.as_of)
    if cutoff is None: return 2
    try:
        if args.if_older_than_hours > 0 and args.output.is_file():
            ex = json.loads(args.output.read_text(encoding="utf-8")); created = cp.parse_utc_iso(ex.get("retrieved_at"))
            if created and ex.get("refresh_status") == "COMPLETE" and ex.get("freshness_status") == "VERIFIED" and 0 <= (cp.utc_now() - created).total_seconds() < args.if_older_than_hours * 3600:
                print("PUBLIC_EVENT_DISCOVERY=SKIPPED_FRESH"); return 0
        disc, sub_st = None, []
        if args.refresh_sec:
            mapping = official_ticker_map(json.loads(args.ticker_map.read_text(encoding="utf-8"))); import active_pool
            layers = active_pool.layers_doc(ROOT, args.layers) if args.layers == DEFAULT_UNIVERSE else json.loads(args.layers.read_text(encoding="utf-8"))
            try: sec_fetch = sec_public_fetcher(); rows = refresh_sec_events(symbols=registered_us_symbols(layers), cik_map=mapping, cutoff=cutoff, fetch=sec_fetch); sub_st.append(_source_status("SEC_SUBMISSIONS", "RETRIEVED_METADATA", "取得已覆蓋公司的申報索引，不代表內容已核實。"))
            except (OSError, ValueError, RuntimeError, TypeError, KeyError):
                rows, sub_st = [], sub_st + [_source_status("SEC_SUBMISSIONS", "UNAVAILABLE", "SEC 免費原始來源或合規聯絡身分不可用；保留未驗證狀態。")]
                def sec_fetch(url: str) -> bytes: raise ValueError("SEC_SOURCE_UNAVAILABLE")
            disc = refresh_public_discovery(cutoff=cutoff, cik_map=mapping, fetch=public_notice_fetcher(), sec_fetch=sec_fetch); rows.extend(disc["events"])
        else: rows = json.loads(args.events.read_text(encoding="utf-8"))
        if args.exchange_notices:
            extra = json.loads(args.exchange_notices.read_text(encoding="utf-8"))
            if not isinstance(extra, dict) or set(extra) - {"TW", "KR"}: raise ValueError("EXCHANGE_NOTICES_INVALID")
            for mkt, sgs in extra.items():
                if not isinstance(sgs, dict): raise ValueError("EXCHANGE_NOTICES_INVALID")
                for sym, nts in sgs.items():
                    if not isinstance(nts, list): raise ValueError("EXCHANGE_NOTICES_INVALID")
                    rows.extend(exchange_notice_events(mkt, sym, nts, cutoff=cutoff))
        univ = json.loads(args.universe.read_text(encoding="utf-8")) if args.universe else []
        if disc is not None: univ.extend(disc["discovered_candidates"])
        rev = json.loads(args.reviewed_events.read_text(encoding="utf-8")) if args.reviewed_events.is_file() else []
        if not isinstance(rows, list) or not isinstance(univ, list) or not isinstance(rev, list): return 2
        adm = json.loads(args.admissions.read_text(encoding="utf-8")) if args.admissions.is_file() else []
        if not isinstance(adm, list): raise ValueError("DYNAMIC_ADMISSION_SHAPE")
        doc = build(rows + rev, cutoff=cutoff, universe=univ, admissions=adm, layer_ids={l["id"] for l in json.loads(args.layers.read_text(encoding="utf-8"))["layers"]})
        if disc is not None:
            for k in ("unresolved_notices", "source_status", "refresh_status", "freshness_status", "coverage_zh"): doc[k] = disc[k]
            doc["source_status"] = sub_st + doc["source_status"]
        doc["retrieved_at"] = cp.utc_iso()
        cp.atomic_write_bytes(args.output, json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8"), fsync_dir=False)
        print("PUBLIC_EVENT_DISCOVERY=" + doc["refresh_status"]); return 0
    except (OSError, TypeError, ValueError, RuntimeError, ET.ParseError): print("PUBLIC_EVENT_DISCOVERY=FAIL"); return 1

if __name__ == "__main__": raise SystemExit(main())
