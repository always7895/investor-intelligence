#!/usr/bin/env python3
"""v3.4.5 (T02) seal-time pre-joined Top20 and company card view models."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any
import core_primitives as cp

VM_TOP20_KEY, VM_COMPANY_KEY, VM_COMPANY_DEEP_KEY = "v213:vm:top20:v1", "v213:vm:company:v1", "v213:vm:company-deep:v1"
VM_COMPANY_SHARD_KEYS = ("v213:vm:company:v1", "v213:vm:company:v1:s1", "v213:vm:company:v1:s2", "v213:vm:company:v1:s3", "v213:vm:company:v1:s4")
VM_TOP20_SCHEMA, VM_COMPANY_SCHEMA, VM_COMPANY_DEEP_SCHEMA = "V345_TOP20_VIEW_MODEL_V1", "V345_COMPANY_VIEW_MODEL_V1", "V351_COMPANY_DEEP_VIEW_MODEL_V1"
ROW_METRICS = ("roic", "dr", "fm", "r2", "pc")
VM_BLOB_MAX_BYTES, COMPANY_SHARD_MAX_BYTES, COMPANY_SHARDS, COMPANY_ROUTE = 100_000, 60_000, 3, "fnv1a32"
COMPANY_SHARD_SAFE_PREFLIGHT_BYTES, COMPANY_SHARD_HARD_LIMIT_BYTES, COMPANY_SHARDS_MAX = 58_500, 59_500, COMPANY_SHARDS
OPTION_SHARD_KEYS = ("v213:options:v2", "v213:options:v2:s1", "v213:options:v2:s2", "v213:options:v2:s3", "v213:options:v2:s4")
PX_WITHDRAWN = "模型試算暫停：未通過橫斷面校準"
QUOTE_MAX_AGE, QUOTE_ROW_MAX_AGE = timedelta(days=4), timedelta(days=7)

def company_shard_of(symbol: str, shard_count: int) -> int:
    h = 0x811C9DC5
    for byte in symbol.upper().encode("utf-8"):
        h = ((h ^ byte) * 0x01000193) & 0xFFFFFFFF
    return (h >> 16) % shard_count

def _jd(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

def _sha256(raw: str) -> str:
    return cp.sha256_hex(raw)

def option_shard_index(option_lazy: dict[str, str] | None) -> dict[str, str]:
    index: dict[str, str] = {}
    if not isinstance(option_lazy, dict): return index
    for sk in OPTION_SHARD_KEYS:
        body = option_lazy.get(sk)
        if not isinstance(body, str) or not body: continue
        try: doc = json.loads(body)
        except ValueError: continue
        opts = doc.get("options") if isinstance(doc, dict) else None
        if not isinstance(opts, dict): continue
        for t, cycles in opts.items():
            up = str(t).upper()
            if up not in index and isinstance(cycles, dict) and any(isinstance(cycles.get(p), dict) and "unavailable" not in cycles[p] for p in ("weekly", "monthly")):
                index[up] = sk
    return index

def _clean_zh(entry: Any) -> list[str] | None:
    if isinstance(entry, (list, tuple)) and len(entry) == 2 and all(isinstance(x, str) for x in entry) and 0 < len(entry[0]) <= 40 and 0 < len(entry[1]) <= 24:
        return [entry[0], entry[1]]
    return None

def english_name_fallback(zh: dict[str, list[str]], tickers: list[str], identity: Any, key_of, lookup: Any = None, sec_titles: dict[str, str] | None = None) -> dict[str, list[str]]:
    out, up_tickers = dict(zh), {x.upper() for x in tickers}
    ok = lambda n: isinstance(n, str) and 0 < len(n.strip()) <= 40
    try:
        want = {key_of(t): t.upper() for t in tickers if t.upper() not in out}
        for shard in identity["symbol_shards"].values():
            for row in shard["rows"]:
                t = want.get(f"{row[2]}:{row[0]}")
                if t and t not in out and ok(row[4]): out[t] = [row[4].strip(), "EN"]
    except (KeyError, TypeError, AttributeError, IndexError): pass
    try:
        for row in lookup["rows"]:
            t = str(row["s"]).upper()
            if t in up_tickers and t not in out and ok(row.get("n")): out[t] = [row["n"].strip(), "EN"]
    except (KeyError, TypeError, AttributeError): pass
    for t in (x.upper() for x in tickers):
        name = (sec_titles or {}).get(t)
        if t not in out and ok(name): out[t] = [name.strip().title() if name.strip().isupper() else name.strip(), "EN"]
    return out

def _num(v: Any) -> bool: return cp.finite_float(v) is not None

def _slim(part: Any) -> Any:
    if not isinstance(part, dict): return part
    out = {k: v for k, v in part.items() if k != "tried" and not (k == "m6_note" and v is None)}
    return {k: int(v) if k in ("m12", "m6") and isinstance(v, float) and v.is_integer() and abs(v) < 1e15 else v for k, v in out.items()}

def card_block(block: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(block, dict) or not isinstance(block.get("px"), dict): return block
    cov = block.get("cov")
    return {**block, "rev": _slim(block.get("rev")), "ord": _slim(block.get("ord")), "px": {"v": None, "reason": PX_WITHDRAWN},
            **({"cov": {**cov, "px": [0, cov["px"][1]]}} if isinstance(cov, dict) and isinstance(cov.get("px"), list) and len(cov["px"]) == 2 else {})}

def _pg_ok(pg: Any) -> bool:
    return (isinstance(pg, list) and len(pg) in (4, 5) and pg[0] in ("A", "B") and _num(pg[1]) and -100 < pg[1] < 100_000 and (len(pg) == 4 or pg[4] == "V")
            and all(x is None or (_num(x) and -100 < x < 100_000) for x in pg[2:4]) and (pg[2] is None) == (pg[3] is None) and (pg[2] is None or pg[2] <= pg[1] <= pg[3]))

def compact_estimate(block: dict[str, Any]) -> dict[str, Any] | None:
    block = card_block(block)
    rev, order = block.get("rev") or {}, block.get("ord") or {}
    fy, pp, pg, pot, ph = rev.get("fy"), block.get("pp"), block.get("pg"), block.get("pot"), block.get("ph")
    try:
        return {
            "rev": [rev["lv"], rev["ccy"], rev["m12"]] if rev.get("lv") else None,
            "ord": [order["lv"], order["ccy"], order["m12"]] if order.get("lv") else None, "px": None,
            **({"rg": rev["g12"]} if rev.get("lv") and _num(rev.get("g12")) and abs(rev["g12"]) < 100_000 else {}),
            **({"fy": [fy[0], fy[1], fy[2]]} if not rev.get("lv") and isinstance(fy, list) and len(fy) == 3 and _num(fy[0]) and abs(fy[0]) < 100_000 and fy[1] in ("T", "Q", "Y", "X", "M", "C") and fy[2] in ("CAP", "INV", "MEM", "STALE") else {}),
            **({"pp": pp[0]} if isinstance(pp, list) and len(pp) == 2 and _num(pp[0]) and 0 <= pp[0] <= 100 else {}),
            **({"pk": 1} if block.get("pk") == 1 and isinstance(pp, list) and len(pp) == 2 else {}),
            **({"pw": pp[1]} if isinstance(pp, list) and len(pp) == 2 and type(pp[1]) is int and 1 <= pp[1] < 100 else {}),
            **({"pg": list(pg)} if _pg_ok(pg) else {}),
            **({"ph": [ph[0], ph[1]]} if isinstance(ph, list) and len(ph) == 2 and ph[0] in ("CAP", "INV", "MEM") and _num(ph[1]) and -100 < ph[1] < 100_000 and _pg_ok(pg) else {}),
            **({"pt": [pot[0], pot[1]]} if isinstance(pot, list) and len(pot) == 2 and all(isinstance(x, str) for x in pot) else {}),
            **({"oc": {"CAP": 1, "INV": 2, "MEM": 3}[order["hd"]]} if order.get("cap") is True and order.get("lv") and order.get("hd") in ("CAP", "INV", "MEM") else {}),
        }
    except (KeyError, IndexError, TypeError):
        return None

def compact_quote(row: Any) -> dict[str, Any] | None:
    try:
        if row.get("price_state") != "QUOTED": return None
        q: dict[str, Any] = {"p": float(f"{float(row['price']):.6g}"), "c": str(row["currency"]), "d": str(row["asof"])}
        for k, f in (("mc", "market_cap_usd"), ("r6", "ret_6m"), ("r1", "ret_1y")):
            if (v := cp.finite_float(row.get(f))) is not None: q[k] = round(v) if k == "mc" else round(v * 100, 1)
        if isinstance(row.get("outlier_note"), str) and 0 < len(row["outlier_note"]) <= 60: q["on"] = row["outlier_note"]
        return q if q["p"] > 0 else None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None

def quote_map(price_doc: dict[str, Any] | None, tickers: list[str], now: datetime) -> dict[str, dict[str, Any]] | None:
    if not isinstance(price_doc, dict) or not isinstance(price_doc.get("symbols"), dict): return None
    ts = cp.parse_utc_iso(str(price_doc.get("generated_at") or ""), strict_z=True)
    if ts is None or not timedelta(minutes=-5) <= (now - ts) <= QUOTE_MAX_AGE: return None
    out: dict[str, dict[str, Any]] = {}
    for t in tickers:
        up = t.upper(); row = price_doc["symbols"].get(up); q = compact_quote(row)
        d = cp.parse_iso_day(q["d"]) if q else None
        if q and d is None: q = None
        if q and (now - datetime.combine(d, datetime.min.time(), tzinfo=ts.tzinfo)) > QUOTE_ROW_MAX_AGE:
            out[up] = {"nq": "QUOTE_STALE"}
        else:
            out[up] = {"q": q} if q else {"nq": (str(row.get("reason") or row.get("status") or "NO_QUOTE") if isinstance(row, dict) else "NOT_IN_PRICE_CACHE")[:40]}
    return out

def row_mx(card_mx: dict[str, Any] | None) -> dict[str, Any]:
    out = {k: (v[0] if isinstance(v, list) else v) for k in ROW_METRICS if isinstance((v := (card_mx or {}).get(k)), (list, str))}
    since = (card_mx or {}).get("r2s")
    if isinstance(since, list) and len(since) == 3:
        try: out["r2s"] = [since[0], (date.fromisoformat(since[1]) - date.fromisoformat(since[2])).days]
        except (TypeError, ValueError): pass
    return out

def build_top20_view_model(report: dict[str, Any], *, report_sha256: str, option_index: dict[str, str],
                           zh_names: dict[str, list[str]] | None = None, ladders: dict[str, Any] | None = None,
                           quotes: dict[str, dict[str, Any]] | None = None, badges: dict[str, list[str]] | None = None,
                           metrics: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    cov, zm = report["coverage"], zh_names or {}
    rows = [{
        "rank": int(r["rank"]), "ticker": (t := str(r["ticker"]).upper()), "score": float(r["score"]),
        "original_layer": str(r["original_layer"]), "revenue_yoy": float(r["revenue_yoy"]),
        "net_income_margin": None if r.get("net_income_margin") is None else float(r["net_income_margin"]),
        "annual_revenue_usd": float(r["annual_revenue_usd"]), "prior_annual_revenue_usd": float(r["prior_annual_revenue_usd"]),
        "filed": str(r["filed"]), "period_end": str(r["period_end"]), "price_state": "NO_QUOTE",
        "has_option_card": (sh := option_index.get(t)) is not None, "option_shard": sh, "name_zh": _clean_zh(zm.get(t)),
        **(quotes or {}).get(t, {}),
        **({"bd": (badges or {})[t]} if (badges or {}).get(t) else {}),
        **({"mx": rmx} if (rmx := row_mx((metrics or {}).get(t))) else {}),
        **({"est": est} if isinstance((ladders or {}).get(t), dict) and (est := compact_estimate(ladders[t])) is not None else {}),
    } for r in report["ranks"]]
    return {
        "schema": VM_TOP20_SCHEMA, "generated_at": str(report["generated_at"]), "report_sha256": report_sha256, "price_state": "NO_QUOTE",
        "coverage": {
            "frozen_industry_layer_count": int(cov["frozen_industry_layer_count"]), "screened_symbol_count": int(cov["screened_symbol_count"]),
            "sec_listing_identity_count": int(cov["sec_listing_identity_count"]), "annual_two_period_sec_bound_count": int(cov["annual_two_period_sec_bound_count"]),
            "latest_annual_filed_at": str(cov["latest_annual_filed_at"]), "latest_annual_period_end": str(cov["latest_annual_period_end"]),
            "sec_identity_retrieved_at": str(cov["sec_identity_retrieved_at"]), "sec_annual_retrieved_at": str(cov["sec_annual_retrieved_at"]),
        },
        "rows": rows,
    }

def _company_card_entry(row: dict[str, Any], rr: dict[str, Any] | None, option_index: dict[str, str],
                        zm: dict[str, list[str]], quotes: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    t = str(row["ticker"]).upper(); sh = option_index.get(t)
    card: dict[str, Any] = {
        "ticker": t, "state": str(row["state"]), "price_state": "NO_QUOTE", "has_option_card": sh is not None, "option_shard": sh,
        "name_zh": _clean_zh(zm.get(t)), "rank": int(rr["rank"]) if rr else None, "score": float(rr["score"]) if rr else None,
        "original_layer": str(rr["original_layer"]) if rr else None,
        "annual_revenue_usd": float(rr["annual_revenue_usd"]) if rr else None,
        "prior_annual_revenue_usd": float(rr["prior_annual_revenue_usd"]) if rr else None, **(quotes or {}).get(t, {}),
    }
    if row.get("exchange"): card["exchange"] = str(row["exchange"])
    if row["state"] == "SEC_10K_TWO_YEAR_BOUND":
        card.update({"revenue_yoy": float(row["revenue_yoy"]), "net_income_margin": None if row.get("net_income_margin") is None else float(row["net_income_margin"]),
                     "filed": str(row["filed"]), "period_end": str(row["period_end"])})
    return card

def _trim_lookup(lookup: dict[str, Any] | None, limit: int) -> dict[str, Any] | None:
    if not isinstance(lookup, dict) or not isinstance(lookup.get("rows"), list) or len(lookup["rows"]) <= limit:
        return lookup
    rows = [r for r in lookup["rows"] if isinstance(r, dict)]
    pri = [r for r in rows if r.get("cv") or str(r.get("src") or "").startswith(("REVIEWED", "UNIVERSE", "ID_SHARD"))]
    rest = [r for r in rows if not (r.get("cv") or str(r.get("src") or "").startswith(("REVIEWED", "UNIVERSE", "ID_SHARD")))]
    buckets: dict[str, list[dict[str, Any]]] = {}
    for r in rest:
        buckets.setdefault(str(r.get("k") or ""), []).append(r)
    kept = list(pri[:limit])
    while len(kept) < limit and any(buckets.values()):
        for mkt in list(buckets):
            if buckets[mkt] and len(kept) < limit:
                kept.append(buckets[mkt].pop(0))
            if not buckets[mkt]:
                buckets.pop(mkt, None)
    return {**lookup, "rows": sorted(kept, key=lambda r: str(r.get("s") or ""))}


def _strip_sr(cards: dict[str, Any], keys: tuple[str, ...]) -> None:
    for c in cards.values():
        if isinstance(sr := c.get("sr"), dict):
            c["sr"] = {k: v for k, v in sr.items() if k not in keys}
            if not c["sr"]: c.pop("sr", None)

def _shard_dicts(meta_base: dict[str, Any], all_cards: dict[str, Any], lookup: dict[str, Any] | None, evicted: dict[str, dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    groups: list[dict[str, Any]] = [{} for _ in range(COMPANY_SHARDS)]
    for t, c in all_cards.items(): groups[company_shard_of(t, COMPANY_SHARDS)][t] = {**c, **({"sr": dict(c["sr"])} if isinstance(c.get("sr"), dict) else {})}
    out: dict[str, dict[str, Any]] = {}
    for idx, cards in enumerate(groups):
        m = {**meta_base, "route": COMPANY_ROUTE, "shard_index": idx, "shard_count": COMPANY_SHARDS, "cards": cards,
             "evicted": {s: r for s, r in (evicted or {}).items() if company_shard_of(s, COMPANY_SHARDS) == idx}}
        if idx == 0 and lookup: m["lk"] = lookup
        elif idx and (own := [r for r in (lookup or {}).get("rows", []) if company_shard_of(str(r.get("s", "")), COMPANY_SHARDS) == idx]):
            m["lk"] = {**lookup, "rows": own}
        out[VM_COMPANY_SHARD_KEYS[idx]] = m
    return out

def _set_shard_lk(shards: dict[str, dict[str, Any]], lookup: dict[str, Any] | None) -> None:
    for idx, k in enumerate(VM_COMPANY_SHARD_KEYS[:COMPANY_SHARDS]):
        shards[k].pop("lk", None)
        if idx == 0 and lookup: shards[k]["lk"] = lookup
        elif idx and (own := [r for r in (lookup or {}).get("rows", []) if company_shard_of(str(r.get("s", "")), COMPANY_SHARDS) == idx]):
            shards[k]["lk"] = {**lookup, "rows": own}

def build_company_view_models(report: dict[str, Any], *, report_sha256: str, option_index: dict[str, str],
                              zh_names: dict[str, list[str]] | None = None, ladders: dict[str, Any] | None = None,
                              quotes: dict[str, dict[str, Any]] | None = None, lookup: dict[str, Any] | None = None,
                              deep: dict[str, dict[str, Any]] | None = None, metrics: dict[str, dict[str, Any]] | None = None,
                              u4: dict[str, dict[str, Any]] | None = None, evicted: dict[str, dict[str, Any]] | None = None,
                              serenity: dict[str, dict[str, Any]] | None = None) -> dict[str, str]:
    kw = dict(report_sha256=report_sha256, option_index=option_index, zh_names=zh_names, evicted=evicted)
    plain = _company_blobs(report, **kw)
    if not plain: raise ValueError("COMPANY_SHARD_SIZE_EXCEEDED")
    trials = [
        (ladders, quotes, lookup, deep, metrics, serenity),
        (ladders, quotes, lookup, None, metrics, serenity),
        (ladders, quotes, lookup, None, metrics, None),
        (ladders, quotes, None, None, metrics, serenity),
        (ladders, quotes, None, None, metrics, None),
        (ladders, quotes, lookup, None, None, None),
        (ladders, quotes, None, None, None, None),
        (ladders, None, None, None, None, None),
        (None, quotes, None, None, None, None),
    ]
    for rl, rq, rlk, rd, rmx, rsr in trials:
        if (rl or rq or rlk or rd or rmx or rsr) and (rich := _company_blobs(report, **kw, ladders=rl, quotes=rq, lookup=rlk, deep=rd, metrics=rmx, u4=u4 if rmx else None, serenity=rsr)):
            return rich
    return plain

def build_company_deep(report: dict[str, Any], deep: dict[str, dict[str, Any]] | None, extra_tickers: set[str] | None = None) -> str:
    known = {str(r["ticker"]).upper() for r in report["universe"]} | {t.upper() for t in (extra_tickers or ())}
    cards = {t.upper(): dc for t, dc in sorted((deep or {}).items()) if t.upper() in known and isinstance(dc, dict) and dc}
    body = _jd({"schema": VM_COMPANY_DEEP_SCHEMA, "as_of": str(report["generated_at"])[:10], "cards": cards}) if cards else ""
    return body if body and len(body.encode("utf-8")) <= VM_BLOB_MAX_BYTES else ""

def _company_blobs(report: dict[str, Any], *, report_sha256: str, option_index: dict[str, str], zh_names: dict[str, list[str]] | None = None,
                   ladders: dict[str, Any] | None = None, quotes: dict[str, dict[str, Any]] | None = None, lookup: dict[str, Any] | None = None,
                   deep: dict[str, dict[str, Any]] | None = None, metrics: dict[str, dict[str, Any]] | None = None,
                   u4: dict[str, dict[str, Any]] | None = None, evicted: dict[str, dict[str, Any]] | None = None,
                   serenity: dict[str, dict[str, Any]] | None = None, raise_on_exceed: bool = False) -> dict[str, str]:
    zm, ranks = zh_names or {}, {str(r["ticker"]).upper(): r for r in report["ranks"]}
    all_cards = {str(r["ticker"]).upper(): _company_card_entry(r, ranks.get(str(r["ticker"]).upper()), option_index, zm, quotes)
                 for r in sorted(report["universe"], key=lambda it: str(it["ticker"]).upper())}
    for field, src, xf in (("estimate_ladders", ladders, card_block), ("dc", deep, None), ("mx", metrics, None), ("u4", u4, None), ("sr", serenity, None)):
        for t, v in (src or {}).items():
            if t.upper() in all_cards and isinstance(v, dict) and (field == "estimate_ladders" or v):
                all_cards[t.upper()][field] = xf(v) if xf else v
    meta_base = {"schema": VM_COMPANY_SCHEMA, "generated_at": str(report["generated_at"]), "report_sha256": report_sha256,
                 "price_state": "NO_QUOTE", "sec_annual_retrieved_at": str(report["coverage"]["sec_annual_retrieved_at"])}
    single = _jd({**meta_base, **({"lk": lookup} if lookup else {}), "shard_index": 0, "shard_count": 1, "cards": all_cards, **({"evicted": evicted} if evicted else {})})
    if len(single.encode("utf-8")) <= COMPANY_SHARD_SAFE_PREFLIGHT_BYTES: return {VM_COMPANY_KEY: single}
    shards = _shard_dicts(meta_base, all_cards, lookup, evicted)
    over = lambda b, lim=COMPANY_SHARD_SAFE_PREFLIGHT_BYTES: [k for k, v in b.items() if len(v.encode("utf-8")) > lim]
    bodies = {k: _jd(m) for k, m in shards.items()}
    for stage in (("rt", "vg", "lc"), ("fq", "ue")):
        for k in over(bodies): _strip_sr(shards[k]["cards"], stage); bodies[k] = _jd(shards[k])
    if over(bodies) and isinstance(lookup, dict) and isinstance(lookup.get("rows"), list):
        for cap in (120, 80, 50):
            if len(lookup["rows"]) <= cap: continue
            _set_shard_lk(shards, _trim_lookup(lookup, cap)); bodies = {k: _jd(m) for k, m in shards.items()}
            if not over(bodies): break
    if not over(bodies, COMPANY_SHARD_HARD_LIMIT_BYTES): return bodies
    if raise_on_exceed: raise ValueError("COMPANY_SHARD_SIZE_EXCEEDED")
    return {}

def build_view_model_lazy(report: dict[str, Any], *, report_body: str, option_lazy: dict[str, str] | None = None,
                          zh_names: dict[str, list[str]] | None = None, ladders: dict[str, Any] | None = None,
                          extras: dict[str, Any] | None = None, quotes: dict[str, dict[str, Any]] | None = None,
                          lookup: dict[str, Any] | None = None, deep: dict[str, dict[str, Any]] | None = None,
                          badges: dict[str, list[str]] | None = None, metrics: dict[str, dict[str, Any]] | None = None,
                          split: bool = False, u4: dict[str, dict[str, Any]] | None = None, evicted: dict[str, dict[str, Any]] | None = None,
                          serenity: dict[str, dict[str, Any]] | None = None, deep_extra: set[str] | None = None) -> dict[str, str]:
    try:
        rsha, opt_idx = _sha256(report_body), option_shard_index(option_lazy)
        cblobs = build_company_view_models(report, report_sha256=rsha, option_index=opt_idx, zh_names=zh_names, ladders=ladders,
                                           quotes=quotes, lookup=lookup, deep=None if split else deep, metrics=metrics, u4=u4, evicted=evicted, serenity=serenity)
        if not cblobs: return {}
        if split and (deep_body := build_company_deep(report, deep, extra_tickers=deep_extra)): cblobs[VM_COMPANY_DEEP_KEY] = deep_body
        if deep and (not split or not cblobs.get(VM_COMPANY_DEEP_KEY)) and not any('"dc":' in b for b in cblobs.values()): badges = None
        for rl, rex, rq, rb, rmx in ((ladders, extras, quotes, badges, metrics), (ladders, None, quotes, badges, metrics), (ladders, None, quotes, None, metrics),
                                     (None, None, quotes, None, metrics), (None, None, quotes, None, None), (None, None, None, None, None)):
            top = _jd({**build_top20_view_model(report, report_sha256=rsha, option_index=opt_idx, zh_names=zh_names, ladders=rl, quotes=rq, badges=rb, metrics=rmx), **(rex or {})})
            if len(top.encode("utf-8")) <= VM_BLOB_MAX_BYTES: return {VM_TOP20_KEY: top, **cblobs}
        return {}
    except Exception:
        return {}
