#!/usr/bin/env python3
"""v3.5.0 (T16) estimate scorecard: every published estimate goes into a local append-only ledger, and when the actual arrives it is scored.

Off-slot (no network, no KV): `run(root, now)` (1) appends the estimates of the latest local seal's company view models to
data/cache/estimate_scorecard/ledger.jsonl, (2) scores every ledger row whose horizon has passed against the quarterly revenue of the SEC
companyfacts (ladder_inputs) and the T05 price cache, and (3) writes scored.json. The slot only READS scored.json (`attach`, `summary`): the result
rides inside the existing estimate_ladders block (`sc`) and the Top20 view model (`sc`); no new blob. Every function degrades to nothing, never raises into the seal.

Methods: rev:L1..L5 (6M and 12M revenue; hit = the actual is within the published backtest band of the estimate) and px:QUOTED (6M and 12M base
price change; hit = the actual change lies between the published bear and bull). Rows are keyed (ticker, method, horizon, anchor quarter | month),
so a re-seal never adds a row.
shortcut: no hit test for a revenue band that was undefined; the price rows of one name overlap across months (n is inflated), use non-overlapping windows when n >= 24.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import revenue_trend as rt  # noqa: E402
import core_primitives as cp  # noqa: E402

DIR = Path("data/cache/estimate_scorecard")
HORIZONS = (6, 12)
MAX_AGE = timedelta(days=8)   # a scored.json older than this is not shown (the job is dead)
PRICE_SLACK_DAYS = 7          # base and actual = the nearest close ON OR BEFORE the date, at most this many days earlier (the cache is resampled: the exact day may be missing)
METHODS_SHOWN = 6


def _jd(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _key(r: dict[str, Any]) -> tuple:
    return r["t"], r["m"], r["h"], r["an"] if r["m"] == "rev" else r["as"][:7]


def method(r: dict[str, Any]) -> str:
    return f"{r['m']}:{r['lv']}"


def rows_from_block(ticker: str, block: dict[str, Any], run: str) -> list[dict[str, Any]]:
    """Ledger rows of one sealed estimate_ladders block (only what the card published)."""
    out: list[dict[str, Any]] = []
    rev, px = block.get("rev") or {}, block.get("px") or {}
    if rev.get("lv") and rev.get("an"):
        band = (rev.get("band") or {}).get("pct")
        for h, v in ((6, rev.get("m6")), (12, rev.get("m12"))):
            out.append({"t": ticker, "m": "rev", "lv": f"L{rev['lv']}", "h": h, "v": v, "ccy": rev.get("ccy"), "b": band, "as": block["as_of"], "an": rev["an"], "run": run})
    if px.get("v") == "QUOTED":
        for h, tri in ((6, px["h6"]), (12, px["h12"])):
            out.append({"t": ticker, "m": "px", "lv": "QUOTED", "h": h, "v": tri[1], "lo": tri[0], "hi": tri[2], "as": px["as_of"], "run": run})
    return out


def load_ledger(root: Path) -> list[dict[str, Any]]:
    path = root / DIR / "ledger.jsonl"
    rows = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue   # a torn last line from a killed run loses only itself
    except OSError:
        pass
    return rows


def append(root: Path, rows: list[dict[str, Any]]) -> int:
    """Append the rows whose key is new; returns how many were added. Never rewrites an existing line."""
    have = {_key(r) for r in load_ledger(root)}
    new = []
    for r in rows:
        if _key(r) not in have:
            have.add(_key(r))
            new.append(r)
    if new:
        (root / DIR).mkdir(parents=True, exist_ok=True)
        with open(root / DIR / "ledger.jsonl", "a", encoding="utf-8", newline="\n") as f:
            f.write("".join(_jd(r) + "\n" for r in new))
    return len(new)


def seal_blocks(root: Path) -> tuple[dict[str, dict[str, Any]], str]:
    """({TICKER: estimate_ladders block}, run id) of the latest local seal's company view models; ({}, "") when there is none."""
    import v345_view_models as vm
    latest = json.loads((root / "data/v342-sec-core/output/v342-seal-latest.json").read_text(encoding="utf-8"))
    directory = root / latest["local_seal_relative"]
    blocks: dict[str, dict[str, Any]] = {}
    for body in json.loads((directory / "objects.json").read_text(encoding="utf-8")).values():
        if '"' + vm.VM_COMPANY_SCHEMA + '"' not in body[:400]:
            continue
        for ticker, card in (json.loads(body).get("cards") or {}).items():
            if isinstance(card.get("estimate_ladders"), dict):
                blocks[ticker.upper()] = card["estimate_ladders"]
    return blocks, directory.name


def score_row(r: dict[str, Any], inp: dict[str, Any], today: date) -> dict[str, Any] | None:
    """{act, hit} when the horizon has passed and the actual is in the inputs, else None (still pending)."""
    if r["m"] == "rev":
        anchor, end = date.fromisoformat(r["an"]), r["h"] // 3
        if inp.get("rev_ccy") != r["ccy"]:
            return None
        got, prev = [], anchor
        for q in sorted((q for q in inp.get("quarters") or [] if isinstance(q, dict) and q.get("end") and q["end"] > r["an"]), key=lambda q: q["end"]):
            d = date.fromisoformat(q["end"])
            if len(got) < end and rt.QUARTER_GAP_DAYS[0] <= (d - prev).days <= rt.QUARTER_GAP_DAYS[1]:
                got.append(q["revenue"])
                prev = d
        if len(got) < end or not r["v"]:
            return None
        act = sum(got)
        err = (act / r["v"] - 1) * 100
        return {"act": float(f"{act:.4g}"), "hit": None if r["b"] is None else int(abs(err) <= r["b"])}
    closes = sorted((date.fromisoformat(d), c) for d, c in ((inp.get("price") or {}).get("closes") or []) if c)

    def at(day: date) -> float | None:
        near = next(((d, c) for d, c in reversed(closes) if d <= day), None)
        return near[1] if near and (day - near[0]).days <= PRICE_SLACK_DAYS else None
    target = date.fromisoformat(r["as"]) + timedelta(days=182 if r["h"] == 6 else 365)
    base, later = at(date.fromisoformat(r["as"])), at(target)
    if base is None or later is None or today < target:
        return None
    act = (later / base - 1) * 100
    return {"act": float(f"{act:.3g}"), "hit": int(r["lo"] <= act <= r["hi"])}


def score(rows: list[dict[str, Any]], inputs: dict[str, dict[str, Any]], today: date, frozen: dict[str, Any] | None = None) -> dict[str, Any]:
    """The scored.json body: {rec, n, by: {method: [hits, n]}, last: {TICKER: [row + act + hit, ...]}}. Deterministic in (rows, inputs, today, frozen).
    `frozen` ({row key: {act, hit}}, updated in place) holds the first scoring of each row: the first filing after the horizon decides, a later restatement never flips it."""
    frozen = {} if frozen is None else frozen
    by: dict[str, list[int]] = {}
    last: dict[str, dict[tuple, dict[str, Any]]] = {}
    n = 0
    for r in rows:
        fk = "|".join(map(str, _key(r)))
        s = frozen.get(fk) or score_row(r, inputs.get(r["t"]) or {}, today)
        if s is None:
            continue
        frozen[fk] = s
        n += 1
        if s["hit"] is not None:
            hits_n = by.setdefault(method(r), [0, 0])
            hits_n[0] += s["hit"]
            hits_n[1] += 1
        slot = last.setdefault(r["t"], {})
        keep = slot.get((r["m"], r["h"]))
        if keep is None or (r["as"], r["an"] if "an" in r else "") > (keep["as"], keep.get("an", "")):
            slot[(r["m"], r["h"])] = {**r, **s}
    return {"v": 1, "rec": len(rows), "n": n, "by": by,
            "last": {t: [[x["m"], x["h"], x["lv"], x["v"], x["act"], x["hit"]] for _, x in sorted(d.items())] for t, d in sorted(last.items())}}


def run(root: Path, now: datetime) -> dict[str, Any]:
    """The off-slot step: record the latest seal, score the ledger, write scored.json. Never raises."""
    root = Path(root)
    out: dict[str, Any] = {"collector": "estimate_scorecard"}
    try:
        try:
            blocks, run_id = seal_blocks(root)
            out["added"] = append(root, [r for t, b in blocks.items() for r in rows_from_block(t, b, run_id)])
        except (OSError, ValueError, KeyError, TypeError):
            out["added"] = 0
        rows = [r for r in load_ledger(root) if r.get("m") != "px"]   # v3.5.4: the 12M model price return is withdrawn (v345_view_models.card_block), so its past rows are neither scored nor shown
        if not rows:
            return {**out, "status": "EMPTY_LEDGER"}
        import ladder_inputs
        report = json.loads((root / "data/v342-sec-core/output/v342-sec-growth-report.json").read_text(encoding="utf-8"))
        try:
            prices = json.loads((root / "data/cache/prices/latest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prices = None
        try:
            frozen = json.loads((root / DIR / "frozen.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            frozen = {}
        doc = {**score(rows, ladder_inputs.build_inputs(report, root, now, prices), now.date(), frozen), "at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
        frozen_path = root / DIR / "frozen.json"
        frozen_tmp = frozen_path.with_suffix(".tmp")
        frozen_tmp.write_text(_jd(frozen), encoding="utf-8")
        frozen_tmp.replace(frozen_path)   # atomic: a killed run never leaves a torn frozen.json
        target = root / DIR / "scored.json"
        tmp = target.with_suffix(".tmp")
        tmp.write_text(_jd(doc), encoding="utf-8")
        tmp.replace(target)
        return {**out, "status": "OK", "rec": doc["rec"], "scored": doc["n"]}
    except Exception as error:
        return {**out, "status": "FAILED", "error": type(error).__name__}


def _scored(root: Path, now: datetime) -> dict[str, Any] | None:
    try:
        doc = json.loads((Path(root) / DIR / "scored.json").read_text(encoding="utf-8"))
        at = datetime.strptime(doc["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=now.tzinfo)
        return doc if doc.get("v") == 1 and timedelta(minutes=-5) <= now - at <= MAX_AGE else None
    except Exception:
        return None


def attach(blocks: dict[str, Any], root: Path, now: datetime) -> dict[str, Any]:
    """Adds `sc` = {p: [[kind, h, level, estimate, actual, hit|null]], hr: {method: [hits, n]}} to the blocks of the names that have a scored estimate."""
    doc = _scored(root, now)
    if doc:
        for ticker, rows in doc["last"].items():
            if isinstance(blocks.get(ticker), dict) and rows:
                blocks[ticker]["sc"] = {"p": rows, "hr": {k: doc["by"][k] for k in {f"{r[0]}:{r[2]}" for r in rows} if k in doc["by"]}}
    return blocks


def summary(root: Path, now: datetime) -> dict[str, Any] | None:
    """The Top20 line: {rec: rows in the ledger, n: scored rows, m: {method: [hits, n]} (the METHODS_SHOWN with most rows)}; None without a fresh scored.json."""
    doc = _scored(root, now)
    if not doc or not doc["rec"]:
        return None
    top = sorted(doc["by"].items(), key=lambda kv: (-kv[1][1], kv[0]))[:METHODS_SHOWN]
    return {"rec": doc["rec"], "n": doc["n"], "m": dict(top)}


# ---- v4.0 Workbench accountability ledger (local-only, additive: nothing above changes, nothing here is sealed) ----
V4_LEDGER, V4_TIERS, V4_DEMOTE_AFTER = "ledger_v4.jsonl", ("TIER1", "TIER2", "TIER3_SOCIAL", "CONSENSUS"), 2


def _v4_key(r: dict[str, Any]) -> tuple:
    return str(r.get("id")), str(r.get("state", "OPEN"))


def load_v4_ledger(directory: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        for line in (Path(directory) / V4_LEDGER).read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        pass
    return rows


def append_v4_ledger(directory: Path, rows: list[dict[str, Any]]) -> int:
    """Append-only and idempotent per (id, state): an OPEN row and its later SETTLED copy are two lines; a rerun adds nothing."""
    have = {_v4_key(r) for r in load_v4_ledger(directory)}
    new = [r for r in rows if r.get("id") and _v4_key(r) not in have and not have.add(_v4_key(r))]
    if new:
        Path(directory).mkdir(parents=True, exist_ok=True)
        with open(Path(directory) / V4_LEDGER, "a", encoding="utf-8", newline="\n") as f:
            f.write("".join(_jd(r) + "\n" for r in new))
    return len(new)


def v4_option_pnl(trade: dict[str, Any], settle_close: float) -> dict[str, Any]:
    """Expiry P&L with realistic fills (SELL at the bid, BUY at the ask) and the mid fill as the benchmark. ValueError on a non-finite strike /
    close or a quote outside 0 <= bid <= ask."""
    k, bid, ask, close = (cp.finite_float(x, allow_str=True) for x in (trade.get("strike"), trade.get("bid"), trade.get("ask"), settle_close))
    if k is None or k <= 0 or close is None or close < 0 or bid is None or ask is None or not 0 <= bid <= ask:
        raise ValueError("V4_OPTION_TRADE_INVALID")
    intrinsic = max(k - close, 0.0) if trade["type"] == "P" else max(close - k, 0.0)
    sell, mid, mult = trade["side"] == "SELL", (bid + ask) / 2, float(trade.get("multiplier", 100)) * int(trade.get("contracts", 1))
    pnl, pnl_mid = (bid - intrinsic, mid - intrinsic) if sell else (intrinsic - ask, intrinsic - mid)
    return {"pnl": round(pnl * mult, 2), "pnl_mid": round(pnl_mid * mult, 2), "fill": bid if sell else ask, "intrinsic": round(intrinsic, 4)}


_V4_WINDOW = re.compile(r"^(\d{4})-(?:Q([1-4])|(\d{2})-(\d{2}))$")
_V4_Q_END = ((3, 31), (6, 30), (9, 30), (12, 31))


def _window_day(w: str) -> date | None:
    """A sortable window: YYYY-Q[1-4] (its quarter end) or YYYY-MM-DD; anything else (e.g. LIVE) is not a scored window."""
    m = _V4_WINDOW.fullmatch(str(w))
    try:
        return (date(int(m[1]), *_V4_Q_END[int(m[2]) - 1]) if m[2] else date(int(m[1]), int(m[3]), int(m[4]))) if m else None
    except ValueError:
        return None


def _trailing_losses(windows: dict[str, bool]) -> int:
    n = 0
    for w in sorted((w for w in windows if _window_day(w)), key=lambda w: (_window_day(w), w), reverse=True):
        if not windows[w]:
            break
        n += 1
    return n


def score_v4_ledger(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Tier-1 / Tier-2 / Tier-3 social / consensus revenue and order MAE and interval hit rate; 4-way option profit factor, win rate, max single
    loss (bid / ask fills, mid benchmark). A source or rule losing V4_DEMOTE_AFTER windows in a row is flagged for demotion
    (a source loses a window when its MAE is worse than the consensus MAE of that window; a rule when its window P&L is negative)."""
    latest: dict[str, dict[str, Any]] = {}
    for r in rows:   # the last line per id wins, except that an OPEN line never replaces a SETTLED one
        k = str(r.get("id"))
        if k not in latest or r.get("state") == "SETTLED" or latest[k].get("state") != "SETTLED":
            latest[k] = r
    est: dict[str, dict[str, list]] = {}
    opt: dict[str, dict[str, list]] = {}
    est_win: dict[str, dict[str, list[float]]] = {}
    opt_win: dict[str, dict[str, float]] = {}
    for r in latest.values():
        if r.get("kind") == "est" and r.get("actual") and r.get("estimate") is not None:
            err, lo, hi = abs(r["estimate"] / r["actual"] - 1) * 100, r.get("lo"), r.get("hi")
            e = est.setdefault(r["source"], {"err": [], "hit": []})
            e["err"].append(err)
            if lo is not None and hi is not None:
                e["hit"].append(int(lo <= r["actual"] <= hi))
            est_win.setdefault(str(r.get("window")), {}).setdefault(r["source"], []).append(err)
        elif r.get("kind") == "opt" and r.get("settle_close") is not None:
            try:
                p = v4_option_pnl(r, r["settle_close"])
            except (ValueError, KeyError, TypeError):
                continue   # an invalid trade row is never scored
            o = opt.setdefault(r["rule"], {"pnl": [], "mid": []})
            o["pnl"].append(p["pnl"])
            o["mid"].append(p["pnl_mid"])
            w = opt_win.setdefault(r["rule"], {})
            w[str(r.get("window"))] = w.get(str(r.get("window")), 0.0) + p["pnl"]
    lost: dict[str, dict[str, bool]] = {}
    for w, by in est_win.items():
        if "CONSENSUS" in by:
            base = sum(by["CONSENSUS"]) / len(by["CONSENSUS"])
            for s, errs in by.items():
                if s != "CONSENSUS":
                    lost.setdefault(f"source:{s}", {})[w] = sum(errs) / len(errs) > base
    for rule, ws in opt_win.items():
        lost[f"rule:{rule}"] = {w: v < 0 for w, v in ws.items()}
    mean = lambda xs: round(sum(xs) / len(xs), 3) if xs else None  # noqa: E731

    def opt_row(o: dict[str, list]) -> dict[str, Any]:
        gains, losses = sum(x for x in o["pnl"] if x > 0), -sum(x for x in o["pnl"] if x < 0)
        return {"n": len(o["pnl"]), "win_rate": mean([int(x > 0) for x in o["pnl"]]), "profit_factor": round(gains / losses, 3) if losses else None,
                "max_single_loss": min(0.0, min(o["pnl"])), "net_pnl": round(sum(o["pnl"]), 2), "net_pnl_mid": round(sum(o["mid"]), 2)}
    return {"v": 4, "estimates": {s: {"n": len(e["err"]), "mae_pct": mean(e["err"]), "interval_hit_rate": mean(e["hit"])} for s, e in sorted(est.items())},
            "options": {k: opt_row(o) for k, o in sorted(opt.items())},
            "demote": sorted(k for k, ws in lost.items() if _trailing_losses(ws) >= V4_DEMOTE_AFTER)}


if __name__ == "__main__":
    from datetime import timezone
    print(_jd(run(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1], datetime.now(timezone.utc).replace(microsecond=0))))
