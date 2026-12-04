#!/usr/bin/env python3
"""v3.5.0 (T16) estimate scorecard + v4.0 local Workbench accountability ledger."""
from __future__ import annotations
import json, re, sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core_primitives as cp, revenue_trend as rt  # noqa: E402

DIR, HORIZONS, MAX_AGE, PRICE_SLACK_DAYS, METHODS_SHOWN = Path("data/cache/estimate_scorecard"), (6, 12), timedelta(days=8), 7, 6
V4_LEDGER, V4_TIERS, V4_DEMOTE_AFTER = "ledger_v4.jsonl", ("TIER1", "TIER2", "TIER3_SOCIAL", "CONSENSUS"), 2
_V4_WINDOW, _V4_Q_END = re.compile(r"^(\d{4})-(?:Q([1-4])|(\d{2})-(\d{2}))$"), ((3, 31), (6, 30), (9, 30), (12, 31))
_jd, _key, method, _v4_key = (lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)), (lambda r: (r["t"], r["m"], r["h"], r["an"] if r["m"] == "rev" else r["as"][:7])), (lambda r: f"{r['m']}:{r['lv']}"), (lambda r: (str(r.get("id")), str(r.get("state", "OPEN"))))

def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try: rows.append(json.loads(line))
            except ValueError: continue
    except OSError: pass
    return rows

def _append_jsonl(path: Path, rows: list[dict[str, Any]], key_fn: Any, req_id: bool = False) -> int:
    have, new = {key_fn(r) for r in _read_jsonl(path)}, []
    for r in rows:
        if (not req_id or r.get("id")) and (k := key_fn(r)) not in have: have.add(k); new.append(r)
    if new:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="\n") as f: f.write("".join(_jd(r) + "\n" for r in new))
    return len(new)

load_ledger, append, load_v4_ledger, append_v4_ledger = (lambda root: _read_jsonl(Path(root) / DIR / "ledger.jsonl")), (lambda root, rows: _append_jsonl(Path(root) / DIR / "ledger.jsonl", rows, _key)), (lambda directory: _read_jsonl(Path(directory) / V4_LEDGER)), (lambda directory, rows: _append_jsonl(Path(directory) / V4_LEDGER, rows, _v4_key, True))

def rows_from_block(ticker: str, block: dict[str, Any], run: str) -> list[dict[str, Any]]:
    out, rev, px = [], block.get("rev") or {}, block.get("px") or {}
    if rev.get("lv") and rev.get("an"):
        band = (rev.get("band") or {}).get("pct")
        for h, v in ((6, rev.get("m6")), (12, rev.get("m12"))): out.append({"t": ticker, "m": "rev", "lv": f"L{rev['lv']}", "h": h, "v": v, "ccy": rev.get("ccy"), "b": band, "as": block["as_of"], "an": rev["an"], "run": run})
    if px.get("v") == "QUOTED":
        for h, tri in ((6, px["h6"]), (12, px["h12"])): out.append({"t": ticker, "m": "px", "lv": "QUOTED", "h": h, "v": tri[1], "lo": tri[0], "hi": tri[2], "as": px["as_of"], "run": run})
    return out

def seal_blocks(root: Path) -> tuple[dict[str, dict[str, Any]], str]:
    import v345_view_models as vm
    directory, blocks = root / json.loads((root / "data/v342-sec-core/output/v342-seal-latest.json").read_text(encoding="utf-8"))["local_seal_relative"], {}
    for body in json.loads((directory / "objects.json").read_text(encoding="utf-8")).values():
        if '"' + vm.VM_COMPANY_SCHEMA + '"' in body[:400]:
            for ticker, card in (json.loads(body).get("cards") or {}).items():
                if isinstance(card.get("estimate_ladders"), dict): blocks[ticker.upper()] = card["estimate_ladders"]
    return blocks, directory.name

def score_row(r: dict[str, Any], inp: dict[str, Any], today: date) -> dict[str, Any] | None:
    if r["m"] == "rev":
        anchor, end = date.fromisoformat(r["an"]), r["h"] // 3
        if inp.get("rev_ccy") != r["ccy"]: return None
        got, prev = [], anchor
        for q in sorted((q for q in inp.get("quarters") or [] if isinstance(q, dict) and q.get("end") and q["end"] > r["an"]), key=lambda q: q["end"]):
            if len(got) < end and rt.QUARTER_GAP_DAYS[0] <= ((d := date.fromisoformat(q["end"])) - prev).days <= rt.QUARTER_GAP_DAYS[1]: got.append(q["revenue"]); prev = d
        if len(got) < end or not r["v"]: return None
        act = sum(got); return {"act": float(f"{act:.4g}"), "hit": None if r["b"] is None else int(abs((act / r["v"] - 1) * 100) <= r["b"])}
    closes = sorted((date.fromisoformat(d), c) for d, c in ((inp.get("price") or {}).get("closes") or []) if c)
    at = lambda day: near[1] if (near := next(((d, c) for d, c in reversed(closes) if d <= day), None)) and (day - near[0]).days <= PRICE_SLACK_DAYS else None
    target = date.fromisoformat(r["as"]) + timedelta(days=182 if r["h"] == 6 else 365); base, later = at(date.fromisoformat(r["as"])), at(target)
    if base is None or later is None or today < target: return None
    act = (later / base - 1) * 100; return {"act": float(f"{act:.3g}"), "hit": int(r["lo"] <= act <= r["hi"])}

def score(rows: list[dict[str, Any]], inputs: dict[str, dict[str, Any]], today: date, frozen: dict[str, Any] | None = None) -> dict[str, Any]:
    frozen, by, last, n = ({} if frozen is None else frozen), {}, {}, 0
    for r in rows:
        fk = "|".join(map(str, _key(r)))
        if (s := frozen.get(fk) or score_row(r, inputs.get(r["t"]) or {}, today)) is None: continue
        frozen[fk] = s; n += 1
        if s["hit"] is not None: hits_n = by.setdefault(method(r), [0, 0]); hits_n[0] += s["hit"]; hits_n[1] += 1
        slot = last.setdefault(r["t"], {}); keep = slot.get((r["m"], r["h"]))
        if keep is None or (r["as"], r.get("an", "")) > (keep["as"], keep.get("an", "")): slot[(r["m"], r["h"])] = {**r, **s}
    return {"v": 1, "rec": len(rows), "n": n, "by": by, "last": {t: [[x["m"], x["h"], x["lv"], x["v"], x["act"], x["hit"]] for _, x in sorted(d.items())] for t, d in sorted(last.items())}}

def run(root: Path, now: datetime) -> dict[str, Any]:
    root, out = Path(root), {"collector": "estimate_scorecard"}
    try:
        try: blocks, run_id = seal_blocks(root); out["added"] = append(root, [r for t, b in blocks.items() for r in rows_from_block(t, b, run_id)])
        except (OSError, ValueError, KeyError, TypeError): out["added"] = 0
        if not (rows := [r for r in load_ledger(root) if r.get("m") != "px"]): return {**out, "status": "EMPTY_LEDGER"}
        import ladder_inputs
        report = json.loads((root / "data/v342-sec-core/output/v342-sec-growth-report.json").read_text(encoding="utf-8"))
        prices, frozen = cp.safe_read_json(root / "data/cache/prices/latest.json"), cp.safe_read_json(root / DIR / "frozen.json", {})
        if not isinstance(frozen, dict): frozen = {}
        doc = {**score(rows, ladder_inputs.build_inputs(report, root, now, prices), now.date(), frozen), "at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
        for p, obj in ((root / DIR / "frozen.json", frozen), (root / DIR / "scored.json", doc)):
            tmp = p.with_suffix(".tmp"); tmp.write_text(_jd(obj), encoding="utf-8"); tmp.replace(p)
        return {**out, "status": "OK", "rec": doc["rec"], "scored": doc["n"]}
    except Exception as error: return {**out, "status": "FAILED", "error": type(error).__name__}

def _scored(root: Path, now: datetime) -> dict[str, Any] | None:
    try:
        doc = json.loads((Path(root) / DIR / "scored.json").read_text(encoding="utf-8"))
        at = datetime.strptime(doc["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=now.tzinfo)
        return doc if doc.get("v") == 1 and timedelta(minutes=-5) <= now - at <= MAX_AGE else None
    except Exception: return None

def attach(blocks: dict[str, Any], root: Path, now: datetime) -> dict[str, Any]:
    if doc := _scored(root, now):
        for ticker, rows in doc["last"].items():
            if isinstance(blocks.get(ticker), dict) and rows: blocks[ticker]["sc"] = {"p": rows, "hr": {k: doc["by"][k] for k in {f"{r[0]}:{r[2]}" for r in rows} if k in doc["by"]}}
    return blocks

summary = lambda root, now: {"rec": doc["rec"], "n": doc["n"], "m": dict(sorted(doc["by"].items(), key=lambda kv: (-kv[1][1], kv[0]))[:METHODS_SHOWN])} if (doc := _scored(root, now)) and doc["rec"] else None  # noqa: E731

def v4_option_pnl(trade: dict[str, Any], settle_close: float) -> dict[str, Any]:
    k, bid, ask, close = (cp.finite_float(x, allow_str=True) for x in (trade.get("strike"), trade.get("bid"), trade.get("ask"), settle_close))
    if k is None or k <= 0 or close is None or close < 0 or bid is None or ask is None or not 0 <= bid <= ask: raise ValueError("V4_OPTION_TRADE_INVALID")
    intrinsic = max(k - close, 0.0) if trade["type"] == "P" else max(close - k, 0.0)
    sell, mid, mult = trade["side"] == "SELL", (bid + ask) / 2, float(trade.get("multiplier", 100)) * int(trade.get("contracts", 1))
    pnl, pnl_mid = (bid - intrinsic, mid - intrinsic) if sell else (intrinsic - ask, intrinsic - mid)
    return {"pnl": round(pnl * mult, 2), "pnl_mid": round(pnl_mid * mult, 2), "fill": bid if sell else ask, "intrinsic": round(intrinsic, 4)}

def _window_day(w: str) -> date | None:
    m = _V4_WINDOW.fullmatch(str(w))
    try: return (date(int(m[1]), *_V4_Q_END[int(m[2]) - 1]) if m[2] else date(int(m[1]), int(m[3]), int(m[4]))) if m else None
    except ValueError: return None

def _trailing_losses(windows: dict[str, bool]) -> int:
    n = 0
    for w in sorted((w for w in windows if _window_day(w)), key=lambda w: (_window_day(w), w), reverse=True):
        if not windows[w]: break
        n += 1
    return n

def score_v4_ledger(rows: list[dict[str, Any]]) -> dict[str, Any]:
    latest: dict[str, dict[str, Any]] = {}
    for r in rows:
        k = str(r.get("id"))
        if k not in latest or r.get("state") == "SETTLED" or latest[k].get("state") != "SETTLED": latest[k] = r
    est, opt, est_win, opt_win = {}, {}, {}, {}
    for r in latest.values():
        if r.get("kind") == "est" and r.get("actual") and r.get("estimate") is not None:
            err, lo, hi = abs(r["estimate"] / r["actual"] - 1) * 100, r.get("lo"), r.get("hi")
            e = est.setdefault(r["source"], {"err": [], "hit": []}); e["err"].append(err)
            if lo is not None and hi is not None: e["hit"].append(int(lo <= r["actual"] <= hi))
            est_win.setdefault(str(r.get("window")), {}).setdefault(r["source"], []).append(err)
        elif r.get("kind") == "opt" and r.get("settle_close") is not None:
            try: p = v4_option_pnl(r, r["settle_close"])
            except (ValueError, KeyError, TypeError): continue
            o = opt.setdefault(r["rule"], {"pnl": [], "mid": []}); o["pnl"].append(p["pnl"]); o["mid"].append(p["pnl_mid"])
            w = opt_win.setdefault(r["rule"], {}); w[str(r.get("window"))] = w.get(str(r.get("window")), 0.0) + p["pnl"]
    lost: dict[str, dict[str, bool]] = {f"rule:{rule}": {w: v < 0 for w, v in ws.items()} for rule, ws in opt_win.items()}
    for w, by in est_win.items():
        if "CONSENSUS" in by:
            base = sum(by["CONSENSUS"]) / len(by["CONSENSUS"])
            for s, errs in by.items():
                if s != "CONSENSUS": lost.setdefault(f"source:{s}", {})[w] = sum(errs) / len(errs) > base
    mean = lambda xs: round(sum(xs) / len(xs), 3) if xs else None
    opt_row = lambda o: {"n": len(o["pnl"]), "win_rate": mean([int(x > 0) for x in o["pnl"]]), "profit_factor": round(sum(x for x in o["pnl"] if x > 0) / losses, 3) if (losses := -sum(x for x in o["pnl"] if x < 0)) else None, "max_single_loss": min(0.0, min(o["pnl"])), "net_pnl": round(sum(o["pnl"]), 2), "net_pnl_mid": round(sum(o["mid"]), 2)}
    return {"v": 4, "estimates": {s: {"n": len(e["err"]), "mae_pct": mean(e["err"]), "interval_hit_rate": mean(e["hit"])} for s, e in sorted(est.items())}, "options": {k: opt_row(o) for k, o in sorted(opt.items())}, "demote": sorted(k for k, ws in lost.items() if _trailing_losses(ws) >= V4_DEMOTE_AFTER)}

if __name__ == "__main__":
    from datetime import timezone
    print(_jd(run(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1], datetime.now(timezone.utc).replace(microsecond=0))))
