#!/usr/bin/env python3
"""v3.4.7 T11a: classify and score every SEC-listed filer (operator Q1: universe = all SEC-listed companies).

Pure functions used by the weekly off-slot job (scripts/v345_collect.py `sec_universe`). Inputs per CIK: the SEC submissions JSON (SIC),
the locally cached companyfacts, and, only for candidates, the Item 1 text of the latest 10-K. The mapping (config/universe-layer-map-v1.json)
is a deterministic proxy audited against the hand-listed capturers; every name ends in a named state, never in silence.

Score (0-100) = 100 * (0.6 * capture_score/30 + 0.4 * share of R01-R05 that PASS among those known): the frozen r4 rules over SEC data only
(scripts/serenity_rules_r4.py), so a score never depends on a person's pick. Names without a revenue basis score 0 and are not ranked.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
MAPPING = ROOT / "config" / "universe-layer-map-v1.json"
LAYERS = ROOT / "config" / "bottleneck-layers-v3.json"
TEXT_LIMIT = 400_000          # characters of Item 1 read per filing (the business section is at the start of a 10-K)
FRESH_QUARTER_DAYS = 400      # a latest quarter older than this is a STALE_FILER, not scored as current
SCORE_RULES = ("R01_REV_GROWTH_20", "R02_REV_ACCEL_10PP", "R03_GM_EXPAND_2PP", "R04_RPO_GROWTH_20", "R05_DILUTION_BELOW_5")
SHARDS = 8
RD_TAGS = [("us-gaap", "ResearchAndDevelopmentExpense"), ("us-gaap", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost")]
PROXY_LABEL = "SEC 分數代理，未經人工層級驗證"   # shown with every universe rank until the anchor audit passes
ANCHOR_PASS_PCT = 70.0                          # share of the hand-listed anchors the classifier must put in the same layer
CANDIDATE_STATES = frozenset(("LAYERED", "CANDIDATE_NOT_ASSIGNED", "CANDIDATE_AMBIGUOUS_NO_TEXT", "CANDIDATE_NO_FINANCIALS"))
CLASSIFIED_STATES = frozenset(("LAYERED", "CANDIDATE_NOT_ASSIGNED", "CANDIDATE_AMBIGUOUS_NO_TEXT", "OUT_OF_SCOPE_SIC", "CANDIDATE_NO_FINANCIALS"))


def load_mapping(path: Path = MAPPING) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def mapping_sha256(path: Path = MAPPING) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def candidate_layers(sic: str | None, mapping: dict[str, Any]) -> list[str]:
    return [layer for layer, row in mapping["layers"].items() if sic and str(sic) in row["sic"]]


def item1_text(raw: bytes) -> str:
    """Lower-case text of Item 1 (Business) of a 10-K page: tags stripped, cut at Item 1A; the first TEXT_LIMIT characters when no heading is found."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw.decode("utf-8", errors="replace"))).lower()
    starts = [m.start() for m in re.finditer(r"item\s*1\s*[\.\-:–—]?\s*business", text)]
    if starts:
        begin = starts[1] if len(starts) > 1 else starts[0]   # the first match is usually the table of contents
        end = text.find("item 1a", begin + 20)
        return text[begin: end if end > 0 else begin + TEXT_LIMIT][:TEXT_LIMIT]
    return text[:TEXT_LIMIT]


def keyword_hits(text: str, keywords: Iterable[str]) -> list[str]:
    return [word for word in keywords if re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", text)]


def _ttm(series: dict[str, dict[str, Any]]) -> float | None:
    ends = sorted(series)[-4:]
    return sum(series[e]["val"] for e in ends) if len(ends) == 4 else None


def pit_facts_for(facts: dict[str, Any], asof: str, tags: Iterable[tuple[str, str]]) -> dict[str, Any]:
    """Point-in-time slice of `facts` for `tags`: keeps only rows filed on or before `asof`."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for taxonomy, tag in tags:
        node = (facts.get("facts") or {}).get(taxonomy, {}).get(tag)
        if not node:
            continue
        units = {u: [row for row in rows if str(row.get("filed", "9999")) <= asof] for u, rows in (node.get("units") or {}).items()}
        units = {u: rows for u, rows in units.items() if rows}
        if units:
            out.setdefault(taxonomy, {})[tag] = {"units": units}
    return {"cik": facts.get("cik"), "facts": out}


def facts_metrics_bundle(facts: dict[str, Any] | None, cik: int, today: date) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]:
    """(metrics, rev_series): computes PIT slice, SEC fundamentals, revenue series, and R&D ratio in a single pass."""
    if not facts or not facts.get("facts"):
        return None, {}
    import bottleneck_top20_v3 as top20
    import serenity_rules_r4 as r4
    asof = today.isoformat()
    pit = pit_facts_for(facts, asof, tuple(r4.FACT_TAXONOMIES) + tuple(RD_TAGS))
    _, revenue = top20._quarter_series(pit, top20.REVENUE_TAGS)
    if not revenue:
        return None, {}
    fund = top20.sec_fundamentals("", cik, pit)
    if fund is None:
        return None, revenue
    prev = fund.get("revenue_yoy_prev")
    rpo = fund["rpo_yoy"] if fund.get("rpo_end") and (date.fromisoformat(fund["quarter_end"]) - date.fromisoformat(fund["rpo_end"])).days <= r4.RPO_MAX_STALE_DAYS else None
    feats = {
        "asof": asof, "quarter_end": fund["quarter_end"], "filed": fund["filed"],
        "revenue_yoy": fund["revenue_yoy"], "revenue_yoy_prev": prev,
        "revenue_acceleration": None if prev is None else fund["revenue_yoy"] - prev,
        "gross_margin_change": fund["gross_margin_change"], "rpo_yoy": rpo,
        "shares_yoy": fund["shares_yoy"], "offerings_12m": None, "late_notices_12m": None,
        "capture_score": round(top20.capture_score({**fund, "rpo_yoy": rpo})[0], 4),
    }
    _, rd = top20._quarter_series(pit_facts_for(pit, asof, RD_TAGS), RD_TAGS)
    rev_ttm, rd_ttm = _ttm(revenue), _ttm(rd) if rd else None
    gross = fund.get("gross_margin")
    metrics = {
        **feats, "revenue_ttm": rev_ttm,
        "rd_ratio": None if not rev_ttm or rd_ttm is None else round(rd_ttm / rev_ttm, 4),
        "gross_margin": gross,
        "stale": (today - date.fromisoformat(feats["quarter_end"])).days > FRESH_QUARTER_DAYS,
    }
    return metrics, revenue


def facts_metrics(facts: dict[str, Any] | None, cik: int, today: date) -> dict[str, Any] | None:
    """SEC-only features of the frozen r4 screen, plus revenue TTM and R&D ratio; None without a revenue basis (no companyfacts, or fewer than 5 quarters)."""
    return facts_metrics_bundle(facts, cik, today)[0]


def gate_ok(gate: dict[str, Any], metrics: dict[str, Any] | None) -> bool:
    if metrics is None or (metrics.get("revenue_ttm") or 0) < gate.get("revenue_ttm_min", 0):
        return False
    tests = gate.get("any")
    if not tests:
        return True
    return any((("rd_ratio_min" in t and metrics.get("rd_ratio") is not None and metrics["rd_ratio"] >= t["rd_ratio_min"]) or
                ("gross_margin_min" in t and metrics.get("gross_margin") is not None and metrics["gross_margin"] >= t["gross_margin_min"]) or
                ("revenue_ttm_min" in t and (metrics.get("revenue_ttm") or 0) >= t["revenue_ttm_min"])) for t in tests)


def needs_text(sic: str | None, metrics: dict[str, Any] | None, mapping: dict[str, Any]) -> bool:
    """True when the filer is a candidate of at least one layer whose gate it passes: only then is a 10-K fetched."""
    return any(gate_ok(mapping["gates"][mapping["layers"][layer]["gate"]], metrics) for layer in candidate_layers(sic, mapping))


def classify(sic: str | None, text: str | None, metrics: dict[str, Any] | None, mapping: dict[str, Any]) -> dict[str, Any]:
    """{layer, state, basis, hits}: LAYERED / CANDIDATE_NOT_ASSIGNED / CANDIDATE_AMBIGUOUS_NO_TEXT / CANDIDATE_NO_FINANCIALS / OUT_OF_SCOPE_SIC."""
    candidates = candidate_layers(sic, mapping)
    if not candidates:
        return {"layer": None, "state": "OUT_OF_SCOPE_SIC", "basis": "SIC", "hits": 0}
    passing = [layer for layer in candidates if gate_ok(mapping["gates"][mapping["layers"][layer]["gate"]], metrics)]
    if not passing:
        return {"layer": None, "state": "CANDIDATE_NO_FINANCIALS" if metrics is None else "CANDIDATE_NOT_ASSIGNED", "basis": "SIC+GATE", "hits": 0}
    if text is None:
        if len(passing) == 1:
            return {"layer": passing[0], "state": "LAYERED", "basis": "SIC_ONLY+GATE", "hits": 0}
        return {"layer": None, "state": "CANDIDATE_AMBIGUOUS_NO_TEXT", "basis": "SIC+GATE", "hits": 0}
    scored = [(len(keyword_hits(text, mapping["layers"][layer]["keywords"])), -list(mapping["layers"]).index(layer), layer) for layer in passing]
    hits, _, layer = max(scored)
    if hits >= mapping.get("min_hits_default", 2):
        return {"layer": layer, "state": "LAYERED", "basis": "SIC+ITEM1+GATE", "hits": hits}
    return {"layer": None, "state": "CANDIDATE_NOT_ASSIGNED", "basis": "SIC+ITEM1+GATE", "hits": hits}


def score(metrics: dict[str, Any] | None) -> tuple[float, str, dict[str, str]]:
    """(0-100 score, basis FULL / PARTIAL / NO_REVENUE_BASIS, rule statuses). Missing inputs are UNKNOWN and lower the basis, never count as zero."""
    if metrics is None:
        return 0.0, "NO_REVENUE_BASIS", {}
    import serenity_rules_r4 as r4
    rules = {rid: status for rid, status in r4.evaluate(metrics)["rules"].items() if rid in SCORE_RULES}
    known = [s for s in rules.values() if s in ("PASS", "FAIL")]
    share = sum(1 for s in known if s == "PASS") / len(known) if known else 0.0
    value = 100 * (0.6 * min(max(metrics["capture_score"], 0.0), 30.0) / 30 + 0.4 * share)
    return round(value, 2), "FULL" if len(known) == len(SCORE_RULES) else "PARTIAL", rules


def build_record(cik: int, ticker: str | None, name: str, sic: str | None, metrics: dict[str, Any] | None, text: str | None, mapping: dict[str, Any], day: str) -> dict[str, Any]:
    cls = classify(sic, text, metrics, mapping)
    value, basis, _ = score(metrics)
    return {"c": cik, "t": ticker, "n": name[:40], "s": sic, "l": cls["layer"], "st": cls["state"], "b": cls["basis"], "h": cls["hits"], "sc": value, "sb": basis,
            "q": None if metrics is None else metrics["quarter_end"], "y": None if metrics is None or metrics["revenue_yoy"] is None else round(metrics["revenue_yoy"], 4),
            "stale": bool(metrics and metrics["stale"]), "u": day}


def ranked(records: dict[str, dict[str, Any]], *, layered_only: bool = False) -> list[dict[str, Any]]:
    """Scored, current names best first (ties by CIK); stale and revenue-less names are not ranked."""
    rows = [r for r in records.values() if r["sb"] != "NO_REVENUE_BASIS" and not r["stale"] and (r["l"] is not None or not layered_only)]
    return sorted(rows, key=lambda r: (-r["sc"], r["c"]))


def summary(records: dict[str, dict[str, Any]], universe_count: int) -> dict[str, Any]:
    states: dict[str, int] = {}
    layers: dict[str, int] = {}
    for rec in records.values():
        states[rec["st"]] = states.get(rec["st"], 0) + 1
        if rec["l"]:
            layers[rec["l"]] = layers.get(rec["l"], 0) + 1
    classified = sum(n for state, n in states.items() if state in CLASSIFIED_STATES)
    candidates = sum(n for state, n in states.items() if state in CANDIDATE_STATES)
    return {"universe": universe_count, "records": len(records), "classified": classified, "classified_pct": round(100 * classified / universe_count, 2) if universe_count else 0.0,
            "layered": states.get("LAYERED", 0), "layered_pct": round(100 * states.get("LAYERED", 0) / candidates, 2) if candidates else 0.0,   # of the SIC candidates, not of the universe
            "states": dict(sorted(states.items())), "layers": dict(sorted(layers.items())), "ranked_all": len(ranked(records)), "ranked_layered": len(ranked(records, layered_only=True))}


def anchor_audit(records: dict[str, dict[str, Any]], tickers: dict[str, int], layers_path: Path = LAYERS) -> dict[str, Any]:
    """Audit of the mapping against the hand-listed capturers: the share of listed US names the classifier puts in the same layer.
    v3.5.9: deliberately STATIC. The anchors are the reviewed hand-listed names, a fixed yardstick for the layer mapping; reading the dynamic pool here would grade the mapping against its own output."""
    doc = json.loads(layers_path.read_text(encoding="utf-8"))
    rows, hits, missing = [], 0, []
    for layer in doc["layers"]:
        for cap in layer["capturers"]:
            cik = tickers.get(cap["symbol"].upper())
            if cik is None:
                continue
            rec = records.get(f"{cik:010d}")
            got = rec["l"] if rec else None
            rows.append(cap["symbol"])
            if got == layer["id"]:
                hits += 1
            else:
                missing.append({"symbol": cap["symbol"], "expected": layer["id"], "got": got, "state": rec["st"] if rec else "NOT_CLASSIFIED"})
    return {"anchors": len(rows), "same_layer": hits, "same_layer_pct": round(100 * hits / len(rows), 1) if rows else None, "misses": missing}


def gate(summary_: dict[str, Any], audit: dict[str, Any]) -> dict[str, Any]:
    """F05: universe ranks are shown unlabelled only when the anchor audit passes (>= 70% of the anchors in the same layer); classified_pct is
    no gate (out-of-scope SIC counts as classified). shortcut: layered_pct is reported but has no bar of its own, set one after a reviewed quarter."""
    pct = audit.get("same_layer_pct")
    ok = pct is not None and pct >= ANCHOR_PASS_PCT
    return {"pass": ok, "anchor_pct": pct, "anchors": audit.get("anchors"), "layered_pct": summary_.get("layered_pct"), "label": None if ok else PROXY_LABEL}


def shard_of(ticker: str) -> int:
    return int(hashlib.sha256(ticker.upper().encode("utf-8")).hexdigest(), 16) % SHARDS


def lookup_shards(records: dict[str, dict[str, Any]]) -> dict[str, str]:
    """On-demand lookup shards (8, by ticker hash): [ticker, cik, name, layer, score, rank, state]. One company per row, never one KV key per company."""
    rank = {r["c"]: i for i, r in enumerate(ranked(records), 1)}
    shards: dict[int, list[list[Any]]] = {i: [] for i in range(SHARDS)}
    for rec in records.values():
        if rec["t"]:
            shards[shard_of(rec["t"])].append([rec["t"], rec["c"], rec["n"], rec["l"], rec["sc"], rank.get(rec["c"]), rec["st"]])
    return {f"v213:universe:v1:s{i}": json.dumps({"schema": "v213-universe-lookup-v1", "shard": i, "rows": sorted(rows)}, ensure_ascii=False, separators=(",", ":"))
            for i, rows in shards.items()}
