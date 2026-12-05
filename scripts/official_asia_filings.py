#!/usr/bin/env python3
"""v5.2 optional official Asia statutory filings (KR OpenDART / JP EDINET v2; skipped cleanly when key absent)."""
from __future__ import annotations
import json, os, re, time, urllib.parse, urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
import core_primitives as cp
OPENDART_URL, EDINET_DOCS_URL, EDINET_DOC_FORMS = "https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json", "https://api.edinet-fsa.go.jp/api/v2/documents.json", frozenset(("120", "140", "160"))
_Q_END = {"11013": "03-31", "11012": "06-30", "11014": "09-30", "11011": "12-31"}
_ACCT = {"매출액": "Revenue", "수익(매출액)": "Revenue", "영업수익": "Revenue", "매출총이익": "GrossProfit", "영업이익": "OperatingIncome", "당기순이익": "NetIncome", "자본총계": "StockholdersEquity", "자산총계": "TotalAssets"}
def _http_bytes(url: str, headers: dict[str, str] | None = None) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "InvestorIntelligence/5.2", **(headers or {})}), timeout=30) as resp: return resp.read(8 * 1024 * 1024)
def _num(val: Any) -> float | None:
    try: v = float(str(val or "").replace(",", "").strip()); return v if abs(v) < 1e18 else None
    except ValueError: return None
def collect_kr_opendart(targets: Iterable[Mapping[str, Any]] | Mapping[str, str], *, fetch_fn: Callable[[str], bytes] | None = None, today: date | None = None, max_rps: float = 1.5, sleep_fn: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """Collect KR OpenDART CFS>OFS statutory statements when OPENDART_API_KEY is set; else SKIPPED_UNCONFIGURED."""
    if not (key := os.environ.get("OPENDART_API_KEY", "").strip()): return {"provider": "fss_dart", "status": "SKIPPED_UNCONFIGURED", "failed": 0, "symbols": {}, "pit_rows": []}
    rows_in = [{"symbol": k, "corp_code": v} for k, v in targets.items()] if isinstance(targets, Mapping) else [dict(r) for r in targets]
    asof, get, obs_utc, wait, by_sym, pit_rows, failed = (today or datetime.now(timezone.utc).date()), fetch_fn or _http_bytes, cp.utc_iso(), 1.0 / max(max_rps, 0.1), {}, [], 0
    for item in rows_in:
        sym, corp, yr = str(item.get("symbol") or "").upper(), str(item.get("corp_code") or "").strip(), int(item.get("bsns_year") or asof.year)
        if not (sym and corp): continue
        for rc, m_end in _Q_END.items():
            end = f"{yr:04d}-{m_end}"
            if end > asof.isoformat(): continue
            qstr = urllib.parse.urlencode({"crtfc_key": key, "corp_code": corp, "bsns_year": str(yr), "reprt_code": rc, "fs_div": "CFS"})
            try:
                sleep_fn(wait); doc = json.loads(get(f"{OPENDART_URL}?{qstr}").decode("utf-8"))
                if doc.get("status") == "013": sleep_fn(wait); doc = json.loads(get(f"{OPENDART_URL}?{qstr[:-3]}OFS").decode("utf-8"))
                if doc.get("status") != "000" or not isinstance(lst := doc.get("list"), list): continue
                for r in ([x for x in lst if x.get("fs_div") == "CFS"] or [x for x in lst if x.get("fs_div") == "OFS"] or lst):
                    if str(r.get("currency") or "KRW").upper() != "KRW" or not (acct := _ACCT.get(str(r.get("account_nm") or "").strip())): continue
                    fd = str(r.get("rcept_dt") or "").strip(); filed = f"{fd[:4]}-{fd[4:6]}-{fd[6:8]}" if len(fd) == 8 and fd.isdigit() else end
                    if filed < end or (val := _num(r.get("thstrm_amount"))) is None: continue
                    metric = f"{'annual' if rc == '11011' else 'quarterly'}{'TotalRevenue' if acct == 'Revenue' else acct}"
                    by_sym.setdefault(sym, {}).setdefault(metric, []).append({"asOfDate": end, "currencyCode": "KRW", "reportedValue": {"raw": val}})
                    pit_rows.append({"symbol": sym, "metric": metric, "period_end": end, "filed_date": filed, "observed_at_utc": obs_utc, "value": val, "ccy": "KRW", "tier": 1, "source_id": "kr-opendart"})
            except Exception: failed += 1
    return {"provider": "fss_dart", "status": "OK" if failed == 0 else "PARTIAL", "failed": failed, "symbols": by_sym, "pit_rows": pit_rows}
def collect_jp_edinet(targets: Iterable[str] | None = None, *, fetch_fn: Callable[[str, dict[str, str]], bytes] | None = None, today: date | None = None, max_rps: float = 1.5, sleep_fn: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """Collect JP EDINET v2 filings (Subscription-Key header only, exclude withdrawn) when EDINET_API_KEY is set."""
    if not (key := os.environ.get("EDINET_API_KEY", "").strip()): return {"provider": "fsa_edinet", "status": "SKIPPED_UNCONFIGURED", "failed": 0, "symbols": {}, "pit_rows": []}
    asof, want, hdrs, get, by_sym, pit_rows, failed, obs_utc = (today or datetime.now(timezone.utc).date()), ({str(s).upper() for s in targets} if targets else set()), {"Subscription-Key": key}, fetch_fn or _http_bytes, {}, [], 0, cp.utc_iso()
    try:
        sleep_fn(1.0 / max(max_rps, 0.1)); meta = json.loads(get(f"{EDINET_DOCS_URL}?date={asof.isoformat()}&type=2", hdrs).decode("utf-8"))
        for row in meta.get("results") or ():
            if not isinstance(row, dict) or str(row.get("withdrawalStatus") or "0") != "0" or str(row.get("docTypeCode") or "") not in EDINET_DOC_FORMS: continue
            if not re.fullmatch(r"\d{4,5}", sec_code := str(row.get("secCode") or "").strip()): continue
            sym = f"{sec_code[:4]}.T"
            if want and sym not in want: continue
            filed, end = str(row.get("submitDateTime") or "")[:10], str(row.get("periodEnd") or "").strip()
            if not (cp.canonical_day(filed) and cp.canonical_day(end) and filed >= end) or str(row.get("currency") or "JPY").upper() != "JPY": continue
            for skey, acct in (("revenue", "TotalRevenue"), ("gross_profit", "GrossProfit"), ("operating_income", "OperatingIncome"), ("net_income", "NetIncome")):
                if (val := _num(row.get(skey))) is None: continue
                metric = f"{'annual' if row.get('docTypeCode') == '120' else 'quarterly'}{acct}"
                by_sym.setdefault(sym, {}).setdefault(metric, []).append({"asOfDate": end, "currencyCode": "JPY", "reportedValue": {"raw": val}})
                pit_rows.append({"symbol": sym, "metric": metric, "period_end": end, "filed_date": filed, "observed_at_utc": obs_utc, "value": val, "ccy": "JPY", "tier": 1, "source_id": "jp-edinet"})
    except Exception: failed += 1
    return {"provider": "fsa_edinet", "status": "OK" if failed == 0 else "PARTIAL", "failed": failed, "symbols": by_sym, "pit_rows": pit_rows}
def collect_asia_filings(root: Path, now: datetime, *, kr_targets: Iterable[Mapping[str, Any]] | Mapping[str, str] = (), jp_targets: Iterable[str] | None = None, kr_fetch: Any = None, jp_fetch: Any = None) -> dict[str, Any]:
    """Run optional KR OpenDART and JP EDINET v2 collectors; return aggregated status and PIT rows."""
    day = now.date(); kr, jp = collect_kr_opendart(kr_targets, fetch_fn=kr_fetch, today=day), collect_jp_edinet(jp_targets, fetch_fn=jp_fetch, today=day); merged = {**kr["symbols"]}
    for sym, ser in jp["symbols"].items(): merged[sym] = {**merged.get(sym, {}), **ser}
    return {"collector": "asia_filings", "status": "OK" if kr["failed"] + jp["failed"] == 0 else "PARTIAL", "kr": kr["status"], "jp": jp["status"], "symbols": merged, "pit_rows": [*kr["pit_rows"], *jp["pit_rows"]], "failed": kr["failed"] + jp["failed"]}