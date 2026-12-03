#!/usr/bin/env python3
"""v3.5.9 dynamic pool (owner D5, 2026-12-01): the Top20 + 10 buffer names with the most growth potential in the whole market, chosen with the Serenity logic.

Windows side only (never the Worker). One daily step at the 01:00Z seal (`seal`); the 09:00Z and 17:00Z seals only refresh numbers (`refresh`).
Score = scripts/sec_universe_t11a.score (r4 SEC score, 0-100) re-computed point in time from the local companyfacts. Serenity gates are filters and tie-breaks,
never points: dilution and ATM block, DEAL_PENDING_TARGET, BROKEN phase, liquidity and price floors. Price momentum is never scored (SERENITY_LOGIC section 7).
Serenity posts only admit a name to the candidate set (RULES_KEPT=0). Every threshold is in config/dynamic-pool-v1.json.
Stability: a challenger takes a seat only after leading the weakest incumbent by MIN_DELTA on 2 consecutive trading days, at most 2 entries a day and 6 in 5 trading days;
a ledger keyed by trading day makes a rerun byte-identical. Output: data/cache/active_pool.json (members with rank, score, reasons, entered_on; evicted with evicted_on).

CLI: dynamic_pool.py seal|refresh|replay --root <runtime root> [--out <dir>] --day YYYY-MM-DD | --days d1,d2,...  [--tw-dir <dir with twse.json tpex.json>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import statistics
import sys
import tempfile
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any


def _pos_finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
ROOT = SCRIPT_DIR.parent
CONFIG = ROOT / "config" / "dynamic-pool-v1.json"
POLICY = ROOT / "config" / "thesis-phase-policy-v1.json"
ACTIONS = ROOT / "config" / "corporate-actions-v1.json"
POOL_FILE = "active_pool.json"
LEDGER_FILE = "active_pool_ledger.json"
SCHEMA = "active-pool-v1"
ENTRY_CODES = ("INITIAL", "ENTER_OUTSCORED", "ENTER_VACANT")


def load_config(path: Path = CONFIG) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def canon(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def atomic_write(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------------------------------------------------------- inputs
class Inputs:
    """Read-only view of the runtime caches one evaluation needs. Everything is local; nothing here touches the network."""

    def __init__(self, root: Path, tw_dir: Path | None = None, cfg: dict[str, Any] | None = None, bars_overlay: Path | None = None):
        self.root = Path(root)
        self.cfg = cfg or load_config()
        cache = self.root / "data" / "cache"

        def payload(name: str) -> dict[str, Any]:
            try:
                doc = json.loads((cache / name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}
            return doc.get("payload", doc) if isinstance(doc, dict) else {}

        self.records: dict[str, dict[str, Any]] = payload("sec_universe/latest.json").get("records", {})
        self.filings: dict[str, Any] = payload("sec_filings/latest.json").get("records", {})
        self.bars_dir = cache / "universe_prices" / "bars"
        self.facts_dir = self.root.parent / "Cache" / "sec_companyfacts" / "ciks"
        self.pit_dir = self.root.parent / "Cache" / "sec_pit"
        self.bars_overlay = Path(bars_overlay) if bars_overlay else None
        nonus_pay = payload("nonus_revenue/latest.json")
        self.nonus_bases_full: dict[str, dict[str, Any]] = {
            str(k).upper(): v for k, v in (nonus_pay.get("bases") or {}).items() if isinstance(v, dict)
        }
        self.nonus_bases = set(self.nonus_bases_full)
        nonsec_pay = payload("nonsec_fundamentals/latest.json")
        nonsec_syms = nonsec_pay.get("symbols", {})
        self.nonsec_symbols: dict[str, dict[str, Any]] = {
            str(k).upper(): v for k, v in (nonsec_syms.items() if isinstance(nonsec_syms, dict) else ()) if isinstance(v, dict)
        }
        tw_fund_ready: set[str] = set()
        for up_s, series in self.nonsec_symbols.items():
            if not up_s.endswith((".TW", ".TWO")):
                continue
            q_cnt = sum(1 for r in series.get("quarterlyTotalRevenue") or [] if isinstance(r, dict) and isinstance((r.get("reportedValue") or {}).get("raw"), (int, float)) and r["reportedValue"]["raw"] > 0)
            a_cnt = sum(1 for r in series.get("annualTotalRevenue") or [] if isinstance(r, dict) and isinstance((r.get("reportedValue") or {}).get("raw"), (int, float)) and r["reportedValue"]["raw"] > 0)
            if q_cnt >= 4 or a_cnt >= 2:
                tw_fund_ready.add(up_s)
        self.tw_u4_ready = self.nonus_bases | tw_fund_ready
        prices_doc = payload("prices/latest.json")
        fx_rates: dict[str, float] = {"USD": 1.0}
        for ccy, info in ((prices_doc.get("fx") or {}).get("rates") or {}).items():
            if isinstance(info, dict) and _pos_finite(info.get("usd_per_unit")):
                fx_rates[str(ccy).upper()] = float(info["usd_per_unit"])
        self.fx_rates = fx_rates
        self.price_currencies: dict[str, str] = {
            str(sym).upper(): str(info["currency"]).strip()
            for sym, info in ((prices_doc.get("symbols") or {}).items())
            if isinstance(info, dict) and isinstance(info.get("currency"), str) and str(info["currency"]).strip()
        }
        import global_universe as gu
        id_doc = payload("identity_shards_latest.json")
        self.global_identity, self.global_identity_counts = gu.load_global_identity_roster(id_doc)
        radar_heat = payload("news_radar/latest.json").get("heat") or []
        self.news_radar_ciks: set[int] = {
            int(r["cik"]) for r in radar_heat if isinstance(r, dict) and r.get("gate_ok") is True and isinstance(r.get("cik"), int)
        }
        cf_ciks = payload("sec_companyfacts/latest.json").get("ciks") or {}
        self.companyfacts_collected: dict[str, str] = {
            str(k): str(v.get("collected_at") or "")[:10]
            for k, v in (cf_ciks.items() if isinstance(cf_ciks, dict) else ())
            if isinstance(v, dict) and v.get("collected_at")
        }
        rotation = payload("industry_rotation_latest.json")
        self.phases = {str(r["ticker"]).upper(): str(r["phase"]) for r in rotation.get("company_ranking", []) if r.get("ticker") and r.get("phase")}
        self.leads = {str(s["symbol"]).upper() for s in payload("serenity_signals_latest.json").get("signals", []) if s.get("symbol")}
        self.static_layers = self._static_layers()
        self._pending_cache: dict[date, dict[str, Any]] = {}
        self.pending = self.pending_for(date.today())
        self.limits = json.loads(POLICY.read_text(encoding="utf-8"))["thresholds"]
        self.tw_rows = self._tw_rows(tw_dir) if tw_dir else []
        self.fallback_names = _fallback_names(self)
        self._cache_lock = threading.RLock()
        self._facts: dict[str, Any] = {}
        self._bars: dict[str, list[list[Any]]] = {}
        self._bulk_acq: dict[str, dict[str, Any] | None] = {}

    def _static_layers(self) -> dict[str, tuple[str, str]]:
        try:
            doc = json.loads((self.root / "config" / "bottleneck-layers-v3.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {str(c["symbol"]).upper(): (lay["id"], lay["name_zh"]) for lay in doc.get("layers", []) for c in lay.get("capturers", [])}

    def pending_for(self, day: date) -> dict[str, Any]:
        if day not in self._pending_cache:
            import corporate_actions
            path = self.root / "config" / "corporate-actions-v1.json"
            try:
                self._pending_cache[day] = {str(k).upper(): v for k, v in corporate_actions.pending_targets(corporate_actions.load_actions(path if path.is_file() else ACTIONS, today=day)).items()}
            except Exception:   # a malformed actions file must not empty the pool; the gate is then off and the receipt says so
                self._pending_cache[day] = {}
        return self._pending_cache[day]

    @staticmethod
    def _tw_rows(tw_dir: Path) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for fname, suffix in (("twse.json", ".TW"), ("tpex.json", ".TWO")):
            try:
                data = json.loads((Path(tw_dir) / fname).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            for r in data if isinstance(data, list) else []:
                try:
                    num = lambda k: float(str(r[k]).replace(",", ""))   # noqa: E731
                    yoy_v, ytd_yoy_v, ytd_k_v = num("營業收入-去年同月增減(%)"), num("累計營業收入-前期比較增減(%)"), num("累計營業收入-當月累計營收")
                    if not all(math.isfinite(x) for x in (yoy_v, ytd_yoy_v, ytd_k_v)):
                        continue
                    rows.append({"symbol": str(r["公司代號"]).strip() + suffix, "name": str(r["公司名稱"]).strip(), "sector": str(r.get("產業別", "")),
                                 "ym": str(r["資料年月"]), "yoy": yoy_v, "ytd_yoy": ytd_yoy_v,
                                 "ytd_twd": ytd_k_v * 1000.0})
                except (KeyError, ValueError, TypeError):
                    continue
        return rows

    def facts(self, cik: int) -> dict[str, Any] | None:
        """companyfacts-shaped document: the PIT store record first (first-filed values, point in time by design), else the bulk file."""
        key = f"{cik:010d}"
        lock = getattr(self, "_cache_lock", None)
        if lock:
            with lock:
                if key in self._facts:
                    return self._facts[key]
        elif key in self._facts:
            return self._facts[key]
        import pit_store
        rec = pit_store.read(self.pit_dir, cik)
        doc = {"cik": cik, "facts": rec["facts"]} if rec and rec.get("facts") else None
        if doc is None:
            try:
                doc = json.loads((self.facts_dir / f"CIK{key}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                doc = None
        if lock:
            with lock:
                return self._facts.setdefault(key, doc)
        self._facts[key] = doc
        return doc

    def bulk_acq_facts(self, cik: int) -> dict[str, Any] | None:
        """Memoized extraction of the 3 M&A tags from the bulk companyfacts file when not already in the cached PIT record."""
        key = f"{cik:010d}"
        lock = getattr(self, "_cache_lock", None)
        if lock:
            with lock:
                if key in self._bulk_acq:
                    return self._bulk_acq[key]
                cached = self._facts.get(key)
        else:
            if key in self._bulk_acq:
                return self._bulk_acq[key]
            cached = self._facts.get(key)
        if cached and ((cached.get("facts") or {}).get("us-gaap") or {}).get("BusinessCombinationRevenueOfAcquireeSinceAcquisitionDateActual"):
            val = None
        else:
            path = self.facts_dir / f"CIK{key}.json"
            if not path.is_file():
                val = None
            else:
                try:
                    import pool_quality
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    gaap = (raw.get("facts") or {}).get("us-gaap") or {}
                    sub = {t: gaap[t] for tax, t in (pool_quality.ACQUIREE_TAG, *pool_quality.ACQ_SPEND_TAGS) if t in gaap}
                    val = {"cik": cik, "facts": {"us-gaap": sub}} if sub else None
                except (OSError, ValueError):
                    val = None
        if lock:
            with lock:
                return self._bulk_acq.setdefault(key, val)
        self._bulk_acq[key] = val
        return val

    def bars(self, ticker: str) -> list[list[Any]]:
        """Local daily bars [yyyymmdd, close, adj_close, volume]: memoized view of universe_prices cache, else cold-start overlay."""
        up_t = str(ticker).upper()
        lock = getattr(self, "_cache_lock", None)
        if lock:
            with lock:
                if up_t in self._bars:
                    return self._bars[up_t]
        elif up_t in self._bars:
            return self._bars[up_t]
        import universe_prices
        got = universe_prices.load_bars(self.bars_dir, ticker)
        if not got and self.bars_overlay:
            got = universe_prices.load_bars(self.bars_overlay, ticker)
        if lock:
            with lock:
                return self._bars.setdefault(up_t, got)
        self._bars[up_t] = got
        return got

    def trading_days(self) -> list[str]:
        """Trading days from the bars of a liquid anchor name (the calendar of the price data itself)."""
        for anchor in ("NVDA", "MSFT", "AAPL"):
            bars = self.bars(anchor)
            if bars:
                return [f"{b[0] // 10000:04d}-{b[0] // 100 % 100:02d}-{b[0] % 100:02d}" for b in bars]
        return []


# --------------------------------------------------------------------------------------------------------------- scoring
def liquidity(bars: list[list[Any]], day: date, cfg: dict[str, Any], fx_rate: float | None = 1.0) -> dict[str, Any]:
    """Last close and 20-bar median USD dollar volume (adjusted close * volume * fx_rate) on bars up to `day`; verdict fields are booleans or None without enough bars or FX."""
    if not _pos_finite(fx_rate):
        return {"px": None, "dv": None, "last": None, "price_ok": None, "dv_ok": None}
    gate = cfg["gates"]
    cut = int(day.strftime("%Y%m%d"))
    rows = [b for b in bars if b[0] <= cut]
    window = rows[-gate["liquidity_window"]:]
    if len(window) < gate["liquidity_window"]:
        return {"px": None, "dv": None, "last": None, "price_ok": None, "dv_ok": None}
    last = date(rows[-1][0] // 10000, rows[-1][0] // 100 % 100, rows[-1][0] % 100)
    px_usd = rows[-1][1] * float(fx_rate)
    dv_usd = statistics.median(b[2] * b[3] for b in window) * float(fx_rate)
    fresh = (day - last).days <= 10   # universe_prices.STALE_DAYS: an older last bar means the series ended
    return {"px": rows[-1][1], "px_usd": round(px_usd, 4), "dv": round(dv_usd, 2), "last": last.isoformat(),
            "price_ok": fresh and px_usd >= gate["min_price_usd"],
            "dv_ok": fresh and dv_usd >= gate["min_median_dollar_volume_usd"]}


def _atm_details(inp: Inputs, symbol: str, facts: dict[str, Any], px: float | None, day: date) -> dict[str, Any]:
    """PIT ATM prospectus (only when p[2] == 1, fixing non-ATM 424B5 false positives) plus 10-Q disclosed ATM sales."""
    import build_t05_prices_fx as t05
    import sec_universe_t11a as t11
    d_iso = day.isoformat()
    atm = ((inp.filings.get(symbol) or {}).get("atm") or {}) if isinstance(getattr(inp, "filings", None), dict) else {}
    p = atm.get("p")
    q = atm.get("q")
    has_p = isinstance(p, (list, tuple)) and len(p) >= 4 and p[2] == 1 and str(p[0]) <= d_iso
    has_q = isinstance(q, (list, tuple)) and len(q) >= 3 and str(q[0]) <= d_iso
    if not has_p and not has_q:
        return {"cap_pct": None, "has_atm": False, "q_sales_pct": None, "has_q_sales": False}
    mcap = None
    if px and px > 0 and facts:
        dei_pit = t11.pit_facts_for(facts, d_iso, (("dei", "EntityCommonStockSharesOutstanding"),))
        shares = t05.extract_sec_dei_shares(dei_pit)
        if shares and shares.get("shares"):
            mcap = float(px) * float(shares["shares"])
    cap_pct = (float(p[3]) / mcap * 100.0) if (has_p and _pos_finite(p[3]) and _pos_finite(mcap)) else None
    q_sales_val = q[2] if has_q else None
    q_sales_ok = q_sales_val is not None and isinstance(q_sales_val, (int, float)) and not isinstance(q_sales_val, bool) and math.isfinite(q_sales_val) and q_sales_val >= 0
    q_sales_pct = (float(q_sales_val) / mcap * 100.0) if (q_sales_ok and _pos_finite(mcap)) else None
    return {"cap_pct": cap_pct, "has_atm": has_p or has_q, "q_sales_pct": q_sales_pct, "has_q_sales": has_q}


def _atm_ratio(inp: Inputs, symbol: str, facts: dict[str, Any], px: float | None, day: date) -> tuple[float | None, bool]:
    """(ATM capacity / market cap in percent or None, an ATM prospectus or disclosed ATM sale is on file) using only filings dated on or before `day`."""
    d = _atm_details(inp, symbol, facts, px, day)
    return d["cap_pct"], d["has_atm"]


def equity_capture_severity(
    metrics: dict[str, Any],
    atm_pct: float | None,
    has_atm: bool,
    limits: dict[str, float],
    cfg: dict[str, Any],
    *,
    atm_q_sales_pct: float | None = None,
) -> tuple[str, list[str]]:
    """Classify Serenity equity-capture risk: DESTROYED, STRUCTURAL_DISQUALIFIER, MATERIAL_OVERHANG, or NONE."""
    gate = cfg["gates"]
    sy = metrics.get("shares_yoy")
    gm_chg = metrics.get("gross_margin_change")
    q_block = float(gate.get("atm_quarterly_sales_block_pct", 25.0))
    q_over = float(gate.get("atm_quarterly_sales_overhang_pct", 3.0))
    if (
        (sy is not None and sy * 100 >= limits[gate["dilution_pct_policy_key"]])
        or (atm_pct is not None and atm_pct >= limits[gate["atm_pct_policy_key"]])
        or (atm_q_sales_pct is not None and atm_q_sales_pct >= q_block)
    ):
        return "DESTROYED", (["ATM_SALES_BLOCK"] if (atm_q_sales_pct is not None and atm_q_sales_pct >= q_block) else [])
    if (atm_pct is not None and atm_pct >= 25.0 and (gm_chg or 0.0) < 0) or (sy is not None and sy * 100 >= 15.0 and atm_pct is not None and atm_pct >= 15.0):
        return "STRUCTURAL_DISQUALIFIER", []
    dil_over = limits.get("dilution_overhang_pct", 5.0)
    atm_over = limits.get("atm_overhang_pct_of_market_cap", 5.0)
    flags: list[str] = []
    if (sy is not None and dil_over <= sy * 100 < limits[gate["dilution_pct_policy_key"]]) or (atm_pct is not None and atm_over <= atm_pct < limits[gate["atm_pct_policy_key"]]):
        flags.append("EQUITY_CAPTURE_OVERHANG")
    if atm_q_sales_pct is not None and q_over <= atm_q_sales_pct < q_block:
        if "EQUITY_CAPTURE_OVERHANG" not in flags:
            flags.append("EQUITY_CAPTURE_OVERHANG")
        flags.append("ATM_SALES_OVERHANG")
    if flags:
        return "MATERIAL_OVERHANG", flags
    return "NONE", []


def _why_zh(m: dict[str, Any], score: float, flags: Any = None) -> str:
    parts = []
    if m.get("revenue_yoy") is not None:
        parts.append(f"營收年增 {m['revenue_yoy'] * 100:+.0f}%")
    if m.get("revenue_acceleration") is not None:
        parts.append(f"增速較前期 {m['revenue_acceleration'] * 100:+.0f} 個百分點")
    if m.get("gross_margin_change") is not None:
        parts.append(f"毛利率變動 {m['gross_margin_change'] * 100:+.1f} 個百分點")
    if m.get("rpo_yoy") is not None:
        parts.append(f"未履約訂單年增 {m['rpo_yoy'] * 100:+.0f}%")
    flag_set = set(flags or ())
    if "OPERATING_LEVERAGE_CONFIRMED" in flag_set:
        parts.append("營業槓桿擴張")
    if "FCF_POSITIVE_CONFIRMED" in flag_set:
        parts.append("自由現金流為正")
    if "EQUITY_CAPTURE_OVERHANG" in flag_set or "ATM_SALES_OVERHANG" in flag_set:
        parts.append("稀釋／ATM 潛在壓抑")
    if "GROSS_MARGIN_CONTRACTING" in flag_set:
        parts.append("毛利率收斂須觀察")
    if "INVENTORY_OUTPACING_REVENUE" in flag_set:
        parts.append("庫存增速高於營收須觀察")
    if "RECEIVABLES_OUTPACING_REVENUE" in flag_set:
        parts.append("應收增速高於營收須觀察")
    if "CASH_CONVERSION_WEAK" in flag_set:
        parts.append("現金轉換待驗證")
    if "AUDITOR_CHANGE_8K_401" in flag_set:
        parts.append("近期更換簽證會計師須留意")
    if "IMPAIRMENT_8K_206" in flag_set:
        parts.append("近期揭露重大減損須留意")
    return "；".join(parts) + f"（SEC r4 指標值 {score:.1f}）"


def _industry(inp: Inputs, symbol: str, sic: str | None) -> tuple[str | None, str, str | None]:
    """(layer id or None, label zh, SIC major group): the hand-listed layer label when the name has one, else its SIC industry."""
    group = str(sic)[:2] if sic else None
    zh = inp.cfg["sic_major_group_zh"].get(group or "", "其他產業")
    if symbol in inp.static_layers:
        return inp.static_layers[symbol][0], inp.static_layers[symbol][1], group
    return None, f"{zh}（SIC {sic}）" if sic else zh, group


def gate_reason(
    metrics: dict[str, Any],
    pending: bool,
    phase: str | None,
    liq: dict[str, Any],
    atm_pct: float | None,
    limits: dict[str, float],
    cfg: dict[str, Any],
    quality: str | None = None,
    *,
    eq_severity: str | None = None,
    atm_q_sales_pct: float | None = None,
) -> str | None:
    """The first Serenity gate a name fails, or None. Order is the contract's: stale facts, pending all-stock target, quality/killer gates (pool_quality), dilution, ATM, ATM sales, structural equity disqualifier, BROKEN phase, price and liquidity floors."""
    gate = cfg["gates"]
    if metrics["stale"]:
        return "STALE_FACTS"
    if pending:
        return "DEAL_PENDING_TARGET"
    if quality:
        return quality   # pool_quality: tiny base, one-quarter spike, part-year comparison, acquisition-driven, negative GP, margin collapse, runway, thesis killers, or sub-line concept
    if metrics["shares_yoy"] is not None and metrics["shares_yoy"] * 100 >= limits[gate["dilution_pct_policy_key"]]:
        return "DILUTION_BLOCK"
    if atm_pct is not None and atm_pct >= limits[gate["atm_pct_policy_key"]]:
        return "ATM_BLOCK"
    if atm_q_sales_pct is not None and atm_q_sales_pct >= float(gate.get("atm_quarterly_sales_block_pct", 25.0)):
        return "ATM_SALES_BLOCK"
    if eq_severity == "STRUCTURAL_DISQUALIFIER":
        return "STRUCTURAL_EQUITY_DISQUALIFIER"
    if phase in gate["phase_excluded"]:
        return "PHASE_BROKEN"
    if liq["price_ok"] is None:
        return "NO_PRICE_DATA"
    if not liq["price_ok"]:
        return "PRICE_BELOW_MIN"
    if not liq["dv_ok"]:
        return "ILLIQUID"
    return None


def _filed_dates(facts: dict[str, Any] | None) -> list[str]:
    """Sorted distinct ISO filed dates across all rows in `facts` for exact multi-day PIT memoization."""
    out: set[str] = set()
    for tags in ((facts or {}).get("facts") or {}).values():
        for node in (tags or {}).values():
            for rows in (node.get("units") or {}).values():
                for r in rows or ():
                    f = r.get("filed")
                    if isinstance(f, str):
                        out.add(f)
    return sorted(out)


def evaluate_us(inp: Inputs, ids: list[str], days: list[date]) -> dict[date, dict[str, dict[str, Any]]]:
    """{day: {SYMBOL: candidate}} for US-listed SEC filers; parallelized preload + PIT-watermark memoized across days."""
    from bisect import bisect_right
    from concurrent.futures import ThreadPoolExecutor
    import global_universe as gu
    import pool_quality
    import sec_universe_t11a as t11
    cfg = inp.cfg
    out: dict[date, dict[str, dict[str, Any]]] = {d: {} for d in days}
    valid = [(cik_key, inp.records.get(cik_key)) for cik_key in ids]
    valid = [(cik_key, rec) for cik_key, rec in valid if rec and rec.get("t")]
    if len(valid) > 20 and hasattr(inp, "facts_dir"):
        with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 4)) as ex:
            list(ex.map(lambda item: (inp.facts(int(item[0])), inp.bars(item[1]["t"])), valid))
    multi_day = len(days) > 1
    day_cuts = [(d, d.isoformat(), int(d.strftime("%Y%m%d"))) for d in days]
    fx_raw = getattr(inp, "fx_rates", None)
    fx_rates = fx_raw if isinstance(fx_raw, dict) else None
    filings_map = inp.filings if isinstance(getattr(inp, "filings", None), dict) else {}
    for cik_key, rec in valid:
        cik_int = int(cik_key)
        sym = str(rec["t"]).upper()
        facts = inp.facts(cik_int)
        bars = inp.bars(rec["t"])
        layer, industry, group = _industry(inp, sym, rec.get("s"))
        filed_list = _filed_dates(facts) if (multi_day and facts) else []
        filing_rec = filings_map.get(sym) if isinstance(filings_map.get(sym), dict) else None
        k8_rows = (filing_rec or {}).get("k8")
        kl_rows = (filing_rec or {}).get("kl")
        tx_row = ((filing_rec or {}).get("atm") or {}).get("tx")
        wm_cache: dict[int, tuple[dict[str, Any] | None, float, str, dict[str, dict[str, Any]]]] = {}
        qual_cache: dict[tuple[Any, ...], tuple[str | None, list[str]]] = {}
        acq_loader = (lambda c=cik_int: inp.bulk_acq_facts(c)) if hasattr(inp, "bulk_acq_facts") else (lambda c=cik_int: inp.bulk_facts(c))
        for d, d_iso, cut in day_cuts:
            wm = bisect_right(filed_list, d_iso) if multi_day else -1
            if multi_day and wm in wm_cache:
                base_met, score, basis, rev_series = wm_cache[wm]
                if base_met is not None:
                    qend_dt = date.fromisoformat(base_met["quarter_end"])
                    metrics = {**base_met, "stale": (d - qend_dt).days > t11.FRESH_QUARTER_DAYS}
                else:
                    metrics = None
            else:
                metrics, rev_series = t11.facts_metrics_bundle(facts, cik_int, d) if facts else (None, {})
                score, basis, _ = t11.score(metrics) if metrics is not None else (0.0, "NO_REVENUE_BASIS", {})
                if multi_day:
                    wm_cache[wm] = (metrics, score, basis, rev_series)
            layer_ev = "VERIFIED_BOTTLENECK_LAYER" if layer else "SIC_PROXY_CANDIDATE"
            c: dict[str, Any] = {"symbol": sym, "cik": cik_int, "name": rec["n"], "market": "US", "sic": rec.get("s"), "sic_group": group, "layer": layer,
                                 "layer_evidence": layer_ev, "industry": industry, "score": 0.0, "basis": "NO_REVENUE_BASIS", "eligible": False, "exit_reason": None,
                                 "flags": [], "equity_capture": "NONE", "phase": inp.phases.get(sym), "yoy": None, "quarter": None, "ready": True, "wait_reason": None,
                                 "why_zh": "", "lead": sym in inp.leads}
            out[d][sym] = c
            if metrics is None:
                c["exit_reason"] = "NO_REVENUE_BASIS"
                continue
            liq = liquidity(bars, d, cfg)
            c["liquidity"] = liq
            atm_info = _atm_details(inp, sym, facts, liq["px"], d)
            atm, has_atm, atm_q_pct = atm_info["cap_pct"], atm_info["has_atm"], atm_info["q_sales_pct"]
            k_floor = (d - timedelta(days=int(cfg["gates"].get("killer_window_days", 365)))).isoformat()
            k8_key = tuple((str(r[0]), str(r[1])) for r in (k8_rows or []) if k_floor <= str(r[0]) <= d_iso) if multi_day else ()
            kl_key = tuple((str(r[0]), str(r[1])) for r in (kl_rows or []) if k_floor <= str(r[1]) <= d_iso) if multi_day else ()
            tx_key = (str(tx_row[0]), tuple(tx_row[2])) if (multi_day and isinstance(tx_row, list) and len(tx_row) >= 3 and k_floor <= str(tx_row[0]) <= d_iso) else ()
            qkey = (wm, k8_key, kl_key, tx_key)
            if multi_day and qkey in qual_cache:
                quality, qflags = qual_cache[qkey]
            else:
                quality, qflags = pool_quality.check(
                    facts, metrics, k8_rows, d, cfg, acq_loader,
                    rev_series=rev_series, fx_rates=fx_rates, filing_rec=filing_rec, sic=rec.get("s"), has_verified_layer=bool(layer),
                )
                if multi_day:
                    qual_cache[qkey] = (quality, qflags)
            eq_sev, eq_flags = equity_capture_severity(metrics, atm, has_atm, inp.limits, cfg, atm_q_sales_pct=atm_q_pct)
            all_flags = [*qflags, *eq_flags]
            if has_atm and atm is None and atm_q_pct is None:
                all_flags.append("ATM_CAPACITY_UNKNOWN")   # an ATM exists (p[2]==1 or disclosed sale) but capacity/market cap is missing: shown, never scored as safe
            if basis != "FULL":
                all_flags.append("PARTIAL_BASIS")
            c["flags"] = all_flags
            c["equity_capture"] = eq_sev
            c.update(score=score, basis=basis, yoy=metrics["revenue_yoy"], quarter=metrics["quarter_end"], why_zh=_why_zh(metrics, score, all_flags))
            pending = inp.pending_for(d) if callable(getattr(inp, "pending_for", None)) else getattr(inp, "pending", {})
            reason = gate_reason(metrics, sym in pending, c["phase"], liq, atm, inp.limits, cfg, quality, eq_severity=eq_sev, atm_q_sales_pct=atm_q_pct)
            c["eligible"], c["exit_reason"] = reason is None, reason
            c["serenity_audit"] = gu.build_serenity_audit(c, metrics, all_flags, cfg)
            if sum(1 for b in bars if b[0] <= cut) < cfg["cold_start"]["min_bars"]:
                c.update(ready=False, wait_reason="COLD_START_NO_BARS")
            elif not facts:
                c.update(ready=False, wait_reason="COLD_START_NO_FACTS")
            elif cfg["cold_start"].get("require_name") and not str(rec.get("n") or "").strip():
                c.update(ready=False, wait_reason="COLD_START_NO_NAME")
    return out


def evaluate_tw(inp: Inputs, day: date | None = None) -> dict[str, dict[str, Any]]:
    """Taiwan candidates from TWSE/TPEx monthly revenue feeds: cumulative revenue >= NT$6bn and monthly & YTD YoY >= 20%.
    Applies full Serenity gates (FX-adjusted liquidity, pending target, BROKEN phase) when full runtime Inputs are provided, while preserving minimal-stub compatibility."""
    import bottleneck_top20_v3 as top20
    import global_universe as gu
    import sec_universe_t11a as t11
    cand = inp.cfg["candidates"]
    tw_rows = inp.tw_rows if isinstance(getattr(inp, "tw_rows", None), list) else []
    rows = [
        r for r in tw_rows
        if r["ytd_twd"] >= cand["tw_min_ytd_revenue_twd"]
        and r["yoy"] >= cand["tw_min_yoy_pct"]
        and r["ytd_yoy"] >= cand["tw_min_yoy_pct"]
        and (day is None or gu._tw_ym_pit_ok(r.get("ym"), day))
    ]
    rows = sorted(rows, key=lambda r: (-r["yoy"], r["symbol"]))[:cand["tw_top"]]
    fx_raw = getattr(inp, "fx_rates", None)
    twd_fx = fx_raw.get("TWD") if isinstance(fx_raw, dict) else None
    has_bars = callable(getattr(inp, "bars", None)) and isinstance(fx_raw, dict) and day is not None
    ph = getattr(inp, "phases", None)
    phases = ph if isinstance(ph, dict) else {}
    p_raw = getattr(inp, "pending", None)
    pending = inp.pending_for(day) if (day is not None and callable(getattr(inp, "pending_for", None))) else (p_raw if isinstance(p_raw, dict) else {})
    lim = getattr(inp, "limits", None)
    limits = lim if isinstance(lim, dict) else {"dilution_broken_pct": 20.0, "atm_block_pct_of_market_cap": 50.0}
    sl = getattr(inp, "static_layers", None)
    static_layers = sl if isinstance(sl, dict) else {}
    ld = getattr(inp, "leads", None)
    leads_set = ld if isinstance(ld, (set, frozenset)) else set()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        sym = str(r["symbol"]).upper()
        y, prev = r["yoy"] / 100.0, r["ytd_yoy"] / 100.0
        cs = top20.capture_score({"revenue_yoy": y, "revenue_yoy_prev": prev})[0]
        m = {"capture_score": cs, "revenue_yoy": y, "revenue_acceleration": y - prev, "gross_margin_change": None, "rpo_yoy": None, "shares_yoy": None,
             "offerings_12m": None, "late_notices_12m": None, "stale": False}
        score, basis, _ = t11.score(m)
        ready = sym in getattr(inp, "tw_u4_ready", getattr(inp, "nonus_bases", set()))
        wait_reason = None if ready else "COLD_START_NO_U4_BASIS"
        phase = phases.get(sym)
        layer_info = static_layers.get(sym)
        layer = layer_info[0] if layer_info else None
        layer_ev = "VERIFIED_BOTTLENECK_LAYER" if layer else "SIC_PROXY_CANDIDATE"
        eligible, exit_reason, liq = True, None, None
        if has_bars and day is not None:
            bars = inp.bars(sym)
            liq = liquidity(bars, day, inp.cfg, fx_rate=twd_fx)
            exit_reason = gate_reason(m, sym in pending, phase, liq, None, limits, inp.cfg)
            eligible = exit_reason is None
            cut = int(day.strftime("%Y%m%d"))
            if sum(1 for b in bars if b[0] <= cut) < inp.cfg["cold_start"]["min_bars"]:
                ready, wait_reason = False, "COLD_START_NO_BARS"
        flags = ["TW_MONTHLY_PROXY", "PARTIAL_BASIS"]
        row = {"symbol": sym, "cik": None, "name": r["name"], "market": "TW", "currency": "TWD", "sic": None, "sic_group": None, "layer": layer,
               "industry": layer_info[1] if layer_info else r["sector"], "score": score, "basis": basis, "eligible": eligible, "exit_reason": exit_reason,
               "flags": flags, "equity_capture": "NONE", "layer_evidence": layer_ev, "phase": phase, "yoy": y,
               "quarter": r["ym"], "ready": ready, "wait_reason": wait_reason, "lead": sym in leads_set,
               "why_zh": f"台灣（TWD）｜月營收年增 {r['yoy']:+.0f}%，累計年增 {r['ytd_yoy']:+.0f}%（官方月營收，SEC r4 規則部分可算，指標值 {score:.1f}）"}
        if liq is not None:
            row["liquidity"] = liq
        row["serenity_audit"] = gu.build_serenity_audit(row, m, flags, inp.cfg)
        out[sym] = row
    return out


def candidate_ids(inp: Inputs, prev_members: list[str], *, ref_day: date | None = None) -> list[str]:
    """CIK keys to re-score: top of stored all-SEC ranking, Serenity leads, gated news_radar hits, fresh PIT filings, static bottleneck layers, and current members."""
    import sec_universe_t11a as t11
    cand = inp.cfg["candidates"]
    ids = [f"{r['c']:010d}" for r in t11.ranked(inp.records)[:cand["us_prefilter_top"]]]
    seen = set(ids)
    extra: set[str] = set(prev_members)
    if cand.get("serenity_lead_admission", True) and isinstance(getattr(inp, "leads", None), set):
        extra |= inp.leads
    if isinstance(getattr(inp, "static_layers", None), dict):
        extra |= {s for s in inp.static_layers if "." not in s}
    by_ticker = {str(r["t"]).upper(): k for k, r in inp.records.items() if r.get("t")}
    for s in sorted(extra):
        k = by_ticker.get(s)
        if k and k not in seen:
            ids.append(k)
            seen.add(k)
    if cand.get("news_radar_admission", True) and isinstance(getattr(inp, "news_radar_ciks", None), set):
        for cik in sorted(inp.news_radar_ciks):
            k = f"{cik:010d}"
            if k in inp.records and k not in seen:
                ids.append(k)
                seen.add(k)
    recent_days = int(cand.get("recent_pit_days", 0) or 0)
    cf_col = getattr(inp, "companyfacts_collected", None)
    if recent_days > 0 and isinstance(cf_col, dict) and cf_col:
        ref = ref_day or date.today()
        floor_iso = (ref - timedelta(days=recent_days)).isoformat()
        ref_iso = ref.isoformat()
        fresh_updates = [
            (col_day, k)
            for k, col_day in cf_col.items()
            if k in inp.records and k not in seen and floor_iso <= col_day <= ref_iso and col_day > str((inp.records[k] or {}).get("u") or "")
        ]
        for _, k in sorted(fresh_updates, reverse=True)[:100]:
            ids.append(k)
            seen.add(k)
    return ids


def public_float(inp: Inputs, cik: int, day: date) -> float | None:
    """Latest dei EntityPublicFloat (USD) filed on or before `day`, or None."""
    rows = [r for r in ((((inp.facts(cik) or {}).get("facts") or {}).get("dei") or {}).get("EntityPublicFloat") or {}).get("units", {}).get("USD", []) if str(r.get("filed", "9")) <= day.isoformat()]
    return max(rows, key=lambda r: (r["end"], r["filed"]))["val"] if rows else None


def cold_start_probe(inp: Inputs, day: date, prior_members: list[str], fetch_fn: Any, budget: int, overlay: Path, log: list[str] | None = None) -> list[str]:
    """P5: fetch one Yahoo chart (1 request per second) for each candidate without local bars that sits above the last seat, best first, until the seats are filled by
    names with bars or the budget is spent. Bars go to the overlay directory only. Returns the probed symbols."""
    import time
    import build_t05_prices_fx as t05
    import universe_prices as up
    cfg = inp.cfg
    size = cfg["size"]["top_n"] + cfg["size"]["buffer"]
    inp.bars_overlay = overlay
    cand = evaluate_us(inp, candidate_ids(inp, prior_members), [day])[day]
    limiter = t05.RateLimiter(1.0)
    tried: dict[str, str] = {}
    while sum(1 for v in tried.values() if v != "FLOAT_PRESCREEN") < budget:
        seats, nxt = 0, None
        for c in sorted((c for c in cand.values() if c["eligible"] or c["exit_reason"] == "NO_PRICE_DATA"), key=lambda c: rank_key(c, cfg)):
            if c["eligible"]:
                seats += 1
            elif c["symbol"] not in tried:
                flt = public_float(inp, c["cik"], day)
                if flt is not None and flt < cfg["cold_start"]["float_prescreen_usd"]:
                    tried[c["symbol"]] = "FLOAT_PRESCREEN"
                    continue
                nxt = c
                break
            if seats >= size:
                break
        if nxt is None:
            break
        sym, ticker = nxt["symbol"], inp.records[f"{nxt['cik']:010d}"]["t"]
        try:
            bars = up.fetch_bars(ticker, fetch_fn, limiter, day - timedelta(days=int(365 * cfg["cold_start"]["bars_years"]) + 20), day, time.sleep)
            overlay.mkdir(parents=True, exist_ok=True)
            (overlay / f"{ticker}.json").write_text(json.dumps(bars, separators=(",", ":")), encoding="utf-8")
            tried[sym] = "FETCHED"
        except Exception as exc:   # one failed name never stops the others; it stays NO_PRICE_DATA
            tried[sym] = f"FETCH_FAILED:{type(exc).__name__}"
        cand[sym] = evaluate_us(inp, [f"{nxt['cik']:010d}"], [day])[day][sym]
    if log is not None:
        log.extend(f"{k}:{v}" for k, v in tried.items())
    return [k for k, v in tried.items() if v != "FLOAT_PRESCREEN"]


# ------------------------------------------------------------------------------------------------------------ stability
_ADVERSARIAL_TIE_FLAGS = frozenset((
    "AUDITOR_CHANGE_8K_401", "IMPAIRMENT_8K_206", "INVENTORY_OUTPACING_REVENUE",
    "RECEIVABLES_OUTPACING_REVENUE", "CASH_CONVERSION_WEAK", "ATM_CAPACITY_UNKNOWN", "ATM_SALES_OVERHANG",
))


def rank_key(c: dict[str, Any], cfg: dict[str, Any]) -> tuple[Any, ...]:
    """Best first: r4 indicator value, Serenity information-gap phase order, equity-capture overhang, contracting margin, adversarial risk count, FULL basis, verified bottleneck layer, operating leverage, revenue YoY (never price momentum), symbol."""
    gate = cfg["gates"]
    prio = gate.get("phase_priority") or ("COMMERCIAL_VALIDATION", "EARLY_VALIDATION", "INSTITUTIONAL_VALIDATION", "DISCOVERY")
    phase = c.get("phase")
    if phase in prio:
        phase_rank = prio.index(phase)
    elif phase in gate["phase_after"]:
        phase_rank = len(prio) + 1
    else:
        phase_rank = len(prio)
    flags = set(c.get("flags") or ())
    eq_after = 1 if c.get("equity_capture") == "MATERIAL_OVERHANG" else 0
    gm_after = 1 if "GROSS_MARGIN_CONTRACTING" in flags else 0
    risk_cnt = len(flags & _ADVERSARIAL_TIE_FLAGS)
    basis_after = 0 if c.get("basis") == "FULL" else 1
    layer_after = 0 if c.get("layer_evidence") == "VERIFIED_BOTTLENECK_LAYER" else 1
    op_after = 0 if "OPERATING_LEVERAGE_CONFIRMED" in flags else 1
    return (-c["score"], phase_rank, eq_after, gm_after, risk_cnt, basis_after, layer_after, op_after, -(c.get("yoy") or 0.0), c["symbol"])


def advance(prev: dict[str, Any] | None, day: str, cand: dict[str, dict[str, Any]], recent_changes: int, cfg: dict[str, Any]) -> dict[str, Any]:
    """One trading day of the pool. prev is the ledger entry of the previous trading day (None for the first seal: INITIAL seed)."""
    import rotation_t11b as rot
    rule, size = cfg["rotation"], cfg["size"]["top_n"] + cfg["size"]["buffer"]
    members = list(prev["order"]) if prev else []
    exited: dict[str, str] = {}
    entered: dict[str, str] = {}
    for sym in list(members):
        c = cand.get(sym)
        if c is None or not c["eligible"]:
            exited[sym] = (c or {}).get("exit_reason") or "UNAVAILABLE"
            members.remove(sym)
    pool = sorted((c for c in cand.values() if c["eligible"] and c["symbol"] not in members), key=lambda c: rank_key(c, cfg))
    ready = [c for c in pool if c["ready"]]
    waiting = {c["symbol"]: c["wait_reason"] for c in pool if not c["ready"]}
    streak: dict[str, int] = {}
    changes = 0
    if prev is None:
        for c in ready[:size]:
            members.append(c["symbol"])
            entered[c["symbol"]] = "INITIAL"
    else:
        budget = max(0, min(rule["max_changes_per_day"], rule["max_changes_per_week"] - recent_changes))
        for c in ready:
            if len(members) >= size or changes >= budget:
                break
            members.append(c["symbol"])
            entered[c["symbol"]] = "ENTER_VACANT"
            changes += 1
        weakest = min((cand[s]["score"] for s in members), default=None)
        if len(members) >= size and weakest is not None:
            for c in ready:
                if c["symbol"] in entered:
                    continue
                beats = c["score"] - weakest >= rule["min_delta"]
                streak[c["symbol"]] = (prev.get("streak", {}).get(c["symbol"], 0) + 1) if beats else 0
            for c in ready:
                if changes >= budget:
                    break
                if streak.get(c["symbol"], 0) < rule["confirm_days"]:
                    continue
                low = min(members, key=lambda s: (cand[s]["score"], s))
                if c["score"] - cand[low]["score"] < rule["min_delta"]:
                    continue
                members[members.index(low)] = c["symbol"]
                exited[low] = "OUTSCORED"
                entered[c["symbol"]] = "ENTER_OUTSCORED"
                changes += 1
    scores = {s: cand[s]["score"] for s in members}
    if prev is None:
        order = sorted(members, key=lambda s: rank_key(cand[s], cfg))
        moves = {s: "INITIAL" for s in order}
    else:
        before = [s for s in prev["order"] if s in members]
        got = rot.sticky_rank(before + [s for s in members if s not in before], scores, top_n=max(len(members), 1), buffer=0, min_delta=rule["min_delta"])
        order, moves = got["order"], got["reasons"]
    since = {s: (prev or {}).get("entered_on", {}).get(s, day) for s in order}
    since.update({s: day for s in entered})
    codes = {s: (prev or {}).get("entry_codes", {}).get(s, "INITIAL") for s in order}
    codes.update(entered)
    return {"day": day, "order": order, "scores": scores, "entered": entered, "exited": exited, "changes": changes if prev else 0, "streak": {k: v for k, v in streak.items() if v > 0}, "moves": {s: moves[s] for s in order},
            "entered_on": since, "waiting": dict(list(waiting.items())[:20]), "entry_codes": codes}


def member_rows(entry: dict[str, Any], cand: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for rank, sym in enumerate(entry["order"], 1):
        c = cand[sym]
        move = entry["moves"].get(sym)
        codes = [entry["entry_codes"][sym]] + ([move] if move not in (None, "INITIAL", "HELD_WITHIN_DELTA") else [])
        row: dict[str, Any] = {
            "symbol": sym, "cik": c["cik"], "name": c["name"], "market": c["market"], "rank": rank, "score": round(c["score"], 2), "basis": c["basis"],
            "reasons": codes + c["flags"] + ([f"PHASE_{c['phase']}"] if c.get("phase") else []), "why_zh": c["why_zh"], "entered_on": entry["entered_on"][sym],
            "layer": c["layer"], "layer_evidence": c.get("layer_evidence") or ("VERIFIED_BOTTLENECK_LAYER" if c.get("layer") else "SIC_PROXY_CANDIDATE"),
            "equity_capture": c.get("equity_capture", "NONE"), "industry": c["industry"], "sic": c["sic"], "sic_group": c["sic_group"], "phase": c.get("phase"),
        }
        if c.get("currency"):
            row["currency"] = c["currency"]
        if c.get("yoy") is not None:
            row["yoy"] = round(float(c["yoy"]), 4)
        if isinstance(c.get("serenity_audit"), dict):
            row["serenity_audit"] = c["serenity_audit"]
        rows.append(row)
    return rows


def _sec_core_reserve(entry: dict[str, Any], cand: dict[str, dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """US SEC-eligible backup symbols when global non-US seats in `members` leave fewer than min_us_sec_floor US SEC names for sec_core_b33."""
    floor = int((cfg.get("gates") or {}).get("min_us_sec_floor", 24))
    live = set(entry["order"])
    us_in_pool = sum(1 for s in entry["order"] if (cand.get(s) or {}).get("market") == "US" and (cand.get(s) or {}).get("cik") is not None)
    need = max(0, floor - us_in_pool)
    if need == 0:
        return []
    backups = sorted(
        (c for s, c in cand.items() if s not in live and c.get("market") == "US" and c.get("cik") is not None and c.get("eligible") and c.get("ready")),
        key=lambda c: rank_key(c, cfg),
    )[:need]
    return [
        {"symbol": c["symbol"], "cik": c["cik"], "name": c["name"], "market": "US", "sic": c.get("sic"), "industry": c.get("industry"), "layer": c.get("layer")}
        for c in backups
    ]


def _global_coverage(cand: dict[str, dict[str, Any]], members: list[dict[str, Any]], inp: Any = None) -> dict[str, Any]:
    ic = getattr(inp, "global_identity_counts", None)
    id_counts = ic if isinstance(ic, dict) else {}
    top20_rows = members[:20]
    markets_in_top20: dict[str, int] = {}
    for m in top20_rows:
        mkt = str(m.get("market") or "US")
        markets_in_top20[mkt] = markets_in_top20.get(mkt, 0) + 1
    us_eval = sum(1 for c in cand.values() if c.get("market") == "US")
    nonus_eval = sum(1 for c in cand.values() if c.get("market") != "US")
    us_elig = sum(1 for c in cand.values() if c.get("market") == "US" and c.get("eligible"))
    nonus_elig = sum(1 for c in cand.values() if c.get("market") != "US" and c.get("eligible"))
    return {
        "standard": "serenity-100x-v1",
        "global_identity_total": sum(id_counts.values()),
        "global_identity_markets": dict(sorted(id_counts.items())),
        "evaluated_us": us_eval,
        "evaluated_nonus": nonus_eval,
        "eligible_us": us_elig,
        "eligible_nonus": nonus_elig,
        "markets_in_top20": dict(sorted(markets_in_top20.items())),
    }


def pool_doc(entry: dict[str, Any], cand: dict[str, dict[str, Any]], ledger: dict[str, Any], cfg: dict[str, Any], day: str, *, inp: Any = None) -> dict[str, Any]:
    """active_pool.json: members[30], global_top20[20], global_coverage, waiting queues, sec_core_reserve, and evicted within evicted_keep_days."""
    keep = timedelta(days=cfg["rotation"]["evicted_keep_days"])
    live = set(entry["order"])
    evicted: dict[str, dict[str, Any]] = {}
    for d in sorted(ledger["days"]):
        if d > day:
            continue
        e = ledger["days"][d]
        for sym, why in e["exited"].items():
            evicted[sym] = {"symbol": sym, "name": e["names"].get(sym, ""), "evicted_on": d, "reason": why, "last_score": e["last_scores"].get(sym), "last_rank": e["last_ranks"].get(sym)}
    rows = [r for s, r in evicted.items() if s not in live and date.fromisoformat(day) - date.fromisoformat(r["evicted_on"]) <= keep]
    m_rows = member_rows(entry, cand)
    top_n = int(cfg["size"]["top_n"])
    waiting_global = [
        c["symbol"]
        for c in sorted(
            (c for s, c in cand.items() if c.get("market") != "US" and s not in live and (not c.get("ready") or c.get("exit_reason") in ("NO_PRICE_DATA", "YOY_NOT_CONFIRMED_2Q", "INSUFFICIENT_QUARTER_HISTORY"))),
            key=lambda c: (-c.get("score", 0.0), -(c.get("yoy") or 0.0), c["symbol"]),
        )[:40]
    ]
    reserve = _sec_core_reserve(entry, cand, cfg)
    return {
        "schema": SCHEMA, "asof": day, "top_n": top_n, "buffer": cfg["size"]["buffer"], "evicted_keep_days": cfg["rotation"]["evicted_keep_days"],
        "config_sha256": hashlib.sha256(CONFIG.read_bytes()).hexdigest(),
        "members": m_rows,
        "global_top20": m_rows[:top_n],
        "global_coverage": _global_coverage(cand, m_rows, inp),
        "sec_core_reserve": reserve,
        "waiting_tw": sorted(s for s, c in cand.items() if c["market"] == "TW" and not c["ready"] and s not in live),
        "waiting_global": waiting_global,
        "evicted": sorted(rows, key=lambda r: (r["evicted_on"], r["symbol"])),
    }


# ------------------------------------------------------------------------------------------------------------------ jobs
def _read_ledger(out: Path) -> dict[str, Any]:
    try:
        doc = json.loads((out / "data" / "cache" / LEDGER_FILE).read_text(encoding="utf-8"))
        if isinstance(doc, dict) and isinstance(doc.get("days"), dict):
            return doc
    except (OSError, ValueError):
        pass
    return {"schema": SCHEMA + "-ledger", "days": {}}


def _fallback_names(inp: Any) -> dict[str, str]:
    """Company names for static/evicted symbols absent from the day's evaluated candidates."""
    if not isinstance(getattr(inp, "root", None), Path):
        return {}
    out: dict[str, str] = {}
    if isinstance(getattr(inp, "records", None), dict):
        for r in inp.records.values():
            if r.get("t") and r.get("n"):
                out[str(r["t"]).upper()] = str(r["n"])
    for rel in ("config/serenity-ticker-map-v1.json", "config/company-zh-names-v1.json"):
        try:
            doc = json.loads((inp.root / rel).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for sec in ("cashtags", "names"):
            val = doc.get(sec)
            if isinstance(val, dict):
                for item in val.values():
                    if isinstance(item, dict) and item.get("symbol") and item.get("name"):
                        out.setdefault(str(item["symbol"]).upper(), str(item["name"]))
            elif isinstance(val, list):
                for item in val:
                    if isinstance(item, dict) and item.get("symbol") and item.get("name_zh"):
                        out[str(item["symbol"]).upper()] = str(item["name_zh"])
    return out


def _merge_day_candidates(us_map: dict[str, dict[str, Any]], global_map: dict[str, dict[str, Any]], tw_map: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Combine US, full global (Yahoo/T04a), and TW monthly-only candidates; keep qualified TW monthly rows when global Yahoo history is still incomplete."""
    merged = dict(us_map)
    for sym, row in tw_map.items():
        g = global_map.get(sym)
        if g is None or g.get("basis") == "NO_REVENUE_BASIS" or g.get("exit_reason") == "INSUFFICIENT_QUARTER_HISTORY":
            merged[sym] = row
    for sym, g in global_map.items():
        if sym in tw_map and (g.get("basis") == "NO_REVENUE_BASIS" or g.get("exit_reason") == "INSUFFICIENT_QUARTER_HISTORY"):
            continue
        merged[sym] = g
    return merged


def run_days(inp: Inputs, days: list[str], out: Path, *, write: bool = True) -> list[dict[str, Any]]:
    """Seal the given trading days in order into `out`. A day already in the ledger is returned as stored (idempotent); the pool file is written for the last day."""
    import global_universe as gu
    cfg = inp.cfg
    ledger = _read_ledger(out)
    todo = [d for d in days if d not in ledger["days"]]
    cands: dict[str, dict[str, dict[str, Any]]] = {}
    if todo:
        prev_members = (ledger["days"][max(ledger["days"])]["order"]) if ledger["days"] else []
        todo_dates = [date.fromisoformat(d) for d in todo]
        c_ids = candidate_ids(inp, prev_members, ref_day=max(todo_dates)) if "ref_day" in candidate_ids.__code__.co_varnames else candidate_ids(inp, prev_members)
        evaluated = evaluate_us(inp, c_ids, todo_dates)
        global_eval = gu.evaluate_global(inp, todo_dates, pinned_symbols=prev_members) if "pinned_symbols" in gu.evaluate_global.__code__.co_varnames else gu.evaluate_global(inp, todo_dates)
        fallback_names = _fallback_names(inp)
        for d, dt in zip(todo, todo_dates):
            tw = evaluate_tw(inp, dt) if "day" in evaluate_tw.__code__.co_varnames else evaluate_tw(inp)
            cands[d] = _merge_day_candidates(evaluated[dt], global_eval[dt], tw)
            before = sorted(x for x in ledger["days"] if x < d)
            prev = ledger["days"][before[-1]] if before else None
            recent = sum(ledger["days"][x]["changes"] for x in before[-4:])
            entry = advance(prev, d, cands[d], recent, cfg)
            if prev is None:   # cutover from the hand-listed 61: every old name outside the new pool is shown as moved out (POOL_CUTOVER) for the next 14 days
                entry["exited"] = {s: "POOL_CUTOVER" for s in sorted(inp.static_layers) if s not in entry["order"]}
            ranks = {s: i for i, s in enumerate(prev["order"], 1)} if prev else {}
            old_names = ledger["days"][before[-1]]["names"] if before else {}
            entry["names"] = {s: (cands[d][s]["name"] if s in cands[d] else (old_names.get(s) or fallback_names.get(s, ""))) for s in list(entry["order"]) + list(entry["exited"])}
            entry["last_scores"] = {s: (prev["scores"].get(s) if prev else None) for s in entry["exited"]}
            entry["last_ranks"] = {s: ranks.get(s) for s in entry["exited"]}
            ledger["days"][d] = entry
    keep_from = (date.fromisoformat(max(ledger["days"])) - timedelta(days=cfg["rotation"]["ledger_keep_days"])).isoformat() if ledger["days"] else ""
    ledger["days"] = {d: e for d, e in ledger["days"].items() if d >= keep_from}
    last = days[-1]
    if last not in cands:   # rerun of a stored day: the pool file is rebuilt from the ledger and a fresh evaluation of that day only for the member rows
        last_dt = date.fromisoformat(last)
        last_order = ledger["days"][last]["order"]
        c_ids = candidate_ids(inp, last_order, ref_day=last_dt) if "ref_day" in candidate_ids.__code__.co_varnames else candidate_ids(inp, last_order)
        us_last = evaluate_us(inp, c_ids, [last_dt])[last_dt]
        gl_last = gu.evaluate_global(inp, [last_dt], pinned_symbols=last_order)[last_dt] if "pinned_symbols" in gu.evaluate_global.__code__.co_varnames else gu.evaluate_global(inp, [last_dt])[last_dt]
        tw_last = evaluate_tw(inp, last_dt) if "day" in evaluate_tw.__code__.co_varnames else evaluate_tw(inp)
        cands[last] = _merge_day_candidates(us_last, gl_last, tw_last)
    doc = pool_doc(ledger["days"][last], cands[last], ledger, cfg, last, inp=inp)
    if write:
        atomic_write(out / "data" / "cache" / LEDGER_FILE, canon(ledger))
        atomic_write(out / "data" / "cache" / POOL_FILE, canon(doc))
    doc["_candidates"] = cands[last]
    doc["_ledger"] = ledger
    return [doc]


def refresh_numbers(inp: Inputs, day: str, out: Path) -> dict[str, Any]:
    """09:00Z and 17:00Z: re-score the sealed US & global members and rewrite their numbers; membership, order, ranks and entered_on never change."""
    import global_universe as gu
    path = out / "data" / "cache" / POOL_FILE
    doc = json.loads(path.read_text(encoding="utf-8"))
    dt = date.fromisoformat(day)
    member_syms = [str(r["symbol"]).upper() for r in doc["members"] if r.get("symbol")]
    us_cand = evaluate_us(inp, [f"{r['cik']:010d}" for r in doc["members"] if r.get("cik")], [dt])[dt]
    gl_cand = gu.evaluate_global(inp, [dt], pinned_symbols=member_syms)[dt] if "pinned_symbols" in gu.evaluate_global.__code__.co_varnames else gu.evaluate_global(inp, [dt])[dt]
    tw_cand = evaluate_tw(inp, dt) if "day" in evaluate_tw.__code__.co_varnames else evaluate_tw(inp)
    cand = _merge_day_candidates(us_cand, gl_cand, tw_cand)
    for row in doc["members"]:
        c = cand.get(row["symbol"])
        if c and c["eligible"]:
            row.update(score=round(c["score"], 2), basis=c["basis"], why_zh=c["why_zh"])
            if isinstance(c.get("serenity_audit"), dict):
                row["serenity_audit"] = c["serenity_audit"]
    if isinstance(doc.get("global_top20"), list):
        by_sym = {r["symbol"]: r for r in doc["members"]}
        doc["global_top20"] = [by_sym.get(r["symbol"], r) for r in doc["global_top20"]]
    doc["numbers_asof"] = day
    atomic_write(path, canon(doc))
    return doc


def global_top20_snapshot(inp: Inputs, day: str) -> dict[str, Any]:
    """On-demand stateless full-global 100x Serenity scan for `day`: returns ranked Global Top 20, coverage, rejection breakdown, and waiting queue without mutating ledger."""
    import global_universe as gu
    dt = date.fromisoformat(day)
    c_ids = candidate_ids(inp, [], ref_day=dt) if "ref_day" in candidate_ids.__code__.co_varnames else candidate_ids(inp, [])
    us = evaluate_us(inp, c_ids, [dt])[dt]
    gl = gu.evaluate_global(inp, [dt])[dt]
    tw = evaluate_tw(inp, dt)
    all_cands = _merge_day_candidates(us, gl, tw)
    eligible_ready = sorted((c for c in all_cands.values() if c["eligible"] and c["ready"]), key=lambda c: rank_key(c, inp.cfg))
    top_n = int(inp.cfg["size"]["top_n"])
    top20 = []
    for i, c in enumerate(eligible_ready[:top_n], 1):
        top20.append({
            "rank": i, "symbol": c["symbol"], "name": c["name"], "market": c["market"], "currency": c.get("currency", "USD"),
            "score": round(c["score"], 2), "basis": c["basis"], "yoy": None if c.get("yoy") is None else round(float(c["yoy"]), 4),
            "layer": c.get("layer"), "industry": c.get("industry"), "phase": c.get("phase"),
            "equity_capture": c.get("equity_capture", "NONE"), "flags": c.get("flags", []),
            "serenity_audit": c.get("serenity_audit"), "why_zh": c.get("why_zh", ""),
        })
    rej: dict[str, int] = {}
    for c in all_cands.values():
        if not c["eligible"] and c.get("exit_reason"):
            rej[c["exit_reason"]] = rej.get(c["exit_reason"], 0) + 1
    waiting_global = [
        {"symbol": c["symbol"], "market": c["market"], "wait_reason": c.get("wait_reason") or c.get("exit_reason")}
        for c in sorted(all_cands.values(), key=lambda x: (-x.get("score", 0.0), x["symbol"]))
        if c.get("market") != "US" and (not c.get("ready") or not c.get("eligible"))
    ][:40]
    return {
        "schema": "global-top20-serenity-v1",
        "asof": day,
        "global_top20": top20,
        "global_coverage": _global_coverage(all_cands, top20, inp),
        "rejected_summary": dict(sorted(rej.items(), key=lambda kv: (-kv[1], kv[0]))),
        "waiting_global": waiting_global,
    }


def seal_job(root: Path, now: datetime, out: Path | None = None) -> dict[str, Any] | None:
    """What a publication slot runs before the SEC refresh: the 01:00Z seal advances the pool by one trading day (the last bar date before today's UTC date, so a weekend or
    holiday repeats no day and a streak counts real trading days only); the 09:00Z and 17:00Z seals only refresh the numbers of the sealed members. None without price calendar."""
    root = Path(root)
    out = out or root
    tw = root / "data" / "cache" / "tw_monthly_feeds"
    inp = Inputs(root, tw if tw.is_dir() else None)
    prior = [d for d in inp.trading_days() if d < now.date().isoformat()]
    if not prior:
        return None
    day = prior[-1]
    if now.hour == 1 or not (out / "data" / "cache" / POOL_FILE).is_file():
        return run_days(inp, [day], out)[0]
    return refresh_numbers(inp, day, out)


def analyze(ledger: dict[str, Any], days: list[str]) -> dict[str, Any]:
    """Replay checks: changes per day (<= 2), A-B-A flips, week total (<= 6)."""
    per_day = {d: ledger["days"][d]["changes"] for d in days}
    flips = []
    for s in sorted(set().union(*(set(ledger["days"][d]["order"]) for d in days))):
        v = [s in ledger["days"][d]["order"] for d in days]
        idx = [i for i, x in enumerate(v) if x]
        if any(not v[i] for i in range(idx[0], idx[-1] + 1)):   # in, out, in again
            flips.append(s)
    return {"changes_per_day": per_day, "max_day": max(per_day.values()), "total": sum(per_day.values()), "aba_flips": sorted(flips)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("job", choices=("seal", "refresh", "replay", "global-top20"))
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--day")
    ap.add_argument("--days")
    ap.add_argument("--tw-dir", type=Path)
    ap.add_argument("--bars-overlay", type=Path, help="cold-start bars written by cold_start_probe (read after the universe_prices cache)")
    args = ap.parse_args(argv)
    out = args.out or args.root
    tw_dir = args.tw_dir or ((args.root / "data" / "cache" / "tw_monthly_feeds") if (args.root / "data" / "cache" / "tw_monthly_feeds").is_dir() else None)
    inp = Inputs(args.root, tw_dir, bars_overlay=args.bars_overlay)
    if args.job == "global-top20":
        day = args.day or (inp.trading_days()[-1] if inp.trading_days() else date.today().isoformat())
        snap = global_top20_snapshot(inp, day)
        print(json.dumps(snap, ensure_ascii=False, indent=2))
        return 0
    if args.job == "refresh":
        refresh_numbers(inp, args.day, out)
        return 0
    days = args.days.split(",") if args.days else [args.day]
    doc = run_days(inp, days, out)[0]
    print(json.dumps({"asof": doc["asof"], "members": len(doc["members"]), "global_top20": len(doc.get("global_top20", [])), "evicted": len(doc["evicted"])}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
