#!/usr/bin/env python3
"""Data-driven industry rotation: SEC SIC codes, BLS PPI, SEC XBRL frames & TWSE/TPEx monthly revenue."""
from __future__ import annotations

import argparse, json, math, re, statistics, sys, time, urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

SCRIPT_DIR = Path(__file__).resolve().parent; ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path: sys.path.insert(0, str(SCRIPT_DIR))
import core_primitives as cp, thesis_phase  # noqa: E402

CONFIG_PATH, OUTPUT_PATH = ROOT / "config" / "industry-rotation-v1.json", ROOT / "data" / "cache" / "industry_rotation_latest.json"
MEMBER_CACHE_DIR, BLS_CACHE = ROOT / "data" / "cache" / "v21" / "sic_members", ROOT / "data" / "cache" / "v21" / "bls_ppi_series.json"
MEMBER_CACHE_DAYS, MAX_BLS_BYTES, RETRY_PAUSES = 30, 10_000_000, (3.0, 8.0, 15.0)
PHASE_ZH = {"INSUFFICIENT_EVIDENCE": "資料不足", "DISCOVERY": "初現（單一來源）", "EARLY_VALIDATION": "驗證中（雙來源確認）", "RELIEVING": "緩解中", "BROKEN": "已失效", "COMMERCIAL_VALIDATION": "商業驗證", "INSTITUTIONAL_VALIDATION": "法人進場", "CONSENSUS": "共識擁擠"}
ADMITTED_PHASES = ("EARLY_VALIDATION", "DISCOVERY")
FAMILY_ZH = {"bls_ppi": "BLS 生產者物價", "sec_xbrl_issuers": "SEC 申報剩餘履約義務", "sec_xbrl_revenue": "SEC 申報同業營收", "sec_xbrl_backlog": "SEC 申報剩餘履約義務", "sec_xbrl_inventory": "SEC 申報存貨", "taiwan_monthly_revenue": "臺灣上市櫃同業月營收", "taiwan_or_global_peers": "全球與臺灣同業營收"}
Fetch, Post = Callable[[str], bytes], Callable[[str, bytes], bytes]

class RotationError(RuntimeError): pass
utc_now = cp.utc_iso

def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    cfg = json.loads(path.read_text(encoding="utf-8")); ids = [r["industry_id"] for r in cfg.get("industries", [])]
    if cfg.get("schema_version") != 1 or not ids or len(ids) != len(set(ids)) or any(not all(re.fullmatch(r"\d{4}", s) for s in r["sic"]) or not all(re.fullmatch(r"PCU[0-9A-Z]{6,14}", p) for p in r["ppi"]) for r in cfg["industries"]):
        raise RotationError("ROTATION_CONFIG_INVALID")
    return cfg

def _stat_getter(allowed_prefixes: tuple[str, ...], url_err: str, size_err: str, *, json_post: bool = False):
    raw_get = cp.make_https_getter(timeout=60.0, max_bytes=MAX_BLS_BYTES, allow_redirects=False, use_certifi=True, err="ROTATION_REDIRECT_REJECTED", exc_cls=ValueError)
    def call(url: str, body: bytes | None = None) -> bytes:
        if not url.startswith(allowed_prefixes): raise ValueError(url_err)
        hdrs = {"User-Agent": "InvestorIntelligence-Research/1.0 (public statistics)", **({"Content-Type": "application/json"} if json_post else {})}
        try: return raw_get(url, extra_headers=hdrs, data=body)
        except ValueError as exc: raise ValueError(size_err if str(exc) == "PAYLOAD_TOO_LARGE" else str(exc)) from None
    return call

bls_post = lambda: (call := _stat_getter(("https://api.bls.gov/",), "ROTATION_BLS_URL_UNADMITTED", "ROTATION_BLS_TOO_LARGE", json_post=True)) and (lambda url, body: call(url, body))
twse_get = lambda: (call := _stat_getter(("https://openapi.twse.com.tw/", "https://www.tpex.org.tw/openapi/"), "ROTATION_TWSE_URL_UNADMITTED", "ROTATION_TWSE_TOO_LARGE")) and (lambda url: call(url))
_receipt = lambda source, url, raw, **extra: {"source": source, "url": url, "sha256": cp.sha256_hex(raw), "bytes": len(raw), "retrieved_at": utc_now(), **extra}

def twse_monthly_revenue(fetch: Fetch, config: Mapping[str, Any], receipts: list) -> dict[str, Any]:
    rows: list = []
    for url in config["sources"]["taiwan_monthly_revenue"]["endpoints"]:
        try: raw = fetch(url); batch = json.loads(raw); receipts.append(_receipt("taiwan_monthly_revenue", url, raw)); rows.extend(batch if isinstance(batch, list) else [])
        except Exception: continue
    if not rows: raise RotationError("ROTATION_TAIWAN_REVENUE_UNAVAILABLE")
    by_cat: dict[str, dict[str, float]] = {}; month = None
    for r in rows:
        try: now_v, prior_v, per = float(r["營業收入-當月營收"]), float(r["營業收入-去年當月營收"]), str(r["資料年月"])
        except (KeyError, TypeError, ValueError): continue
        if prior_v <= 0 or not re.fullmatch(r"\d{4,5}", per): continue
        month = max(month or date.min, date(int(per[:-2]) + 1911, int(per[-2:]), 1))
        b = by_cat.setdefault(str(r.get("產業別", "")), {"now": 0.0, "prior": 0.0, "count": 0}); b["now"] += now_v; b["prior"] += prior_v; b["count"] += 1
    return {"month": month, "categories": by_cat}

def bls_series(series_ids: Sequence[str], post: Post, config: Mapping[str, Any], *, start_year: int, end_year: int, receipts: list, cache: Path | None = None, today: date | None = None) -> dict[str, list[tuple[date, float]]]:
    try: res = _bls_live(series_ids, post, config, start_year=start_year, end_year=end_year, receipts=receipts)
    except Exception:
        if cache is None: raise
        try: st = json.loads(cache.read_text(encoding="utf-8")); ret = date.fromisoformat(st["retrieved_on"])
        except (OSError, ValueError, KeyError): raise RotationError("ROTATION_BLS_UNAVAILABLE_NO_CACHE") from None
        if (today or date.today()) - ret > timedelta(days=35): raise RotationError("ROTATION_BLS_UNAVAILABLE_CACHE_STALE") from None
        receipts.append({"source": "bls_ppi_cache", "url": str(config["sources"]["bls_ppi"]["endpoint"]), "retrieved_on": st["retrieved_on"], "retrieved_at": utc_now()})
        return {sid: [(date.fromisoformat(d), v) for d, v in r] for sid, r in st["series"].items()}
    if cache is not None and res:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"retrieved_on": (today or date.today()).isoformat(), "series": {sid: [[d.isoformat(), v] for d, v in r] for sid, r in res.items()}}), encoding="utf-8")
    return res

def _bls_live(series_ids: Sequence[str], post: Post, config: Mapping[str, Any], *, start_year: int, end_year: int, receipts: list) -> dict[str, list[tuple[date, float]]]:
    src = config["sources"]["bls_ppi"]; size = int(src["max_series_per_request"]); res, ids = {}, sorted(set(series_ids))
    for i in range(0, len(ids), size):
        chunk = ids[i:i + size]; raw = post(src["endpoint"], json.dumps({"seriesid": chunk, "startyear": str(start_year), "endyear": str(end_year)}).encode("utf-8")); payload = json.loads(raw)
        if payload.get("status") != "REQUEST_SUCCEEDED": raise RotationError("ROTATION_BLS_REQUEST_FAILED")
        receipts.append(_receipt("bls_ppi", src["endpoint"], raw, series=chunk))
        for s in payload.get("Results", {}).get("series", []):
            pts = []
            for r in s.get("data", []):
                if re.fullmatch(r"M(0[1-9]|1[0-2])", p := str(r.get("period", ""))):
                    try: pts.append((date(int(r["year"]), int(p[1:]), 1), float(r["value"])))
                    except (KeyError, ValueError): pass
            if pts: res[str(s.get("seriesID"))] = sorted(pts)
    return res

_month_end = lambda day: date(day.year + (day.month == 12), day.month % 12 + 1, 1) - timedelta(days=1)

def yoy_latest(points: Sequence[tuple[date, float]]) -> dict[str, Any] | None:
    if not points: return None
    by_m, (lat, val) = dict(points), max(points)
    return {"month": lat.strftime("%Y-%m"), "as_of": _month_end(lat).isoformat(), "latest": val, "prior": prior, "yoy_pct": round((val / prior - 1) * 100, 2)} if (prior := by_m.get(date(lat.year - 1, lat.month, 1))) else None

def sic_members(sic: str, fetch: Fetch, config: Mapping[str, Any], *, today: date, cache_dir: Path | None, receipts: list, sleep: Callable[[float], None] = time.sleep) -> list[dict[str, Any]]:
    path = cache_dir / f"SIC{sic}.json" if cache_dir else None
    if path and path.exists():
        try:
            c = json.loads(path.read_text(encoding="utf-8"))
            if date.fromisoformat(c["retrieved_on"]) >= today - timedelta(days=MEMBER_CACHE_DAYS): return c["members"]
        except (OSError, ValueError, KeyError): pass
    src, members = config["sources"]["sec_sic_members"], {}
    for page in range(int(src["max_pages"])):
        url = src["endpoint"].format(sic=sic, start=page * int(src["page_size"]))
        for att, pause in enumerate(RETRY_PAUSES):
            try: raw = fetch(url); break
            except Exception as err:
                if getattr(err, "code", None) != 503 or att == len(RETRY_PAUSES) - 1: raise
                sleep(pause)
        receipts.append(_receipt("sec_sic_members", url, raw, sic=sic)); entries = re.findall(r"(?s)<entry\b[^>]*>(.*?)</entry>", raw.decode("utf-8", "ignore"))
        for e in entries:
            if m := re.search(r"<cik>(\d+)</cik>", e): members[int(m.group(1))] = ""
        if len(entries) < int(src["page_size"]): break
    rows = [{"cik": c, "name": n} for c, n in sorted(members.items())]
    if path and rows: path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps({"sic": sic, "retrieved_on": today.isoformat(), "members": rows}, ensure_ascii=False), encoding="utf-8")
    return rows

def frame(concepts: Sequence[str], period: str, fetch: Fetch, config: Mapping[str, Any], receipts: list, cache: dict, unit: str = "USD") -> dict[int, dict[str, Any]]:
    merged: dict[int, dict[str, Any]] = {}
    for concept in concepts:
        if (k := (concept, period)) not in cache:
            url = config["sources"]["sec_xbrl_frames"]["endpoint" if unit == "USD" else "endpoint_shares"].format(concept=concept, period=period)
            try: raw = fetch(url)
            except Exception: cache[k] = {}; continue
            receipts.append(_receipt("sec_xbrl_frames", url, raw, concept=concept, period=period))
            cache[k] = {int(r["cik"]): {"val": float(r["val"]), "end": r.get("end"), "accn": r.get("accn"), "name": r.get("entityName", "")} for r in json.loads(raw).get("data", []) if "cik" in r and "val" in r}
        for cik, r in cache[k].items(): merged.setdefault(cik, {**r, "concept": concept})
    return merged

def latest_quarter(fetch: Fetch, config: Mapping[str, Any], today: date, receipts: list, cache: dict) -> tuple[int, int]:
    y, q = today.year, (today.month - 1) // 3 + 1
    for _ in range(6):
        q -= 1
        if q == 0: y, q = y - 1, 4
        if len(frame(config["concepts"]["revenue"], f"CY{y}Q{q}", fetch, config, receipts, cache)) >= int(config["thresholds"]["min_frame_rows"]): return y, q
    raise RotationError("ROTATION_NO_POPULATED_QUARTER")

def _matched_sum(members: Iterable[int], now: Mapping[int, Mapping[str, Any]], prior: Mapping[int, Mapping[str, Any]]):
    m = [c for c in members if c in now and c in prior and prior[c]["val"] > 0]; tn, tp = sum(now[c]["val"] for c in m), sum(prior[c]["val"] for c in m)
    return {"matched": len(m), "now": tn, "prior": tp, "yoy_pct": round((tn / tp - 1) * 100, 2) if tp > 0 else None, "ciks": m}

_fmt_pct = lambda v: "N/A" if v is None else f"{v:+.1f}%"
_money = lambda v: f"US${v / 1e9:,.2f}B" if v >= 1e8 else f"US${v / 1e6:,.1f}M"
_dir = lambda v, up, dn: None if v is None else ("UP" if v >= up else "DOWN" if v <= dn else "FLAT")
_capped = lambda v, cap, per: min(max(v or 0.0, 0.0), cap) * per

def assess_industry(industry: Mapping[str, Any], *, ppi: Mapping[str, list], members: Sequence[Mapping[str, Any]], frames: Mapping[str, Mapping[int, Mapping[str, Any]]], quarter: tuple[int, int], config: Mapping[str, Any], today: date, taiwan: Mapping[str, Any] | None = None) -> dict[str, Any]:
    lim, fml, src, (y, q) = config["thresholds"], config["strength_formula"], config["sources"], quarter; ciks, minimum = [int(m["cik"]) for m in members], int(lim["min_matched_issuers"])
    prows = [dict(series=s, **st) for s in industry["ppi"] if (st := yoy_latest(ppi.get(s, [])))]
    pyoy = round(sum(r["yoy_pct"] for r in prows) / len(prows), 2) if prows else None
    aggs = {k: _matched_sum(ciks, frames[f"{k}_now"], frames[f"{k}_prior"]) for k in ("revenue", "backlog", "inventory")}
    for a in aggs.values():
        if a["matched"] < minimum: a["yoy_pct"] = None
    ryoy, byoy, iyoy = aggs["revenue"]["yoy_pct"], aggs["backlog"]["yoy_pct"], aggs["inventory"]["yoy_pct"]
    q_end, furl, signals = _month_end(date(y, q * 3, 1)).isoformat(), src["sec_xbrl_frames"]["endpoint"], []
    if (pd := _dir(pyoy, lim["ppi_up_yoy_pct"], lim["ppi_down_yoy_pct"])) and prows: signals.append({"signal_id": f"{industry['industry_id']}:PRICE", "kind": "PRICE", "as_of": max(r["as_of"] for r in prows), "direction": pd, "value": pyoy, "evidence_family": "bls_ppi", "source_url": src["bls_ppi"]["series_page"].format(series=prows[0]["series"])})
    if bd := _dir(byoy, lim["backlog_up_yoy_pct"], lim["backlog_down_yoy_pct"]): signals.append({"signal_id": f"{industry['industry_id']}:BACKLOG", "kind": "BACKLOG", "as_of": q_end, "direction": bd, "value": byoy, "evidence_family": "sec_xbrl_issuers", "source_url": furl.format(concept=config["concepts"]["backlog"][0], period=f"CY{y}Q{q}I")})
    gap, tw = (round(iyoy - ryoy, 2) if iyoy is not None and ryoy is not None else None), {"categories": list(industry.get("tw_industry", [])), "count": 0, "yoy_pct": None, "month": None}
    if taiwan and taiwan.get("month") and tw["categories"]:
        bks = [taiwan["categories"][c] for c in tw["categories"] if c in taiwan["categories"]]
        twn, twp, tw["count"], tw["month"] = sum(b["now"] for b in bks), sum(b["prior"] for b in bks), sum(b["count"] for b in bks), taiwan["month"].strftime("%Y-%m")
        if tw["count"] >= minimum and twp > 0:
            tw["yoy_pct"] = round((twn / twp - 1) * 100, 2)
            signals.append({"signal_id": f"{industry['industry_id']}:TW_REVENUE", "kind": "SUPPLIER_REVENUE", "as_of": _month_end(taiwan["month"]).isoformat(), "direction": _dir(tw["yoy_pct"], lim["tw_revenue_up_yoy_pct"], lim["tw_revenue_down_yoy_pct"]), "value": tw["yoy_pct"], "evidence_family": "taiwan_monthly_revenue", "source_url": src["taiwan_monthly_revenue"]["endpoints"][0]})
    if gap is not None and gap >= lim["inventory_build_gap_pp"]: signals.append({"signal_id": f"{industry['industry_id']}:INVENTORY", "kind": "INVENTORY_BUILD", "as_of": q_end, "value": gap, "evidence_family": "sec_xbrl_inventory", "source_url": furl.format(concept=config["concepts"]["inventory"][0], period=f"CY{y}Q{q}I")})
    phase = thesis_phase.assess_phase(signals, today, scope="industry")
    pts = _capped(pyoy, fml["price_yoy_cap_pct"], fml["price_points_per_pct"]) + _capped(byoy, fml["backlog_yoy_cap_pct"], fml["backlog_points_per_pct"]) + _capped(ryoy, fml["revenue_yoy_cap_pct"], fml["revenue_points_per_pct"]) + _capped(tw["yoy_pct"], fml["tw_revenue_yoy_cap_pct"], fml["tw_revenue_points_per_pct"]) - min(max(gap or 0, 0), fml["inventory_gap_penalty_cap"])
    rev = aggs["revenue"]; top = sorted(rev["ciks"], key=lambda c: frames["revenue_now"][c]["val"], reverse=True)[:5]
    share, avail = (round(sum(frames["revenue_now"][c]["val"] for c in top) / rev["now"] * 100, 1) if rev["now"] > 0 and top else None), sum(v is not None for v in (pyoy, ryoy, byoy, iyoy, tw["yoy_pct"]))
    return {"industry_id": industry["industry_id"], "name_zh": industry["name_zh"], "name_en": industry["name_en"], "sic": list(industry["sic"]), "ppi_series": list(industry["ppi"]), "member_count": len(ciks), "quarter": f"{y} Q{q}", "quarter_end": q_end, "price": {"yoy_pct": pyoy, "series": prows}, **{k: {f: aggs[k][f] for f in ("matched", "now", "prior", "yoy_pct")} for k in ("revenue", "backlog", "inventory")}, "inventory_minus_revenue_pp": gap, "leaders": [{"cik": c, "name": frames["revenue_now"][c]["name"], "revenue": frames["revenue_now"][c]["val"]} for c in top], "top5_revenue_share_pct": share, "data_completeness_pct": avail * 20, "taiwan": tw, "signals": signals, "phase": phase, "strength": int(round(min(max(pts, 0), 100)))}

def _texts(row: Mapping[str, Any], config: Mapping[str, Any]) -> dict[str, Any]:
    pr, rev, bl, inv, ph, th = row["price"], row["revenue"], row["backlog"], row["inventory"], row["phase"], config["thresholds"]
    pt = f"BLS 生產者物價指數年增 {_fmt_pct(pr['yoy_pct'])}（{', '.join(r['series'] for r in pr['series'])}，{sorted({r['month'] for r in pr['series']})[-1]}）" if pr["yoy_pct"] is not None and pr.get("series") else (f"BLS 生產者物價指數年增 {_fmt_pct(pr['yoy_pct'])}" if pr["yoy_pct"] is not None else "BLS 生產者物價指數無可比較的年增資料")
    rt = f"{rev['matched']} 家申報成員季營收年增 {_fmt_pct(rev['yoy_pct'])}（{_money(rev['prior'])} → {_money(rev['now'])}，SEC XBRL {row['quarter']}）" if rev["yoy_pct"] is not None and rev["matched"] >= 2 else f"可比營收申報不足（{rev['matched']} 家）"
    bt = f"{bl['matched']} 家申報成員剩餘履約義務（RPO）年增 {_fmt_pct(bl['yoy_pct'])}（{_money(bl['prior'])} → {_money(bl['now'])}，{row['quarter']}）" if bl["yoy_pct"] is not None and bl["matched"] >= 2 else f"可比 RPO 申報不足（{bl['matched']} 家），積壓訂單未量化"
    tw = row.get("taiwan") or {}; twt = f"臺灣上市櫃同業（{'、'.join(tw['categories'])}）{tw['count']} 家 {tw['month']} 營收年增 {_fmt_pct(tw['yoy_pct'])}（證交所與櫃買中心 OpenAPI）" if tw.get("yoy_pct") is not None else ""
    gap = row["inventory_minus_revenue_pp"]; ivt = f"存貨年增 {_fmt_pct(inv['yoy_pct'])}，較營收成長{'高' if gap > 0 else '低'} {abs(gap):.1f} 個百分點" if gap is not None else "存貨與營收的可比資料不足"
    nr = ph.get("next_review_at") or "下一次 BLS 或 SEC 資料更新"
    tight = "、".join(dict.fromkeys(FAMILY_ZH.get(f, "官方申報資料") for f in ph["constraint_families"])) or "無"
    rel = "、".join(dict.fromkeys(FAMILY_ZH.get(f, "官方申報資料") for f in ph["relief_families"])) or "無"
    return {"current_state": f"{pt}；{rt}；{bt}" + (f"；{twt}" if twt else "") + "。", "outlook": f"資料階段：{PHASE_ZH.get(ph['phase'], ph['phase'])}（吃緊訊號來源：{tight}；緩解訊號來源：{rel}）。下次重新檢查：{nr}。此為官方資料的現況判讀，不是價格或營收預測。", "demand": [rt] + ([twt] if twt else []), "supply": ivt, "bottleneck": bt, "pricing": pt, "value_chain": f"SIC {'、'.join(row['sic'])} 的 EDGAR 申報成員 {row['member_count']} 家" + (f"；營收前五大合計占 {row['top5_revenue_share_pct']:.1f}%" if row["top5_revenue_share_pct"] is not None else ""), "leaders": [l["name"] for l in row["leaders"] if l["name"]] or ["成員營收資料不足"], "killers": [f"PPI 年增降至 {th['ppi_down_yoy_pct']:+.0f}% 以下", f"成員 RPO 年增降至 {th['backlog_down_yoy_pct']:+.0f}% 以下", f"存貨成長超過營收 {th['inventory_build_gap_pp']:.0f} 個百分點"], "next_review": nr, "risks": ([f"緩解訊號：{ivt}"] if gap is not None and gap > 0 else []) + ([f"價格轉弱：{pt}"] if (pr["yoy_pct"] or 0) < 0 else []) or ["目前沒有觸發的緩解訊號；翻轉條件見證偽條件"]}

def to_macro_card(row: Mapping[str, Any], rank: int | None, config: Mapping[str, Any]) -> dict[str, Any]:
    tx, rev, (y, q) = _texts(row, config), row["revenue"], row["quarter"].split(" Q")
    growth = {"rate_pct": rev["yoy_pct"], "units": "% YoY", "period": row["quarter"], "type": "actual", "publisher": config["sources"]["sec_xbrl_frames"]["publisher"], "date": row["quarter_end"], "source_id": "sec-xbrl-frames-revenue", "url": config["sources"]["sec_xbrl_frames"]["endpoint"].format(concept=config["concepts"]["revenue"][0], period=f"CY{y}Q{q}"), "raw_passage": f"Summed quarterly revenue of {rev['matched']} SIC {'/'.join(row['sic'])} issuers: {rev['prior']:.0f} -> {rev['now']:.0f} USD"} if rev["yoy_pct"] is not None and rev["matched"] >= config["thresholds"]["min_matched_issuers"] else None
    extra = {k: row[k] for k in ("emerging", "discovery_track", "z_score", "breadth", "top1_share", "evidence_families", "sic") if k in row and row.get("emerging")}
    return {"rank": rank, "industry_id": row["industry_id"], "industry_name": f"{row['name_zh']} ({row['name_en']})", "current_state": tx["current_state"], "outlook_12_36m": tx["outlook"], "growth": growth, "demand_drivers": tx["demand"], "supply_constraint_chokepoint": tx["bottleneck"], "pricing": tx["pricing"], "value_chain_position": tx["value_chain"], "beneficiaries_key_suppliers": tx["leaders"], "catalysts": {"m6": f"下次資料檢查 {tx['next_review']}（BLS PPI 每月、SEC 財報每季）", "y1": "每季 10-Q／10-K 的 XBRL 更新後自動重算", "y2": "無已公告的兩年期催化劑（不捏造）"}, "risks_lifecycle": "；".join(tx["risks"]), "opportunity_score": row["strength"], "data_strength": row["strength"], "confidence": {"data_completeness": row["data_completeness_pct"], "source_independence": 100 if len({s["evidence_family"] for s in row["signals"]}) >= 2 else 50, "verification_status": "OFFICIAL_DATA_COMPUTED"}, "phase": row["phase"]["phase"], **extra}

def to_deep_analysis(row: Mapping[str, Any], config: Mapping[str, Any]) -> dict[str, Any]:
    tx, (y, q), furl = _texts(row, config), row["quarter"].split(" Q"), config["sources"]["sec_xbrl_frames"]["endpoint"]
    refs = [{"source": f"BLS PPI {r['series']}", "url": config["sources"]["bls_ppi"]["series_page"].format(series=r["series"]), "period": r["month"], "passage": f"{r['prior']} -> {r['latest']} ({r['yoy_pct']:+.2f}% YoY)"} for r in row["price"]["series"]] + [{"source": f"SEC XBRL frames {config['concepts'][lbl][0]}", "url": furl.format(concept=config["concepts"][lbl][0], period=f"CY{y}Q{q}{'' if lbl == 'revenue' else 'I'}"), "period": row["quarter"], "passage": f"{row[lbl]['matched']} matched issuers"} for lbl in ("revenue", "backlog", "inventory")]
    return {"industry_id": row["industry_id"], "industry_name": f"{row['name_zh']} ({row['name_en']})", "demand": "；".join(tx["demand"]), "supply": tx["supply"], "bottleneck": tx["bottleneck"], "pricing": tx["pricing"], "capex": "本資料集未量測買方資本支出；不以推估代替", "competition": tx["value_chain"], "beneficiaries": tx["leaders"], "catalysts": {"m6": f"下次資料檢查 {tx['next_review']}", "y1": "每季財報 XBRL 更新後自動重算", "y2": "無已公告的兩年期催化劑（不捏造）"}, "risks": tx["risks"], "killers": tx["killers"], "source_references": refs}

def rank_companies(rows: Sequence[Mapping[str, Any]], frames: Mapping[str, Mapping[int, Mapping[str, Any]]], config: Mapping[str, Any], today: date, tickers: Mapping[int, str], quarter_end: str) -> list[dict[str, Any]]:
    rules, lim, furl, best = config["company_ranking"], config["thresholds"], config["sources"]["sec_xbrl_frames"]["endpoint"], {}
    for row in rows:
        if row["phase"]["phase"] not in ADMITTED_PHASES or row["strength"] < int(lim["min_admission_strength"]): continue
        ind_sigs = [s for s in row["signals"] if s["kind"] in ("PRICE", "SUPPLIER_REVENUE")]
        for cik in row.get("member_ciks", []):
            now, prior, ticker = frames["revenue_now"].get(cik), frames["revenue_prior"].get(cik), tickers.get(cik)
            if not now or not prior or prior["val"] <= 0 or not ticker or now["val"] < rules["min_quarter_revenue_usd"]: continue
            ryoy = round((now["val"] / prior["val"] - 1) * 100, 2)
            pair = lambda k: (a["val"], b["val"]) if (a := frames.get(f"{k}_now", {}).get(cik)) and (b := frames.get(f"{k}_prior", {}).get(cik)) and b["val"] else (None, None)
            rn, rp = pair("backlog"); rpo_y = round((rn / rp - 1) * 100, 2) if rn is not None and rp > 0 else None
            gn, gp = pair("gross_profit"); gm_c = round((gn / now["val"] - gp / prior["val"]) * 100, 2) if gn is not None else None
            on, op = pair("operating_income"); om_c = round((on / now["val"] - op / prior["val"]) * 100, 2) if on is not None else None
            sn, sp = pair("diluted_shares"); dil = round((sn / sp - 1) * 100, 2) if sn is not None and sp > 0 else None
            invn, invp = pair("inventory"); igap = round((invn / invp - 1) * 100 - ryoy, 2) if invn is not None and invp > 0 else None
            url = furl.format(concept=config["concepts"]["revenue"][0], period=f"CY{row['quarter'].replace(' Q', 'Q')}")
            sigs = [dict(s, signal_id=f"{ticker}:{s['signal_id']}") for s in ind_sigs]
            for cond, sid, kind, val, d, fam in ((rpo_y is not None, "RPO", "BACKLOG", rpo_y, _dir(rpo_y, lim["backlog_up_yoy_pct"], lim["backlog_down_yoy_pct"]), "sec_issuer"), (gm_c is not None, "MARGIN", "COMPANY_MARGIN", gm_c, _dir(gm_c, 1.0, -1.0), "sec_issuer"), (dil is not None and dil > 0, "DILUTION", "DILUTION", dil, None, "sec_issuer"), (igap is not None and igap >= lim["inventory_build_gap_pp"], "INVENTORY", "INVENTORY_BUILD", igap, None, "sec_issuer_inventory")):
                if cond: sigs.append({"signal_id": f"{ticker}:{sid}", "kind": kind, "as_of": quarter_end, "value": val, **({"direction": d} if d is not None else {}), "evidence_family": fam, "source_url": url})
            ph = thesis_phase.assess_phase(sigs, today, scope="company")
            pts = _capped(ryoy, rules["revenue_yoy_cap_pct"], rules["revenue_points_per_pct"]) + _capped(rpo_y, rules["backlog_yoy_cap_pct"], rules["backlog_points_per_pct"]) + _capped(gm_c, rules["margin_change_cap_pp"], rules["margin_points_per_pp"]) + _capped(om_c, rules["margin_change_cap_pp"], rules["margin_points_per_pp"]) - min(max(dil or 0, 0) * rules["dilution_penalty_per_pct"], rules["dilution_penalty_cap"]) - min(max(igap or 0, 0), rules["inventory_gap_penalty_cap"])
            rec = {"ticker": ticker, "cik": f"{cik:010d}", "name": now.get("name", ""), "industry_id": row["industry_id"], "industry_name": row["name_zh"], "industry_phase": row["phase"]["phase"], "quarter": row["quarter"], "revenue": now["val"], "revenue_yoy_pct": ryoy, "rpo_yoy_pct": rpo_y, "gross_margin_change_pp": gm_c, "operating_margin_change_pp": om_c, "dilution_yoy_pct": dil, "inventory_minus_revenue_pp": igap, "phase": ph["phase"], "phase_reasons": ph["reasons"], "next_review_at": ph["next_review_at"], "preference_rank": ph["preference_rank"], "strength": int(round(min(max(pts, 0), 100)))}
            if cik not in best or (-rec["strength"], rec["preference_rank"]) < (-best[cik]["strength"], best[cik]["preference_rank"]): best[cik] = rec
    ordered = sorted([r for r in best.values() if r["phase"] in rules["eligible_phases"] and r["strength"] >= rules["min_company_strength"]], key=lambda r: (r["phase"] not in rules["confirmed_phases"], -r["strength"], r["ticker"]))
    ranked, per_ind = [], {}
    for rec in ordered:
        if per_ind.get(rec["industry_id"], 0) < int(rules["max_per_industry"]):
            per_ind[rec["industry_id"]] = per_ind.get(rec["industry_id"], 0) + 1; rec["rank"] = len(ranked) + 1; ranked.append(rec)
            if len(ranked) == int(rules["size"]): break
    return ranked

def phase_knowledge_withheld(rows: Sequence[Mapping[str, Any]]) -> dict[str, int] | None:
    if not rows: return None
    per_subj, unknown = {}, False
    for row in rows:
        subj, wh = (row.get("industry_id") if isinstance(row, Mapping) else None), ((row.get("phase") or {}).get("withheld_signal_ids") if isinstance(row, Mapping) and isinstance(row.get("phase"), Mapping) else None)
        if not isinstance(subj, str) or not subj or subj != subj.strip() or not isinstance(wh, list) or any(not isinstance(x, str) or not x.strip() for x in wh): unknown = True; continue
        per_subj.setdefault(subj, set()).update(wh)
    aff, sigs = sum(bool(b) for b in per_subj.values()), sum(len(b) for b in per_subj.values())
    if aff > 9007199254740991 or sigs > 9007199254740991: return None
    return (None if unknown else {"affected_industries": 0, "signals": 0}) if sigs == 0 else {"affected_industries": aff, "signals": sigs}

def _winsorized_mean(vals: Sequence[float], frac: float = 0.20) -> float:
    s = sorted(vals); n = len(s); k = int(frac * n)
    if k > 0 and 2 * k < n: s = [s[k]] * k + s[k:n - k] + [s[n - 1 - k]] * k
    return sum(s) / n

def _fget(fmap: Mapping[Any, Any] | None, cik: int) -> Mapping[str, Any] | None:
    return (fmap.get(cik) or fmap.get(str(cik)) or fmap.get(f"{cik:010d}")) if isinstance(fmap, Mapping) else None

def _is_broken_issuer(cik: int, row: Mapping[str, Any], frames: Mapping[str, Any]) -> bool:
    if row.get("broken") is True or str(row.get("phase") or "").upper() == "BROKEN" or row.get("eligible") is False: return True
    sn, sp = _fget(frames.get("diluted_shares_now"), cik), _fget(frames.get("diluted_shares_prior"), cik)
    return bool(sn and sp and (sp.get("val") or 0) > 0 and sn["val"] / sp["val"] - 1.0 >= 0.20)

def _norm_sic_groups(sic_map: Mapping[Any, Any]) -> dict[str, list[int]]:
    by_sic: dict[str, set[int]] = {}
    for k, v in (sic_map or {}).items():
        if isinstance(v, (list, tuple, set, frozenset)):
            s4 = str(k).strip().zfill(4) if str(k).strip().isdigit() else ""
            if re.fullmatch(r"\d{4}", s4):
                for m in v: by_sic.setdefault(s4, set()).add(int(m["cik"] if isinstance(m, Mapping) else m))
        else:
            raw_s = v.get("sic") if isinstance(v, Mapping) else v
            s4 = str(raw_s or "").strip().zfill(4) if str(raw_s or "").strip().isdigit() else ""
            if re.fullmatch(r"\d{4}", s4): by_sic.setdefault(s4, set()).add(int(k))
    return {s: sorted(ciks) for s, ciks in by_sic.items()}

def _norm_peers(global_peers: Any, min_rev: float) -> dict[str, list[Mapping[str, Any]]]:
    out: dict[str, list[Mapping[str, Any]]] = {}
    items = [(str(s).strip().zfill(4), p) for s, ps in global_peers.items() for p in (ps or ())] if isinstance(global_peers, Mapping) else [(str(p.get("sic") or p.get("s") or "").strip().zfill(4), p) for p in (global_peers or ()) if isinstance(p, Mapping)]
    for s4, p in items:
        if not re.fullmatch(r"\d{4}", s4): continue
        pm = p if isinstance(p, Mapping) else {"symbol": str(p)}
        if pm.get("broken") is True or str(pm.get("phase") or "").upper() == "BROKEN": continue
        if (qr := cp.finite_float(pm.get("q_rev_usd"))) is not None and qr < min_rev: continue
        out.setdefault(s4, []).append(pm)
    return out

def _cluster_ppi_yoy(sic: str, frames: Mapping[str, Any], cfg: Mapping[str, Any]) -> float | None:
    pmap = frames.get("bls_ppi") or frames.get("ppi") or cfg.get("bls_ppi") or {}
    val = pmap.get(sic) if isinstance(pmap, Mapping) else None
    if isinstance(val, (int, float)) and not isinstance(val, bool): return round(float(val), 2)
    if isinstance(val, Mapping): return cp.finite_float(val.get("yoy_pct"))
    if isinstance(val, (list, tuple)) and val and (st := yoy_latest(val)): return st["yoy_pct"]
    return None

def discover_emerging_clusters(frames: Mapping[str, Any], sic_map: Mapping[Any, Any], global_peers: Any = None, prior_state: Any = None, config: Mapping[str, Any] | None = None, today: date | None = None) -> list[dict[str, Any]]:
    """Frontier C: non-static, non-financial SIC bottleneck cluster discovery with James-Stein shrinkage, MAD Z-score and 2Q persistence."""
    cfg = config or load_config()
    em = cfg.get("emerging_discovery") or {"min_member_qrev_usd": 25_000_000, "min_issuers": 8, "oligopoly_min_sec": 6, "oligopoly_min_median_qrev_usd": 150_000_000, "oligopoly_min_global": 8, "min_breadth": 0.625, "max_top1_share": 0.50, "kappa_0": 10, "min_z": 2.2, "max_clusters": 5}
    rev_now, rev_pri = frames.get("revenue_now") or {}, frames.get("revenue_prior") or {}
    if not rev_now or not rev_pri or not sic_map: return []
    q1_now, q1_pri = next(((frames.get(a) or {}, frames.get(b) or {}) for a, b in (("revenue_prev_now", "revenue_prev_prior"), ("revenue_q1_now", "revenue_q1_prior"), ("revenue_q_minus_1_now", "revenue_q_minus_1_prior")) if frames.get(a) and frames.get(b)), (None, None))
    if q1_now is None and isinstance(frames.get("q1"), Mapping): q1_now, q1_pri = frames["q1"].get("revenue_now") or {}, frames["q1"].get("revenue_prior") or {}
    if not q1_now or not q1_pri: return []
    min_rev, kappa0, min_z, grace_z = float(em["min_member_qrev_usd"]), float(em["kappa_0"]), float(em["min_z"]), float(em.get("grace_z", 1.6))
    static_sics = {str(s).zfill(4) for ind in (cfg.get("industries") or ()) for s in (ind.get("sic") or ())}
    by_sic, peers_map = _norm_sic_groups(sic_map), _norm_peers(global_peers, min_rev)
    q_by_sic, q1_by_sic, all_q, all_q1 = {}, {}, [], []
    for sic, ciks in by_sic.items():
        if 6000 <= int(sic) <= 6799 or 9900 <= int(sic) <= 9999: continue
        qm, q1m = [], []
        for cik in ciks:
            rn, rp = _fget(rev_now, cik), _fget(rev_pri, cik)
            if rn and rp and (rv := cp.finite_float(rn.get("val"))) is not None and rv >= min_rev and (pv := cp.pos_float(rp.get("val"))) is not None and not _is_broken_issuer(cik, rn, frames):
                y = rv / pv - 1.0; q1n, q1p = _fget(q1_now, cik), _fget(q1_pri, cik)
                yp = (q1n["val"] / q1p["val"] - 1.0) if (q1n and q1p and cp.finite_float(q1n.get("val")) is not None and q1n["val"] >= min_rev and cp.pos_float(q1p.get("val")) is not None and not _is_broken_issuer(cik, q1n, frames)) else None
                qm.append({"cik": cik, "name": str(rn.get("name") or ""), "rev_now": rv, "rev_pri": pv, "rev_delta": rv - pv, "yoy": y, "yoy_prev": yp}); all_q.append(y)
            q1n, q1p = _fget(q1_now, cik), _fget(q1_pri, cik)
            if q1n and q1p and (rv1 := cp.finite_float(q1n.get("val"))) is not None and rv1 >= min_rev and (pv1 := cp.pos_float(q1p.get("val"))) is not None and not _is_broken_issuer(cik, q1n, frames):
                y1 = rv1 / pv1 - 1.0; q1m.append(y1); all_q1.append(y1)
        if qm: q_by_sic[sic] = qm
        if q1m: q1_by_sic[sic] = q1m
    if not all_q or not all_q1: return []
    mu0_q, mu0_q1 = statistics.median(all_q), statistics.median(all_q1)
    sig_q = max(1.4826 * statistics.median(abs(y - mu0_q) for y in all_q), 0.05)
    sig_q1 = max(1.4826 * statistics.median(abs(y - mu0_q1) for y in all_q1), 0.05)
    prior_map = {str(k): v for k, v in prior_state.items()} if isinstance(prior_state, Mapping) else ({str(k): {} for k in prior_state} if isinstance(prior_state, (list, tuple, set, frozenset)) else {})
    ends = [str(r.get("end")) for r in rev_now.values() if isinstance(r, Mapping) and cp.parse_iso_day(r.get("end"))]
    q_end_d = date.fromisoformat(max(ends)) if ends else _month_end(today or date.today())
    q_end, q_lbl = q_end_d.isoformat(), f"{q_end_d.year} Q{(q_end_d.month - 1) // 3 + 1}"
    lim, fml, src, out = cfg["thresholds"], cfg["strength_formula"], cfg["sources"], []
    furl = src["sec_xbrl_frames"]["endpoint"]
    for sic, members in sorted(q_by_sic.items()):
        if sic in static_sics: continue
        n_sec, peers = len(members), peers_map.get(sic, [])
        broad_ok = n_sec >= int(em["min_issuers"])
        oligo_ok = int(em["oligopoly_min_sec"]) <= n_sec < int(em["min_issuers"]) and statistics.median(m["rev_now"] for m in members) >= float(em["oligopoly_min_median_qrev_usd"]) and n_sec + len(peers) >= int(em["oligopoly_min_global"])
        if not (broad_ok or oligo_ok): continue
        track = "SEC_BROAD" if broad_ok else "OLIGOPOLY_GLOBAL"
        breadth = sum(1 for m in members if m["yoy"] > 0 and m["yoy_prev"] is not None and m["yoy"] > m["yoy_prev"]) / n_sec
        if breadth < float(em["min_breadth"]): continue
        pos_d = [max(0.0, m["rev_delta"]) for m in members]; sum_pos = sum(pos_d)
        if sum_pos <= 0: continue
        eta_top1 = max(pos_d) / sum_pos
        if eta_top1 > float(em["max_top1_share"]): continue
        q1m = q1_by_sic.get(sic, [])
        if len(q1m) < min(n_sec, int(em["oligopoly_min_sec"])): continue
        w_q = _winsorized_mean([m["yoy"] for m in members], 0.20)
        mu_q = (n_sec / (n_sec + kappa0)) * w_q + (kappa0 / (n_sec + kappa0)) * mu0_q
        z_q = (mu_q - mu0_q) / (sig_q / math.sqrt(n_sec))
        w_q1 = _winsorized_mean(q1m, 0.20)
        mu_q1 = (len(q1m) / (len(q1m) + kappa0)) * w_q1 + (kappa0 / (len(q1m) + kappa0)) * mu0_q1
        z_q1 = (mu_q1 - mu0_q1) / (sig_q1 / math.sqrt(len(q1m)))
        cid = f"emerging_sic_{sic}"
        p_ent = prior_map.get(cid) if cid in prior_map else prior_map.get(sic)
        p_grace = int(p_ent.get("grace_quarters", 0)) if isinstance(p_ent, Mapping) else 0
        if z_q >= min_z and z_q1 >= min_z: grace_used = 0
        elif p_ent is not None and ((p_grace < 1 and z_q >= grace_z and z_q1 >= grace_z) or (z_q >= min_z and z_q1 >= grace_z)):
            grace_used = 1 if z_q < min_z else 0
        else: continue
        ciks = [m["cik"] for m in members]; families = ["sec_xbrl_revenue"]
        bl_agg = _matched_sum(ciks, frames.get("backlog_now") or {}, frames.get("backlog_prior") or {})
        bl_hits = sum(1 for c in ciks if (bn := _fget(frames.get("backlog_now"), c)) and (bp := _fget(frames.get("backlog_prior"), c)) and bp.get("val", 0) > 0 and bn["val"] / bp["val"] - 1.0 >= 0.15)
        if bl_hits >= 3 and bl_agg["matched"] >= int(lim["min_matched_issuers"]): families.append("sec_xbrl_backlog")
        pyoy = _cluster_ppi_yoy(sic, frames, cfg)
        if pyoy is not None and pyoy >= float(lim["ppi_up_yoy_pct"]): families.append("bls_ppi")
        peer_yoys = [y for p in peers if (y := cp.finite_float(p.get("revenue_yoy") if p.get("revenue_yoy") is not None else (p["yoy_pct"] / 100.0 if p.get("yoy_pct") is not None else None))) is not None]
        peer_hits = sum(1 for y in peer_yoys if y >= 0.20)
        if peer_hits >= 3: families.append("taiwan_or_global_peers")
        inv_agg = _matched_sum(ciks, frames.get("inventory_now") or {}, frames.get("inventory_prior") or {})
        inv_gaps = [((inv_n["val"] / inv_p["val"] - 1.0) - m["yoy"]) * 100.0 for m in members if (inv_n := _fget(frames.get("inventory_now"), m["cik"])) and (inv_p := _fget(frames.get("inventory_prior"), m["cik"])) and inv_p.get("val", 0) > 0]
        med_gap = round(statistics.median(inv_gaps), 2) if inv_gaps else None
        indep_roots = {"sec_xbrl" if f.startswith("sec_xbrl") else f for f in families}
        phase = "EARLY_VALIDATION" if (len(indep_roots) >= 2 and (med_gap is None or med_gap < 10.0)) else "DISCOVERY"
        rn_sum, rp_sum = sum(m["rev_now"] for m in members), sum(m["rev_pri"] for m in members)
        ryoy_pct = round((rn_sum / rp_sum - 1.0) * 100, 2) if rp_sum > 0 else round(w_q * 100, 2)
        bl_yoy = bl_agg["yoy_pct"] if bl_agg["matched"] >= int(lim["min_matched_issuers"]) else None
        peer_yoy_pct = round(statistics.median(peer_yoys) * 100, 2) if len(peer_yoys) >= 3 else None
        pts = _capped(pyoy, fml["price_yoy_cap_pct"], fml["price_points_per_pct"]) + _capped(bl_yoy, fml["backlog_yoy_cap_pct"], fml["backlog_points_per_pct"]) + _capped(ryoy_pct, fml["revenue_yoy_cap_pct"], fml["revenue_points_per_pct"]) + _capped(peer_yoy_pct, fml["tw_revenue_yoy_cap_pct"], fml["tw_revenue_points_per_pct"]) - min(max(med_gap or 0, 0), fml["inventory_gap_penalty_cap"])
        top5 = sorted(members, key=lambda m: m["rev_now"], reverse=True)[:5]
        share = round(sum(m["rev_now"] for m in top5) / rn_sum * 100, 1) if rn_sum > 0 else None
        sigs = [{"signal_id": f"{cid}:REVENUE", "kind": "SUPPLIER_REVENUE", "as_of": q_end, "direction": "UP", "value": ryoy_pct, "evidence_family": "sec_xbrl_revenue", "source_url": furl.format(concept=cfg["concepts"]["revenue"][0], period=f"CY{q_lbl.replace(' Q', 'Q')}")}]
        if pyoy is not None and pyoy >= float(lim["ppi_up_yoy_pct"]): sigs.append({"signal_id": f"{cid}:PRICE", "kind": "PRICE", "as_of": q_end, "direction": "UP", "value": pyoy, "evidence_family": "bls_ppi", "source_url": src["bls_ppi"]["endpoint"]})
        if bl_hits >= 3 and bl_yoy is not None: sigs.append({"signal_id": f"{cid}:BACKLOG", "kind": "BACKLOG", "as_of": q_end, "direction": "UP", "value": bl_yoy, "evidence_family": "sec_xbrl_revenue", "source_url": furl.format(concept=cfg["concepts"]["backlog"][0], period=f"CY{q_lbl.replace(' Q', 'Q')}I")})
        if peer_hits >= 3 and peer_yoy_pct is not None: sigs.append({"signal_id": f"{cid}:GLOBAL_PEERS", "kind": "SUPPLIER_REVENUE", "as_of": q_end, "direction": "UP", "value": peer_yoy_pct, "evidence_family": "taiwan_or_global_peers", "source_url": src["taiwan_monthly_revenue"]["endpoints"][0]})
        out.append({"industry_id": cid, "name_zh": f"新興瓶頸群聚（SIC {sic}）", "name_en": f"Emerging Bottleneck Cluster (SIC {sic})", "sic": [sic], "ppi_series": [], "member_count": n_sec, "member_ciks": ciks, "quarter": q_lbl, "quarter_end": q_end,
                    "price": {"yoy_pct": pyoy, "series": []}, "revenue": {"matched": n_sec, "now": rn_sum, "prior": rp_sum, "yoy_pct": ryoy_pct}, "backlog": {**{k: bl_agg[k] for k in ("matched", "now", "prior")}, "yoy_pct": bl_yoy}, "inventory": {**{k: inv_agg[k] for k in ("matched", "now", "prior")}, "yoy_pct": inv_agg["yoy_pct"]},
                    "inventory_minus_revenue_pp": med_gap, "leaders": [{"cik": m["cik"], "name": m["name"], "revenue": m["rev_now"]} for m in top5], "top5_revenue_share_pct": share,
                    "data_completeness_pct": sum(v is not None for v in (pyoy, ryoy_pct, bl_yoy, inv_agg["yoy_pct"], peer_yoy_pct)) * 20, "taiwan": {"categories": [], "count": len(peers), "yoy_pct": peer_yoy_pct, "month": None},
                    "signals": sigs, "phase": {"phase": phase, "preference_rank": 2 if phase == "EARLY_VALIDATION" else 4, "constraint_families": sorted(families), "relief_families": [], "next_review_at": (q_end_d + timedelta(days=135)).isoformat(), "withheld_signal_ids": []},
                    "strength": int(round(min(max(pts, 0), 100))), "emerging": True, "discovery_track": track, "z_score": round(z_q, 4), "z_score_prev": round(z_q1, 4), "winsorized_yoy_pct": round(w_q * 100, 2), "shrunk_yoy_pct": round(mu_q * 100, 2), "breadth": round(breadth, 4), "top1_share": round(eta_top1, 4), "evidence_families": sorted(families), "global_peer_count": len(peers), "grace_quarters": grace_used})
    out.sort(key=lambda r: (r["phase"]["phase"] != "EARLY_VALIDATION", -r["z_score"], -r["strength"], r["sic"][0]))
    return out[:int(em["max_clusters"])]


def _load_runtime_global_peers(root: Path, as_of: date) -> dict[str, list[dict[str, Any]]]:
    """Load non-US peers grouped by 4-digit SIC from active_pool + global_pit.sqlite without failing the run."""
    out: dict[str, list[dict[str, Any]]] = {}
    pool = cp.safe_read_json(Path(root) / "data" / "cache" / "active_pool.json") or {}
    if not isinstance(pool, Mapping): return out
    rows = [m for k in ("members", "global_top20") for m in (pool.get(k) or ()) if isinstance(m, Mapping) and m.get("symbol")]
    seen: dict[str, dict[str, Any]] = {}
    for m in rows:
        sym = str(m["symbol"]).upper()
        if "." not in sym: continue
        raw_s = str(m.get("sic") or "").strip().zfill(4)
        if not re.fullmatch(r"\d{4}", raw_s): continue
        seen[sym] = {"symbol": sym, "sic": raw_s, "phase": m.get("phase"), "broken": str(m.get("phase") or "").upper() == "BROKEN",
                     "revenue_yoy": cp.finite_float(m.get("yoy")), "q_rev_usd": cp.finite_float(m.get("q_rev_usd"))}
    if seen:
        import global_pit_store as gps
        conn = gps.open_runtime_store(Path(root))
        if conn is not None:
            try:
                asof = as_of.isoformat()
                for sym, ser in gps.pit_series(conn, asof, list(seen)).items():
                    feat = gps._feature(ser)
                    if seen[sym]["revenue_yoy"] is None and feat.get("revenue_yoy") is not None: seen[sym]["revenue_yoy"] = feat["revenue_yoy"]
                    if seen[sym]["q_rev_usd"] is None and (ttm := cp.pos_float(feat.get("revenue_ttm"))) is not None:
                        fx, _ = gps.spot_fx_usd(conn, feat.get("currency"), asof)
                        if fx is not None: seen[sym]["q_rev_usd"] = (ttm / 4.0) * fx
            except Exception: pass
            finally: gps.close_safely(conn)
    for rec in seen.values(): out.setdefault(rec["sic"], []).append(rec)
    return out


def _load_prior_emerging_state(path: Path) -> dict[str, dict[str, Any]]:
    doc = cp.safe_read_json(path) or {}
    rows = doc.get("emerging_clusters") if isinstance(doc, Mapping) else ()
    return {str(r["industry_id"]): {"grace_quarters": int(r.get("grace_quarters") or 0), "z_score": cp.finite_float(r.get("z_score"))}
            for r in (rows or ()) if isinstance(r, Mapping) and r.get("industry_id")}


def build_rotation(config: Mapping[str, Any], *, fetch_sec: Fetch, post_bls: Post, today: date, member_cache: Path | None = MEMBER_CACHE_DIR, fetch_twse: Fetch | None = None, tickers: Mapping[int, str] | None = None, bls_cache: Path | None = BLS_CACHE, sic_map: Mapping[Any, Any] | None = None, global_peers: Any = None, prior_state: Any = None) -> dict[str, Any]:
    receipts, cache, taiwan = [], {}, None
    if fetch_twse is not None:
        try: taiwan = twse_monthly_revenue(fetch_twse, config, receipts)
        except Exception: taiwan = None
    em_sic_ppi = (config.get("emerging_discovery") or {}).get("sic_ppi_map") or {}
    extra_ppi = [s for v in em_sic_ppi.values() for s in (v if isinstance(v, (list, tuple)) else [v]) if isinstance(s, str)]
    all_ppi = list(dict.fromkeys([*(s for ind in config["industries"] for s in ind["ppi"]), *extra_ppi]))
    ppi = bls_series(all_ppi, post_bls, config, start_year=today.year - 2, end_year=today.year, receipts=receipts, cache=bls_cache, today=today)
    y, q = latest_quarter(fetch_sec, config, today, receipts, cache); concepts = config["concepts"]
    py, pq_n = (y - 1, 4) if q == 1 else (y, q - 1)
    frames = {f"{k}_{tag}": frame(concepts[k], f"CY{yr}Q{q}{'I' if k in ('backlog', 'inventory') else ''}", fetch_sec, config, receipts, cache, unit="shares" if k == "diluted_shares" else "USD") for k in (("revenue", "backlog", "inventory") + (("gross_profit", "operating_income", "diluted_shares") if "company_ranking" in config else ())) for tag, yr in (("now", y), ("prior", y - 1))}
    frames["revenue_prev_now"] = frame(concepts["revenue"], f"CY{py}Q{pq_n}", fetch_sec, config, receipts, cache)
    frames["revenue_prev_prior"] = frame(concepts["revenue"], f"CY{py - 1}Q{pq_n}", fetch_sec, config, receipts, cache)
    bls_by_sic: dict[str, float] = {}
    for sic_k, sids in em_sic_ppi.items():
        ys = [st["yoy_pct"] for sid in (sids if isinstance(sids, (list, tuple)) else [sids]) if (st := yoy_latest(ppi.get(sid, [])))]
        if ys: bls_by_sic[str(sic_k).zfill(4)] = round(sum(ys) / len(ys), 2)
    frames["bls_ppi"] = bls_by_sic
    rows, unavail_sic = [], []
    for ind in config["industries"]:
        members: dict[int, dict] = {}
        for sic in ind["sic"]:
            try: members.update({int(m["cik"]): m for m in sic_members(sic, fetch_sec, config, today=today, cache_dir=member_cache, receipts=receipts)})
            except Exception: unavail_sic.append(sic)
        row = assess_industry(ind, ppi=ppi, members=list(members.values()), frames=frames, quarter=(y, q), config=config, today=today, taiwan=taiwan); row["member_ciks"] = sorted(members); rows.append(row)
    eff_sic = sic_map
    if eff_sic is None:
        u_doc = cp.safe_read_json(ROOT / "data" / "cache" / "sec_universe" / "latest.json") or {}
        recs = (u_doc.get("payload") or u_doc).get("records") if isinstance(u_doc, dict) else {}
        eff_sic = {int(k): str(r["s"]) for k, r in (recs.items() if isinstance(recs, dict) else ()) if isinstance(r, dict) and r.get("s")}
    emerging = discover_emerging_clusters(frames, eff_sic or {}, global_peers=global_peers, prior_state=prior_state, config=config, today=today)
    rows.extend(emerging)
    rows.sort(key=lambda r: (r["phase"]["preference_rank"], -r["strength"], r["industry_id"]))
    admitted = sorted([r for r in rows if r["phase"]["phase"] in ADMITTED_PHASES and r["revenue"]["yoy_pct"] is not None and r["strength"] >= int(config["thresholds"]["min_admission_strength"])], key=lambda r: (-r["strength"], r["phase"]["preference_rank"], r["industry_id"]))
    cards, deep = [{**to_macro_card(r, rk, config), "rotation_rank": rk} for rk, r in enumerate(admitted, 1)], {r["industry_id"]: to_deep_analysis(r, config) for r in admitted}
    companies = rank_companies(rows, frames, config, today, tickers, _month_end(date(y, q * 3, 1)).isoformat()) if "company_ranking" in config and tickers is not None else []
    for r in rows: r.pop("member_ciks", None)
    kw = phase_knowledge_withheld(rows)
    return {"schema_version": 1, "policy_id": config["policy_id"], "generated_at": utc_now(), "as_of": today.isoformat(), "company_ranking": companies, "quarter": f"{y} Q{q}", "status": "COMPUTED", "publication_eligible": False, "method": "BLS PPI + SEC XBRL frames by SIC membership + TWSE/TPEx monthly revenue -> thesis_phase(industry) -> data strength", "industries": rows, "emerging_clusters": emerging, "macro_candidates": cards, "deep_analyses": deep, "receipts": receipts, "unavailable_sic": sorted(set(unavail_sic)), **({"phase_knowledge_withheld": kw} if kw is not None else {})}

atomic_write = lambda path, value: cp.atomic_write_bytes(path, json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8"), fsync_dir=False)

def load_rotation(path: Path = OUTPUT_PATH, *, max_age_days: int | None = None, today: date | None = None) -> dict[str, Any] | None:
    try: doc = json.loads(path.read_text(encoding="utf-8")); as_of = date.fromisoformat(doc["as_of"])
    except (OSError, ValueError, KeyError, TypeError): return None
    limit = max_age_days if max_age_days is not None else int(load_config()["thresholds"]["rotation_max_age_days"])
    return None if doc.get("schema_version") != 1 or (today or date.today()) - as_of > timedelta(days=limit) else doc

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__); ap.add_argument("--refresh", action="store_true"); ap.add_argument("--if-older-than-hours", type=float); ap.add_argument("--output", type=Path, default=OUTPUT_PATH)
    args = ap.parse_args()
    if not args.refresh: ap.error("--refresh is required; no implicit network requests")
    cfg = load_config()
    if args.if_older_than_hours is not None and args.output.exists() and (age := (datetime.now().timestamp() - args.output.stat().st_mtime) / 3600) < args.if_older_than_hours:
        print(json.dumps({"status": "SKIPPED_FRESH", "age_hours": round(age, 1)})); return 0
    from sec_contact_headers import sec_identity_headers
    try:
        import company_deep_report; ua = sec_identity_headers()["User-Agent"]; tickers: dict[int, str] = {}
        def fetch(url: str) -> bytes:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json"}), timeout=30) as resp: return resp.read()
        for t, cik in company_deep_report.ticker_ciks(fetch, today=date.today()).items():
            if re.fullmatch(r"[A-Z]{1,5}", t) and ((cur := tickers.get(int(cik))) is None or (len(t), t) < (len(cur), cur)): tickers[int(cik)] = t
        doc = build_rotation(cfg, fetch_sec=fetch, post_bls=bls_post(), today=date.today(), fetch_twse=twse_get(), tickers=tickers,
                             global_peers=_load_runtime_global_peers(ROOT, date.today()), prior_state=_load_prior_emerging_state(args.output))
    except Exception as err: print(json.dumps({"status": "FAILED", "error": type(err).__name__})); return 1
    atomic_write(args.output, doc); print(json.dumps({"status": "OK", "quarter": doc["quarter"], "admitted": len(doc["macro_candidates"]), "top": [{"industry_id": r["industry_id"], "phase": r["phase"]["phase"], "strength": r["strength"]} for r in doc["industries"][:8]]}, ensure_ascii=False)); return 0

if __name__ == "__main__": raise SystemExit(main())
