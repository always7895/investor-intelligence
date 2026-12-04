#!/usr/bin/env python3
"""Traditional Chinese (Taiwan) company names for the identity shards and the Top20."""
from __future__ import annotations

import argparse, json, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from core_primitives import atomic_write_bytes

ROOT = Path(__file__).resolve().parents[1]
OUTPUT, TITLE_CACHE, OFFICIAL = ROOT / "data/cache/zh_names_latest.json", ROOT / "data/cache/zh_names_titles.json", ROOT / "config/company-zh-names-v1.json"
SCHEMA, USER_AGENT = "v213-zh-names-v1", "InvestorIntelligence-research/1.0 (https://github.com/always7895/investor-intelligence)"
SPARQL, ZHWIKI_API, TITLE_TTL_SECONDS = "https://query.wikidata.org/sparql", "https://zh.wikipedia.org/w/api.php", 30 * 86400
EXCHANGES = {"Q82059": "US", "Q13677": "US", "Q217475": "JAPAN", "Q495372": "KOREA", "Q495364": "KOREA", "Q491503": "KOREA", "Q1019992": "SWEDEN", "Q2385849": "EUROPE", "Q478720": "EUROPE", "Q1146518": "EUROPE", "Q936563": "EUROPE", "Q171240": "UK", "Q496672": "HK"}
QUERY = 'SELECT ?item ?ticker ?ex ?title ?tw ?hant ?pub WHERE { VALUES ?ex { %s } ?item p:P414 ?st . ?st ps:P414 ?ex ; pq:P249 ?ticker . FILTER NOT EXISTS { ?st pq:P582 ?ended } OPTIONAL { ?art schema:about ?item ; schema:isPartOf <https://zh.wikipedia.org/> ; schema:name ?title . } OPTIONAL { ?item rdfs:label ?tw FILTER(lang(?tw) = "zh-tw") } OPTIONAL { ?item rdfs:label ?hant FILTER(lang(?hant) = "zh-hant") } OPTIONAL { ?item wdt:P31 wd:Q891723 . BIND("1" AS ?pub) } }'
CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
LEGAL_SUFFIX = re.compile(r"(股份有限公司|有限责任公司|有限責任公司|有限公司|有限|公司)$")
PARENTHETICAL, TAG = re.compile(r"\s*[（(][^）)]*[）)]\s*$"), re.compile(r"<[^>]+>")
SOURCES, IDENTITY = ("OFFICIAL", "ZHWIKI", "WIKIDATA_LABEL"), ROOT / "data/cache/identity_shards_latest.json"
SUFFIX_MARKET = {"TW": "TAIWAN", "TWO": "TAIWAN", "KS": "KOREA", "KQ": "KOREA", "T": "JAPAN", "ST": "SWEDEN", "PA": "EUROPE", "AS": "EUROPE", "BR": "EUROPE", "MI": "EUROPE", "L": "UK", "HK": "HK"}
Fetch = Callable[[str], bytes]

def http_get(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}), timeout=120) as r: return r.read()  # noqa: S310

def clean_name(raw: str | None) -> str | None:
    if not raw: return None
    name = PARENTHETICAL.sub("", TAG.sub("", raw)).strip(); shorter = LEGAL_SUFFIX.sub("", name).strip()
    name = shorter if CJK.search(shorter) else name
    return name if CJK.search(name) and len(name) <= 40 else None

def ticker_key(market: str, ticker: str) -> str | None:
    ticker = ticker.strip().upper()
    if market == "HK" and ticker.isdigit(): ticker = ticker.lstrip("0").zfill(4)
    return f"{market}:{ticker}" if re.fullmatch(r"[A-Z0-9][A-Z0-9 .\-]{0,14}", ticker) else None

def listings(fetch: Fetch) -> list[dict[str, str]]:
    body = json.loads(fetch(SPARQL + "?format=json&query=" + urllib.parse.quote(QUERY % " ".join("wd:" + i for i in EXCHANGES))).decode("utf-8"))
    rows = [{k: v["value"] for k, v in b.items()} for b in body["results"]["bindings"]]
    if len(rows) < 1000: raise RuntimeError(f"ZH_NAMES_LISTINGS_TOO_FEW {len(rows)}")
    return rows

def render_titles(titles: list[str], cache: dict[str, Any], fetch: Fetch, now: float, max_parse: int, checkpoint: Callable[[dict[str, Any]], None] | None = None) -> int:
    parsed = 0
    for title in titles:
        entry = cache.get(title)
        if entry and now - entry.get("at", 0) < TITLE_TTL_SECONDS: continue
        if parsed >= max_parse: break
        try: shown = json.loads(fetch(ZHWIKI_API + "?action=parse&prop=displaytitle&format=json&formatversion=2&variant=zh-tw&page=" + urllib.parse.quote(title)).decode("utf-8")).get("parse", {}).get("displaytitle")
        except Exception: continue
        cache[title] = {"tw": TAG.sub("", shown or "").strip() or None, "at": now}; parsed += 1
        if checkpoint and parsed % 200 == 0: checkpoint(cache)
        time.sleep(0.05)
    return parsed

def load_official(path: Path = OFFICIAL) -> dict[str, list[str]]:
    names: dict[str, list[str]] = {}
    for e in json.loads(path.read_text(encoding="utf-8"))["names"]:
        key, name, src, url = ticker_key(e["market"], e["symbol"]), clean_name(e["name_zh"]), str(e.get("source") or "OFFICIAL"), str(e.get("source_url", ""))
        if not key or not name or not url.startswith("https://") or src not in ("OFFICIAL", "ZHWIKI") or (src == "ZHWIKI" and not url.startswith("https://zh.wikipedia.org/")):
            raise ValueError(f"ZH_OFFICIAL_ENTRY_INVALID {e.get('symbol')}")
        names[key] = [name, src]
    return names

def listing_key(symbol: str) -> str:
    base, dot, suffix = symbol.upper().rpartition(".")
    mkt, body = (SUFFIX_MARKET[suffix], base) if dot and suffix in SUFFIX_MARKET else ("US", symbol.upper())
    if mkt == "SWEDEN": body = body.replace("-", " ")
    elif mkt == "US": body = body.replace("-", ".")
    elif mkt == "HK" and body.isdigit(): body = body.lstrip("0").zfill(4)
    return f"{mkt}:{body}"

def names_for(symbols: list[str], identity_path: Path | None = None, names_path: Path | None = None, official_path: Path | None = None) -> dict[str, list[str]]:
    keys = {s: listing_key(s) for s in symbols}; wanted, found, conflicted = set(keys.values()), {}, set()
    try: found.update({k: v for k, v in load_official(official_path or OFFICIAL).items() if k in wanted})
    except (OSError, ValueError, KeyError, TypeError): pass
    try:
        doc = json.loads((identity_path or IDENTITY).read_bytes().decode("utf-8")); retained: dict[tuple[str, str], int] = {}; first_named: dict[str, list[str]] = {}
        for sh in doc["symbol_shards"].values():
            for row in sh["rows"]:
                key = f"{row[2]}:{row[0]}"
                if key in wanted and key not in found:
                    retained[(str(row[1]), key)] = retained.get((str(row[1]), key), 0) + 1
                    if key not in first_named and len(row) >= 10 and row[9]: first_named[key] = list(row[9])
        conflicted.update(k for (_v, k), cnt in retained.items() if cnt > 1)
        found.update({k: n for k, n in first_named.items() if k not in conflicted})
    except (OSError, ValueError, KeyError, TypeError, AttributeError): pass
    try:
        names = json.loads((names_path or OUTPUT).read_bytes().decode("utf-8"))["names"]
        for k in wanted - set(found) - conflicted:
            if isinstance(names.get(k), list): found[k] = list(names[k])
    except (OSError, ValueError, KeyError, TypeError): pass
    return {s: found[k] for s, k in keys.items() if k in found}

def build(fetch: Fetch = http_get, now: datetime | None = None, cache: dict[str, Any] | None = None, max_parse: int = 400, official: dict[str, list[str]] | None = None, checkpoint: Callable[[dict[str, Any]], None] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    now = now or datetime.now(timezone.utc); cache = {} if cache is None else cache; rows = listings(fetch)
    titles = sorted({r["title"] for r in rows if r.get("title")}); parsed = render_titles(titles, cache, fetch, now.timestamp(), max_parse, checkpoint)
    cands: dict[str, set[tuple[str, str]]] = {}; public: dict[str, set[str]] = {}
    for r in rows:
        key = ticker_key(EXCHANGES[r["ex"].rsplit("/", 1)[1]], r["ticker"])
        if not key: continue
        t = r.get("title"); name = clean_name((cache.get(t) or {}).get("tw")) if t else None; src = "ZHWIKI"
        if not name: name, src = clean_name(r.get("tw") or r.get("hant")), "WIKIDATA_LABEL"
        if name:
            cands.setdefault(key, set()).add((name, src))
            if r.get("pub"): public.setdefault(key, set()).add(name)
    names: dict[str, list[str]] = {}; amb = 0
    for key, found in cands.items():
        best = {n for n, s in found if s == "ZHWIKI"} or {n for n, _ in found}
        if len(best) > 1 and len(best & public.get(key, set())) == 1: best &= public[key]
        if len(best) == 1: n = next(iter(best)); names[key] = [n, "ZHWIKI" if (n, "ZHWIKI") in found else "WIKIDATA_LABEL"]
        else: amb += 1
    names.update(official if official is not None else load_official())
    doc = {"schema": SCHEMA, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
           "sources": [{"id": "OFFICIAL", "url": "config/company-zh-names-v1.json"}, {"id": "ZHWIKI", "url": "https://zh.wikipedia.org/ (zh-tw display title)"}, {"id": "WIKIDATA_LABEL", "url": "https://www.wikidata.org/ (zh-tw/zh-hant label)"}],
           "stats": {"listings": len(rows), "titles": len(titles), "rendered_this_run": parsed, "names": len(names), "ambiguous_dropped": amb}, "names": dict(sorted(names.items()))}
    return doc, cache

def write_json(path: Path, value: Any) -> None:
    atomic_write_bytes(path, json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), fsync_dir=False)

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--output", type=Path, default=OUTPUT); p.add_argument("--if-older-than-hours", type=float, default=0.0); p.add_argument("--max-parse", type=int, default=400)
    args = p.parse_args(argv); now = datetime.now(timezone.utc)
    try: cache = c if isinstance(c := json.loads(TITLE_CACHE.read_text(encoding="utf-8")), dict) else {}
    except (OSError, ValueError): cache = {}
    try:
        prev = json.loads(args.output.read_text(encoding="utf-8"))
        age = (now - datetime.strptime(prev["generated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() / 3600
        pending = prev.get("stats", {}).get("rendered_this_run", 0) >= args.max_parse
    except (OSError, ValueError, KeyError, TypeError): age, pending = None, False
    if age is not None and age < args.if_older_than_hours and not pending: print(json.dumps({"status": "SKIPPED_FRESH", "age_hours": round(age, 1)})); return 0
    try: doc, cache = build(now=now, cache=cache, max_parse=args.max_parse, checkpoint=lambda v: write_json(TITLE_CACHE, v))
    except Exception as err: print(json.dumps({"status": "FAILED", "error": f"{type(err).__name__}: {str(err)[:160]}"})); return 1
    for path, val in ((TITLE_CACHE, cache), (args.output, doc)): write_json(path, val)
    print(json.dumps({"status": "OK", **doc["stats"]})); return 0

if __name__ == "__main__": sys.exit(main())
