#!/usr/bin/env python3
"""v3.4.7 T10: Leopold 13F history over all periods, QoQ new/add/trim/exit, calls/puts, 45-day lag, the fixed 13F panel and 13D/G reconciliation.

The v3.4.2 SEC core pins scripts/leopold_positions.py byte for byte (config/v342-original-dependency-pins.json), so T10 lives here and imports
the pinned original for everything it does not change. The functions below are the T10 versions of the original functions that gained a `cik`
argument, the 13G name match or the QoQ fields. Output goes to its own cache file, never over the original's leopold_positions_latest.json.

Usage: leopold_13f_t10.py [--if-older-than-hours H] [--output PATH]   (SEC contact from SEC_CONTACT_EMAIL)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from leopold_positions import (  # noqa: E402
    CIK,
    FORM_34,
    FORM_34_LIMIT,
    Fetch,
    MAX_SEC_BYTES,
    OWNERSHIP_FORMS,
    ROOT,
    SUBMISSIONS,
    _amendment_kind,
    _iso_date,
    _load_json,
    _local,
    _number,
    _owned_by_fund,
    _parse_event_text,
    _report_periods,
    _validated_recent,
    counts_as_shares,
    cover_totals,
    currency,
    form_34_event_shares,
    load_cusip_map,
    load_regime_events,
    match_ticker,
    parse_info_table,
    parse_ownership_document,
    reconcile,
    resolve_ticker,
    stale_quarter,
    ticker_index,
    valid_cusip,
    worst_reconciliation,
)

OUTPUT = ROOT / "data" / "cache" / "leopold_13f_t10_latest.json"


FUND_NAME = "situational awareness lp"  # Schedule 13G identifies the reporting person by name; the filer header carries the CIK


def sec_fetcher(extra_ciks: tuple[str, ...] = (), pace: float = 0.15) -> Fetch:
    """SEC GET limited to submissions JSON and the Archives of the fund and of the fixed panel filers (`extra_ciks`)."""
    from sec_contact_headers import sec_identity_headers
    headers = sec_identity_headers()
    archive_prefixes = tuple(f"/Archives/edgar/data/{int(cik)}/" for cik in (CIK, *extra_ciks))
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise ValueError("LEOPOLD_SEC_REDIRECT_REFUSED")
    opener = urllib.request.build_opener(NoRedirect)
    def fetch(url: str) -> bytes:
        parsed = urlparse(url)
        allowed = (parsed.hostname == "data.sec.gov" and parsed.path.startswith("/submissions/")) or (
            parsed.hostname == "www.sec.gov" and parsed.path.startswith(archive_prefixes))
        if (parsed.scheme != "https" or not allowed or parsed.username or parsed.password
                or parsed.port not in (None, 443) or parsed.query or parsed.fragment):
            raise ValueError("LEOPOLD_SEC_URL_REFUSED")
        time.sleep(pace)  # standalone pacing only; the collector passes 0 and paces outside its SEC lock
        with opener.open(urllib.request.Request(url, headers=headers), timeout=60) as response:
            raw = response.read(MAX_SEC_BYTES + 1)
        if len(raw) > MAX_SEC_BYTES:
            raise ValueError("LEOPOLD_SEC_PAYLOAD_LIMIT")
        return raw
    return fetch


def folder_url(accession: str, cik: str = CIK) -> str:
    if not isinstance(accession, str) or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
        raise ValueError("LEOPOLD_ACCESSION_INVALID")
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"


def filing_table(fetch: Fetch, accession: str, cik: str = CIK) -> tuple[str, list[dict[str, Any]]]:
    folder = folder_url(accession, cik)
    index = json.loads(fetch(folder + "index.json").decode("utf-8"))
    names = [item["name"] for item in index["directory"]["item"]
             if isinstance(item.get("name"), str) and re.fullmatch(r"[A-Za-z0-9._-]+\.xml", item["name"], re.I)
             and "primary_doc" not in item["name"].lower()]
    matches = []
    for name in names:
        url = folder + name
        raw = fetch(url)
        root = ET.fromstring(raw)
        if _local(root.tag) == "informationTable":
            matches.append((url, parse_info_table(raw)))
    if len(matches) != 1:
        raise ValueError("LEOPOLD_INFO_TABLE_MISSING_OR_AMBIGUOUS")
    return matches[0]


def _cover_root(fetch: Fetch, accession: str, cik: str = CIK) -> ET.Element | None:
    try:
        return ET.fromstring(fetch(folder_url(accession, cik) + "primary_doc.xml"))
    except (ET.ParseError, OSError, KeyError, ValueError):
        return None


def amendment_type(fetch: Fetch, accession: str) -> str | None:
    """amendmentType of a 13F-HR/A cover page (RESTATEMENT or NEW HOLDINGS); None when absent or unreadable."""
    return _amendment_kind(_cover_root(fetch, accession))


def period_table(fetch: Fetch, members: list[tuple[str, str, str, str]],
                 recon: list[dict[str, Any]] | None = None, *,
                 acceptance_times: dict[str, str] | None = None, cik: str = CIK) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], tuple[str, str]]:
    """Compose exactly one report period, in publication order.

    RESTATEMENT replaces all entries; NEW HOLDINGS adds rows without deleting
    pre-existing entries, including distinct lots/managers of the same CUSIP.
    An untyped amendment or a NEW HOLDINGS filing without its base fails closed.
    """
    if not members or len({member[2] for member in members}) != 1:
        raise ValueError("LEOPOLD_MIXED_OR_EMPTY_PERIOD")
    times = {}
    for accession, raw_time in (acceptance_times or {}).items():
        if not raw_time:
            continue
        accepted = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
        if accepted.tzinfo is None:
            raise ValueError("LEOPOLD_ACCEPTANCE_TIME_UNVERIFIED")
        times[accession] = accepted.astimezone(timezone.utc)
    amendment_days: dict[str, list[str]] = {}
    for accession, filed, _, form in members:
        if form == "13F-HR/A":
            amendment_days.setdefault(filed, []).append(accession)
    for accessions in amendment_days.values():
        if len(accessions) > 1 and (any(accession not in times for accession in accessions)
                                   or len({times[accession] for accession in accessions}) != len(accessions)):
            raise ValueError("LEOPOLD_AMENDMENT_ORDER_UNKNOWN")
    floor = datetime.min.replace(tzinfo=timezone.utc)
    ordered_members = sorted(members, key=lambda item: (item[1], times.get(item[0], floor),
                                                       item[3] == "13F-HR/A", item[0]))
    url = ""
    rows: list[dict[str, Any]] = []
    amendments: list[dict[str, Any]] = []
    have_base = False
    for accession, filed, _period, form in ordered_members:
        table_url, table = filing_table(fetch, accession, cik)
        root = _cover_root(fetch, accession, cik)
        if root is not None:
            cover_period = next(((node.text or "").strip() for node in root.iter()
                                 if _local(node.tag) in ("reportCalendarOrQuarter", "periodOfReport")), None)
            if cover_period is not None and _iso_date(cover_period) != _period:
                raise ValueError("LEOPOLD_COVER_PERIOD_MISMATCH")
        own = reconcile(table, cover_totals(root)) if recon is not None else None
        if form == "13F-HR/A":
            kind = _amendment_kind(root)
            amendments.append({"accession": accession, "filed": filed, "period": _period, "type": kind})
            if kind not in ("NEW HOLDINGS", "RESTATEMENT"):
                raise ValueError("LEOPOLD_AMENDMENT_TYPE_UNKNOWN")
            if kind == "NEW HOLDINGS":
                if not have_base:
                    raise ValueError("LEOPOLD_AMENDMENT_BASE_MISSING")
                rows.extend(table)
                url = table_url
                if own is not None:
                    recon.append(own)
                continue
        elif form != "13F-HR" or have_base:
            raise ValueError("LEOPOLD_DUPLICATE_OR_INVALID_BASE")
        rows, have_base = table, True
        url = table_url
        if own is not None:
            recon[:] = [own]  # the base or a restatement is the table of record; earlier covers are superseded
    newest = ordered_members[-1]
    return url, rows, amendments, (newest[0], newest[1])


def parse_event_document(raw: bytes) -> dict[str, Any]:
    """Subject, event date, shares and percent of class of a Schedule 13D/G primary document.

    Structured XML uses only the fund's identified reporting-person block, never
    the largest unrelated holder. Unstructured cover text is parsed as an
    unverified lead and cannot override a position without owner verification."""
    result: dict[str, Any] = {"subject": None, "cusip": None, "event_date": None,
                              "shares": None, "percent_of_class": None, "reporting_owner_verified": False}
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return _parse_event_text(raw.decode("utf-8", errors="replace"), result)
    persons: list[dict[str, str]] = []
    header_ciks: set[str] = set()
    for node in root.iter():
        name = _local(node.tag)
        text = (node.text or "").strip()
        if name == "filerCredentials":
            header_ciks |= {(child.text or "").strip().lstrip("0") for child in node if _local(child.tag) == "cik"}
        if name in ("issuerName", "nameOfIssuer") and text and not result["subject"]:
            result["subject"] = text
        elif name in ("issuerCusipNumber", "issuerCusip", "cusip") and text and not result["cusip"]:
            result["cusip"] = text
        elif name in ("dateOfEvent", "eventDateRequiresFilingThisStatement") and text and not result["event_date"]:
            result["event_date"] = _iso_date(text)
        elif name in ("reportingPersonInfo", "coverPageHeaderReportingPersonDetails"):
            persons.append({_local(child.tag): (child.text or "").strip() for child in node.iter()})
    own_persons = [person for person in persons
                   if person.get("reportingPersonCIK", "").lstrip("0") == CIK.lstrip("0")
                   or (CIK.lstrip("0") in header_ciks and " ".join(person.get("reportingPersonName", "").lower().split()) == FUND_NAME)]
    if len(own_persons) == 1:
        person = own_persons[0]
        result["shares"] = _number(person.get("aggregateAmountOwned") or person.get("reportingPersonBeneficiallyOwnedAggregateNumberOfShares"))
        result["percent_of_class"] = _number(person.get("percentOfClass") or person.get("classPercent"))
        result["reporting_owner_verified"] = True
    if not persons and not result["cusip"]:  # well-formed markup without the 13D/G schema: read the cover page text
        return _parse_event_text(raw.decode("utf-8", errors="replace"), result)
    return result


def form_34_events(fetch: Fetch, recent: dict[str, list[Any]], newest_period: str, index: dict[str, str],
                   issues: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Public fund-owned Form 3/4 reports; unavailable documents remain explicit coverage gaps."""
    candidates = sorted(((str(recent["filingDate"][i]), recent["accessionNumber"][i], i) for i, form in enumerate(recent["form"])
                         if form in FORM_34 and str(recent["filingDate"][i]) > newest_period), reverse=True)
    if len(candidates) > FORM_34_LIMIT and issues is not None:
        issues.append({"status": "FORM4_WINDOW_TRUNCATED", "reason_zh": "公開持股異動超過單次讀取上限，不能宣稱完整更新。"})
    candidates = candidates[:FORM_34_LIMIT]
    symbols = set(index.values())
    events = []
    for filed, accession, i in candidates:
        document = (recent.get("primaryDocument") or [None] * (i + 1))[i]
        if not document:
            if issues is not None:
                issues.append({"form": recent["form"][i], "filed": filed, "status": "DOCUMENT_UNAVAILABLE",
                               "reason_zh": "公開持股異動缺原始文件；不能視為沒有異動。"})
            continue
        try:
            parsed = parse_ownership_document(fetch(folder_url(accession) + str(document).rsplit("/", 1)[-1]))
        except (ET.ParseError, OSError, KeyError, ValueError, TypeError):
            if issues is not None:
                issues.append({"form": recent["form"][i], "filed": filed, "status": "DOCUMENT_UNAVAILABLE",
                               "reason_zh": "公開持股異動原文無法讀取或解析；保留未驗證。"})
            continue
        if not _owned_by_fund(parsed["owners"]):
            continue
        shares, event_date = form_34_event_shares(parsed["transactions"])
        events.append({"form": recent["form"][i], "accession": accession, "filed": filed, "event_date": event_date,
                       "subject": parsed["issuer"] or None, "cusip": None, "ticker": parsed["symbol"] if parsed["symbol"] in symbols else None,
                       "shares": shares, "percent_of_class": None, "source_url": folder_url(accession) + str(document).rsplit("/", 1)[-1],
                       "reporting_owner_verified": True})
    return events


def ownership_events(fetch: Fetch, recent: dict[str, list[Any]], newest_period: str, index: dict[str, str],
                     cusip_map: dict[str, dict[str, Any]], issues: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Schedule 13D/13G filings made by the fund after the newest 13F period end, newest first."""
    events: list[dict[str, Any]] = []
    for i, form in enumerate(recent["form"]):
        if form not in OWNERSHIP_FORMS or str(recent["filingDate"][i]) <= newest_period:
            continue
        accession, filed = recent["accessionNumber"][i], recent["filingDate"][i]
        parsed: dict[str, Any] = {"subject": None, "cusip": None, "event_date": None, "shares": None, "percent_of_class": None}
        names = ["primary_doc.xml"]
        document = (recent.get("primaryDocument") or [None] * (i + 1))[i]
        if document:
            names.append(str(document).rsplit("/", 1)[-1])
        source_url = None
        for name in dict.fromkeys(names):
            try:
                parsed = parse_event_document(fetch(folder_url(accession) + name))
                source_url = folder_url(accession) + name
                break
            except (OSError, KeyError, ValueError):
                continue
        if source_url is None and issues is not None:
            issues.append({"form": form, "filed": filed, "status": "DOCUMENT_UNAVAILABLE",
                           "reason_zh": "公開 13D／G 原文無法取得；不能宣稱完整更新。"})
        if not parsed.get("reporting_owner_verified"):
            parsed["shares"], parsed["percent_of_class"] = None, None
            if source_url is not None and issues is not None:
                issues.append({"form": form, "filed": filed, "status": "OWNER_IDENTITY_UNVERIFIED",
                               "reason_zh": "未能從原文確認基金申報人身分，不採用其他申報人的持股數。"})
        entry = cusip_map.get(parsed["cusip"] or "")
        ticker = entry.get("ticker") if entry else (match_ticker(parsed["subject"], index) if parsed["subject"] else None)
        events.append({"form": form, "accession": accession, "filed": filed, "event_date": parsed["event_date"],
                       "subject": parsed["subject"], "cusip": parsed["cusip"], "ticker": ticker, "shares": parsed["shares"],
                       "percent_of_class": parsed["percent_of_class"], "source_url": source_url,
                       "reporting_owner_verified": parsed.get("reporting_owner_verified", False)})
    events += form_34_events(fetch, recent, newest_period, index, issues)
    return sorted(events, key=lambda event: (event["filed"], event["accession"]), reverse=True)


def aggregate_positions(rows: list[dict[str, Any]], index: dict[str, str],
                        cusip_map: dict[str, dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, float]]:
    """One period's rows by ticker (else CUSIP): long value/shares, PRN principal and put/call notional, plus the book totals."""
    positions: dict[str, dict[str, Any]] = {}
    options_book = {"long_usd": sum(row["value_usd"] for row in rows if not row["put_call"]),
                    "put_notional_usd": 0.0, "call_notional_usd": 0.0}
    for row in rows:
        ticker, match = resolve_ticker(row["issuer"], row["cusip"], index, cusip_map)
        key = ticker or f"CUSIP:{row['cusip']}"
        item = positions.setdefault(key, {"ticker": ticker, "issuer": row["issuer"], "cusip": row["cusip"], "match": match,
                                          "cusips": [], "long_value_usd": 0.0, "long_shares": 0.0, "call_shares": 0.0, "principal_usd": 0.0, "options": [],
                                          "put_notional_usd": 0.0, "call_notional_usd": 0.0})
        if row["cusip"] not in item["cusips"]:
            item["cusips"].append(row["cusip"])
        if row["put_call"]:
            item["options"].append({"type": row["put_call"], "value_usd": row["value_usd"], "shares": row["shares"]})
            side = "put_notional_usd" if row["put_call"] == "PUT" else "call_notional_usd"
            item[side] += row["value_usd"]  # 13F value of an option row is the underlying notional
            if row["put_call"] == "CALL" and row.get("prn_type", "SH") != "PRN":
                item["call_shares"] += row["shares"]  # call underlying counts as exposure for QoQ; puts are reported apart
            options_book[side] += row["value_usd"]
        else:
            item["long_value_usd"] += row["value_usd"]
            if counts_as_shares(row):
                item["long_shares"] += row["shares"]
            else:
                item["principal_usd"] += row["value_usd"]  # PRN rows keep their value, never their amount as shares
    return positions, options_book


QOQ_MIN_CHANGE = 0.01  # a share-count move under 1 % is UNCHANGED (rounding of lots, not a decision)


def qoq_action(before: float | None, after: float) -> str:
    """NEW / EXIT / ADD / TRIM / UNCHANGED between two consecutive 13F periods by share count, long plus call underlying (None = absent last period)."""
    if not before:
        return "NEW" if after > 0 else "UNCHANGED"
    if after <= 0:
        return "EXIT"
    change = after / before - 1
    return "ADD" if change > QOQ_MIN_CHANGE else "TRIM" if change < -QOQ_MIN_CHANGE else "UNCHANGED"


def qoq_transitions(prior: dict[str, dict[str, Any]], current: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Every key of either period with its action on long shares plus call underlying (a call-only line is NEW, not UNCHANGED; a name still
    held through calls is not an EXIT), share change and put/call notional change (exits are keys only in `prior`). Puts never count as exposure."""
    rows = []
    exposure = lambda item: (item["long_shares"] + item["call_shares"]) if item else 0.0  # noqa: E731
    for key in sorted(set(prior) | set(current)):
        before, after = prior.get(key), current.get(key)
        b_sh = exposure(before) or None
        a_sh = exposure(after)
        action = qoq_action(b_sh, a_sh)
        side = after or before
        rows.append({"key": key, "ticker": side["ticker"], "issuer": side["issuer"], "action": action,
                     "shares_before": b_sh, "shares_after": a_sh, "shares_change_pct": None if not b_sh else round(a_sh / b_sh - 1, 4),
                     "value_after_usd": after["long_value_usd"] if after else 0.0,
                     "value_before_usd": before["long_value_usd"] if before else 0.0,
                     "put_before_usd": before["put_notional_usd"] if before else 0.0, "put_after_usd": after["put_notional_usd"] if after else 0.0,
                     "call_before_usd": before["call_notional_usd"] if before else 0.0, "call_after_usd": after["call_notional_usd"] if after else 0.0})
    return rows


THIRTEEN_F_DEADLINE_DAYS = 45


def filing_lag(period: str, filed: str) -> dict[str, Any]:
    """Days from the period end to the filing, the 45-day deadline of Form 13F, and how late (0 when on time)."""
    end = date.fromisoformat(period)
    deadline = end + timedelta(days=THIRTEEN_F_DEADLINE_DAYS)
    while deadline.weekday() >= 5:  # shortcut: a weekend deadline rolls to Monday; federal holidays are not modelled, upgrade if a late flag matters on one
        deadline += timedelta(days=1)
    days = (date.fromisoformat(filed) - end).days
    return {"days": days, "deadline": deadline.isoformat(), "late_days": max(0, (date.fromisoformat(filed) - deadline).days),
            "usable_from": filed}  # a period is usable by a point-in-time rule only from its filing date


def build(fetch: Fetch, index: dict[str, str], now: datetime, cusip_map: dict[str, dict[str, Any]] | None = None,
          regime_events: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    cusip_map = load_cusip_map() if cusip_map is None else cusip_map
    regime_events = load_regime_events() if regime_events is None else regime_events
    submissions_bytes = fetch(SUBMISSIONS)
    submissions = json.loads(submissions_bytes.decode("utf-8"))
    if submissions.get("cik") is not None and int(submissions["cik"]) != int(CIK):
        raise ValueError("LEOPOLD_FUND_IDENTITY_MISMATCH")
    recent = _validated_recent(submissions["filings"]["recent"])
    periods = _report_periods(recent, now.date())
    newest = sorted(periods, reverse=True)[:2]
    needs_history = len(newest) < 2 or any(
        not any(member[3] == "13F-HR" for member in periods[period]) for period in newest)
    archives = submissions["filings"].get("files", []) if needs_history else []
    if not isinstance(archives, list) or len(archives) > 8:
        raise ValueError("LEOPOLD_HISTORY_WINDOW_UNVERIFIED")
    for archive in archives:
        name = archive.get("name", "")
        if not re.fullmatch(r"CIK\d{10}-submissions-\d+\.json", name) or not name.startswith(f"CIK{CIK}-"):
            raise ValueError("LEOPOLD_HISTORY_SOURCE_INVALID")
        older = _validated_recent(json.loads(fetch("https://data.sec.gov/submissions/" + name)))
        for key in recent:
            recent[key].extend(older[key])
    periods = _report_periods(recent, now.date())
    eligible = [i for i, filed in enumerate(recent["filingDate"]) if date.fromisoformat(filed) <= now.date()]
    recent = {key: [values[i] for i in eligible] for key, values in recent.items()}
    acceptance_times = dict(zip(recent["accessionNumber"], recent["acceptanceDateTime"]))
    if not periods:
        raise ValueError("LEOPOLD_NO_13F")
    ordered = sorted(periods, reverse=True)
    latest_period = ordered[0]
    recon: list[dict[str, Any]] = []
    latest_url, latest_rows, amendments, (latest_accession, latest_filed) = period_table(
        fetch, periods[latest_period], recon, acceptance_times=acceptance_times)
    reconciliation = worst_reconciliation(recon)
    prior_recon: list[dict[str, Any]] = []
    prior_rows: list[dict[str, Any]] = []
    prior_meta = None
    if len(ordered) > 1:
        _, prior_rows, prior_amendments, newest_prior = period_table(
            fetch, periods[ordered[1]], prior_recon, acceptance_times=acceptance_times)
        prior_meta = (newest_prior[0], newest_prior[1], ordered[1])
        amendments = amendments + prior_amendments
    prior_shares: dict[str, float] = {}  # sum over every non-option row of a CUSIP; PRN amounts are not shares
    for row in prior_rows:
        if not row["put_call"]:
            prior_shares[row["cusip"]] = prior_shares.get(row["cusip"], 0.0) + (row["shares"] if counts_as_shares(row) else 0.0)
    invalid_cusips = sum(1 for row in latest_rows if not valid_cusip(row["cusip"]))
    long_total = sum(row["value_usd"] for row in latest_rows if not row["put_call"])
    prior_total = sum(row["value_usd"] for row in prior_rows if not row["put_call"])
    positions, options_book = aggregate_positions(latest_rows, index, cusip_map)
    prior_positions, _ = aggregate_positions(prior_rows, index, cusip_map)
    issues: list[dict[str, Any]] = []
    if prior_meta is not None and worst_reconciliation(prior_recon)["status"] != "RECON_OK":
        issues.append({"status": "PRIOR_QUARTER_UNVERIFIED", "reason_zh": "前季比較基準未完整核對；不能將持股變動標為完整更新。"})
    events = ownership_events(fetch, recent, latest_period, index, cusip_map, issues)
    quarter = stale_quarter(latest_period, now)
    applying = [event for event in regime_events if latest_period < event["superseded_by_13f_period_on_or_after"]
                and latest_period < event["date"]]
    today = now.strftime("%Y-%m-%d")
    for event in events:
        if event.get("event_date") and event["event_date"] > event["filed"]:
            issues.append({"form": event["form"], "filed": event["filed"], "status": "EVENT_DATE_UNVERIFIED",
                           "reason_zh": "持股異動日期晚於申報日期，未核實前不覆寫季末部位線索。"})
    overdue = any(today > event["review_by"] for event in applying)
    small_book = bool(prior_total) and long_total < 0.10 * prior_total
    transitions = qoq_transitions(prior_positions, positions) if prior_meta is not None else []
    by_key = {row["key"]: row for row in transitions}
    for key, item in positions.items():
        item["qoq"] = by_key.get(key)
    for item in positions.values():
        item["long_weight"] = round(item["long_value_usd"] / long_total, 4) if long_total else 0.0
        item["stale_quarter_factor"] = quarter["factor"]
        seen = [prior_shares[cusip] for cusip in item["cusips"] if cusip in prior_shares]
        before = sum(seen) if seen else None
        item["prior_shares"] = before
        item["shares_change"] = None if before is None else item["long_shares"] - before
        item["status"] = ("UNKNOWN_PRIOR" if prior_meta is None else
                          "NEW" if item["qoq"]["action"] == "NEW" else "HELD")   # N07: long plus call exposure, as in qoq_transitions (a call-only new line is NEW)
        newest = next((event for event in events
                       if (event["cusip"] == item["cusip"] or (item["ticker"] and event["ticker"] == item["ticker"]))
                       and (event.get("event_date") is None or latest_period < event["event_date"] <= event["filed"])), None)
        item["post_period_event"] = newest
        item["currency_factor"], item["currency_reason"] = currency(item, small_book=small_book, regimes=applying, event=newest,
                                                                 recon_mismatch=reconciliation["status"] == "RECON_MISMATCH")
    ranked = sorted(positions.values(), key=lambda item: -item["long_value_usd"])
    regime = None
    if regime_events:
        shown = applying or regime_events
        regime = {"id": shown[0]["id"], "applies": bool(applying),
                  "factor": round(math.prod(float(event["factor"]) for event in applying), 6) if applying else 1.0,
                  "review_overdue": overdue}
    caveat = "13F shows quarter-end holdings filed up to 45 days later; later trades are not visible."
    if applying:
        caveat += (f" Regime event {applying[0]['id']} ({applying[0]['kind']}, {applying[0]['date']}, press reports of one lineage, "
                   f"no primary confirmation) is later than the 13F period: positions are discounted by currency_factor.")
    if reconciliation["status"] in ("RECON_UNKNOWN", "RECON_MISMATCH", "CONFIDENTIAL_OMITTED"):
        issues.append({"status": reconciliation["status"], "reason_zh": "申報表核對未完整通過或含保密省略，不可宣稱完整持股更新。"})
    if invalid_cusips:
        issues.append({"status": "ISSUER_IDENTITY_UNVERIFIED", "reason_zh": "部分申報證券識別碼無法核實，不能自動建立股票身分。"})
    return {"schema_version": 2, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "submissions_sha256": hashlib.sha256(submissions_bytes).hexdigest(),
            "refresh_status": "PARTIAL" if issues else "COMPLETE",
            "freshness_status": "NOT_FULLY_VERIFIED" if issues else "VERIFIED_QUARTER_END_ONLY",
            "source_issues": issues, "stale_quarter": quarter,
            "fund": "Situational Awareness LP", "cik": CIK, "authority": "LEAD_ONLY_NOT_COMPANY_FACT",
            "filing": {"accession": latest_accession, "filed": latest_filed, "period": latest_period, "url": latest_url,
                       "reconciliation": reconciliation, "invalid_cusips": invalid_cusips},
            "prior_filing": None if prior_meta is None else {"accession": prior_meta[0], "filed": prior_meta[1], "period": prior_meta[2],
                                                           "reconciliation": worst_reconciliation(prior_recon)},
            "filing_lag": filing_lag(latest_period, latest_filed), "exits": [row for row in transitions if row["action"] == "EXIT"],
            "qoq_counts": {name: sum(1 for row in transitions if row["action"] == name) for name in ("NEW", "ADD", "TRIM", "EXIT", "UNCHANGED")},
            "amendments": amendments, "long_book_usd": long_total, "options_book": options_book, "positions": ranked,
            "events": events, "regime": regime, "regime_review_overdue": overdue, "caveat": caveat}


PANEL = ROOT / "config" / "leopold-13f-panel-v1.json"


OWNERSHIP_TOLERANCE = 0.10  # a 13D/G share count within 10 % of a bracketing 13F row (or between the two rows) is CONSISTENT


def load_panel(path: Path = PANEL) -> dict[str, Any]:
    panel = _load_json(path)
    for filer in panel["filers"]:
        folder_url("0000000000-00-000000", filer["cik"])  # the CIK must be numeric
    return panel


def _full_recent(fetch: Fetch, submissions: dict[str, Any], today: date) -> dict[str, list[Any]]:
    """The recent block plus every archived submissions file (at most 8), limited to filings dated up to `today`."""
    recent = _validated_recent(submissions["filings"]["recent"])
    archives = submissions["filings"].get("files", [])
    if not isinstance(archives, list) or len(archives) > 8:
        raise ValueError("LEOPOLD_HISTORY_WINDOW_UNVERIFIED")
    for archive in archives:
        name = archive.get("name", "")
        if not re.fullmatch(r"CIK\d{10}-submissions-\d+\.json", name):
            raise ValueError("LEOPOLD_HISTORY_SOURCE_INVALID")
        older = _validated_recent(json.loads(fetch("https://data.sec.gov/submissions/" + name)))
        for key in recent:
            recent[key].extend(older[key])
    keep = [i for i, filed in enumerate(recent["filingDate"]) if date.fromisoformat(filed) <= today]
    return {key: [values[i] for i in keep] for key, values in recent.items()}


def cusip_coverage(seen: dict[str, dict[str, Any]], cusip_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """How complete the CUSIP map is over every row of every period: a CUSIP is covered when the map holds it (a null ticker is an explicit, reasoned entry)."""
    valid = {cusip: row for cusip, row in seen.items() if valid_cusip(cusip)}
    missing = sorted(cusip for cusip in valid if cusip not in cusip_map)
    return {"cusips": len(seen), "invalid_check_digit": sorted(cusip for cusip in seen if cusip not in valid),
            "in_map": len(valid) - len(missing), "map_complete": not missing,
            "not_in_map": [{"cusip": cusip, "issuer": valid[cusip]["issuer"], "routed_by": valid[cusip]["match"],
                            "ticker": valid[cusip]["ticker"]} for cusip in missing],
            "map_null_ticker": sorted(cusip for cusip in valid if cusip in cusip_map and not cusip_map[cusip].get("ticker"))}


def build_history(fetch: Fetch, recent: dict[str, list[Any]], index: dict[str, str], cusip_map: dict[str, dict[str, Any]],
                  now: datetime) -> tuple[dict[str, Any], dict[str, dict[str, dict[str, Any]]]]:
    """Every 13F-HR period of the fund (amendments composed per period), oldest first: book totals, lag, QoQ counts and CUSIP coverage."""
    periods = _report_periods(recent, now.date())
    acceptance_times = dict(zip(recent["accessionNumber"], recent["acceptanceDateTime"]))
    rows_out, by_period, seen, previous = [], {}, {}, None
    for period in sorted(periods):
        recon: list[dict[str, Any]] = []
        _, rows, amendments, (accession, filed) = period_table(fetch, periods[period], recon, acceptance_times=acceptance_times)
        positions, book = aggregate_positions(rows, index, cusip_map)
        for item in positions.values():
            for cusip in item["cusips"]:
                seen.setdefault(cusip, {"issuer": item["issuer"], "ticker": item["ticker"], "match": item["match"]})
        transitions = qoq_transitions(previous, positions) if previous is not None else []
        rows_out.append({"period": period, "accession": accession, "filed": filed, "lag": filing_lag(period, filed),
                         "rows": len(rows), "positions": len(positions), "long_book_usd": book["long_usd"],
                         "put_notional_usd": book["put_notional_usd"], "call_notional_usd": book["call_notional_usd"],
                         "amendments": len(amendments), "reconciliation": worst_reconciliation(recon)["status"],
                         "qoq": {name: sum(1 for row in transitions if row["action"] == name) for name in ("NEW", "ADD", "TRIM", "EXIT", "UNCHANGED")}})
        by_period[period], previous = positions, positions
    return {"periods": rows_out, "cusip_coverage": cusip_coverage(seen, cusip_map)}, by_period


def reconcile_ownership(fetch: Fetch, recent: dict[str, list[Any]], by_period: dict[str, dict[str, dict[str, Any]]],
                        index: dict[str, str], cusip_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Every Schedule 13D/13G of the fund against the 13F rows around its event date: CONSISTENT / DIVERGENT / NO_13F_HOLDING /
    PENDING_13F (no later period yet) / SHARES_UNKNOWN / DOCUMENT_UNAVAILABLE. The 13F is a quarter-end snapshot, so the comparison is a plausibility check."""
    ordered = sorted(by_period)
    out = []
    for i, form in enumerate(recent["form"]):
        if form not in OWNERSHIP_FORMS:
            continue
        accession, filed = recent["accessionNumber"][i], recent["filingDate"][i]
        parsed, names = None, ["primary_doc.xml"]
        document = (recent.get("primaryDocument") or [None] * (i + 1))[i]
        if document:
            names.append(str(document).rsplit("/", 1)[-1])
        for name in dict.fromkeys(names):
            try:
                parsed = parse_event_document(fetch(folder_url(accession) + name))
                break
            except (OSError, KeyError, ValueError):
                continue
        row = {"form": form, "accession": accession, "filed": filed, "subject": (parsed or {}).get("subject"), "event_date": (parsed or {}).get("event_date")}
        if parsed is None:
            out.append({**row, "status": "DOCUMENT_UNAVAILABLE"})
            continue
        entry = cusip_map.get(parsed["cusip"] or "")
        ticker = entry.get("ticker") if entry else (match_ticker(parsed["subject"], index) if parsed["subject"] else None)
        key = ticker or (f"CUSIP:{parsed['cusip']}" if parsed["cusip"] else None)
        day = parsed["event_date"] or filed
        before = next((p for p in reversed(ordered) if p <= day), None)
        after = next((p for p in ordered if p >= day), None)
        # Schedule 13D/G counts shares the fund can acquire (calls) as beneficially owned, so the 13F comparison base is long shares plus call underlying.
        held = {p: by_period[p][key]["long_shares"] for p in (before, after) if p and key in by_period[p]}
        base = {p: held[p] + sum(o["shares"] for o in by_period[p][key]["options"] if o["type"] == "CALL") for p in held}
        shares = parsed["shares"] if parsed["reporting_owner_verified"] else None
        near = lambda h: h > 0 and abs(shares / h - 1) <= OWNERSHIP_TOLERANCE  # noqa: E731
        status = ("SHARES_UNKNOWN" if shares is None else "NO_13F_HOLDING" if not base else "PENDING_13F" if after is None else
                  "CONSISTENT" if any(near(h) for h in (*held.values(), *base.values()))
                  or (len(base) == 2 and min(base.values()) <= shares <= max(base.values())) else "DIVERGENT")
        out.append({**row, "ticker": ticker, "shares": shares, "status": status, "thirteen_f_shares": held, "thirteen_f_shares_with_calls": base})
    return sorted(out, key=lambda r: (r["filed"], r["accession"]), reverse=True)


def build_panel(fetch: Fetch, panel: dict[str, Any], focus: set[str], index: dict[str, str], cusip_map: dict[str, dict[str, Any]],
                now: datetime) -> dict[str, Any]:
    """Latest two 13F periods of each fixed-panel filer: QoQ action per focus ticker. A filer that cannot be read is listed with its reason, never dropped silently."""
    filers, by_ticker = [], {}
    for filer in panel["filers"]:
        try:
            submissions = json.loads(fetch(f"https://data.sec.gov/submissions/CIK{int(filer['cik']):010d}.json").decode("utf-8"))
            if int(submissions.get("cik", -1)) != int(filer["cik"]):
                raise ValueError("LEOPOLD_PANEL_IDENTITY_MISMATCH")
            recent = _validated_recent(submissions["filings"]["recent"])
            if len(_report_periods(recent, now.date())) < 2:
                recent = _full_recent(fetch, submissions, now.date())
            periods = _report_periods(recent, now.date())
            ordered = sorted(periods, reverse=True)[:2]
            if len(ordered) < 2:
                raise ValueError("LEOPOLD_PANEL_NEEDS_TWO_PERIODS")
            times = dict(zip(recent["accessionNumber"], recent["acceptanceDateTime"]))
            tables = []
            for period in ordered:
                _, rows, _, (_, filed) = period_table(fetch, periods[period], acceptance_times=times, cik=filer["cik"])
                tables.append((period, filed, aggregate_positions(rows, index, cusip_map)[0]))
            transitions = qoq_transitions(tables[1][2], tables[0][2])
        except (OSError, KeyError, ValueError, TypeError, ET.ParseError) as error:
            filers.append({"cik": filer["cik"], "name": filer["name"], "status": "UNAVAILABLE",
                           "reason": str(error)[:60] if isinstance(error, ValueError) else type(error).__name__})
            continue
        filers.append({"cik": filer["cik"], "name": filer["name"], "status": "OK", "period": tables[0][0], "filed": tables[0][1],
                       "lag": filing_lag(tables[0][0], tables[0][1]), "prior_period": tables[1][0], "positions": len(tables[0][2])})
        for row in transitions:
            if row["ticker"] in focus:
                by_ticker.setdefault(row["ticker"], []).append({"cik": filer["cik"], "action": row["action"], "shares_change_pct": row["shares_change_pct"]})
    summary = {}
    for ticker, rows in by_ticker.items():
        count = lambda *names: sum(1 for r in rows if r["action"] in names)  # noqa: E731
        summary[ticker] = {"holders": count("NEW", "ADD", "TRIM", "UNCHANGED"), "adds": count("NEW", "ADD"), "trims": count("TRIM", "EXIT"),
                           "exits": count("EXIT"), "filers": rows}
    ok = sum(1 for f in filers if f["status"] == "OK")
    return {"version": panel["schema_version"], "filers_ok": ok, "filers_total": len(filers), "min_filers_for_signal": panel["min_filers_for_signal"],
            "filers": filers, "by_ticker": summary}


def build_extras(fetch: Fetch, document: dict[str, Any], submissions: dict[str, Any], index: dict[str, str], now: datetime,
                 cusip_map: dict[str, dict[str, Any]] | None = None, panel: dict[str, Any] | None = None) -> None:
    """T10 additions merged into `document` in place: full history, 13D/G reconciliation and the fixed 13F panel. Each part fails alone
    (named in `extras_status`) and never changes refresh_status, so the lead the ranking reads is not lost to a panel filer outage."""
    cusip_map = load_cusip_map() if cusip_map is None else cusip_map
    status: dict[str, str] = {}
    try:
        recent = _full_recent(fetch, submissions, now.date())
        document["history"], by_period = build_history(fetch, recent, index, cusip_map, now)
        status["history"] = "OK"
        document["ownership_reconciliation"] = reconcile_ownership(fetch, recent, by_period, index, cusip_map)
        status["ownership_reconciliation"] = "OK"
    except (OSError, KeyError, ValueError, TypeError, ET.ParseError) as error:
        status.setdefault("history", f"UNAVAILABLE:{type(error).__name__}")
        status.setdefault("ownership_reconciliation", f"UNAVAILABLE:{type(error).__name__}")
    try:
        focus = {item["ticker"] for item in document["positions"] if item["ticker"]} | {row["ticker"] for row in document["exits"] if row["ticker"]}
        document["panel"] = build_panel(fetch, load_panel() if panel is None else panel, focus, index, cusip_map, now)
        for item in document["positions"]:
            item["panel"] = document["panel"]["by_ticker"].get(item["ticker"]) if item["ticker"] else None
        status["panel"] = "OK" if document["panel"]["filers_ok"] == document["panel"]["filers_total"] else "PARTIAL"
    except (OSError, KeyError, ValueError, TypeError, ET.ParseError) as error:
        status["panel"] = f"UNAVAILABLE:{type(error).__name__}"
    document["extras_status"] = status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--if-older-than-hours", type=float, default=0.0)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args(argv)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    previous = None
    try:
        previous = json.loads(args.output.read_text(encoding="utf-8")) if args.if_older_than_hours > 0 and args.output.exists() else None
        age = (now - datetime.strptime(previous["generated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds() / 3600
    except (OSError, ValueError, KeyError, TypeError):
        age = None  # unreadable previous file: rebuild
    try:
        panel = load_panel()
        remote_fetch = sec_fetcher(tuple(filer["cik"] for filer in panel["filers"]))
        submissions_bytes = remote_fetch(SUBMISSIONS)  # always poll the publication head, even inside the age window
        unchanged = previous and previous.get("submissions_sha256") == hashlib.sha256(submissions_bytes).hexdigest()
        if (age is not None and 0 <= age < args.if_older_than_hours and unchanged
                and previous.get("refresh_status") == "COMPLETE"):
            print(json.dumps({"status": "UNCHANGED_QUARTER_END", "age_hours": round(age, 1)}))
            return 0
        def fetch(url: str) -> bytes:
            return submissions_bytes if url == SUBMISSIONS else remote_fetch(url)
        index = ticker_index()
        document = build(fetch, index, now)
        build_extras(fetch, document, json.loads(submissions_bytes.decode("utf-8")), index, now, panel=panel)
    except Exception as error:  # keep the last good file
        print(json.dumps({"status": "FAILED", "error": type(error).__name__,
                          "reason_zh": "免費 SEC 原始資料無法完整核實；保留上次結果，不更新其時效。"}, ensure_ascii=False))
        return 1
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp = args.output.with_name(args.output.name + ".tmp")  # atomic: a killed run never leaves a truncated file
    temp.write_bytes(json.dumps(document, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    temp.replace(args.output)
    print(json.dumps({"status": document["refresh_status"], "filing": document["filing"]["period"],
                      "source_issue_count": len(document["source_issues"])}, ensure_ascii=False))
    return 0
