#!/usr/bin/env python3
"""v3.4.5 (T02) seal-time pre-joined Top20 and company card view models.

Pre-joins report ranks, universe rows, sealed option-shard availability and
sourced Chinese names at seal time into compact <= 100 KB lazy blobs
(``v213:vm:top20:v1`` and ``v213:vm:company:v1[:s1..s4]``) cryptographically
bound to ``v213:top20-report:latest`` via ``report_sha256``. The Worker can
then render cards with O(1) lookup and zero joins or report scans.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

VM_TOP20_KEY = "v213:vm:top20:v1"
VM_COMPANY_KEY = "v213:vm:company:v1"
VM_COMPANY_SHARD_KEYS = (
    "v213:vm:company:v1",
    "v213:vm:company:v1:s1",
    "v213:vm:company:v1:s2",
    "v213:vm:company:v1:s3",
    "v213:vm:company:v1:s4",
)
VM_COMPANY_DEEP_KEY = "v213:vm:company-deep:v1"   # v3.5.1 (M2): the sourced deep blocks (dc) of every card, sealed beside the company core blobs
VM_TOP20_SCHEMA = "V345_TOP20_VIEW_MODEL_V1"
VM_COMPANY_SCHEMA = "V345_COMPANY_VIEW_MODEL_V1"
VM_COMPANY_DEEP_SCHEMA = "V351_COMPANY_DEEP_VIEW_MODEL_V1"
ROW_METRICS = ("roic", "dr", "fm", "r2", "pc")   # the metrics a Top20 row carries (value or named reason only; the card keeps [value, period end, filed])
VM_BLOB_MAX_BYTES = 100_000
COMPANY_SHARD_MAX_BYTES = 60_000   # v3.5.8 O3: each company shard; the blob was ~82 KB at 61 names and a larger pool (<= 65 names, more fields) would pass 100 KB
COMPANY_SHARDS = 3                 # v3.5.8 O3: FIXED shard count of a split (a symbol never changes shard when the pool grows or shrinks); the cadence budget reserves exactly this many company keys
COMPANY_SHARDS_MAX = COMPANY_SHARDS
COMPANY_ROUTE = "fnv1a32"          # meta `route` of a hash-routed split: the Worker reads ONE shard, fnv1a32(symbol) % shard_count


def company_shard_of(symbol: str, shard_count: int) -> int:
    """Deterministic shard of an uppercase symbol (FNV-1a over UTF-8, 32 bit). cloud/src/v213/v345-view-models.ts companyShardOf is the same function."""
    h = 0x811C9DC5
    for byte in symbol.upper().encode("utf-8"):
        h = ((h ^ byte) * 0x01000193) & 0xFFFFFFFF
    return (h >> 16) % shard_count   # the high half: the low bit of FNV-1a is only the parity of the input bytes
OPTION_SHARD_KEYS = (
    "v213:options:v2",
    "v213:options:v2:s1",
    "v213:options:v2:s2",
    "v213:options:v2:s3",
    "v213:options:v2:s4",
)


def _jd(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _sha256(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def option_shard_index(option_lazy: dict[str, str] | None) -> dict[str, str]:
    """Map uppercase ticker -> logical option shard key from already-sealed option bodies."""
    index: dict[str, str] = {}
    if not isinstance(option_lazy, dict):
        return index
    for shard_key in OPTION_SHARD_KEYS:
        body = option_lazy.get(shard_key)
        if not isinstance(body, str) or not body:
            continue
        try:
            doc = json.loads(body)
        except ValueError:
            continue
        options = doc.get("options") if isinstance(doc, dict) else None
        if not isinstance(options, dict):
            continue
        for ticker, cycles in options.items():
            up = str(ticker).upper()
            if up in index or not isinstance(cycles, dict):
                continue
            has_live = any(
                isinstance(cycles.get(period), dict) and "unavailable" not in cycles[period]
                for period in ("weekly", "monthly")
            )
            if has_live:
                index[up] = shard_key
    return index


def _clean_zh(entry: Any) -> list[str] | None:
    if (
        isinstance(entry, (list, tuple))
        and len(entry) == 2
        and isinstance(entry[0], str)
        and isinstance(entry[1], str)
        and 0 < len(entry[0]) <= 40
        and 0 < len(entry[1]) <= 24
    ):
        return [entry[0], entry[1]]
    return None


def english_name_fallback(zh: dict[str, list[str]], tickers: list[str], identity: Any, key_of, lookup: Any = None, sec_titles: dict[str, str] | None = None) -> dict[str, list[str]]:
    """v3.5.7 N7: a ticker with no Chinese name takes its English listing name in the name slot, source word 「EN」: the identity shards first (the SEC company_tickers title and the exchange feeds'
    issuer names), then the T13 non-US lookup rows (`lookup` = {"rows": [{"s": symbol, "n": name}]}). `key_of` = build_zh_names.listing_key. Never raises; a name that is not 1-40 characters is not used."""
    out = dict(zh)
    ok = lambda n: isinstance(n, str) and 0 < len(n.strip()) <= 40  # noqa: E731
    try:
        want = {key_of(t): t.upper() for t in tickers if t.upper() not in out}
        for shard in identity["symbol_shards"].values():
            for row in shard["rows"]:
                t = want.get(f"{row[2]}:{row[0]}")
                if t and t not in out and ok(row[4]):
                    out[t] = [row[4].strip(), "EN"]
    except (KeyError, TypeError, AttributeError, IndexError):
        pass
    try:
        for row in lookup["rows"]:
            t = str(row["s"]).upper()
            if t in {x.upper() for x in tickers} and t not in out and ok(row.get("n")):
                out[t] = [row["n"].strip(), "EN"]
    except (KeyError, TypeError, AttributeError):
        pass
    for t in (x.upper() for x in tickers):   # v3.5.8 U10: the SEC company_tickers title (APLD LEU NBIS SEI have no row in the identity shards)
        name = (sec_titles or {}).get(t)
        if t not in out and ok(name):
            out[t] = [name.strip().title() if name.strip().isupper() else name.strip(), "EN"]
    return out


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v


PX_WITHDRAWN = "模型試算暫停：未通過橫斷面校準"   # the reason an old Worker prints in place of the 12M model return (<= 60 chars)


def _slim(part: Any) -> Any:
    """Size only: no reader of a sealed card uses `tried` (the ladder's own audit trail), `an` is kept (the T16 scorecard reads it), a null m6_note says nothing, and an integral float prints as an integer."""
    if not isinstance(part, dict):
        return part
    out = {k: v for k, v in part.items() if k != "tried" and not (k == "m6_note" and v is None)}   # `an` stays: estimate_scorecard.seal_blocks / rows_from_block read it
    return {k: int(v) if k in ("m12", "m6") and isinstance(v, float) and v.is_integer() and abs(v) < 1e15 else v for k, v in out.items()}


def card_block(block: dict[str, Any]) -> dict[str, Any]:
    """v3.5.4: the card-facing form of an estimate_ladders block. The 12M model price return is withdrawn here, so EVERY reader (this round's and the 3.5.1 to 3.5.3 Workers) gets a named
    reason and no figure: px keeps its computation in estimate_ladders but is never sealed.
    shortcut: unvalidated point return (P/S mean reversion x capped growth, under 20 independent backtest windows); re-enable only after a cross-sectional calibration passes.
    Not a bug (owner Amendment U4, v3.5.7): the V352_UX path shows 股價成長預估 12M as the separate keys pg / ph (method A re-exposes the ladder's h12 inside pg); px itself stays withdrawn for every old reader."""
    if not isinstance(block, dict) or not isinstance(block.get("px"), dict):
        return block
    cov = block.get("cov")
    return {**block, "rev": _slim(block.get("rev")), "ord": _slim(block.get("ord")), "px": {"v": None, "reason": PX_WITHDRAWN},
            **({"cov": {**cov, "px": [0, cov["px"][1]]}} if isinstance(cov, dict) and isinstance(cov.get("px"), list) and len(cov["px"]) == 2 else {})}


def _pg_ok(pg: Any) -> bool:
    return (isinstance(pg, list) and len(pg) in (4, 5) and pg[0] in ("A", "B") and _num(pg[1]) and -100 < pg[1] < 100_000 and (len(pg) == 4 or pg[4] == "V")
            and all(x is None or (_num(x) and -100 < x < 100_000) for x in pg[2:4]) and (pg[2] is None) == (pg[3] is None) and (pg[2] is None or pg[2] <= pg[1] <= pg[3]))


def compact_estimate(block: dict[str, Any]) -> dict[str, Any]:
    """The one-line Top20 form of an estimate_ladders block: [level, ccy, 12M] for revenue and orders (price is always None since v3.5.4).
    Plus `rg` = the revenue ladder's own g12, as the ladder has it (the Worker formats it for the Top20 card and the company card alike). It is a separate key on purpose:
    the v3.5.1 reader validates the shape of `rev` and drops the whole row estimate when it is not exactly three elements, but it ignores a key it does not know.
    v3.5.4: `px` is always None (the model return is withdrawn, see card_block; `pb` and `ph` of v3.5.3 are gone with it). Additive keys the older readers ignore: `fy` = [reported revenue YoY %, "T" or "Q", why
    the estimate is withheld] when the revenue estimate is withheld as capped or cyclical, and `pp` = the P/S percentile (0-100) within the name's own two years."""
    block = card_block(block)
    rev, order = block.get("rev") or {}, block.get("ord") or {}
    fy, pp, pg, pot, ph = rev.get("fy"), block.get("pp"), block.get("pg"), block.get("pot"), block.get("ph")
    try:
        return {
            "rev": [rev["lv"], rev["ccy"], rev["m12"]] if rev.get("lv") else None,
            "ord": [order["lv"], order["ccy"], order["m12"]] if order.get("lv") else None,
            "px": None,   # v3.5.4: the 12M model return is withdrawn (card_block); pb and ph left with it
            **({"rg": rev["g12"]} if rev.get("lv") and isinstance(rev.get("g12"), (int, float)) and not isinstance(rev.get("g12"), bool) and abs(rev["g12"]) < 100_000 else {}),
            # v3.5.4 additive facts: fy = reported YoY [percent, "T" or "Q", why the estimate is withheld], pp = P/S percentile in its own 2y (0-100)
            **({"fy": [fy[0], fy[1], fy[2]]} if not rev.get("lv") and isinstance(fy, list) and len(fy) == 3 and _num(fy[0]) and abs(fy[0]) < 100_000 and fy[1] in ("T", "Q", "Y", "X", "M", "C") and fy[2] in ("CAP", "INV", "MEM", "STALE") else {}),
            **({"pp": pp[0]} if isinstance(pp, list) and len(pp) == 2 and _num(pp[0]) and 0 <= pp[0] <= 100 else {}),
            # v3.5.7 additive keys (older readers ignore them): pw = weeks behind pp, pg = [method "A"|"B", base %, low %, high %] (股價成長預估 12M), pt = [level, trend] (成長潛力 from the pool), oc = 1/2/3 when the order L5 ran on the held growth (CAP, INV, MEM)
            **({"pk": 1} if block.get("pk") == 1 and isinstance(pp, list) and len(pp) == 2 else {}),   # v3.5.8 U2: pp is the percentile of the price itself
            **({"pw": pp[1]} if isinstance(pp, list) and len(pp) == 2 and isinstance(pp[1], int) and not isinstance(pp[1], bool) and 1 <= pp[1] < 100 else {}),
            **({"pg": list(pg)} if _pg_ok(pg) else {}),
            **({"ph": [ph[0], ph[1]]} if isinstance(ph, list) and len(ph) == 2 and ph[0] in ("CAP", "INV", "MEM") and _num(ph[1]) and -100 < ph[1] < 100_000 and _pg_ok(pg) else {}),
            **({"pt": [pot[0], pot[1]]} if isinstance(pot, list) and len(pot) == 2 and all(isinstance(x, str) for x in pot) else {}),
            **({"oc": {"CAP": 1, "INV": 2, "MEM": 3}[order["hd"]]} if order.get("cap") is True and order.get("lv") and order.get("hd") in ("CAP", "INV", "MEM") else {}),
        }
    except (KeyError, IndexError, TypeError):
        return None   # one malformed block loses only its own row estimate, never the whole view model (R1-F13)


def compact_quote(row: Any) -> dict[str, Any] | None:
    """v3.4.8 (8a): [price, ccy, quote date, market cap USD, 6M and 1Y return in percent] of one QUOTED T05 symbol row; None when it is not quoted."""
    try:
        if row.get("price_state") != "QUOTED":
            return None
        quote: dict[str, Any] = {"p": float(f"{float(row['price']):.6g}"), "c": str(row["currency"]), "d": str(row["asof"])}
        for key, field in (("mc", "market_cap_usd"), ("r6", "ret_6m"), ("r1", "ret_1y")):
            value = row.get(field)
            if isinstance(value, (int, float)) and value == value and abs(value) != float("inf"):
                quote[key] = round(value) if key == "mc" else round(value * 100, 1)
        if isinstance(row.get("outlier_note"), str) and 0 < len(row["outlier_note"]) <= 60:
            quote["on"] = row["outlier_note"]   # v3.5.8 U7: 「含 YYYY-MM-DD 單日 +N%，已查核」, the unexplained one-day jump the masked returns stay clear of
        return quote if quote["p"] > 0 else None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


QUOTE_MAX_AGE = timedelta(days=4)   # the same limit as the sealed price shards (build_t05_prices_fx.MAX_CACHE_AGE)
QUOTE_ROW_MAX_AGE = timedelta(days=7)   # R1 F04: a symbol whose last bar is older (halted, delisted) is not shown as a current quote


def quote_map(price_doc: dict[str, Any] | None, tickers: list[str], now: datetime) -> dict[str, dict[str, Any]] | None:
    """{TICKER: {"q": quote} or {"nq": named reason}} from the T05 price cache document; None without a fresh document (rows keep the v3.4.7 shape)."""
    if not isinstance(price_doc, dict) or not isinstance(price_doc.get("symbols"), dict):
        return None
    try:
        age = now - datetime.strptime(str(price_doc["generated_at"]), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (KeyError, ValueError):
        return None
    if not timedelta(minutes=-5) <= age <= QUOTE_MAX_AGE:
        return None
    out: dict[str, dict[str, Any]] = {}
    for ticker in tickers:
        row = price_doc["symbols"].get(ticker.upper())
        quote = compact_quote(row)
        try:
            if quote and now - datetime.strptime(quote["d"], "%Y-%m-%d").replace(tzinfo=timezone.utc) > QUOTE_ROW_MAX_AGE:
                out[ticker.upper()] = {"nq": "QUOTE_STALE"}
                continue
        except ValueError:
            quote = None   # an unreadable quote date is not a quote
        out[ticker.upper()] = {"q": quote} if quote else {"nq": (str(row.get("reason") or row.get("status") or "NO_QUOTE") if isinstance(row, dict) else "NOT_IN_PRICE_CACHE")[:40]}
    return out


def row_mx(card_mx: dict[str, Any] | None) -> dict[str, Any]:
    """The Top20 row form of a card's metrics: {key: value | named reason}; the period end and filing stay on the company card."""
    out = {k: (v[0] if isinstance(v, list) else v) for k in ROW_METRICS if isinstance((v := (card_mx or {}).get(k)), (list, str))}
    since = (card_mx or {}).get("r2s")   # v3.5.7 N1: [value, days since the first close] (the card keeps [value, last day, first day])
    if isinstance(since, list) and len(since) == 3:
        try:
            out["r2s"] = [since[0], (date.fromisoformat(since[1]) - date.fromisoformat(since[2])).days]
        except (TypeError, ValueError):
            pass
    return out


def build_top20_view_model(
    report: dict[str, Any],
    *,
    report_sha256: str,
    option_index: dict[str, str],
    zh_names: dict[str, list[str]] | None = None,
    ladders: dict[str, Any] | None = None,
    quotes: dict[str, dict[str, Any]] | None = None,
    badges: dict[str, list[str]] | None = None,
    metrics: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cov = report["coverage"]
    zh_map = zh_names or {}
    rows = []
    for row in report["ranks"]:
        ticker = str(row["ticker"]).upper()
        shard = option_index.get(ticker)
        rows.append({
            "rank": int(row["rank"]),
            "ticker": ticker,
            "score": float(row["score"]),
            "original_layer": str(row["original_layer"]),
            "revenue_yoy": float(row["revenue_yoy"]),
            "net_income_margin": None if row.get("net_income_margin") is None else float(row["net_income_margin"]),
            "annual_revenue_usd": float(row["annual_revenue_usd"]),
            "prior_annual_revenue_usd": float(row["prior_annual_revenue_usd"]),
            "filed": str(row["filed"]),
            "period_end": str(row["period_end"]),
            "price_state": "NO_QUOTE",
            "has_option_card": shard is not None,
            "option_shard": shard,
            "name_zh": _clean_zh(zh_map.get(ticker)),
            **(quotes or {}).get(ticker, {}),
            **({"bd": (badges or {})[ticker]} if (badges or {}).get(ticker) else {}),
            **({"mx": row_metrics} if (row_metrics := row_mx((metrics or {}).get(ticker))) else {}),
            **({"est": est} if isinstance((ladders or {}).get(ticker), dict) and (est := compact_estimate(ladders[ticker])) is not None else {}),
        })
    return {
        "schema": VM_TOP20_SCHEMA,
        "generated_at": str(report["generated_at"]),
        "report_sha256": report_sha256,
        "price_state": "NO_QUOTE",
        "coverage": {
            "frozen_industry_layer_count": int(cov["frozen_industry_layer_count"]),
            "screened_symbol_count": int(cov["screened_symbol_count"]),
            "sec_listing_identity_count": int(cov["sec_listing_identity_count"]),
            "annual_two_period_sec_bound_count": int(cov["annual_two_period_sec_bound_count"]),
            "latest_annual_filed_at": str(cov["latest_annual_filed_at"]),
            "latest_annual_period_end": str(cov["latest_annual_period_end"]),
            "sec_identity_retrieved_at": str(cov["sec_identity_retrieved_at"]),
            "sec_annual_retrieved_at": str(cov["sec_annual_retrieved_at"]),
        },
        "rows": rows,
    }


def _company_card_entry(
    row: dict[str, Any],
    rank_row: dict[str, Any] | None,
    option_index: dict[str, str],
    zh_map: dict[str, list[str]],
    quotes: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ticker = str(row["ticker"]).upper()
    shard = option_index.get(ticker)
    card: dict[str, Any] = {
        "ticker": ticker,
        "state": str(row["state"]),
        "price_state": "NO_QUOTE",
        "has_option_card": shard is not None,
        "option_shard": shard,
        "name_zh": _clean_zh(zh_map.get(ticker)),
        "rank": int(rank_row["rank"]) if rank_row is not None else None,
        "score": float(rank_row["score"]) if rank_row is not None else None,
        "original_layer": str(rank_row["original_layer"]) if rank_row is not None else None,
        "annual_revenue_usd": float(rank_row["annual_revenue_usd"]) if rank_row is not None else None,
        "prior_annual_revenue_usd": float(rank_row["prior_annual_revenue_usd"]) if rank_row is not None else None,
        **(quotes or {}).get(ticker, {}),
    }
    if row.get("exchange"):
        card["exchange"] = str(row["exchange"])
    if row["state"] == "SEC_10K_TWO_YEAR_BOUND":
        card["revenue_yoy"] = float(row["revenue_yoy"])
        card["net_income_margin"] = None if row.get("net_income_margin") is None else float(row["net_income_margin"])
        card["filed"] = str(row["filed"])
        card["period_end"] = str(row["period_end"])
    return card


def build_company_view_models(
    report: dict[str, Any],
    *,
    report_sha256: str,
    option_index: dict[str, str],
    zh_names: dict[str, list[str]] | None = None,
    ladders: dict[str, Any] | None = None,
    quotes: dict[str, dict[str, Any]] | None = None,
    lookup: dict[str, Any] | None = None,
    deep: dict[str, dict[str, Any]] | None = None,
    metrics: dict[str, dict[str, Any]] | None = None,
    u4: dict[str, dict[str, Any]] | None = None,
    evicted: dict[str, dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Pack pre-joined company cards into <= 100 KB shard(s) keyed by uppercase ticker.

    `ladders` (v3.4.6 2b: ticker -> estimate_ladders block) and `quotes` (v3.4.8 8a) ride inside the same cards; each is kept only when it adds
    no blob (the PUT budget counts these blobs), otherwise the cards are sealed without it (quotes drop first). `lookup` (v3.4.8 T13: the non-US
    identity rows, top-level `lk` of every shard) goes the same way, dropped before the quotes. `deep` (v3.4.9: ticker -> dc) drops first of all.
    `metrics` (v3.5.1: ticker -> mx) drops after `deep` and the lookup, before the quotes. The v3.5.1 split seals `deep` as its own blob (build_company_deep) and passes None here."""
    kwargs = dict(report_sha256=report_sha256, option_index=option_index, zh_names=zh_names, evicted=evicted)
    plain = _company_blobs(report, **kwargs)
    for rich_ladders, rich_quotes, rich_lookup, rich_deep, rich_mx in ((ladders, quotes, lookup, deep, metrics), (ladders, quotes, lookup, None, metrics), (ladders, quotes, lookup, None, None),
                                                                       (ladders, quotes, None, None, metrics), (ladders, quotes, None, None, None), (ladders, None, None, None, None),
                                                                       (None, quotes, None, None, None)):
        if rich_ladders or rich_quotes or rich_lookup or rich_deep or rich_mx:
            rich = _company_blobs(report, **kwargs, ladders=rich_ladders, quotes=rich_quotes, lookup=rich_lookup, deep=rich_deep, metrics=rich_mx, u4=u4 if rich_mx else None)   # v3.5.8 U4: the substitutes go with the metrics
            if rich:   # v3.5.8: up to COMPANY_SHARDS_MAX shards are inside the cadence budget, so the richest variant that fits wins (it used to be refused when it needed a 2nd blob)
                return rich
    return plain


def build_company_deep(report: dict[str, Any], deep: dict[str, dict[str, Any]] | None) -> str:
    """The deep blob (dc per ticker of the report universe), or "" when there is none or it exceeds the blob limit. It carries its own schema id and its own
    as_of day and no digest of any other key: the Worker judges it on its own, so a stale deep blob never withholds a fresh core card and the reverse.
    The body holds no per-slot stamp, so an unchanged deep block of the next slot has the same sha256 and is not PUT again."""
    known = {str(row["ticker"]).upper() for row in report["universe"]}
    cards = {t.upper(): dc for t, dc in sorted((deep or {}).items()) if t.upper() in known and isinstance(dc, dict) and dc}
    body = _jd({"schema": VM_COMPANY_DEEP_SCHEMA, "as_of": str(report["generated_at"])[:10], "cards": cards}) if cards else ""
    return body if body and len(body.encode("utf-8")) <= VM_BLOB_MAX_BYTES else ""


# Blob contract (v3.5.0b, mirrors BLOB_CONTRACT in cloud/src/v213/design-tokens.ts): every company blob (core or deep) carries its own schema id
# (VM_COMPANY_SCHEMA) and its own per-key as_of / generated_at. The Worker checks each key's schema and freshness on its own; there is NO
# cross-key version lock, so a stale deep block never withholds a fresh core card and the reverse.
def _company_blobs(
    report: dict[str, Any],
    *,
    report_sha256: str,
    option_index: dict[str, str],
    zh_names: dict[str, list[str]] | None = None,
    ladders: dict[str, Any] | None = None,
    quotes: dict[str, dict[str, Any]] | None = None,
    lookup: dict[str, Any] | None = None,
    deep: dict[str, dict[str, Any]] | None = None,
    metrics: dict[str, dict[str, Any]] | None = None,
    u4: dict[str, dict[str, Any]] | None = None,
    evicted: dict[str, dict[str, Any]] | None = None,
) -> dict[str, str]:
    zh_map = zh_names or {}
    ranks_by_ticker = {str(r["ticker"]).upper(): r for r in report["ranks"]}
    ordered = sorted(report["universe"], key=lambda item: str(item["ticker"]).upper())
    all_cards = {
        str(row["ticker"]).upper(): _company_card_entry(row, ranks_by_ticker.get(str(row["ticker"]).upper()), option_index, zh_map, quotes)
        for row in ordered
    }
    for ticker, block in (ladders or {}).items():
        if ticker.upper() in all_cards and isinstance(block, dict):
            all_cards[ticker.upper()]["estimate_ladders"] = card_block(block)
    for ticker, dc in (deep or {}).items():
        if ticker.upper() in all_cards and isinstance(dc, dict) and dc:
            all_cards[ticker.upper()]["dc"] = dc
    for ticker, mx in (metrics or {}).items():
        if ticker.upper() in all_cards and isinstance(mx, dict) and mx:
            all_cards[ticker.upper()]["mx"] = mx
    for ticker, sub in (u4 or {}).items():
        if ticker.upper() in all_cards and isinstance(sub, dict) and sub:
            all_cards[ticker.upper()]["u4"] = sub   # v3.5.8 U4: substitute numbers (labelled by their kind) for the fields the card has no real figure for
    base_meta = {
        "schema": VM_COMPANY_SCHEMA,
        "generated_at": str(report["generated_at"]),
        "report_sha256": report_sha256,
        "price_state": "NO_QUOTE",
        "sec_annual_retrieved_at": str(report["coverage"]["sec_annual_retrieved_at"]),
        **({"lk": lookup} if lookup else {}),
    }
    single = _jd({**base_meta, "shard_index": 0, "shard_count": 1, "cards": all_cards, **({"evicted": evicted} if evicted else {})})   # v3.5.9: rows (ev, rk, v, n), never full cards
    if len(single.encode("utf-8")) <= COMPANY_SHARD_MAX_BYTES:
        return {VM_COMPANY_KEY: single}

    # v3.5.8 O3: above one 60 KB key the cards go to COMPANY_SHARDS shards by the static hash of the symbol. The card schema is unchanged, only the container is new (`route`, `evicted`).
    # Shard 0 keeps the old key (and the `lk` rows the v3.4.8 lookup reads there), so a v3.5.7 Worker still finds every card by scanning s0, s1, s2 and the new Worker reads one.
    # All shards are blobs of the same sealed run: the sync PUTs every object, reads them back, and moves snapshot:current LAST, so a partial seal is never served.
    groups: list[dict[str, Any]] = [{} for _ in range(COMPANY_SHARDS)]
    for ticker, card in all_cards.items():
        groups[company_shard_of(ticker, COMPANY_SHARDS)][ticker] = card
    out: dict[str, str] = {}
    for idx, cards in enumerate(groups):
        meta = {**base_meta, "route": COMPANY_ROUTE, "shard_index": idx, "shard_count": COMPANY_SHARDS, "cards": cards,
                "evicted": {s: r for s, r in (evicted or {}).items() if company_shard_of(s, COMPANY_SHARDS) == idx}}   # v3.5.9: one small row per name that left the pool within 14 days ({ev: day, rk, v, n}), read only when the symbol is absent from `cards`
        if idx:   # shard 0 keeps every row (aliases, company words, a v3.5.7 Worker); the others carry the rows of their own symbols so one shard answers card and lookup
            meta.pop("lk", None)
            own = [r for r in (lookup or {}).get("rows", []) if company_shard_of(str(r.get("s", "")), COMPANY_SHARDS) == idx]
            if own:
                meta["lk"] = {**lookup, "rows": own}
        out[VM_COMPANY_SHARD_KEYS[idx]] = _jd(meta)
    return out if all(len(body.encode("utf-8")) <= COMPANY_SHARD_MAX_BYTES for body in out.values()) else {}


def build_view_model_lazy(
    report: dict[str, Any],
    *,
    report_body: str,
    option_lazy: dict[str, str] | None = None,
    zh_names: dict[str, list[str]] | None = None,
    ladders: dict[str, Any] | None = None,
    extras: dict[str, Any] | None = None,
    quotes: dict[str, dict[str, Any]] | None = None,
    lookup: dict[str, Any] | None = None,
    deep: dict[str, dict[str, Any]] | None = None,
    badges: dict[str, list[str]] | None = None,
    metrics: dict[str, dict[str, Any]] | None = None,
    split: bool = False,
    u4: dict[str, dict[str, Any]] | None = None,
    evicted: dict[str, dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Build all seal-time pre-joined view models (<= 100 KB each), or {} on any error. `split` (v3.5.1 M2, V351_SPLIT_COMPANY) seals the deep blocks as the
    own blob VM_COMPANY_DEEP_KEY; without it they ride inside the company cards as before (the shape a v3.5.0.x Worker reads). `extras` (v3.4.7: l13f) are additive top-level
    blocks of the Top20 view model, dropped before the row estimates are when the blob would exceed the limit."""
    try:
        report_sha = _sha256(report_body)
        opt_index = option_shard_index(option_lazy)
        company_blobs = build_company_view_models(
            report,
            report_sha256=report_sha,
            option_index=opt_index,
            zh_names=zh_names,
            ladders=ladders,
            quotes=quotes,
            lookup=lookup,
            deep=None if split else deep,
            metrics=metrics,
            u4=u4,
            evicted=evicted,
        )
        if not company_blobs:
            return {}
        deep_body = build_company_deep(report, deep) if split else ""
        if deep_body:
            company_blobs[VM_COMPANY_DEEP_KEY] = deep_body
        if deep and not deep_body and not any('"dc":' in body for body in company_blobs.values()):
            badges = None   # the company cards were sealed without dc: a Top20 marker must not point at a line the card does not have
        top20_body = ""
        for rows_ladders, rows_extras, rows_quotes, rows_badges, rows_mx in ((ladders, extras, quotes, badges, metrics), (ladders, None, quotes, badges, metrics), (ladders, None, quotes, None, metrics),
                                                                             (None, None, quotes, None, metrics), (None, None, quotes, None, None), (None, None, None, None, None)):  # extras go first, then the row estimates, quotes last; the row badges (v3.4.9) are small and go after the extras, the row metrics (v3.5.1) last of all
            top20_body = _jd({**build_top20_view_model(
                report,
                report_sha256=report_sha,
                option_index=opt_index,
                zh_names=zh_names,
                ladders=rows_ladders,
                quotes=rows_quotes,
                badges=rows_badges,
                metrics=rows_mx,
            ), **(rows_extras or {})})
            if len(top20_body.encode("utf-8")) <= VM_BLOB_MAX_BYTES:
                break
        else:
            return {}
        return {VM_TOP20_KEY: top20_body, **company_blobs}
    except Exception:
        return {}
