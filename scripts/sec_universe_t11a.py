#!/usr/bin/env python3
"""v3.4.7 T11a: classify and score every SEC-listed filer."""
from __future__ import annotations
import json, re
from datetime import date
from pathlib import Path
from typing import Any, Iterable
import core_primitives as cp

ROOT = Path(__file__).resolve().parents[1]
MAPPING, LAYERS = ROOT / "config" / "universe-layer-map-v1.json", ROOT / "config" / "bottleneck-layers-v3.json"
TEXT_LIMIT, FRESH_QUARTER_DAYS, SHARDS, ANCHOR_PASS_PCT = 400_000, 400, 8, 70.0
SCORE_RULES = ("R01_REV_GROWTH_20", "R02_REV_ACCEL_10PP", "R03_GM_EXPAND_2PP", "R04_RPO_GROWTH_20", "R05_DILUTION_BELOW_5")
RD_TAGS = [("us-gaap", "ResearchAndDevelopmentExpense"), ("us-gaap", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost")]
PROXY_LABEL = "SEC 分數代理，未經人工層級驗證"
CANDIDATE_STATES = frozenset(("LAYERED", "CANDIDATE_NOT_ASSIGNED", "CANDIDATE_AMBIGUOUS_NO_TEXT", "CANDIDATE_NO_FINANCIALS"))
CLASSIFIED_STATES = frozenset(("LAYERED", "CANDIDATE_NOT_ASSIGNED", "CANDIDATE_AMBIGUOUS_NO_TEXT", "OUT_OF_SCOPE_SIC", "CANDIDATE_NO_FINANCIALS"))
_ttm = cp.ttm_sum
load_mapping = lambda path=MAPPING: json.loads(path.read_text(encoding="utf-8"))
mapping_sha256 = lambda path=MAPPING: cp.sha256_hex(path.read_bytes())
candidate_layers = lambda sic, mapping: [layer for layer, row in mapping["layers"].items() if sic and str(sic) in row["sic"]]

def item1_text(raw: bytes) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw.decode("utf-8", errors="replace"))).lower()
    if starts := [m.start() for m in re.finditer(r"item\s*1\s*[\.\-:–—]?\s*business", text)]:
        begin = starts[1] if len(starts) > 1 else starts[0]; end = text.find("item 1a", begin + 20)
        return text[begin: end if end > 0 else begin + TEXT_LIMIT][:TEXT_LIMIT]
    return text[:TEXT_LIMIT]

keyword_hits = lambda text, keywords: [w for w in keywords if re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text)]

def pit_facts_for(facts: dict[str, Any], asof: str, tags: Iterable[tuple[str, str]]) -> dict[str, Any]:
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for tax, tag in tags:
        if not (node := (facts.get("facts") or {}).get(tax, {}).get(tag)): continue
        if units := {u: kept for u, rows in (node.get("units") or {}).items() if (kept := [r for r in rows if str(r.get("filed", "9999")) <= asof])}:
            out.setdefault(tax, {})[tag] = {"units": units}
    return {"cik": facts.get("cik"), "facts": out}

def facts_metrics_bundle(facts: dict[str, Any] | None, cik: int, today: date) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]]]:
    if not facts or not facts.get("facts"): return None, {}
    import bottleneck_top20_v3 as top20, serenity_rules_r4 as r4
    asof = today.isoformat(); pit = pit_facts_for(facts, asof, tuple(r4.FACT_TAXONOMIES) + tuple(RD_TAGS))
    _, revenue = top20._quarter_series(pit, top20.REVENUE_TAGS)
    if not revenue: return None, {}
    if (fund := top20.sec_fundamentals("", cik, pit)) is None: return None, revenue
    prev = fund.get("revenue_yoy_prev")
    rpo = fund["rpo_yoy"] if fund.get("rpo_end") and (date.fromisoformat(fund["quarter_end"]) - date.fromisoformat(fund["rpo_end"])).days <= r4.RPO_MAX_STALE_DAYS else None
    feats = {"asof": asof, "quarter_end": fund["quarter_end"], "filed": fund["filed"], "revenue_yoy": fund["revenue_yoy"],
             "revenue_yoy_prev": prev, "revenue_acceleration": None if prev is None else fund["revenue_yoy"] - prev,
             "gross_margin_change": fund["gross_margin_change"], "rpo_yoy": rpo, "shares_yoy": fund["shares_yoy"],
             "offerings_12m": None, "late_notices_12m": None, "capture_score": round(top20.capture_score({**fund, "rpo_yoy": rpo})[0], 4)}
    _, rd = top20._quarter_series(pit_facts_for(pit, asof, RD_TAGS), RD_TAGS); rev_ttm, rd_ttm = _ttm(revenue), _ttm(rd) if rd else None
    return {**feats, "revenue_ttm": rev_ttm, "rd_ratio": None if not rev_ttm or rd_ttm is None else round(rd_ttm / rev_ttm, 4),
            "gross_margin": fund.get("gross_margin"), "stale": (today - date.fromisoformat(feats["quarter_end"])).days > FRESH_QUARTER_DAYS}, revenue

facts_metrics = lambda facts, cik, today: facts_metrics_bundle(facts, cik, today)[0]

def gate_ok(gate: dict[str, Any], metrics: dict[str, Any] | None) -> bool:
    if metrics is None or (metrics.get("revenue_ttm") or 0) < gate.get("revenue_ttm_min", 0): return False
    if not (tests := gate.get("any")): return True
    return any((("rd_ratio_min" in t and metrics.get("rd_ratio") is not None and metrics["rd_ratio"] >= t["rd_ratio_min"]) or
                ("gross_margin_min" in t and metrics.get("gross_margin") is not None and metrics["gross_margin"] >= t["gross_margin_min"]) or
                ("revenue_ttm_min" in t and (metrics.get("revenue_ttm") or 0) >= t["revenue_ttm_min"])) for t in tests)

needs_text = lambda sic, metrics, mapping: any(gate_ok(mapping["gates"][mapping["layers"][l]["gate"]], metrics) for l in candidate_layers(sic, mapping))

def classify(sic: str | None, text: str | None, metrics: dict[str, Any] | None, mapping: dict[str, Any]) -> dict[str, Any]:
    if not (cands := candidate_layers(sic, mapping)): return {"layer": None, "state": "OUT_OF_SCOPE_SIC", "basis": "SIC", "hits": 0}
    if not (passing := [l for l in cands if gate_ok(mapping["gates"][mapping["layers"][l]["gate"]], metrics)]):
        return {"layer": None, "state": "CANDIDATE_NO_FINANCIALS" if metrics is None else "CANDIDATE_NOT_ASSIGNED", "basis": "SIC+GATE", "hits": 0}
    if text is None:
        return {"layer": passing[0], "state": "LAYERED", "basis": "SIC_ONLY+GATE", "hits": 0} if len(passing) == 1 else {"layer": None, "state": "CANDIDATE_AMBIGUOUS_NO_TEXT", "basis": "SIC+GATE", "hits": 0}
    hits, _, layer = max((len(keyword_hits(text, mapping["layers"][l]["keywords"])), -list(mapping["layers"]).index(l), l) for l in passing)
    ok = hits >= mapping.get("min_hits_default", 2)
    return {"layer": layer if ok else None, "state": "LAYERED" if ok else "CANDIDATE_NOT_ASSIGNED", "basis": "SIC+ITEM1+GATE", "hits": hits}

def score(metrics: dict[str, Any] | None) -> tuple[float, str, dict[str, str]]:
    if metrics is None: return 0.0, "NO_REVENUE_BASIS", {}
    import serenity_rules_r4 as r4
    rules = {rid: st for rid, st in r4.evaluate(metrics)["rules"].items() if rid in SCORE_RULES}
    known = [s for s in rules.values() if s in ("PASS", "FAIL")]
    share = sum(1 for s in known if s == "PASS") / len(known) if known else 0.0
    return round(100 * (0.6 * min(max(metrics["capture_score"], 0.0), 30.0) / 30 + 0.4 * share), 2), "FULL" if len(known) == len(SCORE_RULES) else "PARTIAL", rules

def score_v5(metrics: dict[str, Any] | None, *, sic: Any = None, text: str = "", symbol: str = "", lead_confidence: float | None = None, freshness: float = 1.0, tier1_eligible: bool = True) -> tuple[float, str, dict[str, Any]]:
    import serenity_archetypes as sa
    res = sa.precision_score_v5(symbol, sic, text, metrics, lead_confidence=lead_confidence, freshness=freshness, tier1_eligible=tier1_eligible)
    return (res["score"], "V5_CONTINUOUS" if metrics else "NO_REVENUE_BASIS", res)

def build_record(cik: int, ticker: str | None, name: str, sic: str | None, metrics: dict[str, Any] | None, text: str | None, mapping: dict[str, Any], day: str) -> dict[str, Any]:
    cls, (val, basis, _) = classify(sic, text, metrics, mapping), score(metrics)
    return {"c": cik, "t": ticker, "n": name[:40], "s": sic, "l": cls["layer"], "st": cls["state"], "b": cls["basis"], "h": cls["hits"],
            "sc": val, "sb": basis, "q": None if metrics is None else metrics["quarter_end"],
            "y": None if metrics is None or metrics["revenue_yoy"] is None else round(metrics["revenue_yoy"], 4), "stale": bool(metrics and metrics["stale"]), "u": day}

ranked = lambda records, layered_only=False: sorted((r for r in records.values() if r["sb"] != "NO_REVENUE_BASIS" and not r["stale"] and (r["l"] is not None or not layered_only)), key=lambda r: (-r["sc"], r["c"]))

def summary(records: dict[str, dict[str, Any]], universe_count: int) -> dict[str, Any]:
    states: dict[str, int] = {}; layers: dict[str, int] = {}
    for rec in records.values():
        states[rec["st"]] = states.get(rec["st"], 0) + 1
        if rec["l"]: layers[rec["l"]] = layers.get(rec["l"], 0) + 1
    classified, candidates = sum(n for s, n in states.items() if s in CLASSIFIED_STATES), sum(n for s, n in states.items() if s in CANDIDATE_STATES)
    return {"universe": universe_count, "records": len(records), "classified": classified, "classified_pct": round(100 * classified / universe_count, 2) if universe_count else 0.0,
            "layered": states.get("LAYERED", 0), "layered_pct": round(100 * states.get("LAYERED", 0) / candidates, 2) if candidates else 0.0,
            "states": dict(sorted(states.items())), "layers": dict(sorted(layers.items())), "ranked_all": len(ranked(records)), "ranked_layered": len(ranked(records, layered_only=True))}

def anchor_audit(records: dict[str, dict[str, Any]], tickers: dict[str, int], layers_path: Path = LAYERS) -> dict[str, Any]:
    doc, rows, hits, missing = json.loads(layers_path.read_text(encoding="utf-8")), [], 0, []
    for layer in doc["layers"]:
        for cap in layer["capturers"]:
            if (cik := tickers.get(cap["symbol"].upper())) is None: continue
            rec = records.get(f"{cik:010d}"); got = rec["l"] if rec else None; rows.append(cap["symbol"])
            if got == layer["id"]: hits += 1
            else: missing.append({"symbol": cap["symbol"], "expected": layer["id"], "got": got, "state": rec["st"] if rec else "NOT_CLASSIFIED"})
    return {"anchors": len(rows), "same_layer": hits, "same_layer_pct": round(100 * hits / len(rows), 1) if rows else None, "misses": missing}

def gate(summary_: dict[str, Any], audit: dict[str, Any]) -> dict[str, Any]:
    pct = audit.get("same_layer_pct"); ok = pct is not None and pct >= ANCHOR_PASS_PCT
    return {"pass": ok, "anchor_pct": pct, "anchors": audit.get("anchors"), "layered_pct": summary_.get("layered_pct"), "label": None if ok else PROXY_LABEL}

shard_of = lambda ticker: int(cp.sha256_hex(ticker.upper()), 16) % SHARDS

def lookup_shards(records: dict[str, dict[str, Any]]) -> dict[str, str]:
    rank = {r["c"]: i for i, r in enumerate(ranked(records), 1)}
    shards: dict[int, list[list[Any]]] = {i: [] for i in range(SHARDS)}
    for rec in records.values():
        if rec["t"]: shards[shard_of(rec["t"])].append([rec["t"], rec["c"], rec["n"], rec["l"], rec["sc"], rank.get(rec["c"]), rec["st"]])
    return {f"v213:universe:v1:s{i}": json.dumps({"schema": "v213-universe-lookup-v1", "shard": i, "rows": sorted(rows)}, ensure_ascii=False, separators=(",", ":")) for i, rows in shards.items()}
