#!/usr/bin/env python3
"""v3.4.7 T09b: offline builder of the r4 backtest rows, their frozen fixture and the KEPT / DROPPED receipt.

Reads only a local cache (no network): EDGAR full-index master.gz files (cache name = sha256 of the URL, as the fetch helper wrote them), XBRL
companyfacts of listed names (`Cache/sec_companyfacts/ciks`), of delisted names (`dead_facts`) and `Cache/sec_companyfacts/company_tickers.json`.
Same cache + same config + same seed give byte-identical rows, fixture and receipt. The receipt names the inputs (counts + master.gz digest).
Usage: python scripts/serenity_build_rows_r4.py --cache <dir> [--run-on YYYY-MM-DD] [--alive 600 --dead 500]
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bottleneck_top20_v3 as top20  # noqa: E402
import serenity_backtest_r4 as bt  # noqa: E402
import serenity_data_t09a as t09  # noqa: E402
import serenity_rules_r4 as r4  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "serenity-r4-backtest-rows.json.gz"
RECEIPT = ROOT / "config" / "serenity-r4-receipt-v1.json"
SILENT_WINDOW_DAYS = 410   # a year plus the annual-report deadline slack: a member with no periodic filing and no terminal form in it is SILENT


def quarter_ends(first: date, last: date) -> list[str]:
    out, d = [], first
    while d <= last:
        out.append(d.isoformat())
        m, y = d.month + 3, d.year
        if m > 12:
            m, y = m - 12, y + 1
        nxt = date(y, m, 28) + timedelta(days=4)
        d = nxt - timedelta(days=nxt.day)
    return out


def ttm(series: dict, end_limit: str, tolerance_days: int = 20):
    """Sum of the latest four contiguous quarters ending on or before end_limit (None unless the newest ends within tolerance of end_limit)."""
    ends = sorted(e for e in series if e <= end_limit)
    if len(ends) < 4:
        return None
    last4 = ends[-4:]
    if (date.fromisoformat(end_limit) - date.fromisoformat(last4[-1])).days > 120 + tolerance_days:
        return None
    if any(not 80 <= (date.fromisoformat(b) - date.fromisoformat(a)).days <= 105 for a, b in zip(last4, last4[1:])):
        return None
    return sum(series[e]["val"] for e in last4), last4[-1]


def build_rows(cache: Path, cfg: dict, n_alive: int, n_dead: int) -> tuple[list[dict], dict]:
    http, alive_dir, dead_dir = cache / "http", cache / "Cache/sec_companyfacts/ciks", cache / "dead_facts"
    index_rows, missing, digests = [], [], []
    for year in range(2017, 2027):
        for q in range(1, 5):
            if (year, q) < (2017, 3):
                continue
            path = http / hashlib.sha256(f"https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{q}/master.gz".encode()).hexdigest()
            if not path.exists():
                missing.append(f"{year}Q{q}")
                continue
            raw = path.read_bytes()
            digests.append(hashlib.sha256(raw).hexdigest())
            index_rows += t09.parse_master_index(raw)
    archive = t09.build_archive(index_rows)
    asofs = quarter_ends(date(2019, 3, 31), date(2025, 9, 30))
    tickers_raw = (cache / "Cache/sec_companyfacts/company_tickers.json").read_bytes()
    listed = {str(int(v["cik_str"])) for v in json.loads(tickers_raw).values()}
    members = {a: set(t09.universe_as_of(archive, a)) for a in asofs}
    ever = sorted(set().union(*members.values()), key=int)
    alive_pool = [c for c in ever if c in listed and (alive_dir / f"CIK{int(c):010d}.json").exists()]
    dead_pool = [c for c in ever if c not in listed]
    seed = cfg["protocol"]["bootstrap"]["seed"]
    alive = sorted(random.Random(seed).sample(alive_pool, min(n_alive, len(alive_pool))), key=int)
    dead = sorted(random.Random(seed + 1).sample(dead_pool, min(n_dead, len(dead_pool))), key=int)
    rows, stats = [], {"alive_names": 0, "dead_names": 0, "no_facts": 0}
    for group, is_dead in ((alive, False), (dead, True)):
        for cik in group:
            path = (dead_dir if is_dead else alive_dir) / f"CIK{int(cik):010d}.json"
            raw = path.read_bytes() if path.exists() else b""
            facts = json.loads(raw) if len(raw) > 2 else None   # a 2-byte file is a remembered 404 (no XBRL facts)
            if not facts or not facts.get("facts"):
                stats["no_facts"] += 1
                continue
            entry = archive[cik]
            try:
                _, series = top20._quarter_series(facts, top20.REVENUE_TAGS)
            except Exception:  # noqa: BLE001 - a filer with an unreadable facts tree has no series
                series = {}
            if not series:
                stats["no_facts"] += 1
                continue
            used = False
            for asof in asofs:
                if cik not in members[asof]:
                    continue
                floor = (date.fromisoformat(asof) - timedelta(days=365)).isoformat()
                feats = r4.features(facts, int(cik), asof, offerings_12m=t09.offering_count(entry, asof),
                                    late_notices_12m=sum(1 for x in entry["late"] if floor <= x <= asof))
                if feats is None:
                    continue
                qe = feats["quarter_end"]
                now_t = ttm({e: v for e, v in series.items() if e <= qe}, qe)
                fwd_t = ttm(series, (date.fromisoformat(qe) + timedelta(days=364)).isoformat())
                outcome = round(fwd_t[0] / now_t[0] - 1, 6) if now_t and fwd_t and now_t[0] > 0 and fwd_t[1] > qe else None
                terminal = t09.terminal_within(entry, asof, 365) is not None
                end = (date.fromisoformat(asof) + timedelta(days=SILENT_WINDOW_DAYS)).isoformat()
                # F08: no outcome, no terminal form and no periodic filing for a year is a silent failure, not a missing value
                silent = (not terminal and outcome is None and not any(asof < f <= end for f in entry["periodic"]))
                rows.append({"cik": cik, "asof": asof, "dead": is_dead, "outcome": outcome, "terminal": terminal, "silent": silent,
                             "features": {k: (round(v, 6) if isinstance(v, float) else v) for k, v in feats.items()
                                          if k not in ("quarter_end", "filed", "revenue_yoy_prev")}})
                used = True
            if used:
                stats["dead_names" if is_dead else "alive_names"] += 1
    rows.sort(key=lambda r: (r["asof"], int(r["cik"])))
    meta = {"asofs": asofs, "stats": stats, "seed": seed, "sample": {"alive": len(alive), "dead": len(dead)},
            "survivorship": [t09.survivorship_report(archive, a, listed) for a in asofs],
            "inputs": {"index_quarters": len(digests), "index_missing": missing, "index_rows": len(index_rows), "archive_ciks": len(archive),
                       "master_gz_sha256": hashlib.sha256("".join(digests).encode()).hexdigest(), "tickers_sha256": hashlib.sha256(tickers_raw).hexdigest(),
                       "alive_pool": len(alive_pool), "dead_pool": len(dead_pool)}}
    return rows, meta


def build_receipt(rows: list[dict], meta: dict, cfg: dict, run_on: str) -> dict:
    back = bt.run_backtest(rows, cfg)
    every = {**back["rules"], **back["extra_lines"]}
    usable = [r for r in rows if r["outcome"] is not None or r["terminal"] or r["silent"]]
    ids = lambda name: sorted(rid for rid, v in every.items() if v["verdict"] == name)  # noqa: E731
    return {
        "schema": "serenity-r4-receipt-v1", "ruleset_version": cfg["ruleset_version"], "config_sha256": r4.config_sha256(), "run_on": run_on,
        "rows_fixture": "tests/fixtures/serenity-r4-backtest-rows.json.gz", "rows_sha256": bt.rows_sha256(rows), "rows": len(rows), "rows_with_outcome": len(usable),
        "builder": "scripts/serenity_build_rows_r4.py (offline, reads the cached inputs named under provenance.inputs)",
        "provenance": {"data": "public SEC data only: EDGAR full-index master.gz 2017Q3-2026Q4, XBRL companyfacts (point-in-time by filing date), no prices, no person input",
                       "inputs": meta["inputs"],
                       "survivorship_by_asof": [{k: s[k] for k in ("asof", "members", "still_listed_today", "survivor_share")} for s in meta["survivorship"]],
                       "names": {"alive_sampled": meta["sample"]["alive"], "dead_sampled": meta["sample"]["dead"], "usable_alive": meta["stats"]["alive_names"], "usable_dead": meta["stats"]["dead_names"]},
                       "seed": meta["seed"], "dead_rows": sum(1 for r in rows if r["dead"]), "terminal_rows": sum(1 for r in rows if r["terminal"]),
                       "silent_rows": sum(1 for r in rows if r["silent"]), "silent_window_days": SILENT_WINDOW_DAYS,
                       # N06: silent rows of names still listed today are scored -100 % like the delisted ones; listed apart so the split is visible
                       "silent_still_listed": [[r["cik"], r["asof"]] for r in rows if r["silent"] and not r["dead"]]},
        "counts": back["counts"], "verdicts": {rid: v["verdict"] for rid, v in every.items()},
        "kept": ids("KEPT"), "kept_marginal": ids("KEPT_MARGINAL"), "dropped": ids("DROPPED"),
        "unvalidated": ids("UNVALIDATED"), "undefined": ids("UNDEFINED"),
        "backtest": back,
        "limits": ["Outcome is forward four-quarter revenue growth (fundamentals), not price return: price history is outside the SEC/BLS-only data of this release.",
                   "A terminal form inside the window counts as -100 % in the primary treatment (mergers are not separated from failures); the sensitivity excludes terminal names; the third treatment also counts silent members (no filing, no terminal form) as -100 %. All three must agree.",
                   "KEPT_MARGINAL: the primary-treatment test CI95 of the mean spread includes 0.",
                   "R10 uses the offering-filing count as a document-free proxy for an active ATM; the live card uses the parsed prospectus text.",
                   "Names come from a seeded sample of the as-of universe, not all filers; coverage is reported in provenance."]}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--run-on", default="2026-11-29")
    parser.add_argument("--alive", type=int, default=600)
    parser.add_argument("--dead", type=int, default=500)
    args = parser.parse_args()
    cfg = r4.load_config()
    rows, meta = build_rows(args.cache, cfg, args.alive, args.dead)
    with FIXTURE.open("wb") as out, gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as gz:   # mtime 0: byte-identical re-runs
        gz.write(json.dumps(rows, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    receipt = build_receipt(rows, meta, cfg, args.run_on)
    RECEIPT.write_text(json.dumps(receipt, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print("rows", len(rows), "counts", receipt["counts"], "kept", receipt["kept"], "marginal", receipt["kept_marginal"], "dropped", receipt["dropped"],
          "silent", receipt["provenance"]["silent_rows"])


if __name__ == "__main__":
    main()
