#!/usr/bin/env python3
"""v5.2 TWSE/TPEx full-market quarterly financial PIT collector (same-FY YTD de-cumulation + variable par)."""
from __future__ import annotations
import json, math, re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Mapping
import core_primitives as cp
TWSE_IS, TWSE_BS, TWSE_EPS = "https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci", "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_ci", "https://openapi.twse.com.tw/v1/opendata/t187ap14_L"
TPEX_IS, TPEX_BS = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap06_O_ci", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap07_O_ci"
PAR_RE, _ROC_YMD_RE, _Q_END = re.compile(r"^\s*新台幣\s*(\d+(?:\.\d+)?)\s*元\s*$"), re.compile(r"^\d{6,7}$"), {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}
def _num(val: Any) -> float | None:
    if isinstance(val, bool) or val is None: return None
    if isinstance(val, (int, float)): return float(val) if math.isfinite(val) else None
    if not (s := str(val).replace(",", "").strip()) or s in ("-", "--", "N/A", "n/a", "—", "–"): return None
    try: v = float(s); return v if math.isfinite(v) else None
    except ValueError: return None
def parse_par_value_twd(text: Any) -> float | None:
    """Parse variable TWD par value ('新台幣 10.0000元' or '1元'); return None if unknown/non-TWD."""
    if not isinstance(text, str) or not (m := PAR_RE.fullmatch(text)): return None
    try: v = float(m.group(1)); return v if math.isfinite(v) and v > 0 else None
    except ValueError: return None
def _roc_ymd(raw: Any) -> date | None:
    if not _ROC_YMD_RE.fullmatch(s := str(raw or "").strip()): return None
    try: return date(int(s[:-4]) + 1911, int(s[-4:-2]), int(s[-2:]))
    except ValueError: return None
def _filed_day(raw: Any, period_end: str, q: int, today: date) -> str:
    pe = date.fromisoformat(period_end); d = roc if (roc := _roc_ymd(raw)) is not None and roc > pe else (pe + timedelta(days=90 if q == 4 else 45))
    return max(pe, min(d, today)).isoformat()
def _parse_fy_q(r: Mapping[str, Any]) -> tuple[int, int] | None:
    try:
        y_raw, q_raw = int(str(r.get("年度") or r.get("Year") or "").strip()), int(str(r.get("季別") or r.get("Season") or "").strip())
        if q_raw not in _Q_END: return None
        return (fy, q_raw) if 1990 <= (fy := y_raw + 1911 if y_raw < 1900 else y_raw) <= 2100 else None
    except (ValueError, TypeError): return None
_pick = lambda r, *keys: next((v * 1000.0 for k in keys if (v := _num(r.get(k))) is not None), None)
def _rows_json(raw: bytes | str) -> list[dict[str, Any]]:
    try: return [r for r in doc if isinstance(r, dict)] if isinstance(doc := json.loads(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw), list) else []
    except (ValueError, UnicodeError): return []
def collect_tw_quarterly(fetch_fn: Callable[[str], bytes], *, prev_ytd: Mapping[str, Any] | None = None, tw_months: Mapping[str, Mapping[str, Any]] | None = None, today: date | None = None) -> tuple[dict[str, dict[str, list[dict[str, Any]]]], dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """Fetch TWSE/TPEx IS/BS/EPS feeds, apply same-FY YTD de-cumulation and par-value share math."""
    asof_d, obs_utc = today or datetime.now(timezone.utc).date(), cp.utc_iso()
    ytd_state: dict[str, dict[str, Any]] = {str(k): dict(v) for k, v in (prev_ytd or {}).items() if isinstance(v, dict)}
    merged: dict[tuple[str, int, int], dict[str, Any]] = {}; diag: dict[str, int] = {"issuers": 0, "quarters_emitted": 0, "missing_prior_ytd": 0, "ytd_rejected": 0, "errors": 0}
    for url, suf, kind in ((TWSE_IS, ".TW", "is"), (TWSE_BS, ".TW", "bs"), (TWSE_EPS, ".TW", "eps"), (TPEX_IS, ".TWO", "is"), (TPEX_BS, ".TWO", "bs")):
        try: rows = _rows_json(fetch_fn(url))
        except Exception: diag["errors"] += 1; continue
        for r in rows:
            code = str(r.get("公司代號") or r.get("SecuritiesCompanyCode") or "").strip().upper()
            if not (re.fullmatch(r"[A-Z0-9]{4,6}", code) and (fq := _parse_fy_q(r))): continue
            sym, (fy, q) = f"{code}{suf}", fq; cur = merged.setdefault((sym, fy, q), {"end": f"{fy:04d}-{_Q_END[q]}"}); cur["filed"] = max(cur.get("filed", ""), _filed_day(r.get("出表日期") or r.get("Date"), cur["end"], q, asof_d))
            if kind in ("is", "eps"):
                for fld, v in (("rev", _pick(r, "營業收入")), ("gp", _pick(r, "營業毛利（毛損）淨額", "營業毛利（毛損）")), ("oi", _pick(r, "營業利益（損失）", "營業利益")), ("ni", _pick(r, "本期淨利（淨損）", "淨利（淨損）歸屬於母公司業主", "稅後淨利"))):
                    if v is not None and (kind == "is" or fld not in cur): cur[fld] = v
                if kind == "eps" and (par_raw := str(r.get("普通股每股面額") or "").strip()):
                    cur["par_raw"] = par_raw
                    if (par := parse_par_value_twd(par_raw)) is not None: cur["par"] = par
            else:
                for fld, v in (("assets", _pick(r, "資產總計", "資產總額")), ("eq", _pick(r, "歸屬於母公司業主之權益合計", "權益總計", "權益總額")), ("cap", _pick(r, "股本"))):
                    if v is not None: cur[fld] = v
    for (sym, fy, q), rec in merged.items():
        if rec.get("rev") is not None: ytd_state[f"{sym}|{fy}|Q{q}"] = {k: rec[k] for k in ("rev", "gp", "oi", "ni", "end", "filed") if k in rec}
    series_by, pit_rows, syms_seen = {}, [], set()
    for sym, fy, q in sorted(merged):
        rec = merged[(sym, fy, q)]; syms_seen.add(sym); ser = series_by.setdefault(sym, {}); end, filed = rec["end"], rec["filed"]
        def _add(key: str, val: float | None, metric: str | None = None) -> None:
            if val is None or not math.isfinite(val): return
            ser.setdefault(key, []).append({"asOfDate": end, "currencyCode": "TWD", "reportedValue": {"raw": float(val)}})
            if metric: pit_rows.append({"symbol": sym, "metric": metric, "period_end": end, "filed_date": filed, "observed_at_utc": obs_utc, "value": float(val), "ccy": "TWD", "tier": 1, "source_id": "tw-mops-openapi"})
        for bkey, fld in (("quarterlyTotalAssets", "assets"), ("quarterlyStockholdersEquity", "eq")): _add(bkey, rec.get(fld), bkey)
        if (cap := rec.get("cap")) and cap > 0:
            _add("quarterlyOrdinarySharesNumber", cap / 10.0, "quarterlyOrdinarySharesNumber")
            if rec.get("par") or not rec.get("par_raw"): _add("quarterlyActualShares", cap / (rec.get("par") or 10.0), "quarterlyActualShares")
            if rec.get("par"): ser.setdefault("_tw_share_meta", []).append({"asOfDate": end, "par_value_twd": rec["par"], "raw_shares": cap / rec["par"], "econ_shares": cap / 10.0})
        if (crev := rec.get("rev")) is None: continue
        if q == 1: prev = {"rev": 0.0, "gp": 0.0, "oi": 0.0, "ni": 0.0}
        elif not isinstance(prev := ytd_state.get(f"{sym}|{fy}|Q{q - 1}"), dict) or prev.get("rev") is None:
            diag["missing_prior_ytd"] += 1; _add(f"ytdTotalRevenue_Q{q}", crev, f"ytdTotalRevenue_Q{q}"); ser.setdefault("_diag", []).append({"asOfDate": end, "code": "MISSING_PRIOR_YTD_OPERAND"}); continue
        q_rev = crev - float(prev["rev"]); m_sum = sum(float(ms[f"{fy:04d}-{3 * (q - 1) + k:02d}"]["revenue_twd"]) for k in (1, 2, 3)) if (tw_months and isinstance(ms := tw_months.get(sym), dict) and all(isinstance((ms.get(f"{fy:04d}-{3 * (q - 1) + k:02d}") or {}).get("revenue_twd"), (int, float)) for k in (1, 2, 3))) else None
        if q_rev <= 0 or (m_sum and m_sum > 0 and abs(q_rev / m_sum - 1.0) > 0.15):
            diag["ytd_rejected"] += 1; ser.setdefault("_diag", []).append({"asOfDate": end, "code": "YTD_NON_MONOTONE_OR_RESTATED"}); continue
        diag["quarters_emitted"] += 1; _add("quarterlyTotalRevenue", q_rev, "quarterlyTotalRevenue")
        for skey, fld in (("quarterlyGrossProfit", "gp"), ("quarterlyOperatingIncome", "oi"), ("quarterlyNetIncome", "ni")):
            if rec.get(fld) is not None and prev.get(fld) is not None: _add(skey, float(rec[fld]) - float(prev[fld]), skey)
        if q == 4 and crev > 0:
            _add("annualTotalRevenue", crev, "annualTotalRevenue")
            for akey, fld in (("annualGrossProfit", "gp"), ("annualOperatingIncome", "oi"), ("annualNetIncome", "ni")): _add(akey, rec.get(fld), akey)
    diag["issuers"] = len(syms_seen)
    return {s: {k: sorted(v, key=lambda r: r["asOfDate"]) for k, v in ser.items()} for s, ser in series_by.items()}, ytd_state, pit_rows, diag