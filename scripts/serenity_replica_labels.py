#!/usr/bin/env python3
"""v3.5.2 T7 K1: dated per-company events from the public Serenity archive, the labels of the replica (scripts/serenity_replica.py).

Every counted (post, listing) becomes one event: NEW_THESIS (first bullish stance on the name), REAFFIRM (a later one), WATCHLIST (impersonal map of >= 3 names, no stance),
VICTORY_LAP (a gain claim on a held name), REVERSAL (an exit or a trim). Posts that state none of these are counted as `other` and dropped. The reading is the pinned
scripts/serenity_signals.py one (same relay / negation / satire / third-party guards, same type rules as its post_type_timeline) without that function's 120-day window.
An event carries the post time, the cashtag listing, the CIK (US names only, through the caller's ticker map), the layer words found in the post, and a quote of at most 200 characters
with the link. Quotes stay in the scratch events file; the replica config keeps counts and metrics only. Derived metadata, not evidence and not a pick of this project.

shortcut: the CIK map is the caller's (current members and rows), a delisted US ticker outside it stays cik=None and is counted; upgrade with an SEC ticker history file.
Run: python scripts/serenity_replica_labels.py --archive serenity_archive.json --identity identity_shards_latest.json --ticker-cik tk_cik.json --run-on YYYY-MM-DD --out events.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import serenity_signals as sig  # noqa: E402

ROOT = SCRIPT_DIR.parent
LAYER_MAP = ROOT / "config" / "universe-layer-map-v1.json"
TYPES = ("NEW_THESIS", "REAFFIRM", "WATCHLIST", "VICTORY_LAP", "REVERSAL")
QUOTE_MAX = 200
BURN_IN_DAYS = 30   # names first seen this soon after the archive starts are probably older holdings, not new theses
DISCLAIMER_RE = re.compile(r"\b(?:didn't|didnt|never|not)\s+(?:really\s+)?(?:call|tell)\b", re.I)


def layer_words(text: str, layers: dict[str, Any]) -> list[str]:
    """Layers of config/universe-layer-map-v1.json whose keywords occur in the post (a hint of the stated bottleneck, ordered by hits), not a classification."""
    low = text.lower()
    hits = {name: sum(bool(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", low)) for w in row["keywords"]) for name, row in layers.items()}
    return [name for name, n in sorted(hits.items(), key=lambda x: (-x[1], x[0])) if n]


def quote_of(body: str, key: str, mapping: dict[str, Any], us: set[str]) -> str:
    """The first clause that names the listing, cut to QUOTE_MAX characters."""
    for line, _ in sig.post_lines(body):
        for clause in sig.split_clauses(line):
            if any(span[2] == key for span in sig.listing_spans(clause, mapping, us)):
                return " ".join(clause.split())[:QUOTE_MAX]
    return " ".join(body.split())[:QUOTE_MAX]


def build_events(archive: dict[str, Any], mapping: dict[str, Any], us: set[str], now: datetime, ticker_cik: dict[str, int] | None = None,
                 layers: dict[str, Any] | None = None, burn_in_days: int = BURN_IN_DAYS) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """(events sorted by time, post id and symbol; stats). A multi-ticker post gives one event per counted listing. Deltas to the pinned post_type_timeline (replica only): a gain claim on a
    name not held yet in the window is no thesis (claim_on_unheld), and a name first bullish inside the first `burn_in_days` of the archive is marked held but never a NEW_THESIS (burn_in)."""
    ticker_cik, layers = ticker_cik or {}, layers or {}
    posts, stats = sig._prepared_posts(archive, now, set())
    stats = Counter(stats)
    cands = []
    for post in posts:
        body = str(post.get("text") or "")
        reading = sig.analyze_post(body, mapping, us)
        counted = set(reading["found"]) - reading["relay_keys"]
        if not counted:
            continue
        third, personal = set(), set()
        for line, is_third in sig.post_lines(body):
            (third if is_third else personal).update(sig.listings_in(line, mapping, us))
        for key in counted:
            cands.append((post["createdAtISO"], post["_source_key"], key, post, body, reading, key in third - personal,
                          len(counted) >= 3 and not reading["stance"] and not third, bool(sig.SATIRE.search(body))))
    cands.sort(key=lambda c: (c[0], c[1], c[2]))
    burn_end = (datetime.fromisoformat(posts[0]["createdAtISO"].replace("Z", "+00:00")) + timedelta(days=burn_in_days)).strftime("%Y-%m-%dT%H:%M:%SZ") if posts else ""
    held: set[str] = set()
    events = []
    for created, post_id, key, post, body, reading, third_only, map_post, satire in cands:
        stance = reading["stance"].get(key)
        if satire or third_only:
            kind = None
        elif map_post:
            kind = "WATCHLIST"
        elif key in held and sig.VICTORY_CLAIM.search(body) and stance not in {"BEARISH", "TRIM"} and not DISCLAIMER_RE.search(body):
            kind = "VICTORY_LAP"
        elif stance == "BULLISH" and key not in held and sig.VICTORY_CLAIM.search(body) and not DISCLAIMER_RE.search(body):
            kind = None   # "up 40% since I bought": a boast about an older holding, not the opening of a thesis
            held.add(key)
            stats["claim_on_unheld"] += 1
        elif stance == "BULLISH":
            kind = "REAFFIRM" if key in held else ("BURN_IN" if created < burn_end else "NEW_THESIS")
            held.add(key)
            if kind == "BURN_IN":
                kind = None
                stats["burn_in"] += 1
        elif stance in {"BEARISH", "TRIM"}:
            kind = "REVERSAL"
        else:
            kind = None
        if kind is None:
            stats["other"] += 1
            continue
        listing = reading["found"][key]
        url = f"https://x.com/aleabitoreddit/status/{post_id}" if post_id.isdigit() else str(post.get("sourceUrl") or "")
        events.append({"type": kind, "symbol": key, "cik": ticker_cik.get(key), "market": listing.get("exchange") or "US", "created_at": created, "date": created[:10],
                       "post_id": post_id, "url": url, "layers": layer_words(body, layers), "topic": key in reading["thesis"],
                       "exit_kind": ("TRIM" if stance == "TRIM" else "EXIT") if kind == "REVERSAL" else None, "after_thesis": key in held if kind == "REVERSAL" else None,
                       "quote": quote_of(body, key, mapping, us)})
    first_map: dict[str, str] = {}
    for e in events:
        if e["type"] == "WATCHLIST":
            first_map.setdefault(e["symbol"], e["date"])
    for e in events:   # her first watchlist map of the name: a thesis date can lag her first public mention of it (lead time is also measured to this day)
        e["first_map_date"] = first_map.get(e["symbol"])
    return events, dict(stats)


def report(events: list[dict[str, Any]], stats: dict[str, int]) -> dict[str, Any]:
    """Counts per year and type, names per type, and what the model can use (a US name with a CIK)."""
    per_year: dict[str, Counter] = {}
    for e in events:
        per_year.setdefault(e["date"][:4], Counter())[e["type"]] += 1
    names = {t: len({e["symbol"] for e in events if e["type"] == t}) for t in TYPES}
    thesis = [e for e in events if e["type"] == "NEW_THESIS"]
    return {"events": len(events), "per_year_type": {y: {t: c.get(t, 0) for t in TYPES} for y, c in sorted(per_year.items())},
            "totals": {t: sum(e["type"] == t for e in events) for t in TYPES}, "names": names,
            "new_thesis_non_us": sum(e["market"] != "US" for e in thesis), "new_thesis_us_without_cik": sum(e["market"] == "US" and e["cik"] is None for e in thesis),
            "new_thesis_usable": sum(e["cik"] is not None for e in thesis), "first": events[0]["date"] if events else None, "last": events[-1]["date"] if events else None,
            "post_stats": stats}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--archive", type=Path, required=True)
    ap.add_argument("--identity", type=Path, default=sig.IDENTITY)
    ap.add_argument("--ticker-cik", type=Path, default=None, help="{ticker: cik}; without it every event has cik=None")
    ap.add_argument("--run-on", required=True, help="YYYY-MM-DD: posts after the end of this day are ignored")
    ap.add_argument("--out", type=Path, required=True, help="events JSON (with quotes: keep it in a scratch dir)")
    ap.add_argument("--report", type=Path, default=None)
    a = ap.parse_args(argv)
    now = datetime.fromisoformat(a.run_on).replace(tzinfo=timezone.utc) + timedelta(days=1)
    archive = json.loads(a.archive.read_text(encoding="utf-8"))
    mapping = json.loads(sig.TICKER_MAP.read_text(encoding="utf-8"))
    layers = json.loads(LAYER_MAP.read_text(encoding="utf-8"))["layers"]
    tk = {k: int(v) for k, v in json.loads(a.ticker_cik.read_text(encoding="utf-8")).items()} if a.ticker_cik else {}
    events, stats = build_events(archive, mapping, sig.us_symbols(a.identity), now, tk, layers)
    rep = report(events, stats)
    rep["archive_sha256"], rep["archive_posts"] = archive.get("sha256"), len(archive.get("posts", []))
    a.out.write_text(json.dumps(events, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    if a.report:
        a.report.write_text(json.dumps(rep, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"status": "OK", **{k: rep[k] for k in ("events", "totals", "new_thesis_usable")}}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
