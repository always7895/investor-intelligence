#!/usr/bin/env python3
"""v3.4.8 T13: the small non-US identity lookup sealed inside the company view-model blob (key `lk`, no new blob).

Rows are the reviewed names, not a listing: the non-US tickers of the sealed universe (their cards) plus every symbol of the reviewed map
config/serenity-ticker-map-v1.json (cashtags and company names, exchange codes verified by hand) for LSE, Nordic, JP, KR, TW and CA. A row is
enriched from the identity shards (scripts/build_identity_shards.py) when the exchange feed holds the listing; the shards of 2026-11-10 hold no LSE and no
Canadian rows, so those two markets rest on the reviewed map alone (`src` says which). No ISIN source exists in the shards or the map, so `i` is null:
the answer states that instead of guessing one. Pure functions, no network; never raises (a bad input gives fewer rows, never none by accident).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TICKER_MAP = ROOT / "config" / "serenity-ticker-map-v1.json"
SUFFIX_MARKET = {"ST": "SWEDEN", "L": "UK", "T": "JAPAN", "KS": "KOREA", "KQ": "KOREA", "TW": "TAIWAN", "TWO": "TAIWAN", "TO": "CANADA", "PA": "EUROPE", "DE": "EUROPE", "AS": "EUROPE", "BR": "EUROPE", "MI": "EUROPE", "LS": "EUROPE", "IR": "EUROPE", "HK": "HK", "AX": "AUSTRALIA", "SW": "SWITZERLAND", "NS": "INDIA", "SI": "SINGAPORE", "HE": "NORDIC", "CO": "NORDIC", "OL": "NORDIC", "IC": "NORDIC"}
ALIAS = re.compile(r"^[A-Z][A-Z0-9.-]{0,14}$")   # the Worker's bare-ticker shape: a letter first


def _market(symbol: str) -> str | None:
    return SUFFIX_MARKET.get(symbol.rsplit(".", 1)[1]) if "." in symbol else None


def _identity_rows(identity: dict[str, Any] | None) -> dict[tuple[str, str], list[Any]]:
    """{(native symbol, market): shard row}; one row per key (the first), so a clash between markets never mixes."""
    out: dict[tuple[str, str], list[Any]] = {}
    for shard in ((identity or {}).get("symbol_shards") or {}).values():
        for row in shard.get("rows", []):
            out.setdefault((str(row[0]).upper(), str(row[2])), row)
    return out


NUM_ALIAS = re.compile(r"^(?:\d{4}|\d{6})$")


def build(universe: list[str], identity: dict[str, Any] | None = None, ticker_map: dict[str, Any] | None = None, *, extra_symbols: list[str] | None = None, numeric_aliases: bool = False) -> dict[str, Any]:
    """{"v": 1, "rows": [...]} with row {s symbol, a aliases, n name, x exchange, c currency, k market, i isin (null), cv in the sealed universe, src}."""
    try:
        reviewed = ticker_map if ticker_map is not None else json.loads(TICKER_MAP.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        reviewed = {}
    shard_rows = _identity_rows(identity)
    sealed = {str(t).upper() for t in universe}
    entries: dict[str, dict[str, Any]] = {}
    aliases: dict[str, set[str]] = {}
    for section in ("cashtags", "names"):
        for key, item in (reviewed.get(section) or {}).items():
            symbol = str(item["symbol"]).upper()
            entries.setdefault(symbol, {"n": item.get("name"), "x": item.get("exchange"), "c": item.get("currency"), "src": "REVIEWED"})
            norm = str(key).upper().replace(" ", "")
            if ALIAS.match(norm) and norm not in sealed:
                aliases.setdefault(symbol, set()).add(norm)
    for symbol in sealed:
        if _market(symbol) is not None:
            entries.setdefault(symbol, {"n": None, "x": None, "c": None, "src": "UNIVERSE"})
    for raw_sym in extra_symbols or ():
        symbol = str(raw_sym or "").strip().upper()
        if symbol and _market(symbol) is not None and symbol not in entries and len(entries) < 195:
            entries.setdefault(symbol, {"n": None, "x": None, "c": None, "src": "POOL"})
    rows = []
    for symbol, item in sorted(entries.items()):
        market = _market(symbol)
        if market is None:
            continue
        native = symbol.rsplit(".", 1)[0]
        found = shard_rows.get((native, market))
        if found:   # the exchange feed's own name, venue and currency win over the reviewed spelling
            item = {"n": found[4], "x": found[1], "c": found[7], "src": "ID_SHARD" if item["src"] == "UNIVERSE" else ("POOL+ID_SHARD" if item["src"] == "POOL" else "REVIEWED+ID_SHARD")}
        base = native.upper()
        names = aliases.get(symbol, set()) | ({base} if ALIAS.match(base) and base not in sealed else set())
        if numeric_aliases and NUM_ALIAS.match(base) and not (len(base) == 4 and 1900 <= int(base) <= 2100) and base not in sealed:
            names.add(base)
        rows.append({"s": symbol, "a": sorted(names - {symbol}), "n": str(item["n"] or symbol)[:40], "x": str(item["x"] or "?")[:24], "c": str(item["c"] or "?")[:4],
                     "k": market, "i": None, "cv": int(symbol in sealed), "src": item["src"]})
    return {"v": 1, "rows": rows[:195]}
