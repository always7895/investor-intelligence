#!/usr/bin/env python3
"""v3.4.7 T10: Leopold 13F history over all periods, QoQ new/add/trim/exit, calls/puts, 45-day lag, fixed panel & 13D/G reconciliation."""
from __future__ import annotations

import argparse, hashlib, json, math, re, sys, time, urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core_primitives as cp  # noqa: E402
from leopold_positions import (  # noqa: E402
    CIK, FORM_34, FORM_34_LIMIT, Fetch, MAX_SEC_BYTES, OWNERSHIP_FORMS, ROOT, SUBMISSIONS,
    _amendment_kind, _iso_date, _load_json, _local, _number, _owned_by_fund, _parse_event_text,
    _report_periods, _validated_recent, counts_as_shares, cover_totals, currency, form_34_event_shares,
    load_cusip_map, load_regime_events, match_ticker, parse_info_table, parse_ownership_document,
    reconcile, resolve_ticker, stale_quarter, ticker_index, valid_cusip, worst_reconciliation,
)

OUTPUT, PANEL = ROOT / "data" / "cache" / "leopold_13f_t10_latest.json", ROOT / "config" / "leopold-13f-panel-v1.json"
FUND_NAME, QOQ_MIN_CHANGE, THIRTEEN_F_DEADLINE_DAYS, OWNERSHIP_TOLERANCE, _ACTIONS = "situational awareness lp", 0.01, 45, 0.10, ("NEW", "ADD", "TRIM", "EXIT", "UNCHANGED")

def sec_fetcher(extra_ciks: tuple[str, ...] = (), pace: float = 0.15) -> Fetch:
    from sec_contact_headers import sec_identity_headers
    headers, prefixes = sec_identity_headers(), tuple(f"/Archives/edgar/data/{int(cik)}/" for cik in (CIK, *extra_ciks))
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl): raise ValueError("LEOPOLD_SEC_REDIRECT_REFUSED")
    opener = urllib.request.build_opener(NoRedirect)
    def fetch(url: str) -> bytes:
        p = urlparse(url)
        ok = (p.hostname == "data.sec.gov" and p.path.startswith("/submissions/")) or (p.hostname == "www.sec.gov" and p.path.startswith(prefixes))
        if p.scheme != "https" or not ok or p.username or p.password or p.port not in (None, 443) or p.query or p.fragment: raise ValueError("LEOPOLD_SEC_URL_REFUSED")
        time.sleep(pace)
        with opener.open(urllib.request.Request(url, headers=headers), timeout=60) as r: raw = r.read(MAX_SEC_BYTES + 1)
        if len(raw) > MAX_SEC_BYTES: raise ValueError("LEOPOLD_SEC_PAYLOAD_LIMIT")
        return raw
    return fetch

def folder_url(accession: str, cik: str = CIK) -> str:
    if not isinstance(accession, str) or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession): raise ValueError("LEOPOLD_ACCESSION_INVALID")
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"

def filing_table(fetch: Fetch, accession: str, cik: str = CIK) -> tuple[str, list[dict[str, Any]]]:
    folder, matches = folder_url(accession, cik), []
    for item in json.loads(fetch(folder + "index.json").decode("utf-8"))["directory"]["item"]:
        if isinstance(nm := item.get("name"), str) and re.fullmatch(r"[A-Za-z0-9._-]+\.xml", nm, re.I) and "primary_doc" not in nm.lower():
            raw = fetch(url := folder + nm)
            if _local(ET.fromstring(raw).tag) == "informationTable": matches.append((url, parse_info_table(raw)))
    if len(matches) != 1: raise ValueError("LEOPOLD_INFO_TABLE_MISSING_OR_AMBIGUOUS")
    return matches[0]

def _cover_root(fetch: Fetch, accession: str, cik: str = CIK) -> ET.Element | None:
    try: return ET.fromstring(fetch(folder_url(accession, cik) + "primary_doc.xml"))
    except (ET.ParseError, OSError, KeyError, ValueError): return None

amendment_type = lambda fetch, accession: _amendment_kind(_cover_root(fetch, accession))

def period_table(fetch: Fetch, members: list[tuple[str, str, str, str]], recon: list[dict[str, Any]] | None = None, *, acceptance_times: dict[str, str] | None = None, cik: str = CIK) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], tuple[str, str]]:
    if not members or len({m[2] for m in members}) != 1: raise ValueError("LEOPOLD_MIXED_OR_EMPTY_PERIOD")
    times, adays = {}, {}
    for acc, raw_t in (acceptance_times or {}).items():
        if raw_t:
            dt = datetime.fromisoformat(raw_t.replace("Z", "+00:00"))
            if dt.tzinfo is None: raise ValueError("LEOPOLD_ACCEPTANCE_TIME_UNVERIFIED")
            times[acc] = dt.astimezone(timezone.utc)
    for acc, filed, _, form in members:
        if form == "13F-HR/A": adays.setdefault(filed, []).append(acc)
    if any(len(accs) > 1 and (any(a not in times for a in accs) or len({times[a] for a in accs}) != len(accs)) for accs in adays.values()):
        raise ValueError("LEOPOLD_AMENDMENT_ORDER_UNKNOWN")
    ordered = sorted(members, key=lambda it: (it[1], times.get(it[0], datetime.min.replace(tzinfo=timezone.utc)), it[3] == "13F-HR/A", it[0]))
    url, rows, amendments, have_base = "", [], [], False
    for acc, filed, period, form in ordered:
        t_url, table = filing_table(fetch, acc, cik); root = _cover_root(fetch, acc, cik)
        if root is not None:
            cp_raw = next(((n.text or "").strip() for n in root.iter() if _local(n.tag) in ("reportCalendarOrQuarter", "periodOfReport")), None)
            if cp_raw is not None and _iso_date(cp_raw) != period: raise ValueError("LEOPOLD_COVER_PERIOD_MISMATCH")
        own = reconcile(table, cover_totals(root)) if recon is not None else None
        if form == "13F-HR/A":
            kind = _amendment_kind(root); amendments.append({"accession": acc, "filed": filed, "period": period, "type": kind})
            if kind not in ("NEW HOLDINGS", "RESTATEMENT"): raise ValueError("LEOPOLD_AMENDMENT_TYPE_UNKNOWN")
            if kind == "NEW HOLDINGS":
                if not have_base: raise ValueError("LEOPOLD_AMENDMENT_BASE_MISSING")
                rows.extend(table); url = t_url
                if own is not None: recon.append(own)
                continue
        elif form != "13F-HR" or have_base: raise ValueError("LEOPOLD_DUPLICATE_OR_INVALID_BASE")
        rows, have_base, url = table, True, t_url
        if own is not None: recon[:] = [own]
    return url, rows, amendments, (ordered[-1][0], ordered[-1][1])

def parse_event_document(raw: bytes) -> dict[str, Any]:
    res: dict[str, Any] = {"subject": None, "cusip": None, "event_date": None, "shares": None, "percent_of_class": None, "reporting_owner_verified": False}
    try: root = ET.fromstring(raw)
    except ET.ParseError: return _parse_event_text(raw.decode("utf-8", errors="replace"), res)
    persons, hciks = [], set()
    for n in root.iter():
        nm, tx = _local(n.tag), (n.text or "").strip()
        if nm == "filerCredentials": hciks |= {(ch.text or "").strip().lstrip("0") for ch in n if _local(ch.tag) == "cik"}
        elif nm in ("issuerName", "nameOfIssuer") and tx and not res["subject"]: res["subject"] = tx
        elif nm in ("issuerCusipNumber", "issuerCusip", "cusip") and tx and not res["cusip"]: res["cusip"] = tx
        elif nm in ("dateOfEvent", "eventDateRequiresFilingThisStatement") and tx and not res["event_date"]: res["event_date"] = _iso_date(tx)
        elif nm in ("reportingPersonInfo", "coverPageHeaderReportingPersonDetails"): persons.append({_local(ch.tag): (ch.text or "").strip() for ch in n.iter()})
    own = [p for p in persons if p.get("reportingPersonCIK", "").lstrip("0") == CIK.lstrip("0") or (CIK.lstrip("0") in hciks and " ".join(p.get("reportingPersonName", "").lower().split()) == FUND_NAME)]
    if len(own) == 1:
        res["shares"] = _number(own[0].get("aggregateAmountOwned") or own[0].get("reportingPersonBeneficiallyOwnedAggregateNumberOfShares"))
        res["percent_of_class"] = _number(own[0].get("percentOfClass") or own[0].get("classPercent")); res["reporting_owner_verified"] = True
    return _parse_event_text(raw.decode("utf-8", errors="replace"), res) if not persons and not res["cusip"] else res

def _fetch_event_doc(fetch: Fetch, acc: str, doc_name: Any) -> tuple[dict[str, Any] | None, str | None]:
    for nm in dict.fromkeys(["primary_doc.xml"] + ([str(doc_name).rsplit("/", 1)[-1]] if doc_name else [])):
        try: u = folder_url(acc) + nm; return parse_event_document(fetch(u)), u
        except (OSError, KeyError, ValueError): continue
    return None, None

def form_34_events(fetch: Fetch, recent: dict[str, list[Any]], newest_period: str, index: dict[str, str], issues: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    cands = sorted(((str(recent["filingDate"][i]), recent["accessionNumber"][i], i) for i, f in enumerate(recent["form"]) if f in FORM_34 and str(recent["filingDate"][i]) > newest_period), reverse=True)
    if len(cands) > FORM_34_LIMIT and issues is not None: issues.append({"status": "FORM4_WINDOW_TRUNCATED", "reason_zh": "公開持股異動超過單次讀取上限，不能宣稱完整更新。"})
    symbols, events = set(index.values()), []
    for filed, acc, i in cands[:FORM_34_LIMIT]:
        doc = (recent.get("primaryDocument") or [None] * (i + 1))[i]
        if not doc:
            if issues is not None: issues.append({"form": recent["form"][i], "filed": filed, "status": "DOCUMENT_UNAVAILABLE", "reason_zh": "公開持股異動缺原始文件；不能視為沒有異動。"})
            continue
        url = folder_url(acc) + str(doc).rsplit("/", 1)[-1]
        try: parsed = parse_ownership_document(fetch(url))
        except (ET.ParseError, OSError, KeyError, ValueError, TypeError):
            if issues is not None: issues.append({"form": recent["form"][i], "filed": filed, "status": "DOCUMENT_UNAVAILABLE", "reason_zh": "公開持股異動原文無法讀取或解析；保留未驗證。"})
            continue
        if not _owned_by_fund(parsed["owners"]): continue
        sh, ed = form_34_event_shares(parsed["transactions"])
        events.append({"form": recent["form"][i], "accession": acc, "filed": filed, "event_date": ed, "subject": parsed["issuer"] or None, "cusip": None, "ticker": parsed["symbol"] if parsed["symbol"] in symbols else None, "shares": sh, "percent_of_class": None, "source_url": url, "reporting_owner_verified": True})
    return events

def ownership_events(fetch: Fetch, recent: dict[str, list[Any]], newest_period: str, index: dict[str, str], cusip_map: dict[str, dict[str, Any]], issues: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    events = []
    for i, form in enumerate(recent["form"]):
        if form not in OWNERSHIP_FORMS or str(recent["filingDate"][i]) <= newest_period: continue
        acc, filed, doc = recent["accessionNumber"][i], recent["filingDate"][i], (recent.get("primaryDocument") or [None] * (i + 1))[i]
        parsed, src = _fetch_event_doc(fetch, acc, doc)
        parsed = parsed or {"subject": None, "cusip": None, "event_date": None, "shares": None, "percent_of_class": None}
        if src is None and issues is not None: issues.append({"form": form, "filed": filed, "status": "DOCUMENT_UNAVAILABLE", "reason_zh": "公開 13D／G 原文無法取得；不能宣稱完整更新。"})
        if not parsed.get("reporting_owner_verified"):
            parsed["shares"] = parsed["percent_of_class"] = None
            if src is not None and issues is not None: issues.append({"form": form, "filed": filed, "status": "OWNER_IDENTITY_UNVERIFIED", "reason_zh": "未能從原文確認基金申報人身分，不採用其他申報人的持股數。"})
        entry = cusip_map.get(parsed["cusip"] or "")
        ticker = entry.get("ticker") if entry else (match_ticker(parsed["subject"], index) if parsed["subject"] else None)
        events.append({"form": form, "accession": acc, "filed": filed, "event_date": parsed["event_date"], "subject": parsed["subject"], "cusip": parsed["cusip"], "ticker": ticker, "shares": parsed["shares"], "percent_of_class": parsed["percent_of_class"], "source_url": src, "reporting_owner_verified": parsed.get("reporting_owner_verified", False)})
    return sorted(events + form_34_events(fetch, recent, newest_period, index, issues), key=lambda e: (e["filed"], e["accession"]), reverse=True)

def aggregate_positions(rows: list[dict[str, Any]], index: dict[str, str], cusip_map: dict[str, dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, float]]:
    positions, book = {}, {"long_usd": sum(r["value_usd"] for r in rows if not r["put_call"]), "put_notional_usd": 0.0, "call_notional_usd": 0.0}
    for r in rows:
        ticker, match = resolve_ticker(r["issuer"], r["cusip"], index, cusip_map); key = ticker or f"CUSIP:{r['cusip']}"
        it = positions.setdefault(key, {"ticker": ticker, "issuer": r["issuer"], "cusip": r["cusip"], "match": match, "cusips": [], "long_value_usd": 0.0, "long_shares": 0.0, "call_shares": 0.0, "principal_usd": 0.0, "options": [], "put_notional_usd": 0.0, "call_notional_usd": 0.0})
        if r["cusip"] not in it["cusips"]: it["cusips"].append(r["cusip"])
        if r["put_call"]:
            it["options"].append({"type": r["put_call"], "value_usd": r["value_usd"], "shares": r["shares"]})
            side = "put_notional_usd" if r["put_call"] == "PUT" else "call_notional_usd"; it[side] += r["value_usd"]; book[side] += r["value_usd"]
            if r["put_call"] == "CALL" and r.get("prn_type", "SH") != "PRN": it["call_shares"] += r["shares"]
        else:
            it["long_value_usd"] += r["value_usd"]
            if counts_as_shares(r): it["long_shares"] += r["shares"]
            else: it["principal_usd"] += r["value_usd"]
    return positions, book

def qoq_action(before: float | None, after: float) -> str:
    if not before: return "NEW" if after > 0 else "UNCHANGED"
    if after <= 0: return "EXIT"
    chg = after / before - 1
    return "ADD" if chg > QOQ_MIN_CHANGE else "TRIM" if chg < -QOQ_MIN_CHANGE else "UNCHANGED"

def qoq_transitions(prior: dict[str, dict[str, Any]], current: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    exp = lambda it: (it["long_shares"] + it["call_shares"]) if it else 0.0
    rows = []
    for key in sorted(set(prior) | set(current)):
        b, a = prior.get(key), current.get(key); bsh, ash, side = exp(b) or None, exp(a), a or b
        rows.append({"key": key, "ticker": side["ticker"], "issuer": side["issuer"], "action": qoq_action(bsh, ash), "shares_before": bsh, "shares_after": ash, "shares_change_pct": None if not bsh else round(ash / bsh - 1, 4), "value_after_usd": a["long_value_usd"] if a else 0.0, "value_before_usd": b["long_value_usd"] if b else 0.0, "put_before_usd": b["put_notional_usd"] if b else 0.0, "put_after_usd": a["put_notional_usd"] if a else 0.0, "call_before_usd": b["call_notional_usd"] if b else 0.0, "call_after_usd": a["call_notional_usd"] if a else 0.0})
    return rows

def filing_lag(period: str, filed: str) -> dict[str, Any]:
    end = date.fromisoformat(period); ddl = end + timedelta(days=THIRTEEN_F_DEADLINE_DAYS)
    while ddl.weekday() >= 5: ddl += timedelta(days=1)
    return {"days": (date.fromisoformat(filed) - end).days, "deadline": ddl.isoformat(), "late_days": max(0, (date.fromisoformat(filed) - ddl).days), "usable_from": filed}

def _merge_archives(fetch: Fetch, recent: dict[str, list[Any]], files: Any, *, cik_prefix: str | None = None) -> None:
    if not isinstance(files, list) or len(files) > 8: raise ValueError("LEOPOLD_HISTORY_WINDOW_UNVERIFIED")
    for arc in files:
        nm = arc.get("name", "")
        if not re.fullmatch(r"CIK\d{10}-submissions-\d+\.json", nm) or (cik_prefix and not nm.startswith(f"CIK{cik_prefix}-")): raise ValueError("LEOPOLD_HISTORY_SOURCE_INVALID")
        older = _validated_recent(json.loads(fetch("https://data.sec.gov/submissions/" + nm)))
        for k in recent: recent[k].extend(older[k])

def build(fetch: Fetch, index: dict[str, str], now: datetime, cusip_map: dict[str, dict[str, Any]] | None = None, regime_events: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    cusip_map, regime_events = (load_cusip_map() if cusip_map is None else cusip_map), (load_regime_events() if regime_events is None else regime_events)
    sub_bytes = fetch(SUBMISSIONS); sub = json.loads(sub_bytes.decode("utf-8"))
    if sub.get("cik") is not None and int(sub["cik"]) != int(CIK): raise ValueError("LEOPOLD_FUND_IDENTITY_MISMATCH")
    recent = _validated_recent(sub["filings"]["recent"]); periods = _report_periods(recent, now.date()); newest = sorted(periods, reverse=True)[:2]
    if len(newest) < 2 or any(not any(m[3] == "13F-HR" for m in periods[p]) for p in newest):
        _merge_archives(fetch, recent, sub["filings"].get("files", []), cik_prefix=CIK); periods = _report_periods(recent, now.date())
    elig = [i for i, f in enumerate(recent["filingDate"]) if date.fromisoformat(f) <= now.date()]
    recent = {k: [v[i] for i in elig] for k, v in recent.items()}; times = dict(zip(recent["accessionNumber"], recent["acceptanceDateTime"]))
    if not periods: raise ValueError("LEOPOLD_NO_13F")
    ordered = sorted(periods, reverse=True); latest_p = ordered[0]; recon: list[dict[str, Any]] = []
    l_url, l_rows, amends, (l_acc, l_filed) = period_table(fetch, periods[latest_p], recon, acceptance_times=times)
    reconciliation, p_recon, p_rows, p_meta = worst_reconciliation(recon), [], [], None
    if len(ordered) > 1:
        _, p_rows, p_amends, np = period_table(fetch, periods[ordered[1]], p_recon, acceptance_times=times); p_meta = (np[0], np[1], ordered[1]); amends += p_amends
    prior_sh: dict[str, float] = {}
    for r in p_rows:
        if not r["put_call"]: prior_sh[r["cusip"]] = prior_sh.get(r["cusip"], 0.0) + (r["shares"] if counts_as_shares(r) else 0.0)
    inv_cusips, long_tot, prior_tot = sum(1 for r in l_rows if not valid_cusip(r["cusip"])), sum(r["value_usd"] for r in l_rows if not r["put_call"]), sum(r["value_usd"] for r in p_rows if not r["put_call"])
    positions, opt_book = aggregate_positions(l_rows, index, cusip_map); prior_pos, _ = aggregate_positions(p_rows, index, cusip_map)
    issues = [{"status": "PRIOR_QUARTER_UNVERIFIED", "reason_zh": "前季比較基準未完整核對；不能將持股變動標為完整更新。"}] if p_meta is not None and worst_reconciliation(p_recon)["status"] != "RECON_OK" else []
    events, quarter = ownership_events(fetch, recent, latest_p, index, cusip_map, issues), stale_quarter(latest_p, now)
    applying, today = [e for e in regime_events if latest_p < e["superseded_by_13f_period_on_or_after"] and latest_p < e["date"]], now.strftime("%Y-%m-%d")
    for e in events:
        if e.get("event_date") and e["event_date"] > e["filed"]: issues.append({"form": e["form"], "filed": e["filed"], "status": "EVENT_DATE_UNVERIFIED", "reason_zh": "持股異動日期晚於申報日期，未核實前不覆寫季末部位線索。"})
    overdue, small_book = any(today > e["review_by"] for e in applying), bool(prior_tot) and long_tot < 0.10 * prior_tot
    transitions = qoq_transitions(prior_pos, positions) if p_meta is not None else []; by_key = {r["key"]: r for r in transitions}
    for k, it in positions.items():
        it["qoq"], it["long_weight"], it["stale_quarter_factor"] = by_key.get(k), round(it["long_value_usd"] / long_tot, 4) if long_tot else 0.0, quarter["factor"]
        seen_sh = [prior_sh[c] for c in it["cusips"] if c in prior_sh]; before = sum(seen_sh) if seen_sh else None
        it["prior_shares"], it["shares_change"] = before, (None if before is None else it["long_shares"] - before)
        it["status"] = "UNKNOWN_PRIOR" if p_meta is None else "NEW" if it["qoq"]["action"] == "NEW" else "HELD"
        nw = next((e for e in events if (e["cusip"] == it["cusip"] or (it["ticker"] and e["ticker"] == it["ticker"])) and (e.get("event_date") is None or latest_p < e["event_date"] <= e["filed"])), None)
        it["post_period_event"] = nw; it["currency_factor"], it["currency_reason"] = currency(it, small_book=small_book, regimes=applying, event=nw, recon_mismatch=reconciliation["status"] == "RECON_MISMATCH")
    regime = {"id": (applying or regime_events)[0]["id"], "applies": bool(applying), "factor": round(math.prod(float(e["factor"]) for e in applying), 6) if applying else 1.0, "review_overdue": overdue} if regime_events else None
    caveat = "13F shows quarter-end holdings filed up to 45 days later; later trades are not visible." + (f" Regime event {applying[0]['id']} ({applying[0]['kind']}, {applying[0]['date']}, press reports of one lineage, no primary confirmation) is later than the 13F period: positions are discounted by currency_factor." if applying else "")
    if reconciliation["status"] in ("RECON_UNKNOWN", "RECON_MISMATCH", "CONFIDENTIAL_OMITTED"): issues.append({"status": reconciliation["status"], "reason_zh": "申報表核對未完整通過或含保密省略，不可宣稱完整持股更新。"})
    if inv_cusips: issues.append({"status": "ISSUER_IDENTITY_UNVERIFIED", "reason_zh": "部分申報證券識別碼無法核實，不能自動建立股票身分。"})
    return {"schema_version": 2, "generated_at": cp.utc_iso(now), "submissions_sha256": cp.sha256_hex(sub_bytes), "refresh_status": "PARTIAL" if issues else "COMPLETE", "freshness_status": "NOT_FULLY_VERIFIED" if issues else "VERIFIED_QUARTER_END_ONLY", "source_issues": issues, "stale_quarter": quarter, "fund": "Situational Awareness LP", "cik": CIK, "authority": "LEAD_ONLY_NOT_COMPANY_FACT", "filing": {"accession": l_acc, "filed": l_filed, "period": latest_p, "url": l_url, "reconciliation": reconciliation, "invalid_cusips": inv_cusips}, "prior_filing": None if p_meta is None else {"accession": p_meta[0], "filed": p_meta[1], "period": p_meta[2], "reconciliation": worst_reconciliation(p_recon)}, "filing_lag": filing_lag(latest_p, l_filed), "exits": [r for r in transitions if r["action"] == "EXIT"], "qoq_counts": {n: sum(1 for r in transitions if r["action"] == n) for n in _ACTIONS}, "amendments": amends, "long_book_usd": long_tot, "options_book": opt_book, "positions": sorted(positions.values(), key=lambda x: -x["long_value_usd"]), "events": events, "regime": regime, "regime_review_overdue": overdue, "caveat": caveat}

def load_panel(path: Path = PANEL) -> dict[str, Any]:
    panel = _load_json(path)
    for f in panel["filers"]: folder_url("0000000000-00-000000", f["cik"])
    return panel

def _full_recent(fetch: Fetch, submissions: dict[str, Any], today: date) -> dict[str, list[Any]]:
    recent = _validated_recent(submissions["filings"]["recent"]); _merge_archives(fetch, recent, submissions["filings"].get("files", []))
    keep = [i for i, f in enumerate(recent["filingDate"]) if date.fromisoformat(f) <= today]
    return {k: [v[i] for i in keep] for k, v in recent.items()}

def cusip_coverage(seen: dict[str, dict[str, Any]], cusip_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    valid = {c: r for c, r in seen.items() if valid_cusip(c)}; missing = sorted(c for c in valid if c not in cusip_map)
    return {"cusips": len(seen), "invalid_check_digit": sorted(c for c in seen if c not in valid), "in_map": len(valid) - len(missing), "map_complete": not missing, "not_in_map": [{"cusip": c, "issuer": valid[c]["issuer"], "routed_by": valid[c]["match"], "ticker": valid[c]["ticker"]} for c in missing], "map_null_ticker": sorted(c for c in valid if c in cusip_map and not cusip_map[c].get("ticker"))}

def build_history(fetch: Fetch, recent: dict[str, list[Any]], index: dict[str, str], cusip_map: dict[str, dict[str, Any]], now: datetime) -> tuple[dict[str, Any], dict[str, dict[str, dict[str, Any]]]]:
    periods, times, rows_out, by_p, seen, prev = _report_periods(recent, now.date()), dict(zip(recent["accessionNumber"], recent["acceptanceDateTime"])), [], {}, {}, None
    for p in sorted(periods):
        recon: list[dict[str, Any]] = []
        _, rows, amends, (acc, filed) = period_table(fetch, periods[p], recon, acceptance_times=times); pos, book = aggregate_positions(rows, index, cusip_map)
        for it in pos.values():
            for c in it["cusips"]: seen.setdefault(c, {"issuer": it["issuer"], "ticker": it["ticker"], "match": it["match"]})
        tr = qoq_transitions(prev, pos) if prev is not None else []
        rows_out.append({"period": p, "accession": acc, "filed": filed, "lag": filing_lag(p, filed), "rows": len(rows), "positions": len(pos), "long_book_usd": book["long_usd"], "put_notional_usd": book["put_notional_usd"], "call_notional_usd": book["call_notional_usd"], "amendments": len(amends), "reconciliation": worst_reconciliation(recon)["status"], "qoq": {n: sum(1 for r in tr if r["action"] == n) for n in _ACTIONS}})
        by_p[p], prev = pos, pos
    return {"periods": rows_out, "cusip_coverage": cusip_coverage(seen, cusip_map)}, by_p

def reconcile_ownership(fetch: Fetch, recent: dict[str, list[Any]], by_period: dict[str, dict[str, dict[str, Any]]], index: dict[str, str], cusip_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    ordered, out = sorted(by_period), []
    for i, form in enumerate(recent["form"]):
        if form not in OWNERSHIP_FORMS: continue
        acc, filed = recent["accessionNumber"][i], recent["filingDate"][i]
        parsed, _ = _fetch_event_doc(fetch, acc, (recent.get("primaryDocument") or [None] * (i + 1))[i])
        row = {"form": form, "accession": acc, "filed": filed, "subject": (parsed or {}).get("subject"), "event_date": (parsed or {}).get("event_date")}
        if parsed is None: out.append({**row, "status": "DOCUMENT_UNAVAILABLE"}); continue
        entry = cusip_map.get(parsed["cusip"] or "")
        ticker = entry.get("ticker") if entry else (match_ticker(parsed["subject"], index) if parsed["subject"] else None)
        key, day = ticker or (f"CUSIP:{parsed['cusip']}" if parsed["cusip"] else None), parsed["event_date"] or filed
        before, after = next((p for p in reversed(ordered) if p <= day), None), next((p for p in ordered if p >= day), None)
        held = {p: by_period[p][key]["long_shares"] for p in (before, after) if p and key in by_period[p]}
        base = {p: held[p] + sum(o["shares"] for o in by_period[p][key]["options"] if o["type"] == "CALL") for p in held}
        sh = parsed["shares"] if parsed["reporting_owner_verified"] else None; near = lambda h: h > 0 and abs(sh / h - 1) <= OWNERSHIP_TOLERANCE
        st = "SHARES_UNKNOWN" if sh is None else "NO_13F_HOLDING" if not base else "PENDING_13F" if after is None else ("CONSISTENT" if any(near(h) for h in (*held.values(), *base.values())) or (len(base) == 2 and min(base.values()) <= sh <= max(base.values())) else "DIVERGENT")
        out.append({**row, "ticker": ticker, "shares": sh, "status": st, "thirteen_f_shares": held, "thirteen_f_shares_with_calls": base})
    return sorted(out, key=lambda r: (r["filed"], r["accession"]), reverse=True)

def build_panel(fetch: Fetch, panel: dict[str, Any], focus: set[str], index: dict[str, str], cusip_map: dict[str, dict[str, Any]], now: datetime) -> dict[str, Any]:
    filers, by_t = [], {}
    for f in panel["filers"]:
        try:
            sub = json.loads(fetch(f"https://data.sec.gov/submissions/CIK{int(f['cik']):010d}.json").decode("utf-8"))
            if int(sub.get("cik", -1)) != int(f["cik"]): raise ValueError("LEOPOLD_PANEL_IDENTITY_MISMATCH")
            recent = _validated_recent(sub["filings"]["recent"])
            if len(_report_periods(recent, now.date())) < 2: recent = _full_recent(fetch, sub, now.date())
            periods = _report_periods(recent, now.date()); ordered = sorted(periods, reverse=True)[:2]
            if len(ordered) < 2: raise ValueError("LEOPOLD_PANEL_NEEDS_TWO_PERIODS")
            times = dict(zip(recent["accessionNumber"], recent["acceptanceDateTime"]))
            tables = [(p, period_table(fetch, periods[p], acceptance_times=times, cik=f["cik"])) for p in ordered]
            tr = qoq_transitions(aggregate_positions(tables[1][1][1], index, cusip_map)[0], (pos0 := aggregate_positions(tables[0][1][1], index, cusip_map)[0]))
        except (OSError, KeyError, ValueError, TypeError, ET.ParseError) as err:
            filers.append({"cik": f["cik"], "name": f["name"], "status": "UNAVAILABLE", "reason": str(err)[:60] if isinstance(err, ValueError) else type(err).__name__}); continue
        f0 = tables[0][1][3][1]
        filers.append({"cik": f["cik"], "name": f["name"], "status": "OK", "period": tables[0][0], "filed": f0, "lag": filing_lag(tables[0][0], f0), "prior_period": tables[1][0], "positions": len(pos0)})
        for row in tr:
            if row["ticker"] in focus: by_t.setdefault(row["ticker"], []).append({"cik": f["cik"], "action": row["action"], "shares_change_pct": row["shares_change_pct"]})
    summary = {t: {"holders": sum(r["action"] in ("NEW", "ADD", "TRIM", "UNCHANGED") for r in rs), "adds": sum(r["action"] in ("NEW", "ADD") for r in rs), "trims": sum(r["action"] in ("TRIM", "EXIT") for r in rs), "exits": sum(r["action"] == "EXIT" for r in rs), "filers": rs} for t, rs in by_t.items()}
    return {"version": panel["schema_version"], "filers_ok": sum(x["status"] == "OK" for x in filers), "filers_total": len(filers), "min_filers_for_signal": panel["min_filers_for_signal"], "filers": filers, "by_ticker": summary}

def build_extras(fetch: Fetch, document: dict[str, Any], submissions: dict[str, Any], index: dict[str, str], now: datetime, cusip_map: dict[str, dict[str, Any]] | None = None, panel: dict[str, Any] | None = None) -> None:
    cusip_map, status = (load_cusip_map() if cusip_map is None else cusip_map), {}
    try:
        recent = _full_recent(fetch, submissions, now.date())
        document["history"], by_p = build_history(fetch, recent, index, cusip_map, now); status["history"] = "OK"
        document["ownership_reconciliation"] = reconcile_ownership(fetch, recent, by_p, index, cusip_map); status["ownership_reconciliation"] = "OK"
    except (OSError, KeyError, ValueError, TypeError, ET.ParseError) as err: status.setdefault("history", f"UNAVAILABLE:{type(err).__name__}"); status.setdefault("ownership_reconciliation", f"UNAVAILABLE:{type(err).__name__}")
    try:
        focus = {it["ticker"] for it in document["positions"] if it["ticker"]} | {r["ticker"] for r in document["exits"] if r["ticker"]}
        document["panel"] = build_panel(fetch, load_panel() if panel is None else panel, focus, index, cusip_map, now)
        for it in document["positions"]: it["panel"] = document["panel"]["by_ticker"].get(it["ticker"]) if it["ticker"] else None
        status["panel"] = "OK" if document["panel"]["filers_ok"] == document["panel"]["filers_total"] else "PARTIAL"
    except (OSError, KeyError, ValueError, TypeError, ET.ParseError) as err: status["panel"] = f"UNAVAILABLE:{type(err).__name__}"
    document["extras_status"] = status

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--if-older-than-hours", type=float, default=0.0); ap.add_argument("--output", type=Path, default=OUTPUT)
    args = ap.parse_args(argv); now, prev, age = cp.utc_now(floor_sec=True), None, None
    try:
        prev = json.loads(args.output.read_text(encoding="utf-8")) if args.if_older_than_hours > 0 and args.output.exists() else None
        if prev and (ts := cp.parse_utc_iso(prev["generated_at"], strict_z=True)): age = (now - ts).total_seconds() / 3600
    except (OSError, ValueError, KeyError, TypeError): age = None
    try:
        panel = load_panel(); rfetch = sec_fetcher(tuple(f["cik"] for f in panel["filers"])); sub_b = rfetch(SUBMISSIONS)
        if age is not None and 0 <= age < args.if_older_than_hours and prev and prev.get("submissions_sha256") == cp.sha256_hex(sub_b) and prev.get("refresh_status") == "COMPLETE":
            print(json.dumps({"status": "UNCHANGED_QUARTER_END", "age_hours": round(age, 1)})); return 0
        idx = ticker_index(); fetch = lambda u: sub_b if u == SUBMISSIONS else rfetch(u)
        doc = build(fetch, idx, now); build_extras(fetch, doc, json.loads(sub_b.decode("utf-8")), idx, now, panel=panel)
    except Exception as err: print(json.dumps({"status": "FAILED", "error": type(err).__name__, "reason_zh": "免費 SEC 原始資料無法完整核實；保留上次結果，不更新其時效。"}, ensure_ascii=False)); return 1
    cp.atomic_write_bytes(args.output, json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8"), fsync_dir=False)
    print(json.dumps({"status": doc["refresh_status"], "filing": doc["filing"]["period"], "source_issue_count": len(doc["source_issues"])}, ensure_ascii=False)); return 0

if __name__ == "__main__": raise SystemExit(main())
