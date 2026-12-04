#!/usr/bin/env python3
"""v4.0 Workbench CLI: local-only research run that writes JSON receipts, Markdown dossiers and a standalone offline dashboard.html
(5 tabs) ONLY under --out-dir (default %LOCALAPPDATA%\\InvestorIntelligence\\workbench). It refuses an out dir inside the repository, never
writes a git-tracked file, never touches KV, and nothing here is imported by the public seal (dual track).

  --offline-demo   synthetic sample data only (no network, no module calls): the smoke path
  --refresh        calls the optional Worker 2A / 2B modules through the duck-typed protocol
                   `workbench_payload(root=, as_of=, out_dir=) -> dict` (missing modules are reported, never fatal) on the read-only runtime
                   (--runtime-root, default %LOCALAPPDATA%\\InvestorIntelligence\\V213Runtime); never a synthetic fallback, empty structures instead
  --render-dashboard   also writes dashboard.html (self-contained, no external assets)"""
from __future__ import annotations

import argparse
import html
import importlib
import importlib.util
import json
import math
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core_primitives as cp  # noqa: E402
import option_delta_model as bs  # noqa: E402
import option_recommendation_rules as rules  # noqa: E402
import workbench_backtest_pit as bt  # noqa: E402
import workbench_options_4way as w4  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OPTIONAL = (("global_universe", "2A"), ("global_pit_store", "2A"), ("serenity_archetypes", "2A"), ("capital_capture", "2B"),
            ("workbench_intel", "2B"), ("workbench_valuation", "2B"), ("workbench_dossier", "2B"))
PROTOCOL = "workbench_payload"
TABS = ("Global Borderless Top 20", "Company Deep Dossier Viewer", "4-Way Options Radar", "6-Archetype Industry Rotation & Tier-3 Intel", "PIT Backtest & Scorecard")
DEMO = (("DEMOUS", "US", "HARDWARE_SUPPLY_BOTTLENECK", "EARLY_VALIDATION", 82.0, 120.0), ("2330.TW", "TW", "HARDWARE_SUPPLY_BOTTLENECK", "COMMERCIAL_VALIDATION", 78.0, 1000.0),
        ("6758.T", "JP", "CONSUMER_BRAND_PLATFORM", "BROKEN", 55.0, 3200.0), ("ASML.AS", "EU", "HARDWARE_SUPPLY_BOTTLENECK", "COMMERCIAL_VALIDATION", 74.0, 700.0),
        ("SIVE.ST", "SE", "SOFTWARE_CLOUD_NETWORK", "DISCOVERY", 70.0, 40.0), ("000660.KS", "KR", "ENERGY_COMMODITY_CYCLICAL", "COMMERCIAL_VALIDATION", 76.0, 200000.0),
        ("DEMO.L", "UK", "BIOTECH_PHARMA_MEDTECH", "RELIEVING", 50.0, 500.0), ("DEMO.TO", "CA", "FINANCIAL_EXCHANGE_INFRA", "DISCOVERY", 61.0, 50.0))


def default_out_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "InvestorIntelligence" / "workbench"


def default_runtime_root() -> Path:
    """The read-only runtime the --refresh modules read (<root>/data/cache): WORKBENCH_RUNTIME_ROOT, else %LOCALAPPDATA%\\InvestorIntelligence\\V213Runtime."""
    env = os.environ.get("WORKBENCH_RUNTIME_ROOT")
    return Path(env) if env else Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "InvestorIntelligence" / "V213Runtime"


def safe_out_dir(path: Path | str) -> Path:
    raw = Path(os.path.abspath(Path(path).expanduser()))
    cp.assert_no_reparse(raw, check_file=False, err="WORKBENCH_UNSAFE_PATH")
    out, root = raw.resolve(), ROOT.resolve()
    if out == root or root in out.parents: raise ValueError("WORKBENCH_OUT_DIR_INSIDE_REPO")
    return out


def safe_target(out_dir: Path, rel: str) -> Path:
    """An output path that stays inside out_dir and crosses no symlink / junction (a planted link cannot redirect a write)."""
    out = Path(out_dir)
    raw_target = out / rel
    cp.assert_no_reparse(raw_target, check_file=True, err="WORKBENCH_UNSAFE_PATH")
    target = raw_target.resolve()
    return cp.assert_inside(out.resolve(), target, err="WORKBENCH_UNSAFE_PATH")


safe_name = lambda symbol: re.sub(r"[^A-Za-z0-9_-]", "_", str(symbol)) or "_"  # noqa: E731


def _bars(seed: int, base: float, n: int = 90) -> list[dict[str, float]]:
    out = []
    for i in range(n):
        c, w = base * math.exp(0.12 * math.sin((i + seed) / 6.0) + 0.0015 * i), 0.008 + 0.006 * abs(math.sin(i * 0.7 + seed))
        out.append({"close": round(c, 4), "high": round(c * (1 + w), 4), "low": round(c * (1 - w), 4)})
    return out


def _chain(spot: float, iv: float, as_of: date, *, venue: str = "US", oi: int = 500) -> dict[str, Any]:
    """Synthetic Black-Scholes chain (bid / ask = model -/+ 3%) on the venue's weekly day and standard monthly day."""
    wd = 2 if venue == "TAIFEX" else 4
    weekly = as_of + timedelta(days=(wd - as_of.weekday()) % 7)
    months = [divmod(as_of.year * 12 + as_of.month - 1 + k, 12) for k in range(3)]
    monthly = next(d for d in (rules._nth_weekday(y, m + 1, wd, 3) for y, m in months) if d >= as_of)
    rows = []
    for exp in sorted({weekly, monthly}):
        years = max((exp - as_of).days, 1) / 365
        for i in range(50):
            k = round(spot * (0.70 + 0.012 * i), 2)
            cd = bs.bs_call_delta(spot, k, years, iv, 0.04, None)
            for typ, price, delta in (("C", bs.bs_call_price(spot, k, years, iv), cd), ("P", bs.bs_put_price(spot, k, years, iv), None if cd is None else cd - 1)):
                if price is not None and delta is not None and price >= 0.05:
                    rows.append({"type": typ, "strike": k, "expiry": exp.isoformat(), "bid": round(price * 0.97, 2), "ask": round(price * 1.03, 2),
                                 "delta": round(delta, 3), "iv": iv, "oi": oi, "volume": 40})
    return {"spot": spot, "rows": rows}


def demo_universe(as_of: date) -> list[dict[str, Any]]:
    """Synthetic names. The chain IV is set relative to each name's own HV30 (cheap for DEMOUS and the SONY ADR, rich for SIVE.ST) so the
    buy-side IV gates (iv_rank AND iv / hv30) are exercised both ways; the ADR keeps a local-currency bear_floor (shown as unconverted)."""
    items, cfg = [], w4.load_cfg()
    for i, (sym, mkt, arch, phase, score, base) in enumerate(DEMO):
        bars = _bars(i, base)
        spot, hv30 = bars[-1]["close"], w4.vol_pack(bars, cfg)["hv30"] or 0.30
        cheap = sym in ("DEMOUS", "6758.T")
        ctx = {"iv_rank": 28 if cheap else 45, "catalyst_days": 35 if i % 2 == 0 else None, "bear_floor": round(spot * 0.85, 2),
               "earnings_date": (as_of + timedelta(days=12)).isoformat(), "mode": "PROTECTIVE_HEDGE" if sym == "DEMOUS" else None, "long_top20": True,
               "flags": ["FALSIFIER"] if phase in ("BROKEN", "RELIEVING") else []}
        item = {"symbol": sym, "name": f"Synthetic demo {i + 1}", "market": mkt, "archetype": arch, "phase": phase, "score": score, "bars": bars, "ctx": ctx}
        if mkt == "US":
            item["chain"] = _chain(spot, round(hv30 * 1.05, 4), as_of)
        elif mkt == "SE":
            item["chain"] = _chain(spot, round(hv30 * 1.6, 4), as_of, oi=150)
        elif mkt == "TW":
            item["chain"] = _chain(spot, round(hv30 * 1.1, 4), as_of, venue="TAIFEX")
        elif sym == "6758.T":
            item["adr_chain"] = _chain(22.0, round(hv30 * 1.08, 4), as_of)
        elif sym == "ASML.AS":
            item["adr_chain"] = _chain(700.0, 0.35, as_of, oi=20)
        items.append(item)
    return items


def demo_backtest(as_of: date) -> dict[str, Any]:
    start = as_of - timedelta(days=730)
    days = [start + timedelta(days=i) for i in range(731)]
    syms = [f"SYN{i:02d}" for i in range(12)] + ["SYNX.KS"]
    split_day, delist_day = start + timedelta(days=150), start + timedelta(days=200)
    prices: dict[str, Any] = {}
    for j, s in enumerate(syms):
        rows = []
        for t, d in enumerate(days):
            if s == "SYN03" and d > delist_day: break
            p = 100 * math.exp((0.0002 + 0.00008 * j) * t + 0.08 * math.sin(t / (9 + j)))
            rows.append([d.isoformat(), round(p / (2 if s == "SYN05" and d >= split_day else 1), 4)])
        prices[s] = rows
    for b, drift in (("ACWI", 0.0002), ("SPY", 0.00025), ("QQQ", 0.0003)):
        prices[b] = [[d.isoformat(), round(100 * math.exp(drift * t + 0.03 * math.sin(t / 15)), 4)] for t, d in enumerate(days)]
    signals = [{"symbol": s, "filed_date": (start + timedelta(days=5 * j)).isoformat(), "score": 50 + 3 * j, "market": "NONUS" if "." in s else "US"} for j, s in enumerate(syms)]
    signals.append({"symbol": "SYN11", "filed_date": as_of.isoformat(), "score": 999})   # a later filing: withheld from every earlier rebalance
    return bt.run_pit_backtest(signals, prices, [start + timedelta(days=30 * k) for k in range(1, 14)], as_of=as_of, top_n=8,
                               delistings={"SYN03": {"date": delist_day.isoformat(), "return": -0.3}}, actions={"SYN05": [{"date": split_day.isoformat(), "split_factor": 2.0}]})


def demo_ledger(ledger_dir: Path, recs: list[dict[str, Any]], as_of: date) -> dict[str, Any]:
    rows, windows = [], ("2026-Q1", "2026-Q2", "2026-Q3")
    mult = {"TIER1": (1.02, 0.99, 1.01), "TIER2": (1.05, 0.95, 1.06), "TIER3_SOCIAL": (1.25, 1.30, 1.20), "CONSENSUS": (1.08, 1.07, 1.09)}
    closes = {"SELL_CALL": (98, 103, 99), "SELL_PUT": (101, 97, 102), "BUY_CALL": (106, 99, 100), "BUY_PUT": (104, 101, 100)}
    for wi, w in enumerate(windows):
        for subj in ("DEMOUS", "2330.TW"):
            act = 100.0 + 10 * wi
            for tier, m in mult.items():
                est = round(act * m[wi], 2)
                rows.append({"kind": "est", "id": f"{subj}|rev|{w}|{tier}", "state": "SETTLED", "source": tier, "metric": "revenue", "subject": subj, "window": w,
                             "estimate": est, "lo": round(est * 0.93, 2), "hi": round(est * 1.07, 2), "actual": act})
        for rule, cl in closes.items():
            rows.append({"kind": "opt", "id": f"SYNTH|{rule}|{w}", "state": "SETTLED", "rule": rule, "side": rule.split("_")[0], "type": "C" if rule.endswith("CALL") else "P",
                         "strike": 100.0, "bid": 2.0, "ask": 2.2, "window": w, "subject": "SYNTH", "expiry": w, "settle_close": float(cl[wi])})
    for rec in recs:
        rows += bt.option_ledger_rows(rec, f"{as_of.year}-Q{(as_of.month - 1) // 3 + 1}")   # a time-ordered window, never a free label
    added = bt.append_v4_ledger(ledger_dir, rows)
    return {**bt.score_v4_ledger(bt.load_v4_ledger(ledger_dir)), "added": added, **w4.TRACK}


def refresh_ledger(ledger_dir: Path, root: Path, recs: list[dict[str, Any]], as_of: date) -> dict[str, Any]:
    """Real estimate rows of <root>/data/cache/estimate_scorecard/ledger.jsonl (stated on or before as_of; OPEN until an actual exists) plus the
    CANDIDATE option rows of `recs`, appended idempotently to the Workbench ledger and scored. Nothing synthetic is written."""
    rows, day = [], as_of.isoformat()
    try: lines = (Path(root) / "data/cache/estimate_scorecard/ledger.jsonl").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError): lines = []
    for line in lines:
        try: r = json.loads(line)
        except ValueError: continue
        if isinstance(r, dict) and r.get("t") and cp.finite_float(r.get("v")) is not None and cp.canonical_day(r.get("as")) and r["as"] <= day:
            rows.append({"kind": "est", "id": f"{r['t']}|{r.get('m')}|h{r.get('h')}|{r['as']}|{r.get('run')}", "state": "OPEN", "source": f"V213_{str(r.get('m') or '').upper()}_{r.get('lv')}",
                         "metric": {"px": "price", "rev": "revenue"}.get(r.get("m"), r.get("m")), "subject": str(r["t"]).upper(), "window": r["as"], "estimate": float(r["v"]),
                         "lo": cp.finite_float(r.get("lo")), "hi": cp.finite_float(r.get("hi")), "band_pct": cp.finite_float(r.get("b")), "horizon_months": r.get("h"),
                         "anchor": r.get("an"), "currency": r.get("ccy"), "actual": None})
    n_est = len(rows)
    for rec in recs:
        rows += bt.option_ledger_rows(rec, f"{as_of.year}-Q{(as_of.month - 1) // 3 + 1}")
    added = bt.append_v4_ledger(ledger_dir, rows)
    return {**bt.score_v4_ledger(bt.load_v4_ledger(ledger_dir)), "added": added, "estimate_rows": n_est, "basis": "V213_RUNTIME_ESTIMATE_LEDGER", **w4.TRACK}


def refresh_payloads(as_of: date, out_dir: Path, root: Path | None = None, *, extra_tickers: list[str] | None = None) -> tuple[dict[str, Any], dict[str, str]]:
    """Every optional module reads the same read-only runtime root (global_universe first); only out_dir is ever written."""
    payloads, status, root = {}, {}, Path(root or default_runtime_root())
    for mod, _owner in OPTIONAL:
        if importlib.util.find_spec(mod) is None:
            status[mod] = "MODULE_UNAVAILABLE"
            continue
        try:
            fn = getattr(importlib.import_module(mod), PROTOCOL, None)
            if not callable(fn):
                status[mod] = "NO_WORKBENCH_PROTOCOL"
                continue
            kw: dict[str, Any] = {"root": root, "as_of": as_of, "out_dir": out_dir}
            if mod == "global_universe" and extra_tickers and "extra_tickers" in getattr(getattr(fn, "__code__", None), "co_varnames", ()):
                kw["extra_tickers"] = extra_tickers
            payloads[mod], status[mod] = fn(**kw), "OK"
        except Exception as err:   # an optional module never fails the Workbench run
            status[mod] = f"FAILED:{type(err).__name__}"
    return payloads, status


def dossier_md(item: dict[str, Any], rec: dict[str, Any], basis: str, *, verify: bool = False, as_of: date | None = None) -> str:
    """Worker 2B's rule-based dossier (workbench_dossier.build_dossier, no LLM, no write) when present, then the 4-way options section.
    verify (--refresh): the dossier sections are re-checked with workbench_dossier.verify_citations and the real runtime inputs are listed."""
    head, check = "", []
    try:
        mod = importlib.import_module("workbench_dossier") if importlib.util.find_spec("workbench_dossier") else None
        if mod and callable(getattr(mod, "build_dossier", None)) and callable(getattr(mod, "render_markdown", None)):
            now = None if as_of is None else datetime.combine(as_of, datetime.min.time(), tzinfo=timezone.utc)
            doc = mod.build_dossier(str(item["symbol"]), item.get("dossier_ctx") or {}, use_llm=False, write=False, now=now)
            head = mod.render_markdown(doc)
            if verify:
                ok, errs = mod.verify_citations(doc, evidence=doc["evidence"])
                check = ["", "## Citation check", f"- verify_citations: {'PASS' if ok else 'FAIL'} ({len(doc['evidence'])} evidence rows){'; ' + '; '.join(errs[:5]) if errs else ''}"]
    except Exception as err:
        head, check = "", (["", "## Citation check", f"- verify_citations: NOT_RUN ({type(err).__name__})"] if verify else [])
    src = rec["source"]
    elig_line = f"eligible (Serenity 100x pass)" if item.get("eligible", True) else f"INELIGIBLE ({item.get('exit_reason') or 'GATE_REJECTED'})"
    lines = [head or f"# {item['symbol']} {item.get('name', '')}\n", *check, "",
             f"- Track: WORKBENCH_LOCAL_ONLY (never public KV); data basis: {basis}",
             f"- Eligibility: {elig_line}",
             f"- Market {item.get('market')} / archetype {item.get('archetype')} / phase {item.get('phase')} / Workbench rank value {item.get('score')}"]
    if verify:
        num = lambda v, nd=2: "n/a" if (x := cp.finite_float(v)) is None else f"{x:,.{nd}f}"   # noqa: E731
        sc, yoy = ((item.get("assessment") or {}).get("scorecard") or {}), cp.finite_float(item.get("revenue_yoy"))
        lines += ["", "## Runtime inputs (read-only caches)",
                  f"- Price {num(item.get('price'), 4)} {item.get('quote_currency')} ({item.get('price_source')}); shares {num(item.get('shares'), 0)}; market cap USD {num(item.get('mcap_usd'), 0)}",
                  f"- Revenue {num(item.get('revenue_ttm'), 0)} {item.get('currency')} ({item.get('revenue_basis') or 'no revenue basis'}; {item.get('revenue_source')}); revenue YoY {num(None if yoy is None else yoy * 100)}%",
                  f"- Net debt {num(item.get('net_debt'), 0)} {item.get('currency')}; net share change YoY {num(item.get('net_share_change_yoy_pct'))}%; ATM record {'yes' if item.get('atm') else 'none'}; Tier-1 vetoes {', '.join(item.get('vetoes') or []) or 'none'}",
                  f"- Serenity assessment: {(item.get('assessment') or {}).get('archetype')} / phase {(item.get('assessment') or {}).get('phase')} / scorecard {num(sc.get('points'), 1)} of {sc.get('max_available')} (coverage {num(sc.get('coverage'))})",
                  f"- Option chain: {len((item.get('chain') or {}).get('rows') or [])} public delayed rows (spot {num((item.get('chain') or {}).get('spot'), 4)}); bars {len(item.get('bars') or [])}"]
        mult, dcf = (item.get("dossier_ctx") or {}).get("multiples") or {}, ((item.get("dossier_ctx") or {}).get("valuation") or {})
        rx = lambda v: "n/a" if cp.finite_float(v) is None else f"{v:,.2f}x"   # noqa: E731
        if mult: lines.append(f"- EV USD {num(mult.get('ev_usd'), 0)}; EV / trailing revenue {rx(mult.get('ev_ttm_revenue'))}, gross profit {rx(mult.get('ev_ttm_gross_profit'))}, "
                              f"EBIT {rx(mult.get('ev_ttm_ebit'))} ({mult.get('trailing_basis') or 'no trailing basis'}; NTM consensus not in the runtime caches)")
        if dcf: lines.append(f"- Reverse DCF inputs: {json.dumps(dcf.get('inputs'), ensure_ascii=False)}; assumptions {json.dumps(dcf.get('assumptions'), ensure_ascii=False)}; regime {dcf.get('valuation_regime')}; runway_quarters {dcf.get('runway_quarters')}")
        if item.get("valuation_skipped"): lines.append(f"- Valuation steps skipped (inputs missing or invalid, nothing estimated): {', '.join(item['valuation_skipped'])}")
    lines += ["", "## Option source", f"- {src['route']} / {src['status']} / {', '.join(src.get('flags') or [])}", "",
              "## 4-way options", "| cycle | strategy | status | detail |", "|---|---|---|---|"]
    for label, cyc in rec["cycles"].items():
        for k in w4.STRATEGIES:
            x = cyc.get(k) or {}
            detail = ", ".join(x.get("rejection_reasons") or []) or (f"K {x['strike']} bid {x['bid']} ask {x['ask']} delta {x['delta']}" if "strike" in x else "")
            if x.get("bands"): detail = "; ".join(f"d{b['abs_delta']} K{b['strike']} P{b['premium']} BE{b['breakeven']}" for b in x["bands"])
            lines.append(f"| {label} {cyc.get('expiry') or ''} | {k} | {x.get('status')} | {detail} {' '.join(x.get('flags') or [])} |")
    return "\n".join(lines) + "\n"


HTML = """<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Investor Intelligence Workbench (local only)</title><style>
body{font-family:system-ui,sans-serif;margin:0;background:#0f1419;color:#e6e6e6}header{padding:12px 16px;background:#1b2430}
nav button{background:#243042;color:#e6e6e6;border:0;padding:8px 12px;margin:4px;border-radius:6px;cursor:pointer}nav button.on{background:#3b82f6}
section{display:none;padding:12px 16px}section.on{display:block}table{border-collapse:collapse;width:100%;margin:8px 0;font-size:13px}
th,td{border:1px solid #2c3a4f;padding:4px 6px;text-align:left;vertical-align:top}th{background:#1b2430}.rej{color:#f87171}.ok{color:#4ade80}.ref{color:#facc15}
pre{white-space:pre-wrap;background:#1b2430;padding:12px;border-radius:6px}small{color:#9ca3af}
</style></head><body><header><b>Investor Intelligence Workbench</b> <small>__BANNER__</small></header><nav id="nav"></nav><main id="main"></main>
<script id="wb-data" type="application/json">__DATA__</script><script>
const D=JSON.parse(document.getElementById('wb-data').textContent),T=__TABS__,S=['SELL_CALL','SELL_PUT','BUY_CALL','BUY_PUT'];
const e=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const v=x=>typeof x==='object'&&x!==null?JSON.stringify(x):x;
const tb=(rows,cols)=>'<table><tr>'+cols.map(c=>'<th>'+e(c)+'</th>').join('')+'</tr>'+rows.map(r=>'<tr>'+cols.map(c=>'<td>'+e(v(r[c]))+'</td>').join('')+'</tr>').join('')+'</table>';
const cls=s=>s==='CANDIDATE'?'ok':s==='REJECTED'?'rej':'ref';
const leg=x=>e(x.status)+'<br>'+(x.strike!=null?e('K '+x.strike+' bid '+x.bid+' ask '+x.ask+' delta '+x.delta):'')+(x.breakeven_price!=null?e(' BE '+x.breakeven_price+' max loss $'+x.max_loss_usd+' theta '+x.daily_theta_decay_pct+'%/d'):'')+'<br><small>'+e((x.rejection_reasons||x.flags||[]).join(', '))+(x.bands?e(x.bands.map(b=>'d'+b.abs_delta+' K'+b.strike+' P'+b.premium+' BE'+b.breakeven).join(' | ')):'')+'</small>';
const R=[
()=>tb(D.top20,['rank','symbol','name','market','archetype','phase','score','option_route','option_status'])+(D.spotlight&&D.spotlight.length?'<h3>Spotlight (On-Demand / Evicted Diagnostics)</h3>'+tb(D.spotlight,['symbol','name','market','eligible','exit_reason','archetype','phase','score','option_route','option_status']):''),
()=>'<select id="ds">'+Object.keys(D.dossiers).map(k=>'<option>'+e(k)+'</option>').join('')+'</select><pre id="dv"></pre>',
()=>D.options.map(o=>'<h3>'+e(o.symbol)+' <small>'+e(o.source.route+' / '+o.source.status+' / '+(o.source.flags||[]).join(', '))+'</small></h3>'+Object.entries(o.cycles).map(([c,y])=>'<table><tr><th>'+e(c+' '+(y.expiry||'')+' DTE '+y.dte)+'</th>'+S.map(k=>'<th>'+k+'</th>').join('')+'</tr><tr><td></td>'+S.map(k=>'<td class="'+cls((y[k]||{}).status)+'">'+leg(y[k]||{})+'</td>').join('')+'</tr></table>').join('')).join(''),
()=>'<h3>6 Archetypes</h3>'+tb(D.rotation.archetypes,['archetype','count','avg_score','members'])+'<h3>Tier-3 Social/Web Intel (Workbench only)</h3>'+tb(D.rotation.tier3,['symbol','source_tier','claim','confidence']),
()=>'<h3>PIT backtest</h3><small>'+e(D.backtest.pit_rule+' / withheld '+D.backtest.future_signals_withheld+' / turnover '+D.backtest.turnover)+'</small>'+tb(Object.entries(D.backtest.horizons).map(([h,m])=>({horizon:'+'+h+'d',...m})),['horizon','n','mean_return','alpha_vs','win_rate','sharpe','sortino','max_drawdown'])+(D.backtest.hac_calibration&&Object.keys(D.backtest.hac_calibration).length?'<h3>HAC & Staggered-Sleeve Calibration</h3>'+tb(Object.entries(D.backtest.hac_calibration).map(([h,m])=>({horizon:'+'+h+'d',...m})),['horizon','n','n_eff','sharpe_hac','dsr','staggered_max_drawdown','spread_1_10','rank_ic','calibration_status']):'')+'<h3>Estimate scorecard</h3>'+tb(Object.entries(D.scorecard.estimates).map(([s,m])=>({source:s,...m})),['source','n','mae_pct','interval_hit_rate'])+'<h3>4-way options ledger</h3>'+tb(Object.entries(D.scorecard.options).map(([s,m])=>({rule:s,...m})),['rule','n','win_rate','profit_factor','max_single_loss','net_pnl','net_pnl_mid'])+'<p>Demotion: '+e(D.scorecard.demote.join(', ')||'none')+'</p>'];
const nav=document.getElementById('nav'),main=document.getElementById('main');
function show(i){[...nav.children].forEach((b,j)=>b.classList.toggle('on',i===j));[...main.children].forEach((s,j)=>s.classList.toggle('on',i===j));}
T.forEach((t,i)=>{const b=document.createElement('button');b.textContent=t;b.onclick=()=>show(i);nav.appendChild(b);const s=document.createElement('section');s.innerHTML=R[i]();main.appendChild(s);});
const ds=document.getElementById('ds'),dv=document.getElementById('dv');if(ds){const f=()=>{dv.textContent=D.dossiers[ds.value]||''};ds.onchange=f;f();}
show(0);
</script></body></html>"""


def render_dashboard(data: dict[str, Any]) -> str:
    js = lambda x: json.dumps(x, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")  # noqa: E731  # no '<' can open a tag or comment inside <script>
    banner = f"{data['mode']} / as of {data['as_of']} / {data['data_basis']} / WORKBENCH_LOCAL_ONLY (never public KV, no orders)"
    return HTML.replace("__BANNER__", html.escape(banner)).replace("__TABS__", js(list(TABS))).replace("__DATA__", js(data))


def _by(payloads: dict[str, Any], mod: str, sym: str) -> dict[str, Any]:
    p = payloads.get(mod)
    row = ((p.get("by_symbol") or {}) if isinstance(p, dict) else {}).get(sym)
    return row if isinstance(row, dict) else {}


def _oos_stats(backtest: Any) -> dict[str, Any] | None:
    cal = backtest.get("hac_calibration") if isinstance(backtest, dict) else None
    if not isinstance(cal, dict): return None
    for h in ("90", "30", "180", "365", *cal):
        if isinstance(m := cal.get(h), dict) and (m.get("n") or 0) > 0:
            return m
    return None


def refresh_item(item: dict[str, Any], payloads: dict[str, Any], *, as_of: date | None = None) -> dict[str, Any]:
    """A copy of one global_universe candidate with dossier_ctx (capital, valuation, multiples, bridge, intel, industry, unit economics, dated
    falsifiers, vetoes, Serenity forensic / checks / scorecard) and option ctx (expectation gap, bear floor in the quote currency)."""
    sym = str(item["symbol"]).upper()
    cap, val, intel = _by(payloads, "capital_capture", sym), _by(payloads, "workbench_valuation", sym), _by(payloads, "workbench_intel", sym)
    gup = payloads.get("global_universe") if isinstance(payloads.get("global_universe"), dict) else {}
    oos = _oos_stats((payloads.get("global_pit_store") or {}).get("backtest") if isinstance(payloads.get("global_pit_store"), dict) else None)
    if not cap and importlib.util.find_spec("capital_capture") is not None:
        cc_mod = importlib.import_module("capital_capture")
        if callable(getattr(cc_mod, "summarize_candidate", None)):
            cap = cc_mod.summarize_candidate(item, gup.get("fx") or {"USD": 1.0}, (payloads.get("capital_capture") or {}).get("events") or {}, as_of or date.today())
    if not val and importlib.util.find_spec("workbench_valuation") is not None:
        wv_mod = importlib.import_module("workbench_valuation")
        if callable(getattr(wv_mod, "candidate_valuation", None)):
            val = wv_mod.candidate_valuation(item, gup.get("tw_monthly") or {}, oos_stats=oos)
    sa_rows = (payloads.get("serenity_archetypes") or {}).get("assessed") if isinstance(payloads.get("serenity_archetypes"), dict) else None
    assess = item.get("assessment") or next((r for r in sa_rows or () if isinstance(r, dict) and str(r.get("symbol")).upper() == sym), {})
    v = dict(val.get("valuation") or {})
    reg = v.get("valuation_regime")
    if oos and "raw_kelly" in v and reg in ("POSITIVE_CASHFLOW", "IMPLIED_EXPECTATION_ONLY") and not v.get("runway_critical"):
        k_cal = bt.calibrate_kelly_v5(v["raw_kelly"], oos, regime=reg, vetoes=item.get("vetoes") or ())
        v["kelly_fraction_ref"] = min(0.05, k_cal) if reg == "IMPLIED_EXPECTATION_ONLY" else k_cal
    bear = cp.finite_float(((v.get("scenarios") or {}).get("bear") or {}).get("fair_value_per_share"))
    ctx = {**(item.get("ctx") or {}), "expectation_gap": v.get("expectation_gap_pct"),
           "bear_floor": round(bear / item["fx_rate"], 4) if bear is not None and cp.pos_float(item.get("fx_rate")) else None}
    dctx = {"capital": {k: x for k, x in cap.items() if k not in ("inputs", "nonus_events")}, "valuation": v, "multiples": val.get("multiples") or {}, "bridge": val.get("bridge") or {},
            "intel": intel, "industry": item.get("industry_ctx") or {}, "unit_economics": item.get("unit_economics") or {}, "vetoes": item.get("vetoes") or [],
            "falsifiers": [f for f in item.get("falsifiers") or () if isinstance(f, dict) and f.get("date")], **{k: assess.get(k) for k in ("forensic", "checks", "scorecard")}}
    return {**item, "ctx": ctx, "dossier_ctx": dctx, "valuation_skipped": list(val.get("skipped") or ())}


def unavailable_backtest(reason: str) -> dict[str, Any]:
    return {**w4.TRACK, "schema": "workbench-pit-backtest-v1", "available": False, "reason": reason, "pit_rule": "filed_date <= rebalance_date",
            "future_signals_withheld": 0, "turnover": None, "horizons": {}, "hac_calibration": {}, "windows": []}


def run(mode: str, out_dir: Path, as_of: date, render: bool, root: Path | None = None, extra_tickers: list[str] | None = None) -> dict[str, Any]:
    out_dir = safe_out_dir(out_dir)
    cfg, adr_map = w4.load_cfg(), w4.load_adr_map()
    top_key = lambda x: (not bool(x.get("eligible", True)), -float(x.get("score") or 0), str(x.get("symbol") or ""))   # noqa: E731
    spot_raw: list[dict[str, Any]] = []
    if mode == "refresh":   # real runtime caches only: never a demo fallback, empty structures when a cache is missing
        rt = Path(os.path.abspath(root or default_runtime_root())).resolve()
        if out_dir == rt or rt in out_dir.parents: raise ValueError("WORKBENCH_OUT_DIR_INSIDE_RUNTIME")
        payloads, modules = refresh_payloads(as_of, out_dir, rt, extra_tickers=extra_tickers)
        gup = payloads.get("global_universe") if isinstance(payloads.get("global_universe"), dict) else {}
        items = [refresh_item(it, payloads, as_of=as_of) for it in sorted((x for x in gup.get("top20") or () if isinstance(x, dict)), key=top_key)[:20]]
        spot_raw = [refresh_item(it, payloads, as_of=as_of) for it in (gup.get("spotlight") or ()) if isinstance(it, dict)]
        basis = "PUBLIC_REFRESH" if items else "PUBLIC_REFRESH_UNAVAILABLE"
    else:
        payloads, basis, rt = {}, "SYNTHETIC_DEMO", None
        modules = {m: "AVAILABLE_NOT_CALLED_IN_DEMO" if importlib.util.find_spec(m) else "MODULE_UNAVAILABLE" for m, _ in OPTIONAL}
        items = demo_universe(as_of)
    top20, recs, top_recs, dossiers, spotlight = [], [], [], {}, []
    def _eval_one(item: dict[str, Any]):
        sym, bars = str(item["symbol"]).upper(), item.get("bars") or []
        src = w4.resolve_option_source(sym, adr_chain=item.get("adr_chain"), cfg=cfg, adr_map=adr_map)
        ctx = {"phase": item.get("phase"), **(item.get("ctx") or {}), "vol": w4.vol_pack(bars, cfg),
               "spot": bars[-1]["close"] if bars and src["route"] != "US_ADR_CHAIN" else None}   # an ADR is priced from its own (USD) chain only
        rec = w4.recommend_4way_options(item.get("adr_chain") if src["route"] == "US_ADR_CHAIN" else item.get("chain"), ctx, as_of=as_of, source=src, cfg=cfg)
        return sym, src, rec
    for rank, item in enumerate(sorted(items, key=top_key)[:20], 1):
        sym, src, rec = _eval_one(item)
        recs.append(rec)
        top_recs.append(rec)
        top20.append({"rank": rank, **{k: item.get(k) for k in ("symbol", "name", "market", "archetype", "phase", "score")}, "option_route": src["route"], "option_status": src["status"]})
        dossiers[sym] = dossier_md(item, rec, basis, verify=mode == "refresh", as_of=as_of)
    top_syms = {r["symbol"] for r in top20}
    for item in spot_raw:
        sym = str(item["symbol"]).upper()
        norm_item = item if sym in top_syms else {**item, "ctx": {**(item.get("ctx") or {}), "long_top20": False}}
        sym, src, rec = _eval_one(norm_item)
        spotlight.append({k: item.get(k) for k in ("symbol", "name", "market", "eligible", "exit_reason", "archetype", "phase", "score")}, )
        spotlight[-1].update(option_route=src["route"], option_status=src["status"])
        if sym not in top_syms: recs.append(rec); dossiers[sym] = dossier_md(norm_item, rec, basis, verify=mode == "refresh", as_of=as_of)
    arch: dict[str, list[dict[str, Any]]] = {}
    for row in top20: arch.setdefault(str(row["archetype"]), []).append(row)
    tier3 = (payloads.get("workbench_intel") or {}).get("tier3") if isinstance(payloads.get("workbench_intel"), dict) else None
    if mode != "refresh":
        tier3 = tier3 or [{"symbol": r["symbol"], "source_tier": "TIER3_SOCIAL", "claim": "synthetic demo social/web mention (unverified)", "confidence": "LOW"} for r in top20[:3]]
    rotation = {**w4.TRACK, "archetypes": [{"archetype": a, "count": len(rs), "avg_score": round(sum(float(r["score"] or 0) for r in rs) / len(rs), 2), "members": [r["symbol"] for r in rs]} for a, rs in sorted(arch.items())],
                "tier3": tier3 or []}
    backtest = (payloads.get("global_pit_store") or {}).get("backtest") if isinstance(payloads.get("global_pit_store"), dict) else None
    if mode == "refresh":
        backtest = backtest or unavailable_backtest(modules.get("global_pit_store", "MODULE_UNAVAILABLE") if modules.get("global_pit_store") != "OK" else "NO_PIT_SIGNALS_OR_PRICES")
        scorecard = refresh_ledger(safe_target(out_dir, "ledger-refresh/ledger_v4.jsonl").parent, rt, top_recs, as_of)
    else:
        backtest = backtest or demo_backtest(as_of)
        scorecard = demo_ledger(safe_target(out_dir, "ledger/ledger_v4.jsonl").parent, top_recs, as_of)
    data = {"schema": "workbench-dashboard-v1", "mode": mode, "as_of": as_of.isoformat(), "data_basis": basis, **w4.TRACK, "top20": top20, "spotlight": spotlight, "options": recs,
            "dossiers": dossiers, "rotation": rotation, "backtest": backtest, "scorecard": scorecard, "modules": modules}
    files: dict[str, bytes] = {f"receipts/{k}.json": cp.canon_bytes({**w4.TRACK, k: v} if isinstance(v, list) else v, indent=1, newline=True)
                               for k, v in (("top20", top20), ("options-4way", recs), ("rotation", rotation), ("backtest", backtest), ("scorecard", scorecard))}
    if spotlight: files["receipts/spotlight.json"] = cp.canon_bytes({**w4.TRACK, "spotlight": spotlight}, indent=1, newline=True)
    files.update({f"dossiers/{safe_name(s)}.md": md.encode("utf-8") for s, md in dossiers.items()})
    if render: files["dashboard.html"] = render_dashboard(data).encode("utf-8")
    for rel, raw in files.items(): cp.atomic_write_bytes(safe_target(out_dir, rel), raw)
    hac_summary = {h: {k: m.get(k) for k in ("n", "n_eff", "sharpe_hac", "dsr", "staggered_max_drawdown", "spread_1_10", "rank_ic", "calibration_status")}
                   for h, m in (backtest.get("hac_calibration") or {}).items() if isinstance(m, dict)}
    receipt = {"schema": "workbench-receipt-v1", "mode": mode, "as_of": as_of.isoformat(), "generated_at": cp.utc_iso(), "data_basis": basis, **w4.TRACK,
               "out_dir_name": out_dir.name, "modules": modules, "hac_calibration": hac_summary, "files": {rel: cp.sha256_hex(raw) for rel, raw in sorted(files.items())}}
    cp.atomic_write_json(safe_target(out_dir, "receipts/workbench-receipt.json"), receipt, indent=1, newline=True)
    return receipt


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Investor Intelligence v4.0 Workbench (local only)")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--offline-demo", action="store_true")
    g.add_argument("--refresh", action="store_true")
    p.add_argument("--render-dashboard", action="store_true")
    p.add_argument("--out-dir", type=Path, default=None)
    p.add_argument("--as-of", type=str, default=None)
    p.add_argument("--runtime-root", type=Path, default=None, help="read-only runtime for --refresh (default %%LOCALAPPDATA%%\\InvestorIntelligence\\V213Runtime)")
    p.add_argument("--tickers", type=str, default="", help="comma-separated on-demand spotlight symbols (evicted/ineligible allowed without entering top20)")
    a = p.parse_args(argv)
    try:
        as_of = date.fromisoformat(a.as_of) if a.as_of else datetime.now(timezone.utc).date()
        extra = [t.strip().upper() for t in a.tickers.split(",") if t.strip()]
        rec = run("refresh" if a.refresh else "offline-demo", a.out_dir or default_out_dir(), as_of, a.render_dashboard, a.runtime_root, extra or None)
    except (ValueError, OSError) as err:
        print(json.dumps({"status": "FAILED", "error": type(err).__name__, "code": str(err)[:80]}))
        return 2
    print(json.dumps({"status": "OK", "mode": rec["mode"], "as_of": rec["as_of"], "data_basis": rec["data_basis"], "files": len(rec["files"]),
                      "dashboard": "dashboard.html" in rec["files"], "public_kv": rec["public_kv"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
