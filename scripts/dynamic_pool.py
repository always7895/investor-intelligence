#!/usr/bin/env python3
"""v3.5.9 dynamic pool (owner D5, 2026-12-01): Top20 + 10 buffer names under Serenity logic (Windows side only)."""
from __future__ import annotations

import argparse, hashlib, json, math, os, re, statistics, sys, threading
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path: sys.path.insert(0, str(SCRIPT_DIR))
import core_primitives as cp  # noqa: E402

ROOT = SCRIPT_DIR.parent
CONFIG, POLICY, ACTIONS = ROOT / "config" / "dynamic-pool-v1.json", ROOT / "config" / "thesis-phase-policy-v1.json", ROOT / "config" / "corporate-actions-v1.json"
POOL_FILE, LEDGER_FILE, SCHEMA, ENTRY_CODES = "active_pool.json", "active_pool_ledger.json", "active-pool-v1", ("INITIAL", "ENTER_OUTSCORED", "ENTER_VACANT")
_ADVERSARIAL_TIE_FLAGS = frozenset(("AUDITOR_CHANGE_8K_401", "IMPAIRMENT_8K_206", "INVENTORY_OUTPACING_REVENUE", "RECEIVABLES_OUTPACING_REVENUE", "CASH_CONVERSION_WEAK", "ATM_CAPACITY_UNKNOWN", "ATM_SALES_OVERHANG"))
_WHY_NUMS = (("revenue_yoy", "營收年增", "{:+.0f}%"), ("revenue_acceleration", "增速較前期", "{:+.0f} 個百分點"), ("gross_margin_change", "毛利率變動", "{:+.1f} 個百分點"), ("rpo_yoy", "未履約訂單年增", "{:+.0f}%"))
_WHY_FLAGS = (({"OPERATING_LEVERAGE_CONFIRMED"}, "營業槓桿擴張"), ({"FCF_POSITIVE_CONFIRMED"}, "自由現金流為正"), ({"EQUITY_CAPTURE_OVERHANG", "ATM_SALES_OVERHANG"}, "稀釋／ATM 潛在壓抑"), ({"GROSS_MARGIN_CONTRACTING"}, "毛利率收斂須觀察"), ({"INVENTORY_OUTPACING_REVENUE"}, "庫存增速高於營收須觀察"), ({"RECEIVABLES_OUTPACING_REVENUE"}, "應收增速高於營收須觀察"), ({"CASH_CONVERSION_WEAK", "WORKING_CAPITAL_STRESS"}, "現金轉換與營運資金壓力待驗證"), ({"AUDITOR_CHANGE_8K_401"}, "近期更換簽證會計師須留意"), ({"IMPAIRMENT_8K_206"}, "近期揭露重大減損須留意"), ({"MARGIN_ANOMALY"}, "毛利率跳升伴隨營運資金背離須檢視"), ({"INTEREST_COVERAGE_WEAK"}, "利息保障倍數偏低須觀察"), ({"GOODWILL_ROLLUP_STRESS"}, "商譽占比偏高且利潤收斂須檢視"), ({"LOW_MARGIN_GROWTH_DRAG", "LOW_MARGIN_PASSTHROUGH_DRAG"}, "低毛利轉手成長稀釋須觀察"), ({"SBC_MASKED_FCF"}, "扣除股權獎酬後自由現金流轉負"), ({"CYCLICAL_PEAK_INVENTORY_TRAP"}, "景氣高峰毛利伴隨庫存攀升警示"))
_pos_finite, load_config, canon, atomic_write = (lambda v: cp.pos_float(v) is not None), (lambda path=CONFIG: json.loads(path.read_text(encoding="utf-8"))), (lambda value: cp.canon_bytes(value, newline=True)), cp.atomic_write_bytes
_dattr = lambda o, a, d=None: v if isinstance(v := getattr(o, a, None), dict) else ({} if d is None else d)  # noqa: E731
def _acq_nodes(blob: bytes, tags: list[str]) -> dict[str, Any]:
    """Decode only the us-gaap nodes of these tags; an unescaped '"Tag":{' can only be a real key because quotes inside JSON strings are escaped."""
    if not (g := re.search(r'"us-gaap"\s*:\s*\{', text := blob.decode("utf-8"))): return {}
    return {t: json.JSONDecoder().raw_decode(text, m.end() - 1)[0] for t in tags if (m := re.compile(rf'"{re.escape(t)}"\s*:\s*\{{').search(text, g.end()))}
class Inputs:
    """Read-only local cache view for pool evaluation."""
    def __init__(self, root: Path, tw_dir: Path | None = None, cfg: dict[str, Any] | None = None, bars_overlay: Path | None = None):
        import global_pit_store as gps, global_universe as gu
        self.root, self.cfg = Path(root), cfg or load_config(); cache = self.root / "data" / "cache"; payload = lambda name: gu.cache_doc(self.root, f"cache/{name}")
        self.records, self.filings = payload("sec_universe/latest.json").get("records", {}), payload("sec_filings/latest.json").get("records", {})
        self.bars_dir, self.facts_dir, self.pit_dir, self.bars_overlay = cache / "universe_prices" / "bars", self.root.parent / "Cache" / "sec_companyfacts" / "ciks", self.root.parent / "Cache" / "sec_pit", (Path(bars_overlay) if bars_overlay else None)
        self.nonus_bases_full = {str(k).upper(): v for k, v in (payload("nonus_revenue/latest.json").get("bases") or {}).items() if isinstance(v, dict)}; self.nonus_bases = set(self.nonus_bases_full)
        ns = payload("nonsec_fundamentals/latest.json").get("symbols", {}); self.nonsec_symbols = {str(k).upper(): v for k, v in (ns.items() if isinstance(ns, dict) else ()) if isinstance(v, dict)}
        pos_cnt = lambda s, k: sum(1 for r in s.get(k) or [] if isinstance(r, dict) and isinstance((r.get("reportedValue") or {}).get("raw"), (int, float)) and r["reportedValue"]["raw"] > 0)
        self.tw_u4_ready = self.nonus_bases | {s for s, ser in self.nonsec_symbols.items() if s.endswith((".TW", ".TWO")) and (pos_cnt(ser, "quarterlyTotalRevenue") >= 4 or pos_cnt(ser, "annualTotalRevenue") >= 2)}
        pdoc = payload("prices/latest.json"); self.fx_rates = {"USD": 1.0} | {str(c).upper(): float(i["usd_per_unit"]) for c, i in ((pdoc.get("fx") or {}).get("rates") or {}).items() if isinstance(i, dict) and _pos_finite(i.get("usd_per_unit"))}
        self.price_currencies = {str(s).upper(): str(i["currency"]).strip() for s, i in (pdoc.get("symbols") or {}).items() if isinstance(i, dict) and isinstance(i.get("currency"), str) and str(i.get("currency")).strip()}
        self.global_identity, self.global_identity_counts = gu.load_global_identity_roster_file(cache / "identity_shards_latest.json")
        self.news_radar_ciks = {int(r["cik"]) for r in (payload("news_radar/latest.json").get("heat") or []) if isinstance(r, dict) and r.get("gate_ok") is True and isinstance(r.get("cik"), int)}
        cf = payload("sec_companyfacts/latest.json").get("ciks") or {}; self.companyfacts_collected = {str(k): str(v.get("collected_at") or "")[:10] for k, v in (cf.items() if isinstance(cf, dict) else ()) if isinstance(v, dict) and v.get("collected_at")}
        self.phases = {str(r["ticker"]).upper(): str(r["phase"]) for r in payload("industry_rotation_latest.json").get("company_ranking", []) if r.get("ticker") and r.get("phase")}
        sig_doc = payload("serenity_signals_latest.json"); self.leads = {str(s["symbol"]).upper() for s in sig_doc.get("signals", []) if isinstance(s, dict) and s.get("symbol")}; self._init_lead_graph(sig_doc)
        self.static_layers, self._pending_cache = self._static_layers(), {}
        self.pending, self.limits, self.tw_rows = self.pending_for(date.today()), json.loads(POLICY.read_text(encoding="utf-8"))["thresholds"], (self._tw_rows(tw_dir) if tw_dir else [])
        cision = cp.safe_read_json(cache / "cision_interim_revenue.json"); self.cision_revenue = {str(k).upper(): v for k, v in cision.items() if isinstance(v, dict)} if isinstance(cision, dict) else {}
        self.fallback_names, self._cache_lock, self._facts, self._bars, self._bulk_acq, self.global_pit = _fallback_names(self), threading.RLock(), {}, {}, {}, gps.open_runtime_store(self.root)
    def _init_lead_graph(self, sig_doc: dict[str, Any]) -> None:
        import serenity_archetypes as sa; ext = cp.safe_read_json(self.root / "config" / "supply-chain-lead-graph-v1.json")
        links = sig_doc.get("links") or sig_doc.get("lead_links") or (ext.get("links") if isinstance(ext, dict) else (ext if isinstance(ext, list) else None)) or self.cfg.get("lead_graph_links") or []
        self._lead_graph, self._lead_signals = sa.SupplyChainLeadGraph(links if isinstance(links, list) else []), {}
        fund_doc = cp.safe_read_json(self.root / "data" / "cache" / "fundamental_lead_signals_latest.json"); fund_pay = fund_doc.get("payload", fund_doc) if isinstance(fund_doc, dict) else {}
        for raw_ls in (sig_doc.get("lead_signals"), sig_doc.get("fundamental_lead_signals"), fund_pay.get("lead_signals") if isinstance(fund_pay, dict) else None, fund_pay.get("fundamental_lead_signals") if isinstance(fund_pay, dict) else None):
            for k, rows in (raw_ls.items() if isinstance(raw_ls, dict) else ()):
                for r in rows if isinstance(rows, list) else ():
                    if isinstance(r, (list, tuple)) and len(r) >= 2 and cp.canonical_day(d_iso := str(r[0])[:10]) and (val := cp.finite_float(r[1])) is not None: self._lead_signals.setdefault(str(k).upper(), []).append((d_iso, float(val)))
        today_iso = date.today().isoformat(); prop0 = self._lead_graph.propagate(self._lead_signals, today_iso) if self._lead_graph.links and self._lead_signals else {}
        self._lead_prop_cache, self.lead_confidences = {today_iso: prop0}, {k: float(v["lead_confidence"]) for k, v in prop0.items() if cp.finite_float(v.get("lead_confidence")) is not None}
    def lead_confidence_for(self, sym: str, asof: date | str | None = None, downstream_metrics: dict[str, Any] | None = None) -> float | None:
        s, day_iso = str(sym or "").upper(), (asof.isoformat() if isinstance(asof, date) else str(asof or date.today().isoformat()))[:10]
        if not s or not cp.canonical_day(day_iso): return None
        if day_iso not in self._lead_prop_cache: self._lead_prop_cache[day_iso] = self._lead_graph.propagate(self._lead_signals, day_iso) if self._lead_graph.links and self._lead_signals else {}
        row = self._lead_prop_cache[day_iso].get(s); lc = cp.finite_float(row.get("lead_confidence")) if row is not None else None
        if lc is not None and lc > 0 and isinstance(downstream_metrics, dict) and None not in (inv_y := cp.finite_float(downstream_metrics.get("inventory_yoy")), rev_y := cp.finite_float(downstream_metrics.get("revenue_yoy"))) and inv_y - rev_y > 0.15: return 0.0  # type: ignore[operator]
        return lc
    def _static_layers(self) -> dict[str, tuple[str, str]]:
        doc = cp.safe_read_json(self.root / "config" / "bottleneck-layers-v3.json")
        return {str(c["symbol"]).upper(): (lay["id"], lay["name_zh"]) for lay in doc.get("layers", []) for c in lay.get("capturers", [])} if isinstance(doc, dict) else {}
    def pending_for(self, day: date) -> dict[str, Any]:
        if day not in self._pending_cache:
            import corporate_actions; path = self.root / "config" / "corporate-actions-v1.json"
            try: self._pending_cache[day] = {str(k).upper(): v for k, v in corporate_actions.pending_targets(corporate_actions.load_actions(path if path.is_file() else ACTIONS, today=day)).items()}
            except (ValueError, OSError, KeyError, TypeError): self._pending_cache[day] = {"__CORPORATE_ACTIONS_CORRUPT__": True}
        return self._pending_cache[day]
    @staticmethod
    def _tw_rows(tw_dir: Path) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for fname, suffix in (("twse.json", ".TW"), ("tpex.json", ".TWO")):
            for r in data if isinstance(data := cp.safe_read_json(Path(tw_dir) / fname, encoding="utf-8-sig"), list) else ():
                try:
                    yoy_v, ytd_yoy_v, ytd_k_v = (float(str(r[k]).replace(",", "")) for k in ("營業收入-去年同月增減(%)", "累計營業收入-前期比較增減(%)", "累計營業收入-當月累計營收"))
                    if all(math.isfinite(x) for x in (yoy_v, ytd_yoy_v, ytd_k_v)): rows.append({"symbol": str(r["公司代號"]).strip() + suffix, "name": str(r["公司名稱"]).strip(), "sector": str(r.get("產業別", "")), "ym": str(r["資料年月"]), "yoy": yoy_v, "ytd_yoy": ytd_yoy_v, "ytd_twd": ytd_k_v * 1000.0})
                except (KeyError, ValueError, TypeError): continue
        return rows
    def _memo(self, cache: dict[str, Any], key: str, loader: Any) -> Any:
        ctx = getattr(self, "_cache_lock", None) or nullcontext()
        with ctx:
            if key in cache: return cache[key]
        val = loader()
        with ctx: return cache.setdefault(key, val)
    def facts(self, cik: int) -> dict[str, Any] | None:
        key = f"{cik:010d}"
        def _load():
            import pit_store
            if (rec := pit_store.read(self.pit_dir, cik)) and rec.get("facts"): return {"cik": cik, "facts": rec["facts"]}
            return doc if isinstance(doc := cp.safe_read_json(self.facts_dir / f"CIK{key}.json"), dict) else None
        return self._memo(self._facts, key, _load)
    def bulk_acq_facts(self, cik: int) -> dict[str, Any] | None:
        key = f"{cik:010d}"
        def _load():
            import pool_quality; tags, path = [t for _, t in (pool_quality.ACQUIREE_TAG, *pool_quality.ACQ_SPEND_TAGS)], self.facts_dir / f"CIK{key}.json"
            with (getattr(self, "_cache_lock", None) or nullcontext()): cached = self._facts.get(key)
            if cached and ((cached.get("facts") or {}).get("us-gaap") or {}).get(tags[0]): return None
            try: blob = path.read_bytes(); sub = _acq_nodes(blob, tags) if any(t.encode() in blob for t in tags) else {}  # byte pre-scan + partial decode: the multi-MB file is never fully parsed
            except (OSError, ValueError, UnicodeError): return None
            return {"cik": cik, "facts": {"us-gaap": sub}} if sub else None
        return self._memo(self._bulk_acq, key, _load)
    def bars(self, ticker: str) -> list[list[Any]]:
        import universe_prices
        return self._memo(self._bars, str(ticker).upper(), lambda: universe_prices.load_bars(self.bars_dir, ticker) or (universe_prices.load_bars(self.bars_overlay, ticker) if self.bars_overlay else []))
    def trading_days(self) -> list[str]:
        best: list[list[Any]] = []
        for anchor in ("NVDA", "MSFT", "AAPL", "AVGO", "MU", "PLTR"):
            if (bars := self.bars(anchor)) and (not best or bars[-1][0] > best[-1][0]): best = bars
        return [f"{b[0] // 10000:04d}-{b[0] // 100 % 100:02d}-{b[0] % 100:02d}" for b in best]
def is_halted_5d(bars: list[list[Any]], day: date, *, max_bad_days: int = 2) -> bool:
    import global_universe as gu
    return gu.is_halted_5d(bars, day, max_bad_days=max_bad_days)
def liquidity(bars: list[list[Any]], day: date, cfg: dict[str, Any], fx_rate: float | None = 1.0) -> dict[str, Any]:
    if not _pos_finite(fx_rate): return {"px": None, "dv": None, "last": None, "price_ok": None, "dv_ok": None}
    import global_universe as gu
    gate, cut = cfg["gates"], day.year * 10000 + day.month * 100 + day.day; w = int(gate["liquidity_window"])
    if getattr(bars, "_sorted_ok", False):
        if (hi := gu._fast_bisect_bars(bars, cut)) < w or w <= 0: return {"px": None, "dv": None, "last": None, "price_ok": None, "dv_ok": None}
        window, last_bar, halted_src = bars[hi - w:hi], bars[hi - 1], bars
    else:
        rows = [b for b in bars if b[0] <= cut]; window = rows[-w:]
        if len(window) < w or w <= 0: return {"px": None, "dv": None, "last": None, "price_ok": None, "dv_ok": None}
        last_bar, halted_src = rows[-1], rows
    d_int = last_bar[0]; last = date(d_int // 10000, d_int // 100 % 100, d_int % 100)
    halted = gu.is_halted_5d(halted_src, day, max_bad_days=int(gate.get("halt_max_days_5d", cfg.get("halt_max_days_5d", 2))))
    fx, dvs = float(fx_rate), sorted(b[2] * b[3] for b in window)
    px_usd, dv_usd, fresh = last_bar[1] * fx, (dvs[w >> 1] if w & 1 else 0.5 * (dvs[(w >> 1) - 1] + dvs[w >> 1])) * fx, (day.toordinal() - last.toordinal()) <= 10
    return {"px": last_bar[1], "px_usd": round(px_usd, 4), "dv": round(dv_usd, 2), "last": last.isoformat(), "halted_5d": halted, "price_ok": fresh and not halted and px_usd >= gate["min_price_usd"], "dv_ok": fresh and not halted and dv_usd >= gate["min_median_dollar_volume_usd"]}
def _atm_details(inp: Inputs, symbol: str, facts: dict[str, Any], px: float | None, day: date) -> dict[str, Any]:
    import build_t05_prices_fx as t05, sec_universe_t11a as t11; d_iso = day.isoformat()
    atm = (_dattr(inp, "filings").get(symbol) or {}).get("atm") or {}; p, q = atm.get("p"), atm.get("q")
    has_p, has_q = isinstance(p, (list, tuple)) and len(p) >= 4 and p[2] == 1 and str(p[0]) <= d_iso, isinstance(q, (list, tuple)) and len(q) >= 3 and str(q[0]) <= d_iso
    if not has_p and not has_q: return {"cap_pct": None, "has_atm": False, "q_sales_pct": None, "has_q_sales": False}
    mcap = float(px) * float(shares["shares"]) if px and px > 0 and facts and (shares := t05.extract_sec_dei_shares(t11.pit_facts_for(facts, d_iso, (("dei", "EntityCommonStockSharesOutstanding"),)))) and shares.get("shares") else None
    qv = q[2] if has_q else None; q_ok = qv is not None and isinstance(qv, (int, float)) and not isinstance(qv, bool) and math.isfinite(qv) and qv >= 0
    return {"cap_pct": (float(p[3]) / mcap * 100.0) if has_p and _pos_finite(p[3]) and _pos_finite(mcap) else None, "has_atm": has_p or has_q, "q_sales_pct": (float(qv) / mcap * 100.0) if q_ok and _pos_finite(mcap) else None, "has_q_sales": has_q}
_atm_ratio = lambda inp, symbol, facts, px, day: ((d := _atm_details(inp, symbol, facts, px, day))["cap_pct"], d["has_atm"])  # noqa: E731
def equity_capture_severity(metrics: dict[str, Any], atm_pct: float | None, has_atm: bool, limits: dict[str, float], cfg: dict[str, Any], *, atm_q_sales_pct: float | None = None) -> tuple[str, list[str]]:
    gate, sy, gm_chg = cfg["gates"], metrics.get("shares_yoy"), metrics.get("gross_margin_change")
    q_block, q_over = float(gate.get("atm_quarterly_sales_block_pct", 25.0)), float(gate.get("atm_quarterly_sales_overhang_pct", 3.0))
    if (sy is not None and sy * 100 >= limits[gate["dilution_pct_policy_key"]]) or (atm_pct is not None and atm_pct >= limits[gate["atm_pct_policy_key"]]) or (atm_q_sales_pct is not None and atm_q_sales_pct >= q_block):
        return "DESTROYED", (["ATM_SALES_BLOCK"] if atm_q_sales_pct is not None and atm_q_sales_pct >= q_block else [])
    if (atm_pct is not None and atm_pct >= 25.0 and (gm_chg or 0.0) < 0) or (sy is not None and sy * 100 >= 15.0 and atm_pct is not None and atm_pct >= 15.0): return "STRUCTURAL_DISQUALIFIER", []
    dil_over, atm_over, flags = limits.get("dilution_overhang_pct", 5.0), limits.get("atm_overhang_pct_of_market_cap", 5.0), []
    if (sy is not None and dil_over <= sy * 100 < limits[gate["dilution_pct_policy_key"]]) or (atm_pct is not None and atm_over <= atm_pct < limits[gate["atm_pct_policy_key"]]): flags.append("EQUITY_CAPTURE_OVERHANG")
    if atm_q_sales_pct is not None and q_over <= atm_q_sales_pct < q_block:
        if "EQUITY_CAPTURE_OVERHANG" not in flags: flags.append("EQUITY_CAPTURE_OVERHANG")
        flags.append("ATM_SALES_OVERHANG")
    return ("MATERIAL_OVERHANG", flags) if flags else ("NONE", [])
_why_zh = lambda m, score, flags=None: "；".join([f"{lbl} {fmt.format(m[k] * 100)}" for k, lbl, fmt in _WHY_NUMS if m.get(k) is not None] + [msg for keys, msg in _WHY_FLAGS if keys & set(flags or ())]) + f"（SEC v5 指標值 {score:.2f}）"  # noqa: E731
def _industry(inp: Inputs, symbol: str, sic: str | None) -> tuple[str | None, str, str | None]:
    group = str(sic)[:2] if sic else None
    if symbol in inp.static_layers: return inp.static_layers[symbol][0], inp.static_layers[symbol][1], group
    zh = inp.cfg["sic_major_group_zh"].get(group or "", "其他產業")
    return None, f"{zh}（SIC {sic}）" if sic else zh, group
def gate_reason(metrics: dict[str, Any], pending: bool, phase: str | None, liq: dict[str, Any], atm_pct: float | None, limits: dict[str, float], cfg: dict[str, Any], quality: str | None = None, *, eq_severity: str | None = None, atm_q_sales_pct: float | None = None, actions_corrupt: bool = False) -> str | None:
    gate = cfg["gates"]
    checks = ((metrics["stale"], "STALE_FACTS"), (pending, "DEAL_PENDING_TARGET"), (actions_corrupt, "CORPORATE_ACTIONS_UNVERIFIED"), (bool(quality), quality), (metrics["shares_yoy"] is not None and metrics["shares_yoy"] * 100 >= limits[gate["dilution_pct_policy_key"]], "DILUTION_BLOCK"), (atm_pct is not None and atm_pct >= limits[gate["atm_pct_policy_key"]], "ATM_BLOCK"), (atm_q_sales_pct is not None and atm_q_sales_pct >= float(gate.get("atm_quarterly_sales_block_pct", 25.0)), "ATM_SALES_BLOCK"), (eq_severity == "STRUCTURAL_DISQUALIFIER", "STRUCTURAL_EQUITY_DISQUALIFIER"), (phase in gate["phase_excluded"], "PHASE_BROKEN"), (liq["price_ok"] is None, "NO_PRICE_DATA"), (bool(liq.get("halted_5d")), "HALTED_5D"), (not liq["price_ok"], "PRICE_BELOW_MIN"), (not liq["dv_ok"], "ILLIQUID"))
    return next((msg for cond, msg in checks if cond), None)
_filed_dates = lambda facts: sorted({r["filed"] for tags in ((facts or {}).get("facts") or {}).values() for node in (tags or {}).values() for rows in (node.get("units") or {}).values() for r in (rows or ()) if isinstance(r.get("filed"), str)})  # noqa: E731
def _v5_extra_metrics(facts: dict[str, Any] | None, metrics: dict[str, Any], d_iso: str, rev_series: dict[str, dict[str, Any]], _pre_out: dict[str, Any] | None = None) -> dict[str, Any]:
    import bottleneck_top20_v3 as top20, pool_quality as pq, sec_universe_t11a as t11
    if not facts or not (end := metrics.get("quarter_end")): return {}
    rev_unit = (rev_series.get(end) or {}).get("unit"); pit = t11.pit_facts_for(facts, d_iso, tuple(pq.QUALITY_TAGS) + tuple(top20.COST_TAGS) + tuple(pq.EQ_TAGS)); pit_u = pq._facts_for_unit(pit, rev_unit); pre = {} if _pre_out is None else _pre_out; pre.update(pit=pit, pit_u=pit_u, unit=rev_unit)
    ser = lambda pk, tags, inst=False, recent=True: pq._ser(pre, pit_u, end, pk, tags, inst, recent)  # pool_quality's own keys and flavours, so check(pre=...) re-derives none of these
    cur_r, ago_r, oi_s = rev_series.get(end), top20._near(rev_series, end, 364), ser("oi_s", pq.OI_TAGS)
    oi_cur, oi_ago, ni_s, cfo_s, cap_s = oi_s.get(end), top20._near(oi_s, end, 364), ser("ni_s", pq.NI_TAGS), ser("cfo_s", pq.CFO_TAGS, recent=False), ser("cap_s", pq.CAPEX_TAGS, recent=False)
    cfo_ttm, cap_ttm, oi_ttm, rev_ttm, da_ttm = pq._ttm(cfo_s, end), pq._ttm(cap_s, end), pq._ttm(oi_s, end), metrics.get("revenue_ttm"), pq._ttm(ser("pq_da", pq.DA_TAGS, recent=False), end)
    sbc_ttm, ie_ttm = ((pq._ttm(pre[pk], end) if pk in pre else None) or pq._ttm(top20._quarter_series(pit_u, tags)[1], end) for pk, tags in (("pq_sbc", [("us-gaap", "ShareBasedCompensation")]), ("pq_ie", [("us-gaap", "InterestExpense"), ("us-gaap", "InterestExpenseNonoperating"), ("ifrs-full", "FinanceCosts")])))  # the kernel keeps its full-history reads: pool_quality's recent SBC / IE would null 197 / 43 of 933 sampled issuer-days
    cash_i, ar_i, inv_i, gross = ser("cash_i", pq.CASH_TAGS, True), ser("ar_i", pq.AR_TAGS, True), ser("inv_i", pq.INV_TAGS, True), ser("pq_gp", top20.GROSS_TAGS, recent=False)
    assets_rows, gw_rows = ser("pq_ta", pq.TA_TAGS, True), ser("pq_gw", pq.GW_TAGS, True)
    gw_yoy, gw_cur = pq._instant_yoy(gw_rows, end), pq._latest_instant_near(gw_rows, end)
    gp_s = gross or {e: {**r, "val": rev_series[e]["val"] - r["val"]} for e, r in top20._quarter_series(pit_u, top20.COST_TAGS)[1].items() if e in rev_series}; eq, ni_ttm, debt, cash = pq._latest_instant_near(ser("pq_eq", pq.EQ_TAGS, True), end), pq._ttm(ni_s, end), sum(pq._latest_instant_near(ser(pk, tags, True), end) or 0.0 for pk, tags in (("pq_std", pq.STD_TAGS), ("pq_ltd", pq.LTD_TAGS))), pq._latest_instant_near(cash_i, end); ic = None if eq is None else debt + eq - (cash or 0.0)
    cap0, ebitda = pq._ttm(cap_s, (top20._near(cap_s, end, 364) or {}).get("end") or ""), (None if oi_ttm is None or da_ttm is None else oi_ttm + abs(da_ttm))
    return {"gross_profit": (gp_s.get(end) or {}).get("val"), "gross_profit_prior": (top20._near(gp_s, end, 364) or {}).get("val"), "gm_history": [gp_s[e]["val"] / rv for e in sorted(gp_s) if e < end and (rv := (rev_series.get(e) or {}).get("val") or 0) > 0][-20:], "sbc_ttm": sbc_ttm, "interest_expense": ie_ttm, "interest_coverage": None if oi_ttm is None or not ie_ttm else max(oi_ttm, oi_ttm if ebitda is None else ebitda, oi_ttm if cfo_ttm is None else cfo_ttm) / abs(ie_ttm), "ebitda_ttm": ebitda, "short_term_debt": pq._latest_instant_near(ser("pq_std", pq.STD_TAGS, True), end), "long_term_debt": pq._latest_instant_near(ser("pq_ltd", pq.LTD_TAGS, True), end), "short_term_investments": pq._latest_instant_near(ser("pq_sti", pq.STI_TAGS, True), end), "amortization_ttm": pq._ttm(ser("pq_am", pq.AMORT_TAGS, recent=False), end), "capex_yoy": abs(cap_ttm) / abs(cap0) - 1.0 if cap_ttm is not None and cap0 else None, "disclosure_regime": "US_SEC",
            "revenue": cur_r["val"] if cur_r else None, "revenue_prior": ago_r["val"] if ago_r else None, "revenue_ttm_prior": pq._ttm(rev_series, ago_r["end"]) if ago_r else None, "ebit": oi_cur["val"] if oi_cur else None, "ebit_prior": oi_ago["val"] if oi_ago else None, "net_income": (ni_s.get(end) or {}).get("val"), "cfo": (cfo_s.get(end) or {}).get("val"), "cfo_ttm": cfo_ttm, "cash": pq._latest_instant_near(cash_i, end), "total_assets": pq._latest_instant_near(assets_rows, end), "assets_yoy": pq._instant_yoy(assets_rows, end), "goodwill_delta": (gw_cur - gw_cur / (1.0 + gw_yoy)) if gw_cur is not None and gw_yoy is not None and gw_yoy > -1.0 else None, "ar_yoy": pq._instant_yoy(ar_i, end), "inventory_yoy": pq._instant_yoy(inv_i, end), "capex_to_revenue": abs(cap_ttm) / rev_ttm if cap_ttm is not None and rev_ttm and rev_ttm > 0 else None, "fcf_margin": (cfo_ttm - abs(cap_ttm)) / rev_ttm if cfo_ttm is not None and cap_ttm is not None and rev_ttm and rev_ttm > 0 else None, "sbc_to_revenue": sbc_ttm / rev_ttm if sbc_ttm is not None and rev_ttm and rev_ttm > 0 else None, **{k: v for k, v in (("roic", oi_ttm * 0.79 / ic if oi_ttm is not None and ic is not None and ic > 0 else None), ("cfo_to_ni", cfo_ttm / ni_ttm if cfo_ttm is not None and ni_ttm and ni_ttm > 0 else None)) if metrics.get(k) is None}}  # operating efficiency ratios (consumer kernel); regulated FIN capital_ratio/ROE require Basel/ROTCE, never raw book Equity/Assets
def evaluate_us(inp: Inputs, ids: list[str], days: list[date]) -> dict[date, dict[str, dict[str, Any]]]:
    from bisect import bisect_right; from concurrent.futures import ThreadPoolExecutor
    import global_universe as gu, pool_quality, sec_universe_t11a as t11
    cfg, out, valid = inp.cfg, {d: {} for d in days}, [(k, rec) for k in ids if isinstance(rec := inp.records.get(k), dict) and rec.get("t")]
    if len(valid) > 20 and hasattr(inp, "facts_dir"):
        with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 4)) as ex: list(ex.map(lambda it: (inp.facts(int(it[0])), inp.bars(it[1]["t"])), valid))
    pend, kwin = (inp.pending_for if callable(getattr(inp, "pending_for", None)) else (lambda _d: getattr(inp, "pending", {}))), timedelta(days=int(cfg["gates"].get("killer_window_days", 365)))
    multi_day, day_cuts = len(days) > 1, [(d, d.isoformat(), int(d.strftime("%Y%m%d")), (d - kwin).isoformat(), pend(d)) for d in days]  # per-day constants hoisted out of the symbol loop
    fx_rates, filings_map, lead_map, lead_fn = _dattr(inp, "fx_rates", None) or None, _dattr(inp, "filings"), _dattr(inp, "lead_confidences"), getattr(inp, "lead_confidence_for", None)
    for cik_key, rec in valid:
        cik_int, sym = int(cik_key), str(rec["t"]).upper(); facts_raw, bars = inp.facts(cik_int), inp.bars(rec["t"])
        facts = facts_raw if isinstance(facts_raw, dict) else None; layer, industry, group = _industry(inp, sym, rec.get("s"))
        filed_list, archetype = (_filed_dates(facts) if (multi_day and facts) else []), gu.archetype_of(sym, industry, None, rec.get("s"))
        frec = filings_map.get(sym) if isinstance(filings_map.get(sym), dict) else None
        k8_rows, kl_rows, tx_row, wm_cache, qual_cache = (frec or {}).get("k8"), (frec or {}).get("kl"), ((frec or {}).get("atm") or {}).get("tx"), {}, {}
        acq_loader = (lambda c=cik_int: inp.bulk_acq_facts(c)) if hasattr(inp, "bulk_acq_facts") else (lambda c=cik_int: inp.bulk_facts(c))
        for d, d_iso, cut, k_floor, pending in day_cuts:
            wm = bisect_right(filed_list, d_iso) if multi_day else -1
            if multi_day and wm in wm_cache:
                base_met, v5_extra, rev_series, pre_pq = wm_cache[wm]; metrics = {**base_met, "stale": (d - date.fromisoformat(base_met["quarter_end"])).days > t11.FRESH_QUARTER_DAYS} if base_met is not None else None
            else:
                metrics, rev_series = t11.facts_metrics_bundle(facts, cik_int, d) if facts else (None, {}); pre_pq = {}
                v5_extra = _v5_extra_metrics(facts, metrics, d_iso, rev_series, pre_pq) if metrics is not None else {}
                if multi_day: wm_cache[wm] = (metrics, v5_extra, rev_series, pre_pq)
            c = {"symbol": sym, "cik": cik_int, "name": rec.get("n") or "", "market": "US", "sic": rec.get("s"), "sic_group": group, "layer": layer, "layer_evidence": "VERIFIED_BOTTLENECK_LAYER" if layer else "SIC_PROXY_CANDIDATE", "industry": industry, "score": 0.0, "basis": "NO_REVENUE_BASIS", "eligible": False, "exit_reason": None, "flags": [], "equity_capture": "NONE", "phase": inp.phases.get(sym), "yoy": None, "quarter": None, "ready": True, "wait_reason": None, "why_zh": "", "lead": sym in inp.leads, "archetype": archetype}
            out[d][sym] = c
            if metrics is None: c["exit_reason"] = "NO_REVENUE_BASIS"; continue
            liq = liquidity(bars, d, cfg); c["liquidity"] = liq; atm_info = _atm_details(inp, sym, facts, liq["px"], d); atm, has_atm, atm_q_pct = atm_info["cap_pct"], atm_info["has_atm"], atm_info["q_sales_pct"]
            qkey = (wm, tuple((str(r[0]), str(r[1])) for r in (k8_rows or []) if k_floor <= str(r[0]) <= d_iso), tuple((str(r[0]), str(r[1])) for r in (kl_rows or []) if k_floor <= str(r[1]) <= d_iso), (str(tx_row[0]), tuple(tx_row[2])) if isinstance(tx_row, list) and len(tx_row) >= 3 and k_floor <= str(tx_row[0]) <= d_iso else ()) if multi_day else ()
            if multi_day and qkey in qual_cache: quality, qflags = qual_cache[qkey]
            else:
                quality, qflags = pool_quality.check(facts, metrics, k8_rows, d, cfg, acq_loader, rev_series=rev_series, fx_rates=fx_rates, filing_rec=frec, sic=rec.get("s"), has_verified_layer=bool(layer), pre=pre_pq)
                if multi_day: qual_cache[qkey] = (quality, qflags)
            eq_sev, eq_flags = equity_capture_severity(metrics, atm, has_atm, inp.limits, cfg, atm_q_sales_pct=atm_q_pct)
            all_flags = [*qflags, *eq_flags] + (["ATM_CAPACITY_UNKNOWN"] if has_atm and atm is None and atm_q_pct is None else [])
            reason = gate_reason(metrics, sym in pending, c["phase"], liq, atm, inp.limits, cfg, quality, eq_severity=eq_sev, atm_q_sales_pct=atm_q_pct, actions_corrupt=bool(isinstance(pending, dict) and pending.get("__CORPORATE_ACTIONS_CORRUPT__")))
            age_days = d.toordinal() - cp._day_ord(metrics["quarter_end"]); freshness = 1.0 if age_days <= 180 else max(0.25, 1.0 - (age_days - 180) / 365.0)
            tier1_ok = (not metrics["stale"]) and (quality is None) and (eq_sev not in ("DESTROYED", "STRUCTURAL_DISQUALIFIER")) and (c["phase"] not in cfg["gates"]["phase_excluded"]) and (not liq.get("halted_5d"))
            v5_m = {**metrics, **v5_extra, "flags": all_flags, "has_atm": has_atm, "equity_capture": eq_sev}; lead_conf = lead_fn(sym, d, v5_m) if callable(lead_fn) else cp.finite_float(lead_map.get(sym))
            score, basis, _ = t11.score_v5(v5_m, sic=rec.get("s"), text=industry, symbol=sym, lead_confidence=lead_conf, freshness=freshness, tier1_eligible=tier1_ok); all_flags += gu.erosion_flags(v5_m, all_flags, cfg["quality"])
            sy, gm = cp.finite_float(metrics.get("shares_yoy")), cp.finite_float(metrics.get("gross_margin"))
            c.update(flags=all_flags, equity_capture=eq_sev, score=score, basis=basis, yoy=metrics["revenue_yoy"], quarter=metrics["quarter_end"], shares_yoy=None if sy is None else round(sy, 4), gross_margin=None if gm is None else round(gm, 4), why_zh=_why_zh(metrics, score, all_flags), eligible=reason is None, exit_reason=reason)
            c["serenity_audit"] = gu.build_serenity_audit(c, metrics, all_flags, cfg)
            if (gu._fast_bisect_bars(bars, cut) if getattr(bars, "_sorted_ok", False) else sum(1 for b in bars if b[0] <= cut)) < cfg["cold_start"]["min_bars"]: c.update(ready=False, wait_reason="COLD_START_NO_BARS")
            elif not facts: c.update(ready=False, wait_reason="COLD_START_NO_FACTS")
            elif cfg["cold_start"].get("require_name") and not str(rec.get("n") or "").strip(): c.update(ready=False, wait_reason="COLD_START_NO_NAME")
    return out
def evaluate_tw(inp: Inputs, day: date | None = None) -> dict[str, dict[str, Any]]:
    import bottleneck_top20_v3 as top20, global_universe as gu, sec_universe_t11a as t11; cand = inp.cfg["candidates"]; safe_rows = []
    for r in (inp.tw_rows if isinstance(getattr(inp, "tw_rows", None), list) else []):
        if isinstance(r, dict) and r.get("symbol") and None not in (vals := tuple(cp.finite_float(r.get(k)) for k in ("yoy", "ytd_yoy", "ytd_twd"))) and vals[2] >= cand["tw_min_ytd_revenue_twd"] and vals[0] >= cand["tw_min_yoy_pct"] and vals[1] >= cand["tw_min_yoy_pct"] and (day is None or gu._tw_ym_pit_ok(r.get("ym"), day)):
            safe_rows.append({**r, "yoy": vals[0], "ytd_yoy": vals[1], "ytd_twd": vals[2]})
    rows, fx_raw = sorted(safe_rows, key=lambda r: (-r["yoy"], str(r["symbol"])))[:cand["tw_top"]], getattr(inp, "fx_rates", None)
    twd_fx, has_bars = (fx_raw.get("TWD") if isinstance(fx_raw, dict) else None), callable(getattr(inp, "bars", None)) and isinstance(fx_raw, dict) and day is not None
    phases, limits, static_layers, lead_map, nonsec_map = _dattr(inp, "phases"), _dattr(inp, "limits", {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0}), _dattr(inp, "static_layers"), _dattr(inp, "lead_confidences"), _dattr(inp, "nonsec_symbols")
    pending = inp.pending_for(day) if (day is not None and callable(getattr(inp, "pending_for", None))) else _dattr(inp, "pending")
    leads_set, lead_fn, asof_iso, out, actions_corrupt = (getattr(inp, "leads", None) if isinstance(getattr(inp, "leads", None), (set, frozenset)) else set()), getattr(inp, "lead_confidence_for", None), (day or date.today()).isoformat(), {}, bool(isinstance(pending, dict) and pending.get("__CORPORATE_ACTIONS_CORRUPT__"))
    for r in rows:
        sym, y, prev = str(r["symbol"]).upper(), r["yoy"] / 100.0, r["ytd_yoy"] / 100.0
        m: dict[str, Any] = {"capture_score": top20.capture_score({"revenue_yoy": y, "revenue_yoy_prev": prev})[0], "revenue_yoy": y, "revenue_yoy_prev": prev, "revenue_acceleration": y - prev, "gross_margin_change": None, "rpo_yoy": None, "shares_yoy": None, "offerings_12m": None, "late_notices_12m": None, "stale": False, "disclosure_regime": "TW_MONTHLY_PIT"}
        if isinstance(ser := nonsec_map.get(sym), dict) and ser:
            rev_q = [(d_s, v_s) for d_s, v_s in gu._pit_rows(ser, "quarterlyTotalRevenue", asof_iso) if v_s > 0]; last4 = [d_s for d_s, _ in rev_q[-4:]] if len(rev_q) >= 4 else []
            q_ok = len(rev_q) >= 4 and gu._quarter_gap_ok(last4); semi_ok = (not q_ok) and len(rev_q) >= 4 and gu._semi_gap_ok(last4)
            ttm_ends = last4[-2:] if semi_ok else (last4 if q_ok else []); end_s = ttm_ends[-1] if ttm_ends else (rev_q[-1][0] if rev_q else None)
            cur_r, ago_r = (rev_q[-1][1] if rev_q else None), (rev_q[-3][1] if semi_ok and rev_q[-3][1] > 0 else (gu._year_ago_val(rev_q, end_s) if end_s else None))
            rev_ttm = ((rev_q[-1][1] + rev_q[-2][1]) if semi_ok else sum(v_s for _, v_s in rev_q[-4:])) if ttm_ends else None
            gp_q, gp_ttm, _oi_q, oi_ttm, ni_ttm, cfo_ttm, fcf_ttm, total_assets, cash_val, shares_yoy, ar_yoy, inv_yoy, extras = gu._nonsec_ttm_pack(ser, asof_iso, ttm_ends, last4[:2] if semi_ok else (p4 if len(p4 := [d_s for d_s, _ in rev_q[-8:-4]]) == 4 and gu._quarter_gap_ok(p4) else []), rev_q)  # type: ignore[misc]
            gm_v = gu._div(gp_ttm, rev_ttm) if rev_ttm and rev_ttm > 0 else (gu._div(dict(gp_q).get(end_s), cur_r) if end_s and cur_r and cur_r > 0 else None)
            gp_cur, gp_ago = (dict(gp_q).get(end_s), gu._year_ago_val(gp_q, end_s)) if end_s else (None, None)
            gm_chg_v = (gp_cur / cur_r - gp_ago / ago_r) if gp_cur is not None and gp_ago is not None and cur_r and cur_r > 0 and ago_r and ago_r > 0 else None
            m.update({ek: ev for ek, ev in {"gross_margin": gm_v, "gross_margin_change": gm_chg_v, "shares_yoy": shares_yoy, "ebit": oi_ttm, "revenue": rev_ttm, "net_income": ni_ttm, "cfo": cfo_ttm, "cfo_ttm": cfo_ttm, "total_assets": total_assets, "cash": cash_val, "ar_yoy": ar_yoy, "inventory_yoy": inv_yoy, "fcf_margin": gu._div(fcf_ttm, rev_ttm) if rev_ttm and rev_ttm > 0 else None, **extras}.items() if ev is not None})
        ready, phase, layer_info = sym in getattr(inp, "tw_u4_ready", getattr(inp, "nonus_bases", set())), phases.get(sym), static_layers.get(sym)
        wait_reason, layer = (None if ready else "COLD_START_NO_U4_BASIS"), (layer_info[0] if layer_info else None)
        eq_sev, eq_flags = equity_capture_severity(m, None, False, limits, inp.cfg); tw_quality = "GROSS_PROFIT_NONPOSITIVE" if (m.get("gross_margin") is not None and m["gross_margin"] <= 0.0) else None
        bars = inp.bars(sym) if has_bars and day is not None else None; liq = liquidity(bars, day, inp.cfg, fx_rate=twd_fx) if bars is not None and day is not None else None
        exit_reason = gate_reason(m, sym in pending, phase, liq if liq is not None else {"price_ok": True, "dv_ok": True}, None, limits, inp.cfg, tw_quality, eq_severity=eq_sev, actions_corrupt=actions_corrupt)
        if bars is not None and day is not None and sum(1 for b in bars if b[0] <= int(day.strftime("%Y%m%d"))) < inp.cfg["cold_start"]["min_bars"]: ready, wait_reason = False, "COLD_START_NO_BARS"
        eligible, ind_txt = exit_reason is None, layer_info[1] if layer_info else str(r.get("sector") or "")
        tier1_ok = eligible and tw_quality is None and eq_sev not in ("DESTROYED", "STRUCTURAL_DISQUALIFIER") and phase not in inp.cfg["gates"]["phase_excluded"]
        m["equity_capture"] = eq_sev; lead_conf = lead_fn(sym, day, m) if callable(lead_fn) else cp.finite_float(lead_map.get(sym))
        score, basis, _ = t11.score_v5(m, text=ind_txt, symbol=sym, lead_confidence=lead_conf, tier1_eligible=tier1_ok)
        flags, sy_r, gm_r = [*eq_flags, "TW_MONTHLY_PROXY", "PARTIAL_BASIS"], cp.finite_float(m.get("shares_yoy")), cp.finite_float(m.get("gross_margin"))
        row = {"symbol": sym, "cik": None, "name": r.get("name") or sym, "market": "TW", "currency": "TWD", "sic": None, "sic_group": None, "layer": layer, "industry": ind_txt, "score": score, "basis": basis, "eligible": eligible, "exit_reason": exit_reason, "flags": flags, "equity_capture": eq_sev, "layer_evidence": "VERIFIED_BOTTLENECK_LAYER" if layer else "SIC_PROXY_CANDIDATE", "phase": phase, "yoy": y, "quarter": r.get("ym"), "ready": ready, "wait_reason": wait_reason, "lead": sym in leads_set, "shares_yoy": None if sy_r is None else round(sy_r, 4), "gross_margin": None if gm_r is None else round(gm_r, 4), "why_zh": f"台灣（TWD）｜月營收年增 {r['yoy']:+.0f}%，累計年增 {r['ytd_yoy']:+.0f}%（官方月營收，SEC v5 指標值 {score:.2f}）"}
        if liq is not None: row["liquidity"] = liq
        row["archetype"], row["serenity_audit"] = gu.archetype_of(sym, row["industry"]), gu.build_serenity_audit(row, m, flags, inp.cfg); out[sym] = row
    return out
def candidate_ids(inp: Inputs, prev_members: list[str], *, ref_day: date | None = None) -> list[str]:
    import sec_universe_t11a as t11; cand = inp.cfg["candidates"]
    ids = [f"{r['c']:010d}" for r in t11.ranked(inp.records)[:cand["us_prefilter_top"]]]; seen, by_ticker = set(ids), {str(r["t"]).upper(): k for k, r in inp.records.items() if r.get("t")}
    extra = set(prev_members) | (inp.leads if cand.get("serenity_lead_admission", True) and isinstance(getattr(inp, "leads", None), set) else set()) | ({s for s in inp.static_layers if "." not in s} if isinstance(getattr(inp, "static_layers", None), dict) else set())
    for s in sorted(extra):
        if (k := by_ticker.get(s)) and k not in seen: ids.append(k); seen.add(k)
    if cand.get("news_radar_admission", True) and isinstance(getattr(inp, "news_radar_ciks", None), set):
        for cik in sorted(inp.news_radar_ciks):
            if (k := f"{cik:010d}") in inp.records and k not in seen: ids.append(k); seen.add(k)
    cf_col, recent_days = getattr(inp, "companyfacts_collected", None), int(cand.get("recent_pit_days", 0) or 0)
    if recent_days > 0 and isinstance(cf_col, dict) and cf_col:
        ref = ref_day or date.today(); floor_iso, ref_iso = (ref - timedelta(days=recent_days)).isoformat(), ref.isoformat()
        for _, k in sorted(((col_day, k) for k, col_day in cf_col.items() if k in inp.records and k not in seen and floor_iso <= col_day <= ref_iso and col_day > str((inp.records[k] or {}).get("u") or "")), reverse=True)[:100]: ids.append(k); seen.add(k)
    return ids
def public_float(inp: Inputs, cik: int, day: date) -> float | None:
    rows = [r for r in ((((inp.facts(cik) or {}).get("facts") or {}).get("dei") or {}).get("EntityPublicFloat") or {}).get("units", {}).get("USD", []) if str(r.get("filed", "9")) <= day.isoformat()]
    return max(rows, key=lambda r: (r["end"], r["filed"]))["val"] if rows else None
def cold_start_probe(inp: Inputs, day: date, prior_members: list[str], fetch_fn: Any, budget: int, overlay: Path, log: list[str] | None = None) -> list[str]:
    import time, build_t05_prices_fx as t05, universe_prices as up; cfg, size, inp.bars_overlay = inp.cfg, inp.cfg["size"]["top_n"] + inp.cfg["size"]["buffer"], overlay
    cand, limiter, tried = evaluate_us(inp, candidate_ids(inp, prior_members), [day])[day], t05.RateLimiter(1.0), {}
    while sum(1 for v in tried.values() if v != "FLOAT_PRESCREEN") < budget:
        seats, nxt = 0, None
        for c in sorted((c for c in cand.values() if c["eligible"] or c["exit_reason"] == "NO_PRICE_DATA"), key=lambda c: rank_key(c, cfg)):
            if c["eligible"]: seats += 1
            elif c["symbol"] not in tried:
                if (flt := public_float(inp, c["cik"], day)) is not None and flt < cfg["cold_start"]["float_prescreen_usd"]: tried[c["symbol"]] = "FLOAT_PRESCREEN"; continue
                nxt = c; break
            if seats >= size: break
        if nxt is None: break
        sym, ticker = nxt["symbol"], inp.records[f"{nxt['cik']:010d}"]["t"]
        try:
            bars = up.fetch_bars(ticker, fetch_fn, limiter, day - timedelta(days=int(365 * cfg["cold_start"]["bars_years"]) + 20), day, time.sleep)
            overlay.mkdir(parents=True, exist_ok=True); (overlay / f"{ticker}.json").write_text(json.dumps(bars, separators=(",", ":")), encoding="utf-8"); tried[sym] = "FETCHED"
        except Exception as exc: tried[sym] = f"FETCH_FAILED:{type(exc).__name__}"
        cand[sym] = evaluate_us(inp, [f"{nxt['cik']:010d}"], [day])[day][sym]
    if log is not None: log.extend(f"{k}:{v}" for k, v in tried.items())
    return [k for k, v in tried.items() if v != "FLOAT_PRESCREEN"]
def rank_key(c: dict[str, Any], cfg: dict[str, Any]) -> tuple[Any, ...]:
    gate, phase, flags = cfg["gates"], c.get("phase"), set(c.get("flags") or ())
    prio = gate.get("phase_priority") or ("COMMERCIAL_VALIDATION", "EARLY_VALIDATION", "INSTITUTIONAL_VALIDATION", "DISCOVERY")
    phase_rank = prio.index(phase) if phase in prio else (len(prio) + 1 if phase in gate["phase_after"] else len(prio))
    return (-c["score"], phase_rank, int(c.get("equity_capture") == "MATERIAL_OVERHANG"), int("GROSS_MARGIN_CONTRACTING" in flags), len(flags & _ADVERSARIAL_TIE_FLAGS), int(c.get("basis") not in ("FULL", "V5_CONTINUOUS")), int(c.get("layer_evidence") != "VERIFIED_BOTTLENECK_LAYER"), int("OPERATING_LEVERAGE_CONFIRMED" not in flags), -(c.get("yoy") or 0.0), c["symbol"])
def _diversify(order: list[str], cand: dict[str, dict[str, Any]], cfg: dict[str, Any]) -> list[str]:
    """Top-n seats defer a name whose archetype / SIC-2 group holds its cap while a diversified name within the score gap of the best deferred one remains; unfilled seats relax to rank order."""
    pf, n, top, rest, cnt = cfg.get("portfolio") or {}, int(cfg["size"]["top_n"]), [], [], {}; caps, gap = {f: int(pf.get(k, n)) for f, k in (("archetype", "max_archetype_top20"), ("sic_group", "max_sic2_top20"))}, float(pf.get("diversify_max_score_gap", 100.0))
    for s in order:
        keys = [(f, v) for f in caps if (v := (cand.get(s) or {}).get(f))]
        if len(top) < n and all(cnt.get(k, 0) < caps[k[0]] for k in keys) and (not rest or cand[s]["score"] >= cand[rest[0]]["score"] - gap): top.append(s); cnt.update((k, cnt.get(k, 0) + 1) for k in keys)
        else: rest.append(s)
    return top + rest
def advance(prev: dict[str, Any] | None, day: str, cand: dict[str, dict[str, Any]], recent_changes: int, cfg: dict[str, Any]) -> dict[str, Any]:
    import rotation_t11b as rot
    rule, size, members, exited, entered, streak, changes = cfg["rotation"], cfg["size"]["top_n"] + cfg["size"]["buffer"], (list(prev["order"]) if prev else []), {}, {}, {}, 0
    min_delta = float(rule.get("min_delta", 3.0))
    for sym in list(members):
        if (c := cand.get(sym)) is None or not c["eligible"]: exited[sym] = (c or {}).get("exit_reason") or "UNAVAILABLE"; members.remove(sym)
    pool = sorted((c for c in cand.values() if c["eligible"] and c["symbol"] not in members), key=lambda c: rank_key(c, cfg))
    ready, waiting = [c for c in pool if c["ready"]], {c["symbol"]: c["wait_reason"] for c in pool if not c["ready"]}
    if prev is None:
        for s in _diversify([c["symbol"] for c in ready], cand, cfg)[:size]: members.append(s); entered[s] = "INITIAL"
    else:
        budget = max(0, min(int(rule.get("max_changes_per_day", 3)), int(rule.get("max_daily_replacements", 3)), 3, int(rule.get("max_changes_per_week", 6)) - recent_changes))
        for c in ready:
            if len(members) >= size or changes >= budget: break
            members.append(c["symbol"]); entered[c["symbol"]] = "ENTER_VACANT"; changes += 1
        pf = cfg.get("portfolio") or {}; bad, need = set(pf.get("early_erosion_fast_exit_flags") or ()), int(pf.get("early_erosion_min_flags", 2))
        for c in (c for c in ready if bad and c["symbol"] not in entered and not bad & set(c.get("flags") or ())):  # asymmetric exit: acute forensic erosion skips min_delta / confirm_days
            if changes >= budget or (low := min((s for s in members if len(bad & set(cand[s].get("flags") or ())) >= need), key=lambda s: (cand[s]["score"], s), default=None)) is None or c["score"] <= cand[low]["score"]: break
            members[members.index(low)] = c["symbol"]; exited[low], entered[c["symbol"]] = "FORENSIC_EROSION_FAST_EXIT", "ENTER_OUTSCORED"; changes += 1
        if len(members) >= size and (weakest := min((cand[s]["score"] for s in members), default=None)) is not None:
            for c in ready:
                if c["symbol"] not in entered: streak[c["symbol"]] = (prev.get("streak", {}).get(c["symbol"], 0) + 1) if round(c["score"] - weakest, 6) >= min_delta else 0
            for c in ready:
                if changes >= budget: break
                if streak.get(c["symbol"], 0) < rule["confirm_days"]: continue
                low = min(members, key=lambda s: (cand[s]["score"], s))
                if round(c["score"] - cand[low]["score"], 6) < min_delta: continue
                members[members.index(low)] = c["symbol"]; exited[low], entered[c["symbol"]] = "OUTSCORED", "ENTER_OUTSCORED"; changes += 1
    scores = {s: cand[s]["score"] for s in members}
    if prev is None: order, moves = _diversify(sorted(members, key=lambda s: rank_key(cand[s], cfg)), cand, cfg), {s: "INITIAL" for s in members}
    else:
        before = [s for s in prev["order"] if s in members]; got = rot.sticky_rank(before + [s for s in members if s not in before], scores, top_n=max(len(members), 1), buffer=0, min_delta=min_delta); order, moves = _diversify(got["order"], cand, cfg), got["reasons"]
    since, codes = {s: day if s in entered else (prev or {}).get("entered_on", {}).get(s, day) for s in order}, {s: entered.get(s, (prev or {}).get("entry_codes", {}).get(s, "INITIAL")) for s in order}
    return {"day": day, "order": order, "scores": scores, "entered": entered, "exited": exited, "changes": changes if prev else 0, "streak": {k: v for k, v in streak.items() if v > 0}, "moves": {s: moves[s] for s in order}, "entered_on": since, "waiting": dict(list(waiting.items())[:20]), "entry_codes": codes}
def member_rows(entry: dict[str, Any], cand: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for rank, sym in enumerate(entry["order"], 1):
        c, move = cand[sym], entry["moves"].get(sym); codes = [entry["entry_codes"][sym]] + ([move] if move not in (None, "INITIAL", "HELD_WITHIN_DELTA") else [])
        row = {"symbol": sym, "cik": c["cik"], "name": c["name"], "market": c["market"], "rank": rank, "score": round(c["score"], 6), "basis": c["basis"], "reasons": codes + c["flags"] + ([f"PHASE_{c['phase']}"] if c.get("phase") else []), "why_zh": c["why_zh"], "entered_on": entry["entered_on"][sym], "layer": c["layer"], "layer_evidence": c.get("layer_evidence") or ("VERIFIED_BOTTLENECK_LAYER" if c.get("layer") else "SIC_PROXY_CANDIDATE"), "equity_capture": c.get("equity_capture", "NONE"), "industry": c["industry"], "sic": c["sic"], "sic_group": c["sic_group"], "phase": c.get("phase")}
        if c.get("currency"): row["currency"] = c["currency"]
        if c.get("archetype"): row["archetype"] = c["archetype"]
        if c.get("yoy") is not None: row["yoy"] = round(float(c["yoy"]), 4)
        if isinstance(c.get("serenity_audit"), dict): row["serenity_audit"] = c["serenity_audit"]
        rows.append(row)
    return rows
def _sec_core_reserve(entry: dict[str, Any], cand: dict[str, dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    gate = cfg.get("gates") or {}; floor, live = max(int(gate.get("min_us_sec_floor", 24)), int(gate.get("sec_collection_reserve", 0))), set(entry["order"])
    if (need := max(0, floor - sum(1 for s in entry["order"] if (cand.get(s) or {}).get("market") == "US" and (cand.get(s) or {}).get("cik") is not None))) == 0: return []
    return [{"symbol": c["symbol"], "cik": c["cik"], "name": c["name"], "market": "US", "sic": c.get("sic"), "industry": c.get("industry"), "layer": c.get("layer")} for c in sorted((c for s, c in cand.items() if s not in live and c.get("market") == "US" and c.get("cik") is not None and c.get("eligible") and c.get("ready")), key=lambda c: rank_key(c, cfg))[:need]]
def _global_coverage(cand: dict[str, dict[str, Any]], members: list[dict[str, Any]], inp: Any = None) -> dict[str, Any]:
    id_counts, mkt20, arch20 = _dattr(inp, "global_identity_counts"), {}, {}
    for m in members[:20]:
        mkt = str(m.get("market") or "US"); mkt20[mkt] = mkt20.get(mkt, 0) + 1
        if m.get("archetype"): arch20[m["archetype"]] = arch20.get(m["archetype"], 0) + 1
    borderless = bool((_dattr(inp, "cfg").get("candidates") or {}).get("borderless_global_mode"))
    return {"standard": "serenity-100x-v1", "global_identity_total": sum(id_counts.values()), "global_identity_markets": dict(sorted(id_counts.items())), "evaluated_us": sum(1 for c in cand.values() if c.get("market") == "US"), "evaluated_nonus": sum(1 for c in cand.values() if c.get("market") != "US"), "eligible_us": sum(1 for c in cand.values() if c.get("market") == "US" and c.get("eligible")), "eligible_nonus": sum(1 for c in cand.values() if c.get("market") != "US" and c.get("eligible")), "markets_in_top20": dict(sorted(mkt20.items())), "archetypes_in_top20": dict(sorted(arch20.items())), "borderless_global_mode": borderless}
def pool_doc(entry: dict[str, Any], cand: dict[str, dict[str, Any]], ledger: dict[str, Any], cfg: dict[str, Any], day: str, *, inp: Any = None) -> dict[str, Any]:
    keep, live, evicted = timedelta(days=cfg["rotation"]["evicted_keep_days"]), set(entry["order"]), {}
    for d in sorted(ledger["days"]):
        if d <= day:
            e = ledger["days"][d]
            for sym, why in e["exited"].items():
                c_ev, extra = cand.get(sym) if isinstance(cand, dict) else None, {}
                if isinstance(c_ev, dict):
                    if (gr := c_ev.get("exit_reason") or ("OUTSCORED" if c_ev.get("eligible") and why != "FORENSIC_EROSION_FAST_EXIT" else why)) and gr != why: extra["gate_reason"] = gr
                    for ek in ("equity_capture", "archetype"):
                        if c_ev.get(ek): extra[ek] = c_ev[ek]
                    for fk in ("yoy", "shares_yoy", "gross_margin"):
                        if (fv := cp.finite_float(c_ev.get(fk))) is not None: extra[fk] = round(fv, 4)
                    if (fls := ((c_ev.get("serenity_audit") or {}).get("falsifiers") or [])) and isinstance(fls[0], str): extra["falsifier"] = fls[0][:80]
                evicted[sym] = {"symbol": sym, "name": e["names"].get(sym, ""), "evicted_on": d, "reason": why, "last_score": e["last_scores"].get(sym), "last_rank": e["last_ranks"].get(sym), **extra}
    rows, m_rows, top_n = [r for s, r in evicted.items() if s not in live and date.fromisoformat(day) - date.fromisoformat(r["evicted_on"]) <= keep], member_rows(entry, cand), int(cfg["size"]["top_n"])
    wg = [c["symbol"] for c in sorted((c for s, c in cand.items() if c.get("market") != "US" and s not in live and (not c.get("ready") or c.get("exit_reason") in ("NO_PRICE_DATA", "YOY_NOT_CONFIRMED_2Q", "INSUFFICIENT_QUARTER_HISTORY"))), key=lambda c: (-c.get("score", 0.0), -(c.get("yoy") or 0.0), c["symbol"]))[:40]]
    return {"schema": SCHEMA, "asof": day, "top_n": top_n, "buffer": cfg["size"]["buffer"], "evicted_keep_days": cfg["rotation"]["evicted_keep_days"], "config_sha256": hashlib.sha256(CONFIG.read_bytes()).hexdigest(), "members": m_rows, "global_top20": m_rows[:top_n], "global_coverage": _global_coverage(cand, m_rows, inp), "sec_core_reserve": _sec_core_reserve(entry, cand, cfg), "waiting_tw": sorted(s for s, c in cand.items() if c["market"] == "TW" and not c["ready"] and s not in live), "waiting_global": wg, "evicted": sorted(rows, key=lambda r: (r["evicted_on"], r["symbol"]))}
_read_ledger = lambda out: doc if isinstance(doc := cp.safe_read_json(out / "data" / "cache" / LEDGER_FILE), dict) and isinstance(doc.get("days"), dict) else {"schema": SCHEMA + "-ledger", "days": {}}  # noqa: E731
def _fallback_names(inp: Any) -> dict[str, str]:
    if not isinstance(getattr(inp, "root", None), Path): return {}
    out = {str(r["t"]).upper(): str(r["n"]) for r in (_dattr(inp, "records").values()) if r.get("t") and r.get("n")}
    for rel in ("config/serenity-ticker-map-v1.json", "config/company-zh-names-v1.json"):
        if not isinstance(doc := cp.safe_read_json(inp.root / rel), dict): continue
        for sec in ("cashtags", "names"):
            if isinstance(val := doc.get(sec), dict):
                for item in val.values():
                    if isinstance(item, dict) and item.get("symbol") and item.get("name"): out.setdefault(str(item["symbol"]).upper(), str(item["name"]))
            elif isinstance(val, list):
                for item in val:
                    if isinstance(item, dict) and item.get("symbol") and item.get("name_zh"): out[str(item["symbol"]).upper()] = str(item["name_zh"])
    return out
def _merge_day_candidates(us_map: dict[str, dict[str, Any]], global_map: dict[str, dict[str, Any]], tw_map: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    merged, missing_gl = dict(us_map), lambda g: g is None or g.get("basis") == "NO_REVENUE_BASIS" or g.get("exit_reason") == "INSUFFICIENT_QUARTER_HISTORY"
    for sym, row in tw_map.items():
        if missing_gl(global_map.get(sym)): merged[sym] = row
    for sym, g in global_map.items():
        if not (sym in tw_map and missing_gl(g)): merged[sym] = g
    return merged
_eval_global = lambda gu, inp, dates, pinned: gu.evaluate_global(inp, dates, pinned_symbols=pinned) if "pinned_symbols" in gu.evaluate_global.__code__.co_varnames else gu.evaluate_global(inp, dates)  # noqa: E731
_eval_tw = lambda inp, dt: evaluate_tw(inp, dt) if "day" in evaluate_tw.__code__.co_varnames else evaluate_tw(inp)  # noqa: E731
_cand_ids = lambda inp, members, dt: candidate_ids(inp, members, ref_day=dt) if "ref_day" in candidate_ids.__code__.co_varnames else candidate_ids(inp, members)  # noqa: E731
_eval_1d = lambda gu, inp, ids, dt, pinned: _merge_day_candidates(evaluate_us(inp, ids, [dt])[dt], _eval_global(gu, inp, [dt], pinned)[dt], _eval_tw(inp, dt))  # noqa: E731
def run_days(inp: Inputs, days: list[str], out: Path, *, write: bool = True) -> list[dict[str, Any]]:
    import global_universe as gu; cfg, ledger, cands = inp.cfg, _read_ledger(out), {}
    if todo := [d for d in days if d not in ledger["days"]]:
        prev_members, todo_dates = (ledger["days"][max(ledger["days"])]["order"] if ledger["days"] else []), [date.fromisoformat(d) for d in todo]
        evaluated, global_eval, fallback_names = evaluate_us(inp, _cand_ids(inp, prev_members, max(todo_dates)), todo_dates), _eval_global(gu, inp, todo_dates, prev_members), _fallback_names(inp)
        for d, dt in zip(todo, todo_dates):
            cands[d], before = _merge_day_candidates(evaluated[dt], global_eval[dt], _eval_tw(inp, dt)), sorted(x for x in ledger["days"] if x < d)
            prev = ledger["days"][before[-1]] if before else None; entry = advance(prev, d, cands[d], sum(ledger["days"][x]["changes"] for x in before[-4:]), cfg)
            if prev is None: entry["exited"] = {s: "POOL_CUTOVER" for s in sorted(inp.static_layers) if s not in entry["order"]}
            ranks, old_names = ({s: i for i, s in enumerate(prev["order"], 1)} if prev else {}), (ledger["days"][before[-1]]["names"] if before else {})
            entry["names"] = {s: (cands[d][s]["name"] if s in cands[d] else (old_names.get(s) or fallback_names.get(s, ""))) for s in [*entry["order"], *entry["exited"]]}
            entry["last_scores"], entry["last_ranks"] = {s: (prev["scores"].get(s) if prev else None) for s in entry["exited"]}, {s: ranks.get(s) for s in entry["exited"]}
            ledger["days"][d] = entry
    keep_from = (date.fromisoformat(max(ledger["days"])) - timedelta(days=cfg["rotation"]["ledger_keep_days"])).isoformat() if ledger["days"] else ""
    ledger["days"], last = {d: e for d, e in ledger["days"].items() if d >= keep_from}, days[-1]
    if last not in cands:
        last_dt, last_order = date.fromisoformat(last), ledger["days"][last]["order"]; cands[last] = _eval_1d(gu, inp, _cand_ids(inp, last_order, last_dt), last_dt, last_order)
    last_dt, keep_win, live_set = date.fromisoformat(last), timedelta(days=cfg["rotation"]["evicted_keep_days"]), set(ledger["days"][last]["order"])
    if ev_syms := sorted({s for dk, e in ledger["days"].items() if dk <= last and last_dt - date.fromisoformat(dk) <= keep_win for s in (e.get("exited") or ()) if s not in live_set and s not in cands[last]}):
        by_t = {str(r["t"]).upper(): k for k, r in (_dattr(inp, "records").items()) if isinstance(r, dict) and r.get("t")}
        ev_ids, ev_nonus = [by_t[s] for s in ev_syms if "." not in s and s in by_t], [s for s in ev_syms if "." in s]
        extra_ev = _merge_day_candidates(evaluate_us(inp, ev_ids, [last_dt])[last_dt] if ev_ids else {}, _eval_global(gu, inp, [last_dt], ev_nonus)[last_dt] if ev_nonus else {}, {})
        for s in ev_syms:
            if s in extra_ev: cands[last][s] = extra_ev[s]
    doc = pool_doc(ledger["days"][last], cands[last], ledger, cfg, last, inp=inp)
    if write: atomic_write(out / "data" / "cache" / LEDGER_FILE, canon(ledger)); atomic_write(out / "data" / "cache" / POOL_FILE, canon(doc))
    doc["_candidates"], doc["_ledger"] = cands[last], ledger; return [doc]
def refresh_numbers(inp: Inputs, day: str, out: Path) -> dict[str, Any]:
    import global_universe as gu; path = out / "data" / "cache" / POOL_FILE; doc, dt = json.loads(path.read_text(encoding="utf-8")), date.fromisoformat(day)
    cand = _eval_1d(gu, inp, [f"{r['cik']:010d}" for r in doc["members"] if r.get("cik")], dt, [str(r["symbol"]).upper() for r in doc["members"] if r.get("symbol")])
    for row in doc["members"]:
        if (c := cand.get(row["symbol"])) and c["eligible"]:
            row.update(score=round(c["score"], 6), basis=c["basis"], why_zh=c["why_zh"])
            if isinstance(c.get("serenity_audit"), dict): row["serenity_audit"] = c["serenity_audit"]
    if isinstance(doc.get("global_top20"), list): by_sym = {r["symbol"]: r for r in doc["members"]}; doc["global_top20"] = [by_sym.get(r["symbol"], r) for r in doc["global_top20"]]
    doc["numbers_asof"] = day; atomic_write(path, canon(doc)); return doc
def global_top20_snapshot(inp: Inputs, day: str) -> dict[str, Any]:
    import global_universe as gu; dt = date.fromisoformat(day); all_cands = _eval_1d(gu, inp, _cand_ids(inp, [], dt), dt, [])
    eligible_ready = [all_cands[s] for s in _diversify([c["symbol"] for c in sorted((c for c in all_cands.values() if c["eligible"] and c["ready"]), key=lambda c: rank_key(c, inp.cfg))], all_cands, inp.cfg)]
    top20 = [{"rank": i, "symbol": c["symbol"], "name": c["name"], "market": c["market"], "currency": c.get("currency", "USD"), "score": round(c["score"], 6), "basis": c["basis"], "yoy": None if c.get("yoy") is None else round(float(c["yoy"]), 4), "layer": c.get("layer"), "industry": c.get("industry"), "phase": c.get("phase"), "equity_capture": c.get("equity_capture", "NONE"), "flags": c.get("flags", []), "archetype": c.get("archetype"), "serenity_audit": c.get("serenity_audit"), "why_zh": c.get("why_zh", "")} for i, c in enumerate(eligible_ready[:int(inp.cfg["size"]["top_n"])], 1)]
    rej: dict[str, int] = {}
    for c in all_cands.values():
        if not c["eligible"] and c.get("exit_reason"): rej[c["exit_reason"]] = rej.get(c["exit_reason"], 0) + 1
    waiting_global = [{"symbol": c["symbol"], "market": c["market"], "wait_reason": c.get("wait_reason") or c.get("exit_reason")} for c in sorted(all_cands.values(), key=lambda x: (-x.get("score", 0.0), x["symbol"])) if c.get("market") != "US" and (not c.get("ready") or not c.get("eligible"))][:40]
    return {"schema": "global-top20-serenity-v1", "asof": day, "global_top20": top20, "global_coverage": _global_coverage(all_cands, top20, inp), "rejected_summary": dict(sorted(rej.items(), key=lambda kv: (-kv[1], kv[0]))), "waiting_global": waiting_global}
def seal_job(root: Path, now: datetime, out: Path | None = None) -> dict[str, Any] | None:
    root, out = Path(root), out or Path(root); tw = root / "data" / "cache" / "tw_monthly_feeds"; inp = Inputs(root, tw if tw.is_dir() else None)
    if not (prior := [d for d in inp.trading_days() if d < now.date().isoformat()]): return None
    return run_days(inp, [prior[-1]], out)[0] if (now.hour == 1 or not (out / "data" / "cache" / POOL_FILE).is_file()) else refresh_numbers(inp, prior[-1], out)
def analyze(ledger: dict[str, Any], days: list[str]) -> dict[str, Any]:
    per_day, flips = {d: ledger["days"][d]["changes"] for d in days}, []
    for s in sorted(set().union(*(set(ledger["days"][d]["order"]) for d in days))):
        v = [s in ledger["days"][d]["order"] for d in days]; idx = [i for i, x in enumerate(v) if x]
        if any(not v[i] for i in range(idx[0], idx[-1] + 1)): flips.append(s)
    return {"changes_per_day": per_day, "max_day": max(per_day.values()), "total": sum(per_day.values()), "aba_flips": sorted(flips)}
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0]); ap.add_argument("job", choices=("seal", "refresh", "replay", "global-top20")); ap.add_argument("--root", required=True, type=Path); ap.add_argument("--out", type=Path); ap.add_argument("--day"); ap.add_argument("--days"); ap.add_argument("--tw-dir", type=Path); ap.add_argument("--bars-overlay", type=Path)
    args = ap.parse_args(argv); out = args.out or args.root; tw_dir = args.tw_dir or ((args.root / "data" / "cache" / "tw_monthly_feeds") if (args.root / "data" / "cache" / "tw_monthly_feeds").is_dir() else None)
    inp = Inputs(args.root, tw_dir, bars_overlay=args.bars_overlay)
    if args.job == "global-top20": print(json.dumps(global_top20_snapshot(inp, args.day or (inp.trading_days()[-1] if inp.trading_days() else date.today().isoformat())), ensure_ascii=False, indent=2)); return 0
    if args.job == "refresh": refresh_numbers(inp, args.day, out); return 0
    doc = run_days(inp, args.days.split(",") if args.days else [args.day], out)[0]
    print(json.dumps({"asof": doc["asof"], "members": len(doc["members"]), "global_top20": len(doc.get("global_top20", [])), "evicted": len(doc["evicted"])})); return 0
if __name__ == "__main__": raise SystemExit(main())
