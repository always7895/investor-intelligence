#!/usr/bin/env python3
from __future__ import annotations; import argparse, calendar, hashlib, html, inspect, json, math, os, re, sqlite3, subprocess, sys, time, urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree as ET, zipfile; from collections import Counter; from contextlib import contextmanager; from datetime import date, datetime, timedelta, timezone; from pathlib import Path; from typing import Any, Callable, Iterable, Iterator, Mapping; from urllib.parse import urlparse; ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT / "scripts"))
import core_primitives as cp, ranking_write_policy as sec_lock, v342_cadence as cadence  # noqa: E402
# --- merged from leopold_positions.py
CIK = "0002045724"
SUBMISSIONS = f"https://data.sec.gov/submissions/CIK{CIK}.json"
TICKERS = ROOT / "data" / "cache" / "v21" / "company_tickers_exchange.json"
CUSIP_MAP = ROOT / "config" / "leopold-cusip-map-v1.json"
REGIME_EVENTS = ROOT / "config" / "leopold-regime-events-v1.json"
OWNERSHIP_FORMS = ("SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A", "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G", "SCHEDULE 13G/A")
SMALL_BOOK_FACTOR = 0.25
RECON_FACTOR = 0.5
FORM_34 = ("3", "3/A", "4", "4/A")
FORM_34_LIMIT = 20
OPEN_MARKET_CODES = ("P", "S")
RECON_TOLERANCE = 0.005
STALE_13F_DAYS = 200
MAX_SEC_BYTES = 24 * 1024 * 1024
SUFFIXES = re.compile(r"\b(?:inc|incorporated|corp|corporation|co|company|ltd|limited|plc|holdings?|group|sa|nv|ag|se|"
                      r"class [a-z]|cl [a-z]|com|common stock|new|del|adr|ads|sponsored|the)\b")
Fetch = Callable[[str], bytes]
def normalize(name: str) -> str:
    text = re.sub(r"[^a-z0-9 ]", " ", name.lower().replace("&", " and "))
    return re.sub(r"\s+", " ", SUFFIXES.sub(" ", text)).strip()
def ticker_index(path: Path = TICKERS) -> dict[str, str]:
    document = json.loads(path.read_text(encoding="utf-8"))
    fields = document["fields"]
    index: dict[str, str] = {}
    for row in document["data"]:
        item = dict(zip(fields, row))
        key = normalize(str(item["name"]))
        if key and key not in index:  # first (primary) listing wins
            index[key] = str(item["ticker"])
    return index
def match_ticker(issuer: str, index: dict[str, str]) -> str | None:
    """Exact normalized name, else a unique prefix match (13F issuer names are truncated to about 28 characters)."""
    key = normalize(issuer)
    if not key:
        return None
    if key in index:
        return index[key]
    candidates = {ticker for name, ticker in index.items() if len(key) >= 6 and (name.startswith(key) or key.startswith(name + " "))}
    return next(iter(candidates)) if len(candidates) == 1 else None
def parse_info_table(raw: bytes) -> list[dict[str, Any]]:
    root = ET.fromstring(raw)
    rows = []
    for node in root.iter():
        if not node.tag.endswith("infoTable"):
            continue
        get = lambda name: next((child.text or "" for child in node.iter() if child.tag.endswith(name)), "")  # noqa: E731
        value, shares = float(get("value")), float(get("sshPrnamt"))
        put_call = get("putCall").strip().upper() or None
        prn_type = get("sshPrnamtType").strip().upper() or "SH"
        if (not all(math.isfinite(number) and number >= 0 for number in (value, shares))
                or put_call not in (None, "PUT", "CALL") or prn_type not in ("SH", "PRN")):
            raise ValueError("LEOPOLD_TABLE_ROW_INVALID")
        rows.append({"issuer": get("nameOfIssuer").strip(), "cusip": get("cusip").strip().upper(),
                     "value_usd": value, "shares": shares, "put_call": put_call, "prn_type": prn_type})
    return rows
def counts_as_shares(row: dict[str, Any]) -> bool:
    """Share count of a row: not an option row and not a principal amount (PRN keeps its value, never its amount as shares)."""
    return not row["put_call"] and row.get("prn_type", "SH") != "PRN"
def valid_cusip(cusip: str) -> bool:
    """9 characters; the ninth is the modulus-10 double-add-double check digit of the first eight (A=10.., * @ # = 36 37 38)."""
    cusip = (cusip or "").strip().upper()
    if len(cusip) != 9 or not cusip[8].isdigit():
        return False
    total = 0
    for i, char in enumerate(cusip[:8]):
        if char.isdigit():
            value = int(char)
        elif "A" <= char <= "Z":
            value = ord(char) - 55
        elif char in "*@#":
            value = 36 + "*@#".index(char)
        else:
            return False
        if i % 2 == 1:
            value *= 2
        total += value // 10 + value % 10
    return int(cusip[8]) == (10 - total % 10) % 10
def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))
def load_cusip_map(path: Path = CUSIP_MAP) -> dict[str, dict[str, Any]]:
    entries = dict(_load_json(path)["entries"])
    for key in entries:
        if not valid_cusip(key):
            raise ValueError(f"LEOPOLD_CUSIP_MAP_INVALID: {key}")
    return entries
def load_regime_events(path: Path = REGIME_EVENTS) -> list[dict[str, Any]]:
    return list(_load_json(path)["events"])
def resolve_ticker(issuer: str, cusip: str, index: dict[str, str], cusip_map: dict[str, dict[str, Any]]) -> tuple[str | None, str]:
    """CUSIP map first (a null entry is final), then the normalized issuer name, else NONE."""
    if not valid_cusip(cusip):
        return None, "NONE"  # a failed check digit is never name-matched
    entry = cusip_map.get(cusip)
    if entry is not None:
        ticker = entry.get("ticker")
        return (ticker, "CUSIP_MAP") if ticker else (None, "NONE")
    ticker = match_ticker(issuer, index)
    return (ticker, "NAME") if ticker else (None, "NONE")
def LP_folder_url(accession: str) -> str:
    if not isinstance(accession, str) or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
        raise ValueError("LEOPOLD_ACCESSION_INVALID")
    return f"https://www.sec.gov/Archives/edgar/data/{int(CIK)}/{accession.replace('-', '')}/"
def LP_filing_table(fetch: Fetch, accession: str) -> tuple[str, list[dict[str, Any]]]:
    folder = LP_folder_url(accession)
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
def LP_cover_root(fetch: Fetch, accession: str) -> ET.Element | None:
    try:
        return ET.fromstring(fetch(LP_folder_url(accession) + "primary_doc.xml"))
    except (ET.ParseError, OSError, KeyError, ValueError):
        return None
def _amendment_kind(root: ET.Element | None) -> str | None:
    if root is None:
        return None
    for node in root.iter():
        if node.tag.endswith("amendmentType") and (node.text or "").strip():
            return " ".join((node.text or "").upper().split())
    return None
def cover_totals(root: ET.Element | None) -> dict[str, Any] | None:
    """tableEntryTotal, tableValueTotal and isConfidentialOmitted of a 13F primary_doc.xml; None when unreadable."""
    if root is None:
        return None
    found: dict[str, str] = {}
    for node in root.iter():
        name = _local(node.tag)
        if name in ("tableEntryTotal", "tableValueTotal", "isConfidentialOmitted") and name not in found:
            found[name] = (node.text or "").strip()
    entries, value = _number(found.get("tableEntryTotal")), _number(found.get("tableValueTotal"))
    return {"entries": None if entries is None else int(entries), "value": value,
            "confidential_omitted": found.get("isConfidentialOmitted", "").lower() in ("true", "1", "yes")}
def reconcile(rows: list[dict[str, Any]], cover: dict[str, Any] | None) -> dict[str, Any]:
    """One filing's own parsed table against its own cover page. RECON_MISMATCH only on a real mismatch (row count or value
    sum beyond 0.5 % of the cover total); a missing or unreadable cover is RECON_UNKNOWN, never an error."""
    if (cover is None or cover["entries"] is None or cover["value"] is None or cover["value"] < 0
            or (cover["value"] == 0 and cover["entries"] != 0)):
        return {"entries_ok": None, "value_ok": None, "confidential_omitted": bool(cover and cover["confidential_omitted"]),
                "status": "RECON_UNKNOWN"}
    entries_ok = len(rows) == cover["entries"]
    value_ok = abs(sum(row["value_usd"] for row in rows) - cover["value"]) <= RECON_TOLERANCE * cover["value"]
    status = "RECON_MISMATCH" if not (entries_ok and value_ok) else "CONFIDENTIAL_OMITTED" if cover["confidential_omitted"] else "RECON_OK"
    return {"entries_ok": entries_ok, "value_ok": value_ok, "confidential_omitted": cover["confidential_omitted"], "status": status}
RECON_ORDER = ("RECON_MISMATCH", "RECON_UNKNOWN", "CONFIDENTIAL_OMITTED", "RECON_OK")
def worst_reconciliation(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """Worst status over the filings that form the table of record."""
    if not parts:
        return {"entries_ok": None, "value_ok": None, "confidential_omitted": False, "status": "RECON_UNKNOWN"}

    def all_or_none(key: str) -> bool | None:
        values = [part[key] for part in parts]
        return None if any(value is None for value in values) else all(values)
    return {"entries_ok": all_or_none("entries_ok"), "value_ok": all_or_none("value_ok"),
            "confidential_omitted": any(part["confidential_omitted"] for part in parts),
            "status": min((part["status"] for part in parts), key=RECON_ORDER.index)}
def LP_period_table(fetch: Fetch, members: list[tuple[str, str, str, str]],
                 recon: list[dict[str, Any]] | None = None, *,
                 acceptance_times: dict[str, str] | None = None) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], tuple[str, str]]:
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
        table_url, table = LP_filing_table(fetch, accession)
        root = LP_cover_root(fetch, accession)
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
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]
def _number(text: str | None) -> float | None:
    try:
        value = float(str(text).replace(",", "").strip())
        return value if math.isfinite(value) and value >= 0 else None
    except (TypeError, ValueError):
        return None
def _iso_date(text: str | None) -> str | None:
    text = (text or "").strip()
    match = re.fullmatch(r"(\d{2})[/-](\d{2})[/-](\d{4})", text)
    if match:
        text = f"{match.group(3)}-{match.group(1)}-{match.group(2)}"
    try:
        return date.fromisoformat(text).isoformat() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else None
    except ValueError:
        return None
def LP_parse_event_document(raw: bytes) -> dict[str, Any]:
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
    for node in root.iter():
        name = _local(node.tag)
        text = (node.text or "").strip()
        if name in ("issuerName", "nameOfIssuer") and text and not result["subject"]:
            result["subject"] = text
        elif name in ("issuerCusipNumber", "issuerCusip", "cusip") and text and not result["cusip"]:
            result["cusip"] = text
        elif name in ("dateOfEvent", "eventDateRequiresFilingThisStatement") and text and not result["event_date"]:
            result["event_date"] = _iso_date(text)
        elif name in ("reportingPersonInfo", "coverPageHeaderReportingPersonDetails"):
            persons.append({_local(child.tag): (child.text or "").strip() for child in node.iter()})
    own_persons = [person for person in persons
                   if person.get("reportingPersonCIK", "").lstrip("0") == CIK.lstrip("0")]
    if len(own_persons) == 1:
        person = own_persons[0]
        result["shares"] = _number(person.get("aggregateAmountOwned") or person.get("reportingPersonBeneficiallyOwnedAggregateNumberOfShares"))
        result["percent_of_class"] = _number(person.get("percentOfClass") or person.get("classPercent"))
        result["reporting_owner_verified"] = True
    if not persons and not result["cusip"]:  # well-formed markup without the 13D/G schema: read the cover page text
        return _parse_event_text(raw.decode("utf-8", errors="replace"), result)
    return result
def _parse_event_text(text: str, result: dict[str, Any]) -> dict[str, Any]:
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))
    cusip = re.search(r"CUSIP(?: No\.?| Number)?[:\s]+([0-9A-Z]{9})\b", plain, re.I)
    result["cusip"] = cusip.group(1).upper() if cusip else None
    event = re.search(r"Date of Event[^0-9]{0,80}(\d{2}/\d{2}/\d{4})", plain, re.I)
    result["event_date"] = _iso_date(event.group(1)) if event else None
    shares = re.search(r"Aggregate Amount Beneficially Owned[^0-9]{0,80}([\d,]{4,})", plain, re.I)
    result["shares"] = _number(shares.group(1)) if shares else None
    percent = re.search(r"Percent of Class[^0-9]{0,80}(\d+(?:\.\d+)?)\s*%?", plain, re.I)
    result["percent_of_class"] = _number(percent.group(1)) if percent else None
    return result
def _text(node: ET.Element, name: str) -> str:
    """Text of the first descendant called name (its own text, else its <value> child)."""
    for child in node.iter():
        if _local(child.tag) == name:
            if (child.text or "").strip():
                return child.text.strip()
            return next(((sub.text or "").strip() for sub in child if _local(sub.tag) == "value"), "")
    return ""
def parse_ownership_document(raw: bytes) -> dict[str, Any]:
    """Form 3/4 ownershipDocument: issuer symbol, reporting-owner CIKs and the non-derivative transactions (document order)."""
    root = ET.fromstring(raw)
    owners = [_text(node, "rpOwnerCik") for node in root.iter() if _local(node.tag) == "reportingOwner"]
    transactions = []
    for node in root.iter():
        if _local(node.tag) != "nonDerivativeTransaction":
            continue
        transactions.append({"date": _iso_date(_text(node, "transactionDate")), "code": _text(node, "transactionCode").upper(),
                             "shares": _number(_text(node, "transactionShares")),
                             "owned_after": _number(_text(node, "sharesOwnedFollowingTransaction")),
                             "nature": _text(node, "directOrIndirectOwnership").upper()})
    return {"symbol": _text(root, "issuerTradingSymbol").upper(), "issuer": _text(root, "issuerName"),
            "owners": [owner for owner in owners if owner], "transactions": transactions}
def _owned_by_fund(owners: list[str]) -> bool:
    for owner in owners:
        try:
            if int(owner) == int(CIK):
                return True
        except ValueError:
            continue
    return False
def form_34_event_shares(transactions: list[dict[str, Any]]) -> tuple[float | None, str | None]:
    """(shares owned after the newest open-market P or S row, its date); mixed ownership natures use the newest direct row."""
    rows = [row for row in transactions if row["code"] in OPEN_MARKET_CODES and row["owned_after"] is not None and row["date"]]
    if not rows:
        return None, None
    if len({row["nature"] for row in rows}) > 1:
        rows = [row for row in rows if row["nature"] == "D"]
        if not rows:
            return None, None
    newest = max(range(len(rows)), key=lambda i: (rows[i]["date"], i))  # ties: the later row in document order
    return rows[newest]["owned_after"], rows[newest]["date"]
def LP_form_34_events(fetch: Fetch, recent: dict[str, list[Any]], newest_period: str, index: dict[str, str],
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
            parsed = parse_ownership_document(fetch(LP_folder_url(accession) + str(document).rsplit("/", 1)[-1]))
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
                       "shares": shares, "percent_of_class": None, "source_url": LP_folder_url(accession) + str(document).rsplit("/", 1)[-1],
                       "reporting_owner_verified": True})
    return events
def LP_ownership_events(fetch: Fetch, recent: dict[str, list[Any]], newest_period: str, index: dict[str, str],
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
                parsed = LP_parse_event_document(fetch(LP_folder_url(accession) + name))
                source_url = LP_folder_url(accession) + name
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
    events += LP_form_34_events(fetch, recent, newest_period, index, issues)
    return sorted(events, key=lambda event: (event["filed"], event["accession"]), reverse=True)
def currency(item: dict[str, Any], *, small_book: bool, regimes: list[dict[str, Any]], event: dict[str, Any] | None,
             recon_mismatch: bool = False) -> tuple[float, list[str]]:
    """Currency factor of one position and its reasons (SMALL_BOOK, REGIME_<id>, EVENT_<form>_<filed>, RECON_MISMATCH), in that order."""
    factor, reasons = 1.0, []
    if small_book:
        factor *= SMALL_BOOK_FACTOR
        reasons.append("SMALL_BOOK")
    event_date = (event or {}).get("event_date") or (event or {}).get("filed") or ""
    event_shares = (event or {}).get("shares")
    sized = event is not None and event_shares is not None and item["long_shares"] > 0
    for regime in regimes:
        if sized and event_date >= regime["date"]:
            continue  # the ownership event is dated after the regime event: it measures the position directly
        factor *= float(regime["factor"])
        reasons.append("REGIME_" + regime["id"])
    if event is not None:
        if sized:
            factor *= min(1.0, event_shares / item["long_shares"])
            reasons.append(f"EVENT_{event['form']}_{event['filed']}")
        elif event_shares is None:
            reasons.append("EVENT_SHARES_UNKNOWN")
    if recon_mismatch:
        factor *= RECON_FACTOR
        reasons.append("RECON_MISMATCH")
    return factor, reasons
def _validated_recent(raw: Any) -> dict[str, list[Any]]:
    keys = ("form", "accessionNumber", "filingDate", "reportDate")
    if (not isinstance(raw, dict) or not all(isinstance(raw.get(key), list) for key in keys)
            or len({len(raw[key]) for key in keys}) != 1):
        raise ValueError("LEOPOLD_SUBMISSION_SHAPE")
    result = {key: list(raw[key]) for key in keys}
    primary = raw.get("primaryDocument", [""] * len(result["form"]))
    if not isinstance(primary, list) or len(primary) != len(result["form"]):
        raise ValueError("LEOPOLD_SUBMISSION_LENGTH")
    result["primaryDocument"] = list(primary)
    accepted = raw.get("acceptanceDateTime", [""] * len(result["form"]))
    if not isinstance(accepted, list) or len(accepted) != len(result["form"]) or not all(isinstance(value, str) for value in accepted):
        raise ValueError("LEOPOLD_ACCEPTANCE_TIME_SHAPE")
    result["acceptanceDateTime"] = list(accepted)
    return result
def _report_periods(recent: dict[str, list[Any]], today: date) -> dict[str, list[tuple[str, str, str, str]]]:
    periods: dict[str, list[tuple[str, str, str, str]]] = {}
    seen = {}
    for i, form in enumerate(recent["form"]):
        filed = _iso_date(recent["filingDate"][i])
        if filed is None:
            raise ValueError("LEOPOLD_FILING_DATE_INVALID")
        if date.fromisoformat(filed) > today:
            continue
        if form not in ("13F-HR", "13F-HR/A"):
            continue
        period = _iso_date(recent["reportDate"][i])
        if (period is None or period[5:] not in ("03-31", "06-30", "09-30", "12-31")
                or period > filed):
            raise ValueError("LEOPOLD_REPORT_PERIOD_INVALID")
        accession = recent["accessionNumber"][i]
        LP_folder_url(accession)
        member = (accession, filed, period, form)
        if accession in seen:
            if seen[accession] != member:
                raise ValueError("LEOPOLD_ACCESSION_CONFLICT")
            continue
        seen[accession] = member
        periods.setdefault(period, []).append(member)
    return periods
def stale_quarter(period: str, now: datetime) -> dict[str, Any]:
    """Expose the existing 200-day ranking discount, without changing or stacking score weights."""
    age = (now.date() - date.fromisoformat(period)).days
    stale = age > STALE_13F_DAYS
    return {"period": period, "age_days": age, "threshold_days": STALE_13F_DAYS,
            "factor": 0.0 if stale else 1.0, "status": "STALE_QUARTER" if stale else "LAGGED_QUARTER_END",
            "applied_by": "RANKING_AGE_GATE",
            "reason_zh": "申報季末超過 200 天，投資線索權重歸零。" if stale else "13F 僅代表申報季末部位，並非即時持股。"}
def LP_build(fetch: Fetch, index: dict[str, str], now: datetime, cusip_map: dict[str, dict[str, Any]] | None = None,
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
    latest_url, latest_rows, amendments, (latest_accession, latest_filed) = LP_period_table(
        fetch, periods[latest_period], recon, acceptance_times=acceptance_times)
    reconciliation = worst_reconciliation(recon)
    prior_recon: list[dict[str, Any]] = []
    prior_rows: list[dict[str, Any]] = []
    prior_meta = None
    if len(ordered) > 1:
        _, prior_rows, prior_amendments, newest_prior = LP_period_table(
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
    positions: dict[str, dict[str, Any]] = {}
    options_book = {"long_usd": sum(row["value_usd"] for row in latest_rows if not row["put_call"]),
                    "put_notional_usd": 0.0, "call_notional_usd": 0.0}
    for row in latest_rows:
        ticker, match = resolve_ticker(row["issuer"], row["cusip"], index, cusip_map)
        key = ticker or f"CUSIP:{row['cusip']}"
        item = positions.setdefault(key, {"ticker": ticker, "issuer": row["issuer"], "cusip": row["cusip"], "match": match,
                                          "cusips": [], "long_value_usd": 0.0, "long_shares": 0.0, "principal_usd": 0.0, "options": [],
                                          "put_notional_usd": 0.0, "call_notional_usd": 0.0})
        if row["cusip"] not in item["cusips"]:
            item["cusips"].append(row["cusip"])
        if row["put_call"]:
            item["options"].append({"type": row["put_call"], "value_usd": row["value_usd"], "shares": row["shares"]})
            side = "put_notional_usd" if row["put_call"] == "PUT" else "call_notional_usd"
            item[side] += row["value_usd"]  # 13F value of an option row is the underlying notional
            options_book[side] += row["value_usd"]
        else:
            item["long_value_usd"] += row["value_usd"]
            if counts_as_shares(row):
                item["long_shares"] += row["shares"]
            else:
                item["principal_usd"] += row["value_usd"]  # PRN rows keep their value, never their amount as shares
    issues: list[dict[str, Any]] = []
    if prior_meta is not None and worst_reconciliation(prior_recon)["status"] != "RECON_OK":
        issues.append({"status": "PRIOR_QUARTER_UNVERIFIED", "reason_zh": "前季比較基準未完整核對；不能將持股變動標為完整更新。"})
    events = LP_ownership_events(fetch, recent, latest_period, index, cusip_map, issues)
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
    for item in positions.values():
        item["long_weight"] = round(item["long_value_usd"] / long_total, 4) if long_total else 0.0
        item["stale_quarter_factor"] = quarter["factor"]
        seen = [prior_shares[cusip] for cusip in item["cusips"] if cusip in prior_shares]
        before = sum(seen) if seen else None
        item["prior_shares"] = before
        item["shares_change"] = None if before is None else item["long_shares"] - before
        item["status"] = ("UNKNOWN_PRIOR" if prior_meta is None else
                          "NEW" if before is None and item["long_shares"] > 0 else "HELD")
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
            "amendments": amendments, "long_book_usd": long_total, "options_book": options_book, "positions": ranked,
            "events": events, "regime": regime, "regime_review_overdue": overdue, "caveat": caveat}
CACHE_SCHEMA, MAX_SEC_RPS, DEFAULT_SEC_RPS, DEFAULT_SEC_BATCH_SIZE = "V345_OFFSLOT_CACHE_V1", 8.0, 6.5, 250; SEC_TICKERS_URL, SEC_TICKERS_EXCHANGE_URL = "https://www.sec.gov/files/company_tickers.json", "https://www.sec.gov/files/company_tickers_exchange.json"; SEC_COMPANYFACTS_URL, SEC_SUBMISSIONS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", "https://data.sec.gov/submissions/CIK{cik:010d}.json"; SEC_MAX_PAYLOAD_BYTES, SEC_CACHE_MAX_BYTES, SEC_CACHE_MAX_AGE_DAYS, SEC_LOCK_WAIT_SECONDS = 32 * 1024 * 1024, 4 * 1024 ** 3, 30.0, 60.0; ALLOWED_SEC_HOSTS, COMPANYFACTS_CACHE_DIRNAME, SUBPROCESS_COLLECTORS = frozenset(("www.sec.gov", "data.sec.gov")), "Cache", ("macro_industry", "public_events", "zh_names", "identity_shards"); COLLECTOR_DEADLINE_SECONDS, DEGRADED_RETRY_HOURS = (cadence.COLLECTOR_TASK_LIMIT_MINUTES - 5) * 60.0, 24.0; NONUS_MAX_RPS, NONUS_MAX_REQUESTS, NONUS_6K_LOOKBACK_DAYS, NONUS_INDEX_FILES_PER_FILING, NONUS_COVER_MAX_BYTES, NONUS_QUARTERS_WANTED, NONUS_ISSUER_REQUESTS = 2.0, 250, 800, 3, 40_000, 8, 90; _TWSE, _TPEX = ("twse_openapi_public", "TW", "TWSE_OPENAPI"), ("tpex_openapi_public", "TW", "TPEX_OPENAPI")
GATE_CLAIMS: dict[str, tuple[tuple[str, str, str, str], ...]] = {"macro_industry": (("bls_public_data_ppi", "US", "BLS_PUBLIC_API", "macro_ppi_series"), (*_TWSE, "issuer_monthly_revenue"), (*_TPEX, "issuer_monthly_revenue")), "public_events": ((*_TWSE, "exchange_notice_metadata"), (*_TPEX, "exchange_notice_metadata")), "zh_names": (("wikidata_zh_labels", "GLOBAL", "WIKIDATA_SPARQL", "issuer_zh_names"),), "identity_shards": ((*_TWSE, "listing_directory"), (*_TPEX, "listing_directory")), "nonus_revenue": ((*_TWSE, "issuer_monthly_revenue"), (*_TPEX, "issuer_monthly_revenue")), "tw_quarterly": ((*_TWSE, "statutory_financial_filings"), (*_TPEX, "statutory_financial_filings")), "nonsec_fundamentals": (("yahoo_finance_fundamentals_timeseries", "GLOBAL", "YAHOO_FUNDAMENTALS_TIMESERIES", "issuer_fundamentals_timeseries"),)}
COLLECTOR_SPECS: dict[str, dict[str, Any]] = {"macro_industry": {"refresh_hours": 20.0, "max_age_hours": 24.0, "timeout_seconds": 600}, "public_events": {"refresh_hours": 6.0, "max_age_hours": 24.0, "timeout_seconds": 480}, "zh_names": {"refresh_hours": 168.0, "max_age_hours": 192.0, "timeout_seconds": 600}, "identity_shards": {"refresh_hours": 72.0, "max_age_hours": 192.0, "timeout_seconds": 480}, "sec_bulk": {"refresh_hours": 168.0, "max_age_hours": 336.0, "timeout_seconds": 1800}, "sec_companyfacts": {"refresh_hours": 1.0, "max_age_hours": 168.0, "timeout_seconds": 900}, "nonus_revenue": {"refresh_hours": 20.0, "max_age_hours": 72.0, "timeout_seconds": 900}, "nonsec_fundamentals": {"refresh_hours": 1.0, "max_age_hours": 96.0, "timeout_seconds": 600}, "asia_filings": {"refresh_hours": 24.0, "max_age_hours": 96.0, "timeout_seconds": 600}, "prices_fx": {"refresh_hours": 20.0, "max_age_hours": 96.0, "timeout_seconds": 900}, "leopold_13f": {"refresh_hours": 20.0, "max_age_hours": 96.0, "timeout_seconds": 900}, "sec_filings": {"refresh_hours": 20.0, "max_age_hours": 72.0, "timeout_seconds": 900}, "sec_universe": {"refresh_hours": 1.0, "max_age_hours": 240.0, "timeout_seconds": 2700}, "universe_prices": {"refresh_hours": 1.0, "max_age_hours": 72.0, "timeout_seconds": 900}, "news_radar": {"refresh_hours": 0.75, "max_age_hours": 12.0, "timeout_seconds": 600}}; COLLECTOR_ORDER = ("macro_industry", "public_events", "zh_names", "identity_shards", "sec_companyfacts", "nonus_revenue", "prices_fx", "nonsec_fundamentals", "leopold_13f", "sec_filings", "news_radar", "universe_prices", "sec_universe"); _NAME_RE, _CIK_FILE_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$"), re.compile(r"^CIK(\d{10})\.json$")
STALL_FAILED_RUNS, PIT_FAIL_CAP, PIT_QUARANTINE_RUNS, PIT_QUARANTINE_DAYS, STALL_RECORDS_HOURS = 3, 200, 3, 7, 6.0; UNIVERSE_RECORD_MAX_AGE_DAYS, UNIVERSE_SAVE_EVERY, UNIVERSE_FAILURES_MAX, UNIVERSE_TEXT_DOCS = 7.0, 400, 3, ("10-K", "10-K405", "10-KT", "10-K/A"); UNIVERSE_PRICES_MAX_NAMES, UNIVERSE_PRICES_MAX_SECONDS, UNIVERSE_PRICES_MIN_INTERVAL, UNIVERSE_PRICES_TERMINAL_PER_RUN, UNIVERSE_PRICES_UNIVERSE_DAYS, UNIVERSE_PRICES_SAVE_EVERY, UNIVERSE_PRICES_CANDIDATE_CAP = 400, 900.0, 0.6, 150, 7, 100, 1000; NONSEC_FUND_MAX_RPS, NONSEC_MAX_STORED_SYMBOLS, GLOBAL_PRICES_BATCH_PER_RUN, NONSEC_FUND_BATCH_PER_RUN, PRICES_FX_MIN_SECONDS, COLLECTOR_SAFE_STOP_SECONDS, NONSEC_PIT_COMMIT_EVERY = 1.0, 12_000, 120, 75, 300.0, 1650.0, 25; LEOPOLD_13F_MIN_SECONDS, LEOPOLD_13F_MAX_REQUESTS, LEOPOLD_13F_MAX_RPS, LEOPOLD_13F_RETRY_HOURS = 300.0, 400, 4.0, 6.0; SEC_FILINGS_MIN_SECONDS, SEC_FILINGS_MAX_REQUESTS, SEC_FILINGS_FAILURES_MAX = 120.0, 800, 3; _FPI_CURRENCY = FPI_CURRENCY = {"TSM": "TWD", "ASX": "TWD", "CCJ": "CAD"}
_utc_now, _iso, _parse_utc, _canon_bytes, _sha256_bytes, _assert_inside, atomic_write_bytes, _req = (lambda: cp.utc_now(floor_sec=True)), cp.utc_iso, (lambda r: cp.parse_utc_iso(r, strict_z=True)), cp.canon_bytes, cp.sha256_hex, cp.assert_inside, cp.atomic_write_bytes, cp.req; atomic_write_json, companyfacts_cache_dir, _rj = (lambda p, v: cp.atomic_write_json(p, v, newline=True)), (lambda root: Path(root).resolve().parent / COMPANYFACTS_CACHE_DIRNAME / "sec_companyfacts"), cp.rjson
_try = lambda fn, default=None, exc=(OSError, ValueError, KeyError, TypeError): cp.try_do(fn, default, exc)
_sec_base_dir = lambda runtime, cache_dir: (lambda bd: (_req(bd != runtime and runtime not in bd.parents, "SEC_CACHE_INSIDE_RUNTIME"), bd)[1])(Path(cache_dir).resolve() if cache_dir is not None else companyfacts_cache_dir(runtime))
class _NoRedir(urllib.request.HTTPRedirectHandler):
    def __init__(self, check: Any) -> None: self._check = check
    def redirect_request(self, req, fp, code, msg, headers, newurl): (self._check(newurl) if callable(self._check) else (_ for _ in ()).throw(ValueError(self._check))); return super().redirect_request(req, fp, code, msg, headers, newurl)
_no_redirect_opener = lambda check: urllib.request.build_opener(_NoRedir(check))
def _make_sec_get(check_url: Callable[[Any], None], *, err_redir: str, err_size: str, max_bytes: int, timeout: float = 45.0, pace: float | None = None) -> Callable[[str], bytes]:
    from core_primitives import sec_identity_headers; headers, opener = sec_identity_headers(), _no_redirect_opener(err_redir)
    def fetch(url: str) -> bytes:
        check_url(urlparse(url)); (time.sleep(pace) if pace is not None else None)
        with opener.open(urllib.request.Request(url, headers=headers), timeout=timeout) as r: return cp.read_bounded_stream(r, max_bytes, err=err_size, exc_cls=ValueError)
    return fetch
def prune_companyfacts_cache(ciks_dir: Path, entries: dict[str, Any], now: datetime, *, max_bytes: int = SEC_CACHE_MAX_BYTES, max_age_days: float = SEC_CACHE_MAX_AGE_DAYS, keep: frozenset[str] = frozenset()) -> dict[str, int]:
    rows, now_ts, kept, rem_age, rem_sz = sorted(((it.stat().st_mtime, it.stat().st_size, it, m.group(1)) for it in Path(ciks_dir).iterdir() if (m := _CIK_FILE_RE.fullmatch(it.name)) and it.is_file() and not it.is_symlink()), key=lambda r: r[0]), now.timestamp(), [], 0, 0
    for row in rows: (row[2].unlink(), entries.pop(row[3], None), rem_age := rem_age + 1) if now_ts - row[0] > max_age_days * 86400.0 else kept.append(row)
    total = sum(r[1] for r in kept)
    for row in kept:
        if total <= max_bytes: break
        if row[3] not in keep: row[2].unlink(); entries.pop(row[3], None); total -= row[1]; rem_sz += 1
    return {"removed_age": rem_age, "removed_size": rem_sz, "bytes": max(total, 0)}
cache_path = lambda root, name: (_req(_NAME_RE.fullmatch(name), "OFFSLOT_COLLECTOR_NAME_INVALID"), _assert_inside(root, Path(root) / "data/cache" / name / "latest.json"))[1]; write_stamped_cache = lambda root, name, payload, *, now=None, max_age_hours=None, source_meta=None: (_req((age_limit := float(max_age_hours if max_age_hours is not None else COLLECTOR_SPECS.get(name, {}).get("max_age_hours", 24.0))) > 0, "OFFSLOT_MAX_AGE_INVALID"), target := cache_path(root, name), atomic_write_json(target, {"schema": CACHE_SCHEMA, "collector": name, "collected_at": _iso(now or _utc_now()), "max_age_hours": age_limit, "payload_sha256": _sha256_bytes(_canon_bytes(payload)), "payload": payload, **({"meta": source_meta} if source_meta is not None else {})}), target)[3]
def _load_fresh(root: Path, name: str, now: datetime | None, max_age_hours: float | None, ignore_age: bool) -> dict[str, Any] | None:
    if not (target := cache_path(root, name)).is_file() or not isinstance(doc := _rj(target), dict) or doc.get("schema") != CACHE_SCHEMA or doc.get("collector") != name or "payload" not in doc or (collected := _parse_utc(doc.get("collected_at"))) is None or not isinstance(declared_age := doc.get("max_age_hours"), (int, float)) or isinstance(declared_age, bool) or declared_age <= 0: return None
    effective, age_sec = float(declared_age) if max_age_hours is None else min(float(declared_age), float(max_age_hours)), ((now or _utc_now()).astimezone(timezone.utc) - collected).total_seconds(); return None if effective <= 0 or age_sec < -300 or (not ignore_age and age_sec > effective * 3600.0) else doc if isinstance(doc.get("payload_sha256"), str) and doc["payload_sha256"] == _sha256_bytes(_canon_bytes(doc["payload"])) else None
load_fresh_cache = lambda root, name, now=None, *, max_age_hours=None, ignore_age=False: _try(lambda: _load_fresh(root, name, now, max_age_hours, ignore_age), None, (OSError, ValueError, TypeError, KeyError, UnicodeError))
_doc_cache_path, _near_seal_slot = (lambda root, name: cache_path(root, "prices") if name == "prices_fx" else _assert_inside(root, Path(root) / "data/cache/leopold_13f_t10_latest.json")), (lambda ref_now, elapsed_sec=0.0, lead_minutes=15.0: (lambda cur, base: any(0.0 < ((base + timedelta(days=d, hours=h)) - cur).total_seconds() < lead_minutes * 60.0 for d in (0, 1) for h in cadence.UTC_SLOTS))(cadence.utc(ref_now) + timedelta(seconds=max(0.0, elapsed_sec)), (cadence.utc(ref_now) + timedelta(seconds=max(0.0, elapsed_sec))).replace(hour=0, minute=0, second=0, microsecond=0)))
_safe_stop = lambda started, ref_now, clock_fn, deadline=None, *, cur=None: (lambda cur_v: (started.__setitem__(0, cur_v) if isinstance(started, list) and started[0] is None else None, (elapsed := cur_v - (started[0] if isinstance(started, list) else started)) >= COLLECTOR_SAFE_STOP_SECONDS or (deadline is not None and cur_v >= deadline) or _near_seal_slot(ref_now, elapsed))[1])(clock_fn() if cur is None else cur)
_is_http_429, stall_next, fail_reason = (lambda err: (isinstance(err, urllib.error.HTTPError) and err.code == 429) or getattr(err, "code", None) == 429 or (isinstance(err, RuntimeError) and "429" in str(err))), (lambda prev, now, failed, records, busy: (lambda p: (lambda streak: {"failed_streak": streak + 1 if failed > 0 else (streak if busy else 0), "records": records, "records_since": p.get("records_since") if p.get("records") == records and _parse_utc(p.get("records_since")) else _iso(now)})(int(p.get("failed_streak") or 0)))(prev if isinstance(prev, dict) else {})), (lambda err: (f"HTTP_{err.code}", not (400 <= err.code < 500 and err.code not in (403, 429))) if isinstance(err, urllib.error.HTTPError) else (type(err).__name__, isinstance(err, OSError)))
fail_record = lambda fails, key, reason, retryable, now: (lambda day, old: (fails.__setitem__(key, {"reason": reason, "first": old.get("first", day), "last": day, "count": int(old.get("count") or 0) + 1, "retry": retryable} if isinstance(old, dict) and old.get("reason") == reason else {"reason": reason, "first": day, "last": day, "count": 1, "retry": retryable}), [fails.pop(k, None) for k in sorted(fails, key=lambda k: (not fails[k].get("retry", True), str(fails[k].get("last"))))[: max(0, len(fails) - PIT_FAIL_CAP)]]))(now.date().isoformat(), fails.get(key)) and None
fail_quarantined = lambda rec: isinstance(rec, dict) and int(rec.get("count") or 0) >= PIT_QUARANTINE_RUNS and not rec.get("retry", True)
stale_lines = lambda root, now: [] if not isinstance(stall := (payload := ((load_fresh_cache(root, "sec_companyfacts", now, ignore_age=True) or {}).get("payload")) or {}).get("stall"), dict) else [*([f"STALE sec_companyfacts: failed > 0 for {stall['failed_streak']} consecutive runs"] if int(stall.get("failed_streak") or 0) >= STALL_FAILED_RUNS else []), *([f"STALE sec_companyfacts: PIT records unchanged at {stall.get('records')} of {payload.get('universe_count')} for {STALL_RECORDS_HOURS:g} h or more"] if (since := _parse_utc(stall.get("records_since"))) and (now - since).total_seconds() >= STALL_RECORDS_HOURS * 3600.0 and int(stall.get("records") or 0) + int(payload.get("quarantined_uncovered") or 0) < int(payload.get("universe_count") or 0) else [])]
_doc_fresh_within, offline_fresh, _is_fresh_for_refresh = (lambda target, now, hours, allow_future=False: (stamp := _try(lambda: _parse_utc(_rj(target).get("generated_at")), None, (OSError, ValueError))) is not None and (-300.0 if allow_future else 0.0) <= (now - stamp).total_seconds() < hours * 3600.0), (lambda root, name, now: load_fresh_cache(root, name, now) is not None if name not in ("prices_fx", "leopold_13f") else _doc_fresh_within(_doc_cache_path(root, name), now, COLLECTOR_SPECS[name]["max_age_hours"], allow_future=True)), (lambda root, name, now, refresh_hours: refresh_hours > 0 and load_fresh_cache(root, name, now, max_age_hours=refresh_hours) is not None)
class SecRateLimiter:
    def __init__(self, max_rps: float = DEFAULT_SEC_RPS, *, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep) -> None: _req(not isinstance(max_rps, bool) and isinstance(max_rps, (int, float)) and 0 < max_rps <= MAX_SEC_RPS, "SEC_RATE_LIMIT_EXCEEDED"); self.max_rps, self.min_interval, self._clock, self._sleep, self._last_at, self.requests = float(max_rps), 1.0 / float(max_rps), clock_fn, sleep_fn, None, 0
    def acquire(self) -> float:
        now, waited = self._clock(), 0.0
        if self._last_at is not None and (gap := self.min_interval - (now - self._last_at)) > 0: self._sleep(gap); waited, now = gap, self._clock()
        self._last_at = now; self.requests += 1; return waited
_collector_env, _run_subprocess = (lambda: (env := dict(os.environ) | {"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}, _reg := (lambda var: (lambda k: v if isinstance(v := __import__("winreg").QueryValueEx(k, var)[0], str) and v else None)(__import__("winreg").OpenKey(__import__("winreg").HKEY_CURRENT_USER, "Environment"))), [env.__setitem__(var, val) for var in ("SEC_CONTACT_EMAIL", "SEC_CORE_USER_AGENT", "SEC_USER_AGENT") if not env.get(var) and (val := _try(lambda v=var: _reg(v), None, (ImportError, OSError, ValueError)))], env)[3]), (lambda cmd, cwd, timeout, env: subprocess.run(cmd, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", timeout=timeout, env=env).returncode)
def _run_subproc_collector(root: Path, now: datetime, name: str, rel_native: str, script: str, prefix_args: tuple[str, ...], count_key: str | None, *, runner: Callable[[list[str], Path, int, dict[str, str]], int], force: bool) -> dict[str, Any]:
    spec = COLLECTOR_SPECS[name]; cfg_stale = False
    if name == "macro_industry" and not force and (cfg_p := root / "config" / "industry-rotation-v1.json").is_file():
        import industry_rotation as ir; pay = _old_payload(root, name, now)
        cfg_stale = not isinstance(pay, dict) or pay.get("config_sha256") != ir.config_sha256(ir.load_config(cfg_p))
    if not force and not cfg_stale and _is_fresh_for_refresh(root, name, now, spec["refresh_hours"]): return {"collector": name, "status": "SKIPPED_FRESH"}
    native = _assert_inside(root, root / rel_native); native.parent.mkdir(parents=True, exist_ok=True)
    if (code := runner([sys.executable, "-B", str(root / "scripts" / script), *prefix_args, "--if-older-than-hours", "0" if (force or cfg_stale) else str(spec["refresh_hours"]), "--output", str(native)], root, int(spec["timeout_seconds"]), _collector_env())) != 0 or not native.is_file(): return {"collector": name, "status": "FAILED", "exit_code": code}
    payload = _rj(native); write_stamped_cache(root, name, payload, now=now, max_age_hours=spec["max_age_hours"], source_meta={"native_relative": rel_native}); return {"collector": name, "status": "OK", **({count_key: len(payload.get(count_key, {} if count_key == "names" else []))} if count_key else {})}
collect_macro_industry, collect_public_events, collect_zh_names = (lambda root, now, *, runner=_run_subprocess, force=False: _run_subproc_collector(root, now, "macro_industry", "data/v342-macro/industry_rotation_latest.json", "industry_rotation.py", ("--refresh",), None, runner=runner, force=force)), (lambda root, now, *, runner=_run_subprocess, force=False: _run_subproc_collector(root, now, "public_events", "data/cache/public_event_research_latest.json", "industry_rotation.py", ("--public-events", "--refresh-sec"), "events", runner=runner, force=force)), (lambda root, now, *, runner=_run_subprocess, force=False: _run_subproc_collector(root, now, "zh_names", "data/cache/zh_names_latest.json", "build_identity_shards.py", ("--zh-names",), "names", runner=runner, force=force))
def collect_identity_shards(root: Path, now: datetime, *, runner: Callable[[list[str], Path, int, dict[str, str]], int] = _run_subprocess, force: bool = False) -> dict[str, Any]:
    spec, cached, native = COLLECTOR_SPECS["identity_shards"], load_fresh_cache(root, "identity_shards", now), _assert_inside(root, root / "data/cache/identity_shards_latest.json")
    if not force and _is_fresh_for_refresh(root, "identity_shards", now, DEGRADED_RETRY_HOURS if bool(cached and cached["payload"].get("degraded")) else spec["refresh_hours"]): return {"collector": "identity_shards", "status": "SKIPPED_FRESH"}
    native.parent.mkdir(parents=True, exist_ok=True)
    if (code := runner([sys.executable, "-B", str(root / "scripts/build_identity_shards.py"), "--if-older-than-hours", str(spec["refresh_hours"]), "--output", str(native)], root, int(spec["timeout_seconds"]), _collector_env())) not in (0, 2) or not native.is_file(): return {"collector": "identity_shards", "status": "FAILED", "exit_code": code}
    doc = json.loads(raw := native.read_bytes()); meta = {"schema": doc.get("schema"), "generated_at": doc.get("generated_at"), "records": doc.get("records", 0), "symbol_shards": len(doc.get("symbol_shards", {})), "name_shards": len(doc.get("name_shards", {})), "token_shards": len(doc.get("token_shards", {})), "degraded": code == 2, "degraded_feeds": doc.get("degraded_feeds", []), "native_sha256": _sha256_bytes(raw)}; write_stamped_cache(root, "identity_shards", meta, now=now, max_age_hours=spec["max_age_hours"], source_meta={"native_relative": "data/cache/identity_shards_latest.json"}); return {"collector": "identity_shards", "status": "OK"} if code != 2 else ({"collector": "identity_shards", "status": "DEGRADED_US_FALLBACK+DEGRADED_FEEDS" if any(f.get("fallback_for") for f in doc.get("feeds", [])) else "DEGRADED_FEEDS", "reason": ",".join(meta["degraded_feeds"])} if meta["degraded_feeds"] else {"collector": "identity_shards", "status": "DEGRADED_US_FALLBACK"})
parse_sec_universe = lambda raw: (doc := json.loads(raw.decode("utf-8")), _req(isinstance(doc, dict) and not (isinstance(doc.get("fields"), list) and isinstance(doc.get("data"), list) and not {"cik", "ticker", "name"}.issubset(doc["fields"])), "SEC_UNIVERSE_SCHEMA_INVALID"), by_cik := {}, [(entry := by_cik.setdefault(cik, {"cik": cik, "tickers": [], "name": name, "exchange": exchange}), ticker not in entry["tickers"] and entry["tickers"].append(ticker)) for cik, ticker, name, exchange in cp.iter_sec_tickers(doc) if cik > 0 and ticker], [{**by_cik[c], "tickers": sorted(by_cik[c]["tickers"])} for c in sorted(by_cik)])[4]
sec_http_fetcher = lambda: _make_sec_get(lambda p: _req(p.scheme == "https" and p.hostname in ALLOWED_SEC_HOSTS and p.port in (None, 443) and not (p.username or p.password or p.fragment or p.query), "SEC_URL_REFUSED"), err_redir="SEC_REDIRECT_REFUSED", err_size="SEC_PAYLOAD_TOO_LARGE", max_bytes=SEC_MAX_PAYLOAD_BYTES)
_old_payload, _sec_ctx, _fresh_24h = (lambda root, name, now: p if (c := load_fresh_cache(root, name, now, ignore_age=True)) and isinstance(p := c.get("payload"), dict) else {}), (lambda root, limiter, max_rps, cache_dir: (lambda rate, runtime: (_req(rate.max_rps <= MAX_SEC_RPS, "SEC_RATE_LIMIT_EXCEEDED"), (runtime, _sec_base_dir(runtime, cache_dir), rate))[1])(limiter or SecRateLimiter(max_rps=max_rps), Path(root).resolve())), (lambda path, now: path.is_file() and 0 <= (now - datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)).total_seconds() < 24 * 3600)
def _refresh_24h_file(path: Path, url: str, locked_fetch: Callable[[str], bytes], now: datetime, *, allow_cached: bool = False) -> bool:
    if _fresh_24h(path, now): return True
    try: atomic_write_bytes(path, locked_fetch(url)); return True
    except sec_lock.SecLockBusy: return False
    except (OSError, ValueError):
        if allow_cached and path.is_file(): return True
        raise
def _locked_sec_call(runtime: Path, rate: SecRateLimiter, fetch_fn: Callable[[str], bytes], wait_s: float, *, max_req: int | None = None, err: str = "", deadline: float | None = None, clock_fn: Callable[[], float] | None = None, sec_only: bool = False, counter: dict[str, int] | None = None) -> Callable[[str], bytes]:
    def locked_fetch(url: str) -> bytes:
        if (max_req is not None and (counter["requests"] if counter is not None else rate.requests) >= max_req) or (deadline is not None and clock_fn is not None and clock_fn() >= deadline): raise TimeoutError(err)
        (counter.__setitem__("requests", counter["requests"] + 1) if counter is not None else None); rate.acquire()
        if sec_only and not (urlparse(url).hostname or "").endswith("sec.gov"): return fetch_fn(url)
        with sec_lock.sec_fair_access(runtime, wait_seconds=wait_s): return fetch_fn(url)
    return locked_fetch
def collect_sec_bulk(root: Path, now: datetime, *, opener: Any = None, force: bool = False, cache_dir: Path | None = None, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, max_members: int | None = None) -> dict[str, Any]:
    spec, runtime = COLLECTOR_SPECS["sec_bulk"], Path(root).resolve()
    if not force and _is_fresh_for_refresh(runtime, "sec_bulk", now, spec["refresh_hours"]): return {"collector": "sec_bulk", "status": "SKIPPED_FRESH"}
    import global_universe as gps; base_dir, pit_dir = _sec_base_dir(runtime, cache_dir), _sec_base_dir(runtime, cache_dir).parent / "sec_pit"
    try: dl = download_companyfacts_zip(base_dir, opener=opener, force=force, lock_path=runtime / BULK_LOCK_REL)
    except sec_lock.SecLockBusy: return {"collector": "sec_bulk", "status": "SKIPPED_SEC_BUSY"}
    tmap, conn = _try(lambda: {it["cik"]: it["tickers"][0] for it in parse_sec_universe((base_dir / "company_tickers.json").read_bytes()) if it.get("tickers")}), _try(lambda: gps.connect(runtime / gps.DEFAULT_REL), None, (ValueError, OSError, gps.sqlite3.Error))
    try: res = stream_ingest_zip(Path(dl["zip_path"]), pit_dir, pit_conn=conn, manifest_path=base_dir / MANIFEST_NAME, cik_symbols=tmap, today=now.date(), max_members=max_members, deadline=deadline, clock_fn=clock_fn, force=force)
    finally: _pit_write_close(conn, [], gps.upsert_fundamentals, gps)
    (write_stamped_cache(runtime, "sec_bulk", {"download": dl["status"], **{k: res[k] for k in ("written", "failed", "total_members", "currency_quarantined")}}, now=now, max_age_hours=spec["max_age_hours"]) if res.get("completed") else None); return {"collector": "sec_bulk", **res, "download": dl["status"]}
def collect_sec_companyfacts(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, limiter: SecRateLimiter | None = None, batch_size: int = DEFAULT_SEC_BATCH_SIZE, max_rps: float = DEFAULT_SEC_RPS, item_ttl_hours: float = 168.0, cache_dir: Path | None = None, cache_max_bytes: int = SEC_CACHE_MAX_BYTES, cache_max_age_days: float = SEC_CACHE_MAX_AGE_DAYS, lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    _req(0 < batch_size <= 2000, "SEC_BATCH_SIZE_INVALID"); runtime, base_dir, rate = _sec_ctx(root, limiter, max_rps, cache_dir); ciks_dir, tickers_file = _assert_inside(base_dir, base_dir / "ciks"), _assert_inside(base_dir, base_dir / "company_tickers.json"); ciks_dir.mkdir(parents=True, exist_ok=True); locked_fetch = _locked_sec_call(runtime, rate, fetch or sec_http_fetcher(), lock_wait_seconds)
    if not _refresh_24h_file(tickers_file, SEC_TICKERS_URL, locked_fetch, now): return {"collector": "sec_companyfacts", "status": "SKIPPED_SEC_BUSY"}
    _req(universe := parse_sec_universe(tickers_file.read_bytes()), "SEC_UNIVERSE_EMPTY")
    import core_primitives as active_pool, build_identity_shards as sec_full_index, global_universe as pit_store; n_current, known = len(universe), {it["cik"] for it in universe}; universe += [{"cik": c, "tickers": [], "name": h["name"], "exchange": ""} for c, h in sorted(sec_full_index.load_cached(cache_path(runtime, "universe_prices").parent / "fullindex", now.date()).items(), key=lambda kv: kv[1]["lf"], reverse=True) if c not in known]; ppay = _old_payload(root, "sec_companyfacts", now); prev_entries, cursor = (dict(ppay["ciks"]) if isinstance(ppay.get("ciks"), dict) else {}), (ppay["cursor"] % len(universe) if isinstance(ppay.get("cursor"), int) and ppay["cursor"] >= 0 else 0); prev_stall, total, fetched = ppay.get("stall"), len(universe), 0; cohort = _try(lambda: set(active_pool.symbols(runtime)), set); queue = [n for n, e in enumerate(universe) if cohort.intersection(e["tickers"])]; keep, pit_dir, have, pit_written, pit_failed, stale_ts, v1_cohort = frozenset(f"{universe[n]['cik']:010d}" for n in queue), base_dir.parent / "sec_pit", {}, 0, 0, now.timestamp() - pit_store.REFRESH_DAYS * 86400.0, set()
    try: have, listed = pit_store.listing(pit_dir), _try(lambda: {x["cik"] for x in pit_store.parse_exchange_lines((base_dir / "company_tickers_exchange.json").read_bytes()) if x["exchange"].lower() in pit_store.US_EXCHANGES}, None, (OSError, ValueError)); v1_cohort = {c for n in queue if (c := universe[n]["cik"]) in have and not (ciks_dir / f"CIK{c:010d}.json").is_file() and pit_store.read(pit_dir, c, min_version=pit_store.VERSION) is None}; queue = sorted(queue, key=lambda n: universe[n]["cik"] not in v1_cohort) if v1_cohort else queue; queued = set(queue); queue += sorted((n for n in range(total) if universe[n]["cik"] not in have and n not in queued), key=lambda n: (n >= n_current, listed is not None and universe[n]["cik"] not in listed, n if n >= n_current else universe[n]["cik"])); queue += sorted((n for n in range(total) if have.get(universe[n]["cik"], stale_ts) < stale_ts and n not in queued), key=lambda n: have[universe[n]["cik"]]); pit_error = None
    except Exception as err: pit_error = type(err).__name__
    empty, fails = {k: v for k, v in (ppay.get("empty") or {}).items() if v >= (now - timedelta(days=pit_store.REFRESH_DAYS)).date().isoformat()}, {k: v for k, v in (ppay.get("fails") or {}).items() if isinstance(v, dict)}; quarantine_from = (now - timedelta(days=PIT_QUARANTINE_DAYS)).date().isoformat(); quarantined = {k for k, v in fails.items() if fail_quarantined(v) and str(v.get("last")) > quarantine_from}; stats, run_fails, ttl_seconds, started = [0, 0, 0, False, 0], {}, item_ttl_hours * 3600.0, [None]
    def pit_write(doc: dict[str, Any], cik: int, file: Path) -> bool:
        nonlocal pit_written, pit_failed
        try: pit_store.write(pit_dir, pit_store.record(doc, cik, now.date(), file.stat().st_mtime_ns)); have[cik] = now.timestamp(); pit_written += 1; return True
        except Exception: pit_failed += 1; return False
    while (queue or stats[2] < total) and fetched + stats[4] < batch_size and not _safe_stop(started, now, clock_fn, deadline):
        index, rotating = (queue.pop(0), False) if queue else (cursor, True); item = universe[index]; cik, cik_key = item["cik"], f"{item['cik']:010d}"; cik_file, meta = _assert_inside(base_dir, ciks_dir / f"CIK{cik_key}.json"), prev_entries.get(cik_key); fresh = (cik not in v1_cohort and ((isinstance(meta, dict) and cik_file.is_file() and (stamp := _parse_utc(meta.get("collected_at"))) is not None and 0 <= (now - stamp).total_seconds() < ttl_seconds) or (cik_key in empty or (not item["tickers"] and have.get(cik, 0.0) >= stale_ts)))) or cik_key in quarantined or cik_key in run_fails
        if fresh:
            stats[0] += 1
            if (cik not in have or (cik_file.is_file() and pit_store.read(pit_dir, cik, min_version=pit_store.VERSION) is None)) and not _try(lambda cf=cik_file, c=cik: pit_write(_rj(cf), c, cf), False, (OSError, ValueError, UnicodeError)): pit_failed += 1
        else:
            try: raw = locked_fetch(SEC_COMPANYFACTS_URL.format(cik=cik)); parsed = json.loads(raw.decode("utf-8")); _req(isinstance(parsed, dict) and int(parsed.get("cik", -1)) == cik, "SEC_COMPANYFACTS_CIK_MISMATCH"); atomic_write_bytes(cik_file, raw); recorded = pit_write(parsed, cik, cik_file); (prev_entries.__setitem__(cik_key, {"cik": cik, "tickers": item["tickers"], "collected_at": _iso(now), "sha256": _sha256_bytes(raw), "bytes": len(raw)}) if item["tickers"] else (cik_file.unlink(missing_ok=True) if recorded else empty.__setitem__(cik_key, now.date().isoformat()))); fetched += 1; fails.pop(cik_key, None); run_fails.pop(cik_key, None)
            except sec_lock.SecLockBusy: stats[3] = True; break
            except urllib.error.HTTPError as err:
                if err.code != 404: run_fails[cik_key] = fail_reason(err)
                else: fails.pop(cik_key, None); run_fails.pop(cik_key, None); stats[4] += 1; empty[cik_key] = now.date().isoformat(); pit_failed += int(_try(lambda: (pit_store.write(pit_dir, {"v": pit_store.VERSION, "cik": cik, "at": now.date().isoformat(), "m": None, "i": [], "r": {}, "c": None, "facts": {}}), have.__setitem__(cik, now.timestamp()), False)[2], True, OSError))
            except (OSError, ValueError, TypeError, KeyError, UnicodeError) as err: run_fails[cik_key] = fail_reason(err)
        if rotating: cursor = (cursor + 1) % total; stats[2] += 1
    skipped_fresh, failed, _, busy, not_found = stats; today, n_new = now.date().isoformat(), len(run_fails); ok_day = today if fetched + not_found > 0 else str(ppay.get("ok_day") or ""); skip_rec = n_new >= 20 or (n_new >= 3 and n_new * 10 >= rate.requests); [((fail_record(fails, key, reason, retry or ok_day < (fails.get(key) or {}).get("first", today), now)), stats.__setitem__(1, stats[1] + int(not fail_quarantined(fails.get(key))))) for key, (reason, retry) in (() if skip_rec else run_fails.items())]; failed = stats[1] + (n_new if skip_rec else 0); quar_keys, pruned = [k for k, v in fails.items() if fail_quarantined(v) and str(v.get("last")) > quarantine_from], prune_companyfacts_cache(ciks_dir, prev_entries, now, max_bytes=cache_max_bytes, max_age_days=cache_max_age_days, keep=keep); payload = {"universe_count": total, "cached_count": len(prev_entries), "cache_pruned": pruned, "pit": {"written": pit_written, "failed": pit_failed, "records": len(have)}, "stall": stall_next(prev_stall, now, failed, len(have), busy), "empty": empty, "fails": fails, "ok_day": ok_day, "quarantined_uncovered": sum(1 for k in quar_keys if int(k) not in have), "quarantined": len(quar_keys), "cursor": cursor, "max_rps": rate.max_rps, "batch_size": batch_size, "last_run": {"fetched": fetched, "skipped_fresh": skipped_fresh, "failed": failed, "requests": rate.requests}, "ciks": prev_entries}; write_stamped_cache(root, "sec_companyfacts", payload, now=now, max_age_hours=COLLECTOR_SPECS["sec_companyfacts"]["max_age_hours"], source_meta={"tickers_source": SEC_TICKERS_URL, "max_rps": rate.max_rps}); return {"collector": "sec_companyfacts", "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if failed == 0 else "PARTIAL"), "universe_count": total, "cached_count": len(prev_entries), "fetched": fetched, "skipped_fresh": skipped_fresh, "failed": failed, "quarantined": len(quar_keys), "pit_written": pit_written, "pit_failed": pit_failed, **({"pit_error": pit_error} if pit_error else {}), "max_rps": rate.max_rps}
_universe_save = lambda root, now, state, base_dir, universe_count, complete: (lambda t11: (summary := t11.summary(state["records"], universe_count), write_stamped_cache(root, "sec_universe", {**state, "summary": summary, "complete": complete, "mapping_sha256": t11.mapping_sha256(), "gate": t11.gate(summary, (state.get("receipt") or {}).get("anchor_audit") or {})}, now=now, max_age_hours=COLLECTOR_SPECS["sec_universe"]["max_age_hours"], source_meta={"tickers_source": SEC_TICKERS_URL, "max_rps": DEFAULT_SEC_RPS}))[1])(__import__("global_universe"))
def collect_sec_universe(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, limiter: SecRateLimiter | None = None, max_rps: float = DEFAULT_SEC_RPS, cache_dir: Path | None = None, lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, force: bool = False, max_items: int | None = None, macro: dict[str, Any] | None = None) -> dict[str, Any]:
    import global_universe as t11; runtime, base_dir, rate = _sec_ctx(root, limiter, max_rps, cache_dir); tickers_file = base_dir / "company_tickers.json"; locked_fetch = _locked_sec_call(runtime, rate, fetch or sec_http_fetcher(), lock_wait_seconds)
    if not _refresh_24h_file(tickers_file, SEC_TICKERS_URL, locked_fetch, now, allow_cached=True): return {"collector": "sec_universe", "status": "SKIPPED_SEC_BUSY"}
    universe, ppay = parse_sec_universe(tickers_file.read_bytes()), _old_payload(root, "sec_universe", now); state: dict[str, Any] = {"records": dict(ppay.get("records", {})), **({"rotation": ppay["rotation"]} if ppay.get("rotation") else {})}; records, day, floor = state["records"], now.date().isoformat(), (now - timedelta(days=UNIVERSE_RECORD_MAX_AGE_DAYS)).date().isoformat()
    if not (todo := sorted((it for it in universe if force or not records.get(f"{it['cik']:010d}") or (records[f"{it['cik']:010d}"].get("u") or "") < floor), key=lambda it: ((records.get(f"{it['cik']:010d}") or {}).get("u") or "", it["cik"]))): return {"collector": "sec_universe", "status": "SKIPPED_FRESH", "universe": len(universe), "records": len(records)}
    mapping, ciks_dir, done, failed, texts, busy, started = t11.load_mapping(), base_dir / "ciks", 0, 0, 0, False, [None]
    for item in todo:
        if _safe_stop(started, now, clock_fn, deadline) or (max_items is not None and done >= max_items): break
        cik, key = item["cik"], f"{item['cik']:010d}"
        try: subs = json.loads(locked_fetch(SEC_SUBMISSIONS_URL.format(cik=cik)).decode("utf-8")); _req(int(subs.get("cik", -1)) == cik, "SEC_SUBMISSIONS_CIK_MISMATCH")
        except sec_lock.SecLockBusy: busy = True; break
        except (OSError, ValueError, TypeError, KeyError, UnicodeError): old = records.get(key) or {}; fails = int(old.get("f", 0)) + 1; records[key] = {**old, "f": fails} if old.get("st") not in (None, "FETCH_FAILED", "NO_SUBMISSIONS") and fails < UNIVERSE_FAILURES_MAX else {"c": cik, "t": item["tickers"][0] if item["tickers"] else None, "n": item["name"][:40], "s": None, "l": None, "b": None, "h": 0, "sc": 0.0, "sb": "NO_REVENUE_BASIS", "q": None, "y": None, "stale": False, "st": "NO_SUBMISSIONS" if fails >= UNIVERSE_FAILURES_MAX else "FETCH_FAILED", "f": fails, "u": day if fails >= UNIVERSE_FAILURES_MAX else None}; failed += 1; continue
        sic = str(subs.get("sic") or "") or None; facts = cp.safe_read_json(ciks_dir / f"CIK{key}.json") or ({"cik": cik, "facts": pit_rec["facts"]} if (pit_rec := t11.read(base_dir.parent / "sec_pit", cik)) and isinstance(pit_rec.get("facts"), dict) else None); metrics, text = t11.facts_metrics(facts if isinstance(facts, dict) else None, cik, now.date()), None
        if t11.needs_text(sic, metrics, mapping) and (hit := next(((form, acc, doc) for form, acc, doc in zip(*((subs.get("filings") or {}).get("recent", {}).get(k, []) for k in ("form", "accessionNumber", "primaryDocument"))) if form in UNIVERSE_TEXT_DOCS and doc), None)):
            try: text = t11.item1_text(locked_fetch(f"https://www.sec.gov/Archives/edgar/data/{cik}/{hit[1].replace('-', '')}/{hit[2].rsplit('/', 1)[-1]}")); texts += 1
            except sec_lock.SecLockBusy: busy = True; break
            except (OSError, ValueError, UnicodeError): text = None
        records[key] = t11.build_record(cik, item["tickers"][0] if item["tickers"] else None, str(subs.get("name") or item["name"]), sic, metrics, text, mapping, day); done += 1; (_universe_save(root, now, state, base_dir, len(universe), False) if done % UNIVERSE_SAVE_EVERY == 0 else None)
    complete = not busy and all((r := records.get(f"{i['cik']:010d}")) and (r.get("u") or "") >= floor and r.get("st") != "FETCH_FAILED" for i in universe); state["receipt"] = {"mapping_sha256": t11.mapping_sha256(), "anchor_audit": t11.anchor_audit(records, {t: i["cik"] for i in universe for t in i["tickers"]})}; (state.__setitem__("rotation", t11.advance_from_records(records, ppay.get("rotation"), macro if macro is not None else _macro_payload(root, now), now)) if complete else None); (state.__setitem__("rotation", {k: ({**v, "label": t11.gate(t11.summary(records, len(universe)), state["receipt"]["anchor_audit"])["label"]} if isinstance(v, dict) else v) for k, v in state["rotation"].items()}) if state.get("rotation") else None); _universe_save(root, now, state, base_dir, len(universe), complete); (write_stamped_cache(root, "sec_universe_shards", t11.lookup_shards(records), now=now, max_age_hours=COLLECTOR_SPECS["sec_universe"]["max_age_hours"]) if complete else None); return {"collector": "sec_universe", "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if complete and failed == 0 else "PARTIAL"), "universe": len(universe), "processed": done, "failed": failed, "texts": texts, "remaining": len(todo) - done - failed, "requests": rate.requests, "complete": complete, "max_rps": rate.max_rps}
_pit_write_close = lambda conn, rows, upsert, gps: None if conn is None else ((upsert(conn, rows) if rows else None), gps.close_safely(conn))[1]
def _collect_universe_prices(root: Path, now: datetime, *, fetch: Callable[[str], tuple[bytes, str]] | None = None, sec_fetch: Callable[[str], bytes] | None = None, limiter: SecRateLimiter | None = None, max_rps: float = DEFAULT_SEC_RPS, max_names: int = UNIVERSE_PRICES_MAX_NAMES, min_interval: float = UNIVERSE_PRICES_MIN_INTERVAL, max_seconds: float | None = UNIVERSE_PRICES_MAX_SECONDS, rebuild_seconds: float | None = None, candidate_cap: int = UNIVERSE_PRICES_CANDIDATE_CAP, universe_only: bool = False, cache_dir: Path | None = None, lines_dir: Path | None = None, pit_dir: Path | None = None, lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    import build_price_shards as t05; up, runtime = t05, Path(root).resolve()
    if not universe_only and not t05.price_gate.price_provider_admitted(t05.PROVIDER_ID, runtime, today=now.date()): return {"collector": "universe_prices", "status": "SKIPPED_RIGHTS_GATE", "providers": [t05.PROVIDER_ID]}
    runtime, base_dir, rate = _sec_ctx(root, limiter, max_rps, cache_dir); sec_box, today, day = [sec_fetch], now.date(), now.date().isoformat(); locked_fetch = _locked_sec_call(runtime, rate, lambda u: (sec_box[0] or sec_box.__setitem__(0, sec_http_fetcher()) or sec_box[0])(u), lock_wait_seconds); lines_file = (Path(lines_dir).resolve() if lines_dir is not None else base_dir) / "company_tickers_exchange.json"
    if not _refresh_24h_file(lines_file, SEC_TICKERS_EXCHANGE_URL, locked_fetch, now, allow_cached=True): return {"collector": "universe_prices", "status": "SKIPPED_SEC_BUSY"}
    state: dict[str, Any] = dict(_old_payload(runtime, "universe_prices", now)); names, terms, uni, started = state.setdefault("names", {}), state.setdefault("terms", {}), state.get("universe"), clock_fn(); rebuilt = universe_only or not uni or (today - date.fromisoformat(uni["asof"])).days >= UNIVERSE_PRICES_UNIVERSE_DAYS; out_of_time = lambda: _safe_stop(started, now, clock_fn, deadline, cur=(cur := clock_fn())) or (max_seconds is not None and cur - started >= max_seconds); save = lambda: (state.__setitem__("settle", {k: v for k, v in up.settle(state["universe"]["members"], names, today, terms).items() if k != "eligible_rows"}), write_stamped_cache(runtime, "universe_prices", state, now=now, max_age_hours=COLLECTOR_SPECS["universe_prices"]["max_age_hours"], source_meta={"provider": t05.PROVIDER_ID, "min_interval": min_interval, "kv": False}))[1]
    if rebuilt:
        import core_primitives as active_pool, build_identity_shards as sec_full_index, global_universe as t11
        records, last_tickers = _old_payload(runtime, "sec_universe", now).get("records") or {}, {int(k): v["tickers"][0] for k, v in (_old_payload(runtime, "sec_companyfacts", now).get("ciks") or {}).items() if v.get("tickers")}; last_tickers.update({int(k): r["t"] for k, r in records.items() if r.get("t") and int(k) not in last_tickers}); cohort = _try(lambda: active_pool.symbols(runtime), []); fi_dir = cache_path(runtime, "universe_prices").parent / "fullindex"; index_run = _try(lambda: sec_full_index.refresh(fi_dir, today, now, locked_fetch), {"fetched": 0, "failed": 0, "busy": True}, sec_lock.SecLockBusy); cap_s = min((x for x in (rebuild_seconds if rebuild_seconds is not None else up.REBUILD_MAX_SECONDS, None if deadline is None else max(0.0, deadline - clock_fn()), None if max_seconds is None else max(0.0, max_seconds - (clock_fn() - started))) if x is not None)); built = up.rebuild(lines_file.read_bytes(), base_dir / "ciks", (Path(pit_dir).resolve() if pit_dir is not None else base_dir.parent / "sec_pit"), today, historical=sec_full_index.load_cached(fi_dir, today), sic={int(k): r.get("s") for k, r in records.items()}, last_tickers=last_tickers, names={int(k): r.get("n", "") for k, r in records.items()}, cohort_tickers=cohort, top_ciks=[r["c"] for r in t11.ranked(records)[:up.TOP_N]], cap=candidate_cap, max_seconds=cap_s, clock_fn=clock_fn, listing={int(k): v.get("xd") or v.get("x301d") for k, v in terms.items() if "xd" in v})
        if built["complete"]: uni = state["universe"] = {k: built[k] for k in ("asof", "receipt", "members")} | {"rebuild_seconds": built["seconds"], "full_index": index_run}; gone = up.prune_bars(cache_path(runtime, "universe_prices").parent / "bars", {t for m in uni["members"] for t in m["lines"]} | set(_global_price_targets(runtime, now)), now.timestamp()); [names.pop(t, None) for t in gone]; uni["bars_pruned"] = len(gone)
        elif not uni: return {"collector": "universe_prices", "status": "PARTIAL_UNIVERSE_SCAN", "scanned": built["scanned"], "remaining": built["remaining"], "seconds": built["seconds"]}
        else: rebuilt = False
    if universe_only:
        if not rebuilt: return {"collector": "universe_prices", "status": "PARTIAL_UNIVERSE_SCAN", "scanned": built["scanned"], "remaining": built["remaining"], "seconds": built["seconds"]}
        save(); return {"collector": "universe_prices", "status": "UNIVERSE_OK", "seconds": built["seconds"], "scanned": built["scanned"], "receipt": uni["receipt"]}
    members = uni["members"]; tickers, plan_todo = sorted(t for m in members for t in m["lines"]), up.plan(members, names, today)
    import core_primitives as ap_mod; hot = _try(lambda: ["NVDA", "MSFT", "AAPL", *(s for s in ap_mod.symbols(runtime) if "." not in s), *(s for s in ap_mod.evicted(runtime, today) if "." not in s)], ["NVDA", "MSFT", "AAPL"]); hot_todo = [t for t in dict.fromkeys(hot) if t in set(plan_todo)]; todo, global_todo, bars_dir = [*hot_todo, *(t for t in plan_todo if t not in set(hot_todo))], [s for s in _global_price_targets(runtime, now) if (names.get(s) or {}).get("u") != day], cache_path(runtime, "universe_prices").parent / "bars"; ended_lookups = lambda: [m for m in members if up.needs_terminal(m, names, today, terms)]
    if not todo and not global_todo and not ended_lookups() and not rebuilt: return {"collector": "universe_prices", "status": "SKIPPED_FRESH", "lines": len(tickers)}
    yahoo, raw_fetch, done, us_done, failed, lookups, global_done, busy, streak_429 = t05.RateLimiter(min_interval, sleep_fn=sleep_fn), fetch or t05.default_http_fetch, 0, 0, 0, 0, 0, False, 0; _gbox = [streak_429]
    def _guarded_fetch(url: str) -> tuple[bytes, str]:
        try: res = raw_fetch(url); _gbox[0] = 0; return res
        except Exception as exc: _gbox[0] = (_gbox[0] + 1) if _is_http_429(exc) else 0; raise
    px_doc, pit_px_rows, pit_px_syms = _old_payload(runtime, "prices", now), [], 0; px_ccys = {str(k).upper(): t05.normalize_quote_currency(v.get("currency"), "") for k, v in (px_doc.get("symbols") or {}).items() if isinstance(v, dict) and isinstance(v.get("currency"), str) and v.get("currency").strip()}
    import global_universe as gps; pit_conn = _try(lambda: gps.connect(runtime / gps.DEFAULT_REL), None, (ValueError, OSError, gps.sqlite3.Error)) if global_todo else None
    g_cap = int((_try(lambda: _rj(runtime / "config/dynamic-pool-v1.json"), {}).get("candidates") or {}).get("global_price_batch_per_run", GLOBAL_PRICES_BATCH_PER_RUN))
    try:
        for is_global, seq in ((False, todo), (True, global_todo)):
            for t in seq:
                if _gbox[0] >= 3 or (global_done >= g_cap if is_global else us_done >= max_names) or out_of_time(): break
                names[t] = up.refresh(t, names.get(t), bars_dir, _guarded_fetch, yahoo, today, sleep_fn); failed += names[t]["s"] == "FETCH_FAILED"; done += 1; us_done += int(not is_global); global_done += int(is_global)
                if is_global and pit_conn is not None and names[t].get("s") == "OK": ccy = names[t].get("c") or px_ccys.get(t.upper()) or ("GBX" if t.endswith(".L") else t05.symbol_market_currency(t)[1]); pit_px_rows.extend({"symbol": t, "trade_date": f"{(ds := str(b[0]))[:4]}-{ds[4:6]}-{ds[6:8]}", "close": b[1], "adj_close": b[2], "volume": b[3], **({"open": b[4], "high": b[5], "low": b[6]} if len(b) >= 7 else {}), "ccy": ccy} for b in up.load_bars(bars_dir, t)[-260:] if isinstance(b, list) and len(b) >= 4); pit_px_syms += 1; ((gps.upsert_prices(pit_conn, pit_px_rows), pit_px_rows.clear(), pit_px_syms := 0) if pit_px_syms >= NONSEC_PIT_COMMIT_EVERY else None)
                (save() if done % UNIVERSE_PRICES_SAVE_EVERY == 0 else None)
    finally: _pit_write_close(pit_conn, pit_px_rows, gps.upsert_prices, gps)
    for m in ended_lookups():
        if lookups >= UNIVERSE_PRICES_TERMINAL_PER_RUN or out_of_time(): break
        line = next((t for t in m["lines"] if t in names), None)
        try: doc = json.loads(locked_fetch(SEC_SUBMISSIONS_URL.format(cik=m["cik"])).decode("utf-8")); anchor, recent = (names.get(line) or {}).get("last") or m.get("lf"), (doc.get("filings") or {}).get("recent") or {}; reason = up.terminal_reason(recent, date.fromisoformat(anchor) if anchor else None, today, str(doc.get("sic") or "") or None); (terms.__setitem__(f"{m['cik']:010d}", {"term": up.LIVE_OTC if (m.get("own") and any(up.is_live(names[t]) for t in m["lines"] if t in names)) else reason, "xd": up.delisting_day(recent), "x301d": up.item_day(recent, "3.01"), "x103d": up.item_day(recent, "1.03"), "tu": day}) if m.get("bt") else names[line].update(term=reason, x301d=up.item_day(recent, "3.01"), x103d=up.item_day(recent, "1.03"), tu=day)); lookups += 1
        except sec_lock.SecLockBusy: busy = True; break
        except (OSError, ValueError, TypeError, KeyError, UnicodeError): failed += 1; lookups += 1
    save(); receipt = state["settle"]; complete = not busy and receipt["complete"] and us_done >= len(todo) and failed == 0; return {"collector": "universe_prices", "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if complete else "PARTIAL"), "lines": len(tickers), "processed": done, "failed": failed, "remaining": len(todo) - us_done, "terminal_lookups": lookups, "members": receipt["members"], "eligible": receipt["eligible"], "complete": complete, "universe_rebuilt": rebuilt}
def _wrap_collect(name: str, fn: Any, *args: Any, catch_busy: bool = False, **kwargs: Any) -> dict[str, Any]:
    try: return fn(*args, **kwargs)
    except (sec_lock.SecLockBusy if catch_busy else ()): return {"collector": name, "status": "SKIPPED_SEC_BUSY"}
    except Exception as err: return {"collector": name, "status": "FAILED_SOURCE", "error": type(err).__name__}
collect_universe_prices, collect_news_radar = (lambda *a, **kw: _wrap_collect("universe_prices", _collect_universe_prices, *a, catch_busy=True, **kw)), (lambda *a, **kw: _wrap_collect("news_radar", collect, *a, **kw)); _macro_payload = lambda root, now: c["payload"] if (c := load_fresh_cache(root, "macro_industry", now, ignore_age=True)) and isinstance(c.get("payload"), dict) else None
def rights_gate(root: Path, name: str, now: datetime) -> list[str]:
    if not (claims := GATE_CLAIMS.get(name)): return []
    import public_options_provider_gate as gate; policy = gate.load_public_data_policy(Path(root), today=now.date()); return sorted({c[0] for c in claims if gate.public_data_source_admission({"provider_id": c[0], "jurisdiction": c[1], "venue": c[2], "data_kind": c[3], "publication_scope": "public_line_display"}, policy) is not None})
def _sec_6k_observations(t04a: Any, ticker: str, cik: int, filing: dict[str, str], get: Callable[[str], bytes]) -> list[dict[str, Any]]:
    base, names, tried_index = f"https://www.sec.gov/Archives/edgar/data/{cik}/{filing['acc'].replace('-', '')}/", [filing["primary"]], False
    while names:
        if obs := t04a.parse_sec_6k_exhibit(raw := get(url := base + names.pop(0)), filed=filing["filed"], source_url=url, accession=filing["acc"], default_currency=_FPI_CURRENCY.get(ticker, "USD")): return obs
        if tried_index or len(raw) > NONUS_COVER_MAX_BYTES: return []
        tried_index, names = True, [i["name"] for i in json.loads(get(base + "index.json").decode("utf-8")).get("directory", {}).get("item", []) if str(i.get("name", "")).lower().endswith((".htm", ".html")) and "-index" not in i["name"] and i["name"] != filing["primary"]][:NONUS_INDEX_FILES_PER_FILING]
    return []
def collect_nonus_revenue(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, force: bool = False, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep, max_rps: float = NONUS_MAX_RPS) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["nonus_revenue"]
    if not force and _is_fresh_for_refresh(root, "nonus_revenue", now, spec["refresh_hours"]): return {"collector": "nonus_revenue", "status": "SKIPPED_FRESH"}
    t04a = sys.modules[__name__]; limiter, raw, state, runtime = SecRateLimiter(max_rps=max_rps, sleep_fn=sleep_fn), fetch or (lambda u: t04a.fetch_public_bytes(u)[0]), {"requests": 0, "failed": 0}, Path(root).resolve(); get = _locked_sec_call(runtime, limiter, raw, SEC_LOCK_WAIT_SECONDS, max_req=NONUS_MAX_REQUESTS, err="NONUS_BUDGET_EXHAUSTED", deadline=deadline, clock_fn=clock_fn, sec_only=True, counter=state); ledger = _old_payload(root, "nonus_revenue", now); sec6k, tw_months, bases, reasons, results, since, busy = {t: dict(v) for t, v in (ledger.get("sec6k") or {}).items()}, {s: dict(v) for s, v in (ledger.get("tw_months") or {}).items()}, {}, {}, {}, (now.date() - timedelta(days=NONUS_6K_LOOKBACK_DAYS)).isoformat(), False
    for ticker, cik in t04a.fpi_issuers(runtime).items():
        done = sec6k.setdefault(ticker, {})
        try:
            recent, first = json.loads(get(SEC_SUBMISSIONS_URL.format(cik=cik)).decode("utf-8"))["filings"]["recent"], state["requests"]
            for filing in [{"acc": a, "filed": f, "primary": p} for a, form, f, p in zip(recent["accessionNumber"], recent["form"], recent["filingDate"], recent["primaryDocument"]) if form in ("6-K", "6-K/A") and f >= since and p and (a not in done or 0 < done[a].get("failed", 0) < 3)]:
                if len({o["end"] for v in done.values() for o in v.get("obs", [])}) >= NONUS_QUARTERS_WANTED or state["requests"] - first >= NONUS_ISSUER_REQUESTS: break
                try: done[filing["acc"]] = {"filed": filing["filed"], "obs": _sec_6k_observations(t04a, ticker, cik, filing, get)}
                except (sec_lock.SecLockBusy, TimeoutError): raise
                except (OSError, ValueError, KeyError, TypeError, t04a.NonUsSourceError): state["failed"] += 1; done[filing["acc"]] = {"filed": filing["filed"], "obs": [], "failed": done.get(filing["acc"], {}).get("failed", 0) + 1}
        except sec_lock.SecLockBusy: busy = True
        except (TimeoutError, OSError, ValueError, KeyError, TypeError) as err: state["failed"] += 0 if isinstance(err, TimeoutError) else 1
        [done.pop(acc, None) for acc in [a for a, v in done.items() if v.get("filed", "") < since]]; results[ticker] = t04a.build_basis_from_quarters([o for v in done.values() for o in v.get("obs", [])], report_day=now.date(), source_label="SEC 6-K exhibits", source_url=f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type=6-K")
    for source_id, url, suffix in (("TWSE", t04a.TWSE_MONTHLY_URL, ".TW"), ("TPEX", t04a.TPEX_MONTHLY_URL, ".TWO")):
        symbols = [s for s in t04a.tw_issuers(runtime) if s.endswith(suffix)]
        try: feed_raw = get(url); _cache_tw_raw_feed(runtime, source_id, feed_raw); fresh = t04a.parse_tw_monthly_feed(feed_raw, source_id=source_id, source_url=url, symbols=symbols)
        except (TimeoutError, OSError, ValueError, t04a.NonUsSourceError): state["failed"] += 1; fresh = {}
        [tw_months.__setitem__(sym, t04a.merge_monthly_history(tw_months.get(sym), rec["months"])) for sym, rec in fresh.items()]; [results.__setitem__(sym, t04a.aggregate_tw_monthly_to_trend_basis(sym, tw_months.get(sym, {}), report_day=now.date(), source_id=source_id, source_url=url)) for sym in symbols]
    [bases.__setitem__(sym, res["revenue_trend_basis"]) if res.get("status") == "OK" and res.get("revenue_trend_basis") is not None else reasons.__setitem__(sym, str(res.get("reason") or "NO_DATA")) for sym, res in results.items()]; write_stamped_cache(root, "nonus_revenue", {"bases": bases, "reasons": reasons, "sec6k": sec6k, "tw_months": tw_months, "requests": state["requests"], "coverage": t04a.summarize_t04a_coverage(results, results.keys())}, now=now, max_age_hours=spec["max_age_hours"], source_meta={"max_rps": limiter.max_rps}); return {"collector": "nonus_revenue", "status": "SKIPPED_SEC_BUSY" if busy else ("OK" if state["failed"] == 0 else "PARTIAL"), "bases": len(bases), "targets": len(results), "requests": state["requests"], "failed": state["failed"]}
_cache_tw_raw_feed = lambda root, source_id, raw_bytes: _try(lambda: isinstance(parsed := json.loads(raw_bytes.decode("utf-8-sig")), list) and parsed and atomic_write_bytes(_assert_inside(root, Path(root) / "data/cache/tw_monthly_feeds" / ("twse.json" if source_id == "TWSE" else "tpex.json")), raw_bytes), exc=(OSError, ValueError, UnicodeError))
def _global_price_targets(root: Path, now: datetime) -> list[str]:
    import build_price_shards as yts, global_universe as gu
    bars_dir, anchors, cached = cache_path(root, "universe_prices").parent / "bars", gu.nonsec_priority_anchors(Path(root)), gu.interleave_nonsec_markets((_old_payload(root, "nonsec_fundamentals", now).get("symbols")) or ())
    ok = lambda s: len(s) <= 12 and set(s) <= yts._TICKER_OK and not s.startswith("."); valid = [s for s in dict.fromkeys([*anchors, *cached]) if ok(s)]; missing = [s for s in valid if not (bars_dir / cp.bar_cache_name(s)).is_file()]; have = [s for s in valid if (bars_dir / cp.bar_cache_name(s)).is_file()]; return [*missing, *have]
def _append_pit_obs(pit_rows: list[dict[str, Any]], sym: str, old_sym: dict[str, Any], parsed: dict[str, Any], now_stamp: str) -> None:
    import global_universe as gps; [pit_rows.extend({"symbol": sym, "metric": key, "period_end": end, "filed_date": filed, "observed_at_utc": now_stamp, "value": val, "ccy": r.get("currencyCode"), "tier": 2, "source_id": "nonsec-timeseries-lag"} for r in rows for end, val in ((r["asOfDate"], float(r["reportedValue"]["raw"])),) if not (end in old_by_end and abs(old_by_end[end] - val) <= 1e-12) and (filed := (date.fromisoformat(end) + timedelta(days=lag)).isoformat()) >= end) for key, rows in parsed.items() for old_by_end, lag in (({str(r.get("asOfDate")): float(r["reportedValue"]["raw"]) for r in (old_sym.get(key) or ()) if isinstance(r, dict) and r.get("asOfDate") and isinstance((r.get("reportedValue") or {}).get("raw"), (int, float))}, gps.NONSEC_LAG_DAYS["quarterly" if key.startswith("quarterly") else "annual"]),)]
def collect_nonsec_fundamentals(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, force: bool = False, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep, max_rps: float = NONSEC_FUND_MAX_RPS) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["nonsec_fundamentals"]
    if denied := rights_gate(root, "nonsec_fundamentals", now): return {"collector": "nonsec_fundamentals", "status": "SKIPPED_RIGHTS_GATE", "providers": denied}
    if not force and _is_fresh_for_refresh(root, "nonsec_fundamentals", now, spec["refresh_hours"]): return {"collector": "nonsec_fundamentals", "status": "SKIPPED_FRESH"}
    import core_primitives as active_pool, build_price_shards as t05, dynamic_pool as dp, global_universe as gps, global_universe as gu; t04a = twq = sys.modules[__name__]; yts = t05; runtime, raw, limiter, started = Path(root).resolve(), fetch or (lambda u: t05.default_http_fetch(u)[0]), SecRateLimiter(max_rps=max_rps, sleep_fn=sleep_fn), [None]; old = _old_payload(root, "nonsec_fundamentals", now); symbols, fetched_at = dict(old.get("symbols") or {}), ({str(k).upper(): str(v) for k, v in (old.get("fetched_at") or {}).items()} if isinstance(old.get("fetched_at"), dict) else {}); tw, reasons, failed, streak_429, now_stamp, p2 = dict(old.get("tw") or {}), {}, 0, 0, now.strftime("%Y-%m-%dT%H:%M:%SZ"), int(now.timestamp()); pool_cfg = _try(lambda: dp.load_config(runtime / "config/dynamic-pool-v1.json") if (runtime / "config/dynamic-pool-v1.json").is_file() else dp.load_config(), {}, (OSError, ValueError)); batch_n, prev_cursor = int((pool_cfg.get("candidates") or {}).get("global_fund_batch_per_run", NONSEC_FUND_BATCH_PER_RUN)), (int(old.get("cursor") or 0) if isinstance(old.get("cursor"), int) else 0); targets, next_cursor, total_global = gu.select_nonsec_batch(runtime, cursor=prev_cursor, batch_size=batch_n, cfg=pool_cfg); pit_conn, pit_rows, pit_syms, tw_ytd = _try(lambda: gps.connect(runtime / gps.DEFAULT_REL), None, (ValueError, OSError, gps.sqlite3.Error)), [], 0, dict(old.get("tw_ytd_state") or {}); fetch_cap, fetched_now, stopped_early = max(batch_n + 80, 330), 0, False
    _clean_fresh = lambda sym: (not force and (ts := fetched_at.get(sym)) is not None and (dt := _parse_utc(ts)) is not None and 0 <= (now - dt).total_seconds() < 7 * 86400 and not gu.nonsec_needs_repair(symbols.get(sym), fetched_at_ts=ts, now=now))
    try:
        for sym in targets:
            if _clean_fresh(sym): continue
            if fetched_now >= fetch_cap or streak_429 >= 3 or _safe_stop(started, now, clock_fn, deadline):
                stopped_early = True
                if streak_429 >= 3 or _safe_stop(started, now, clock_fn, deadline): reasons[sym] = "HTTP_429_BREAKER" if streak_429 >= 3 else "FEED_BREAKER_OR_DEADLINE"; continue
                break
            limiter.acquire(); fetched_now += 1
            try:
                parsed, old_sym = yts.parse(raw(yts.url_for(sym, p2 - 4 * 365 * 86400, p2))), symbols.get(sym) or {}; symbols[sym], fetched_at[sym], streak_429 = yts.merge_series(old_sym, parsed), now_stamp, 0
                if pit_conn is not None:
                    _append_pit_obs(pit_rows, sym, old_sym, parsed, now_stamp); pit_syms += 1
                    if pit_syms >= NONSEC_PIT_COMMIT_EVERY: gps.upsert_fundamentals(pit_conn, pit_rows); pit_rows.clear(); pit_syms = 0
            except (OSError, ValueError, KeyError, TypeError) as err: failed += 1; streak_429 = (streak_429 + 1) if _is_http_429(err) else 0; reasons[sym] = fail_reason(err)[0] if isinstance(err, urllib.error.HTTPError) else type(err).__name__
        for sym in targets:
            if streak_429 >= 3 or _safe_stop(started, now, clock_fn, deadline): break
            if fetched_at.get(sym) == now_stamp and len((cur_sym := symbols.get(sym) or {}).get("quarterlyTotalRevenue") or ()) < 6 and len(cur_sym.get("annualTotalRevenue") or ()) < 2: limiter.acquire(); _try(lambda s=sym, cs=cur_sym: (hist := yts.parse(raw(yts.url_windows_for(s, p2)[0])), symbols.__setitem__(s, yts.merge_series(cs, hist)), (_append_pit_obs(pit_rows, s, cs, hist, now_stamp) if pit_conn is not None else None)), exc=Exception)
        if not rights_gate(root, "tw_quarterly", now) and not _safe_stop(started, now, clock_fn, deadline): tw_months_map = _try(lambda: (_old_payload(root, "nonus_revenue", now).get("tw_months") or {}), {}); twq_ser, tw_ytd, twq_pit, _ = _try(lambda: twq.collect_tw_quarterly(raw, prev_ytd=tw_ytd, tw_months=tw_months_map, today=now.date()), ({}, tw_ytd, [], {}), Exception); [symbols.__setitem__(tsym, yts.merge_series(symbols.get(tsym), clean_ser)) or fetched_at.setdefault(tsym, now_stamp) for tsym, tser in twq_ser.items() if (clean_ser := {k: v for k, v in tser.items() if not k.startswith("_")})]; (pit_rows.extend(twq_pit) if pit_conn is not None and twq_pit else None)
    finally: _pit_write_close(pit_conn, pit_rows, gps.upsert_fundamentals, gps)
    if len(symbols) > NONSEC_MAX_STORED_SYMBOLS: keep_now = set(targets) | _try(lambda: {str(s).upper() for s in active_pool.global_symbols(runtime)}, set); [(symbols.pop(drop_k, None), fetched_at.pop(drop_k, None)) for drop_k in sorted((k for k in symbols if k not in keep_now), key=lambda k: (fetched_at.get(k, ""), k))[: max(0, len(symbols) - NONSEC_MAX_STORED_SYMBOLS)]]
    parents = _try(lambda: [str(v["listing"]).upper() for v in t05.load_adr_map(runtime / "config/option-adr-map-v1.json").values() if str(v.get("listing", "")).upper().endswith((".TW", ".TWO"))], []); issuers = list(dict.fromkeys([*t04a.tw_issuers(runtime), *parents]))
    if not rights_gate(root, "nonus_revenue", now) and not _safe_stop(started, now, clock_fn, deadline):
        for source_id, url, suffix in (("TWSE", t04a.TWSE_MONTHLY_URL, ".TW"), ("TPEX", t04a.TPEX_MONTHLY_URL, ".TWO")):
            try: limiter.acquire(); feed_raw = raw(url); _cache_tw_raw_feed(runtime, source_id, feed_raw); [tw.__setitem__(sym, {k: rec[k] for k in ("latest_month", "monthly_revenue_twd", "monthly_yoy", "ytd_yoy", "currency", "source_url")}) for sym, rec in t04a.parse_tw_monthly_feed(feed_raw, source_id=source_id, source_url=url, symbols=[s for s in issuers if s.endswith(suffix)]).items()]
            except (OSError, ValueError, t04a.NonUsSourceError): failed += 1
    write_stamped_cache(root, "nonsec_fundamentals", {"symbols": symbols, "fetched_at": fetched_at, "tw": tw, "tw_ytd_state": tw_ytd, "reasons": reasons, "cursor": prev_cursor if stopped_early else next_cursor, "global_nonus_total": total_global}, now=now, max_age_hours=spec["max_age_hours"], source_meta={"max_rps": max_rps}); return {"collector": "nonsec_fundamentals", "status": "OK" if failed == 0 else "PARTIAL", "symbols": len(symbols), "tw": len(tw), "failed": failed, "global_nonus_total": total_global}
def collect_asia_filings_job(root: Path, now: datetime, *, force: bool = False) -> dict[str, Any]:
    spec, runtime = COLLECTOR_SPECS["asia_filings"], Path(root).resolve()
    if not force and _is_fresh_for_refresh(runtime, "asia_filings", now, spec["refresh_hours"]): return {"collector": "asia_filings", "status": "SKIPPED_FRESH"}
    import global_universe as gps; res = gps.collect_asia_filings(runtime, now); (conn := _try(lambda: gps.connect(runtime / gps.DEFAULT_REL), None, (ValueError, OSError, gps.sqlite3.Error))) and _pit_write_close(conn, res["pit_rows"], gps.upsert_fundamentals, gps) if res["pit_rows"] else None; write_stamped_cache(runtime, "asia_filings", {k: res[k] for k in ("status", "kr", "jp", "failed")}, now=now, max_age_hours=spec["max_age_hours"]); return {k: v for k, v in res.items() if k not in ("symbols", "pit_rows")}
def collect_prices_fx_job(root: Path, now: datetime, *, force: bool = False, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, collect: Callable[..., dict[str, Any]] | None = None) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["prices_fx"]; import core_primitives as active_pool, build_price_shards as t05, revenue_consensus_quarterly as ladder_inputs
    if deadline is not None and deadline - clock_fn() < PRICES_FX_MIN_SECONDS: return {"collector": "prices_fx", "status": "SKIPPED_DEADLINE"}
    target = _assert_inside(root, Path(root) / "data/cache/prices/latest.json"); cached_prices = cp.safe_read_json(target) if not force and target.is_file() else None
    if isinstance(cached_prices, dict) and (stamp := _parse_utc(cached_prices.get("generated_at"))) is not None and 0 <= (now - stamp).total_seconds() < spec["refresh_hours"] * 3600.0 and not _try(lambda: bool(active_pool.load(Path(root)) is not None and isinstance(cs := cached_prices.get("symbols"), dict) and (set(active_pool.symbols(Path(root))) - set(cs))), False, Exception): return {"collector": "prices_fx", "status": "SKIPPED_FRESH"}
    shares = _try(lambda: {sym: info for idx in (ladder_inputs.facts_index(Path(root), now),) for sym in active_pool.symbols(Path(root)) if (path := idx.get(sym.upper(), (None, None))[1]) and (doc := cp.safe_read_json(path)) and (info := t05.extract_sec_dei_shares(doc))}, dict)
    try: fn = collect or t05.collect_prices_fx; sig = inspect.signature(fn).parameters; has_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.values()); doc = fn(now=now, shares_map=shares, root=Path(root), **{k: v for k, v in (("deadline", deadline), ("monotonic_fn", clock_fn)) if has_kw or k in sig})
    except t05.price_gate.PublicPricesProviderError: return {"collector": "prices_fx", "status": "SKIPPED_RIGHTS_GATE", "providers": [t05.PROVIDER_ID]}
    t05.write_cache_atomic(target, doc)
    if isinstance(doc.get("fx"), dict): import global_universe as gps; _try(lambda: t05.sync_fx_to_pit_store(doc, db_path=_assert_inside(Path(root).resolve(), Path(root).resolve() / gps.DEFAULT_REL)), None, (ValueError, OSError, gps.sqlite3.Error))
    return {"collector": "prices_fx", "status": "OK", "quoted": doc["summary"]["quoted"], "no_quote": doc["summary"]["no_quote"]}
def collect_leopold_13f(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, force: bool = False, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep, max_rps: float = LEOPOLD_13F_MAX_RPS) -> dict[str, Any]:
    spec, target = COLLECTOR_SPECS["leopold_13f"], _doc_cache_path(root, "leopold_13f"); attempt = target.with_name("leopold_13f_t10_attempt.json")
    if deadline is not None and deadline - clock_fn() < LEOPOLD_13F_MIN_SECONDS: return {"collector": "leopold_13f", "status": "SKIPPED_DEADLINE"}
    if not force and _doc_fresh_within(target, now, spec["refresh_hours"]): return {"collector": "leopold_13f", "status": "SKIPPED_FRESH"}
    if not force and _doc_fresh_within(attempt, now, LEOPOLD_13F_RETRY_HOURS): return {"collector": "leopold_13f", "status": "SKIPPED_BACKOFF"}
    limiter, runtime, state = SecRateLimiter(max_rps=max_rps, sleep_fn=sleep_fn), Path(root).resolve(), {"requests": 0}; failed = lambda res: (atomic_write_bytes(attempt, json.dumps({"generated_at": _iso(now)}).encode("utf-8")), res)[1]
    try: panel = load_panel(); raw = fetch or sec_fetcher(tuple(f["cik"] for f in panel["filers"]), pace=0.0); get = _locked_sec_call(runtime, limiter, raw, SEC_LOCK_WAIT_SECONDS, max_req=LEOPOLD_13F_MAX_REQUESTS, err="LEOPOLD_13F_BUDGET_EXHAUSTED", deadline=deadline, clock_fn=clock_fn, counter=state); submissions, index = get(SUBMISSIONS), ticker_index(runtime / "data/cache/v21/company_tickers_exchange.json"); document = build(lambda u: submissions if u == SUBMISSIONS else get(u), index, now); build_extras(get, document, json.loads(submissions.decode("utf-8")), index, now, panel=panel)
    except sec_lock.SecLockBusy: return {"collector": "leopold_13f", "status": "SKIPPED_SEC_BUSY", "requests": state["requests"]}
    except Exception as err: return failed({"collector": "leopold_13f", "status": "FAILED_SOURCE", "error": type(err).__name__, "requests": state["requests"]})
    if document.get("refresh_status") != "COMPLETE": return failed({"collector": "leopold_13f", "status": "PARTIAL_KEPT_PREVIOUS", "refresh_status": document.get("refresh_status"), "requests": state["requests"]})
    attempt.unlink(missing_ok=True); atomic_write_bytes(target, json.dumps(document, ensure_ascii=False, allow_nan=False).encode("utf-8")); return {"collector": "leopold_13f", "status": "OK", "period": document["filing"]["period"], "requests": state["requests"], "extras": document.get("extras_status")}
def collect_sec_filings(root: Path, now: datetime, *, fetch: Callable[[str], bytes] | None = None, limiter: SecRateLimiter | None = None, max_rps: float = DEFAULT_SEC_RPS, lock_wait_seconds: float = SEC_LOCK_WAIT_SECONDS, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, force: bool = False, cache_dir: Path | None = None) -> dict[str, Any]:
    spec = COLLECTOR_SPECS["sec_filings"]
    if deadline is not None and deadline - clock_fn() < SEC_FILINGS_MIN_SECONDS: return {"collector": "sec_filings", "status": "SKIPPED_DEADLINE"}
    fresh = load_fresh_cache(root, "sec_filings", now, max_age_hours=spec["refresh_hours"]) if spec["refresh_hours"] > 0 else None
    import core_primitives as active_pool, bottleneck_top20_v3 as actions; runtime = Path(root).resolve()
    if not force and fresh is not None and (fresh.get("payload") or {}).get("complete") and _try(lambda: not any((s not in (rm := (fresh.get("payload") or {}).get("records") or {})) or (not rm[s].get("u") and rm[s].get("st") != "NO_CIK") for s in active_pool.symbols(runtime) if "." not in s and actions.SYMBOL.fullmatch(s)), True, Exception): return {"collector": "sec_filings", "status": "SKIPPED_FRESH"}
    runtime, base_dir, rate = _sec_ctx(root, limiter, max_rps, cache_dir); fetch, state = fetch or sec_http_fetcher(), {"busy": False}; locked_fetch = _locked_sec_call(runtime, rate, fetch, lock_wait_seconds, max_req=SEC_FILINGS_MAX_REQUESTS, err="SEC_FILINGS_BUDGET_EXHAUSTED")
    try: cik_by, symbols = {t: e["cik"] for e in parse_sec_universe((base_dir / "company_tickers.json").read_bytes()) for t in e["tickers"]}, sorted(s for s in active_pool.symbols(runtime) if "." not in s and actions.SYMBOL.fullmatch(s))
    except (OSError, ValueError, KeyError, TypeError): return {"collector": "sec_filings", "status": "FAILED_NO_COHORT"}
    old = dict(_old_payload(root, "sec_filings", now).get("records", {})); records, day, failed, done = {}, now.date().isoformat(), 0, 0
    for sym in sorted(symbols, key=lambda s: str((old.get(s) or {}).get("u") or "")):
        if deadline is not None and clock_fn() >= deadline: records[sym] = old.get(sym) or {"st": "NOT_REACHED"}; continue
        if type(cik := cik_by.get(sym)) is not int: records[sym] = {"st": "NO_CIK"}; continue
        try: subs = json.loads(locked_fetch(SEC_SUBMISSIONS_URL.format(cik=cik)).decode("utf-8")); _req(int(subs.get("cik", -1)) == cik, "SEC_SUBMISSIONS_CIK_MISMATCH"); facts = cp.safe_read_json(base_dir / "ciks" / f"CIK{cik:010d}.json"); records[sym] = {"u": day, "cik": cik, **company_record((subs.get("filings") or {}).get("recent"), cik, now.date(), locked_fetch, facts if isinstance(facts, dict) else None, old.get(sym), str(subs.get("name") or ""))}; done += 1
        except sec_lock.SecLockBusy: state["busy"] = True; records[sym] = old.get(sym) or {"st": "NOT_REACHED"}; break
        except (OSError, ValueError, TypeError, KeyError, UnicodeError) as err:
            if isinstance(err, TimeoutError) and str(err) == "SEC_FILINGS_BUDGET_EXHAUSTED": records[sym] = old.get(sym) or {"st": "NOT_REACHED"}; break
            prior = old.get(sym) or {}; fails = int(prior.get("f", 0)) + 1; records[sym] = {**prior, "f": fails} if prior.get("u") and fails < SEC_FILINGS_FAILURES_MAX else {"st": "FETCH_FAILED", "f": fails}; failed += 1
    [records.setdefault(sym, old.get(sym) or {"st": "NOT_REACHED"}) for sym in symbols]; complete = not state["busy"] and all((r.get("u") or "") == day for r in records.values() if r.get("st") != "NO_CIK"); write_stamped_cache(root, "sec_filings", {"as_of": day, "records": records, "complete": complete, "requests": rate.requests}, now=now, max_age_hours=spec["max_age_hours"]); return {"collector": "sec_filings", "status": "SKIPPED_SEC_BUSY" if state["busy"] else ("OK" if complete else "PARTIAL"), "names": len(symbols), "processed": done, "failed": failed, "requests": rate.requests, "max_rps": rate.max_rps}
PRICE_SHARDS_REFRESH_HOURS, PRICE_SHARDS_TIMEOUT_SECONDS = 20.0, 600
def heal_stale_caches(root: Path, now: datetime, *, runner: Callable[[list[str], Path, int, dict[str, str]], int] = _run_subprocess, tw_bulk: Callable[..., Any] | None = None) -> dict[str, Any]:
    """Live runs only (main never calls this under --offline-check): the daily rebuilds run_daily_data_refresh.ps1 did before it was retired."""
    native, out = _assert_inside(root, root / "data/cache/price_shards_latest.json"), {}
    if _doc_fresh_within(native, now, PRICE_SHARDS_REFRESH_HOURS): out["price_shards"] = "SKIPPED_FRESH"
    else:
        code = runner([sys.executable, "-B", str(root / "scripts/build_price_shards.py"), "--if-older-than-hours", str(PRICE_SHARDS_REFRESH_HOURS), "--output", str(native)], root, PRICE_SHARDS_TIMEOUT_SECONDS, _collector_env())
        out["price_shards"] = {0: "OK", 2: "PARTIAL"}.get(code, f"FAILED:{code}")  # 2 = written without some feeds
    if denied := rights_gate(root, "nonus_revenue", now): out["tw_bulk"] = "SKIPPED_RIGHTS_GATE:" + ",".join(denied)
    else:  # warms data/cache/free_sources (6 h TTL) for the dynamic pool discovery radar; cached roles cost no request
        import global_free_sources as gfs
        rows = _try(lambda: (tw_bulk or gfs.fetch_taiwan_full_market)(Path(root) / gfs.CFG["default_cache_dir"]), None, Exception)
        out["tw_bulk"] = "FAILED" if not rows else f"OK:{len(rows)}"
    return out
def run_all(root: Path, *, collectors: tuple[str, ...] = COLLECTOR_ORDER, now: datetime | None = None, sec_batch_size: int = DEFAULT_SEC_BATCH_SIZE, sec_max_rps: float = DEFAULT_SEC_RPS, force: bool = False, deadline_seconds: float = COLLECTOR_DEADLINE_SECONDS, clock_fn: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    started_val = clock_fn(); started, ref_now, results, deadline = [started_val], now or _utc_now(), [], started_val + min(deadline_seconds, COLLECTOR_SAFE_STOP_SECONDS); bounded_runner = lambda cmd, cwd, timeout, env: _run_subprocess(cmd, cwd, max(1, min(timeout, int(deadline - clock_fn()))), env)
    if cadence.overlaps_slot(ref_now, cadence.COLLECTOR_TASK_LIMIT_MINUTES): return {"schema": "V345_OFFSLOT_RUN_V1", "ran_at": _iso(ref_now), "results": [], "failed": 0, "skipped": "SLOT_WINDOW_OVERLAP", "real_kv_puts": 0}
    subproc, inproc = {"macro_industry": collect_macro_industry, "public_events": collect_public_events, "zh_names": collect_zh_names, "identity_shards": collect_identity_shards}, {"sec_bulk": lambda: collect_sec_bulk(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn), "sec_companyfacts": lambda: collect_sec_companyfacts(root, ref_now, batch_size=sec_batch_size, max_rps=sec_max_rps, deadline=deadline, clock_fn=clock_fn), "nonus_revenue": lambda: collect_nonus_revenue(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn), "prices_fx": lambda: collect_prices_fx_job(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn), "nonsec_fundamentals": lambda: collect_nonsec_fundamentals(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn), "asia_filings": lambda: collect_asia_filings_job(root, ref_now, force=force), "leopold_13f": lambda: collect_leopold_13f(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn), "sec_filings": lambda: collect_sec_filings(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps), "news_radar": lambda: collect_news_radar(root, ref_now, force=force, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps), "universe_prices": lambda: collect_universe_prices(root, ref_now, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps), "sec_universe": lambda: collect_sec_universe(root, ref_now, force=False, deadline=deadline, clock_fn=clock_fn, max_rps=sec_max_rps)}
    for name in collectors:
        _req(name in COLLECTOR_SPECS, f"UNKNOWN_COLLECTOR:{name}")
        if _safe_stop(started, ref_now, clock_fn, deadline): results.append({"collector": name, "status": "SKIPPED_DEADLINE"}); continue
        if denied := rights_gate(root, name, ref_now): results.append({"collector": name, "status": "SKIPPED_RIGHTS_GATE", "providers": denied}); continue
        try:
            if name in SUBPROCESS_COLLECTORS:
                try:
                    with sec_lock.sec_fair_access(root, wait_seconds=SEC_LOCK_WAIT_SECONDS): res = subproc[name](root, ref_now, force=force, runner=bounded_runner)
                except sec_lock.SecLockBusy: res = {"collector": name, "status": "SKIPPED_SEC_BUSY"}
            else: res = inproc[name]()
        except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as err: res = {"collector": name, "status": "FAILED", "error": type(err).__name__}
        results.append(res)
    return {"schema": "V345_OFFSLOT_RUN_V1", "ran_at": _iso(ref_now), "results": results, "failed": sum(1 for it in results if it.get("status") == "FAILED"), "real_kv_puts": 0}
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__); [p.add_argument(k, **kw) for k, kw in (("--runtime-root", {"type": Path, "default": ROOT}), ("--collectors", {"default": ",".join(COLLECTOR_ORDER)}), ("--sec-batch-size", {"type": int, "default": DEFAULT_SEC_BATCH_SIZE}), ("--sec-max-rps", {"type": float, "default": DEFAULT_SEC_RPS}), ("--force", {"action": "store_true"}), ("--offline-check", {"action": "store_true"}))]; args = p.parse_args(argv); root = args.runtime_root.resolve(); selected = tuple(i.strip() for i in args.collectors.split(",") if i.strip())
    if errs := [msg for bad, msg in ((not (root / "scripts/v345_collect.py").is_file(), "V345_COLLECT_ROOT_INVALID"), (args.sec_max_rps <= 0 or args.sec_max_rps > MAX_SEC_RPS, "V345_COLLECT_RATE_LIMIT_INVALID"), (not selected or any(i not in COLLECTOR_SPECS for i in selected), "V345_COLLECT_SELECTOR_INVALID")) if bad]: print(errs[0], file=sys.stderr); return 1
    if args.offline_check: now = _utc_now(); print(json.dumps({"status": "V345_OFFSLOT_CHECK_OK", "fresh": {n: offline_fresh(root, n, now) for n in selected}, "max_rps": args.sec_max_rps, "stale": stale_lines(root, now)}, sort_keys=True)); return 0
    summary = run_all(root, collectors=selected, sec_batch_size=args.sec_batch_size, sec_max_rps=args.sec_max_rps, force=args.force)
    if not summary.get("skipped"):
        summary["self_heal"] = heal_stale_caches(root, _utc_now())
        import revenue_consensus_quarterly as estimate_scorecard; summary["scorecard"] = estimate_scorecard.run(root, _utc_now())
    summary["stale"] = stale_lines(root, _utc_now()); print(json.dumps(summary, sort_keys=True, separators=(",", ":"))); return 0 if summary["failed"] == 0 else 1
PANEL, FUND_NAME, QOQ_MIN_CHANGE, THIRTEEN_F_DEADLINE_DAYS, OWNERSHIP_TOLERANCE, _ACTIONS = ROOT / "config" / "leopold-13f-panel-v1.json", "situational awareness lp", 0.01, 45, 0.10, ("NEW", "ADD", "TRIM", "EXIT", "UNCHANGED"); _match_evt = lambda parsed, index, cusip_map: entry.get("ticker") if (entry := cusip_map.get(parsed["cusip"] or "")) else (match_ticker(parsed["subject"], index) if parsed["subject"] else None); sec_fetcher = lambda extra_ciks=(), pace=0.15: (lambda prefixes: _make_sec_get(lambda p: _req(p.scheme == "https" and ((p.hostname == "data.sec.gov" and p.path.startswith("/submissions/")) or (p.hostname == "www.sec.gov" and p.path.startswith(prefixes))) and not p.username and not p.password and p.port in (None, 443) and not p.query and not p.fragment, "LEOPOLD_SEC_URL_REFUSED"), err_redir="LEOPOLD_SEC_REDIRECT_REFUSED", err_size="LEOPOLD_SEC_PAYLOAD_LIMIT", max_bytes=MAX_SEC_BYTES, timeout=60.0, pace=pace))(tuple(f"/Archives/edgar/data/{int(cik)}/" for cik in (CIK, *extra_ciks))); folder_url = lambda accession, cik=CIK: (_req(isinstance(accession, str) and re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession), "LEOPOLD_ACCESSION_INVALID"), f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/")[1]
def filing_table(fetch: Fetch, accession: str, cik: str = CIK) -> tuple[str, list[dict[str, Any]]]: folder = folder_url(accession, cik); matches = [(url, parse_info_table(raw)) for item in json.loads(fetch(folder + "index.json").decode("utf-8"))["directory"]["item"] if isinstance(nm := item.get("name"), str) and re.fullmatch(r"[A-Za-z0-9._-]+\.xml", nm, re.I) and "primary_doc" not in nm.lower() and _local(ET.fromstring(raw := fetch(url := folder + nm)).tag) == "informationTable"]; _req(len(matches) == 1, "LEOPOLD_INFO_TABLE_MISSING_OR_AMBIGUOUS"); return matches[0]
_cover_root = lambda fetch, accession, cik=CIK: _try(lambda: ET.fromstring(fetch(folder_url(accession, cik) + "primary_doc.xml")), exc=(ET.ParseError, OSError, KeyError, ValueError))
def period_table(fetch: Fetch, members: list[tuple[str, str, str, str]], recon: list[dict[str, Any]] | None = None, *, acceptance_times: dict[str, str] | None = None, cik: str = CIK) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], tuple[str, str]]:
    _req(members and len({m[2] for m in members}) == 1, "LEOPOLD_MIXED_OR_EMPTY_PERIOD"); times, adays = {}, {}
    for acc, raw_t in (acceptance_times or {}).items():
        if raw_t: dt = datetime.fromisoformat(raw_t.replace("Z", "+00:00")); _req(dt.tzinfo is not None, "LEOPOLD_ACCEPTANCE_TIME_UNVERIFIED"); times[acc] = dt.astimezone(timezone.utc)
    [adays.setdefault(filed, []).append(acc) for acc, filed, _, form in members if form == "13F-HR/A"]; _req(not any(len(accs) > 1 and (any(a not in times for a in accs) or len({times[a] for a in accs}) != len(accs)) for accs in adays.values()), "LEOPOLD_AMENDMENT_ORDER_UNKNOWN"); ordered = sorted(members, key=lambda it: (it[1], times.get(it[0], datetime.min.replace(tzinfo=timezone.utc)), it[3] == "13F-HR/A", it[0])); url, rows, amendments, have_base = "", [], [], False
    for acc, filed, period, form in ordered:
        t_url, table = filing_table(fetch, acc, cik); root = _cover_root(fetch, acc, cik); ((_req(_iso_date(cp_raw) == period, "LEOPOLD_COVER_PERIOD_MISMATCH")) if root is not None and (cp_raw := next(((n.text or "").strip() for n in root.iter() if _local(n.tag) in ("reportCalendarOrQuarter", "periodOfReport")), None)) is not None else None); own = reconcile(table, cover_totals(root)) if recon is not None else None
        if form == "13F-HR/A":
            kind = _amendment_kind(root); amendments.append({"accession": acc, "filed": filed, "period": period, "type": kind}); _req(kind in ("NEW HOLDINGS", "RESTATEMENT"), "LEOPOLD_AMENDMENT_TYPE_UNKNOWN")
            if kind == "NEW HOLDINGS": _req(have_base, "LEOPOLD_AMENDMENT_BASE_MISSING"); rows.extend(table); url = t_url; (recon.append(own) if own is not None else None); continue
        else: _req(form == "13F-HR" and not have_base, "LEOPOLD_DUPLICATE_OR_INVALID_BASE")
        rows, have_base, url = table, True, t_url; (recon.__setitem__(slice(None), [own]) if own is not None else None)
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
    if len(own := [p for p in persons if p.get("reportingPersonCIK", "").lstrip("0") == CIK.lstrip("0") or (CIK.lstrip("0") in hciks and " ".join(p.get("reportingPersonName", "").lower().split()) == FUND_NAME)]) == 1: res["shares"], res["percent_of_class"], res["reporting_owner_verified"] = _number(own[0].get("aggregateAmountOwned") or own[0].get("reportingPersonBeneficiallyOwnedAggregateNumberOfShares")), _number(own[0].get("percentOfClass") or own[0].get("classPercent")), True
    return _parse_event_text(raw.decode("utf-8", errors="replace"), res) if not persons and not res["cusip"] else res
def _fetch_event_doc(fetch: Fetch, acc: str, doc_name: Any) -> tuple[dict[str, Any] | None, str | None]:
    for nm in dict.fromkeys(["primary_doc.xml"] + ([str(doc_name).rsplit("/", 1)[-1]] if doc_name else [])):
        try: u = folder_url(acc) + nm; return parse_event_document(fetch(u)), u
        except (OSError, KeyError, ValueError): continue
    return None, None
def form_34_events(fetch: Fetch, recent: dict[str, list[Any]], newest_period: str, index: dict[str, str], issues: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    cands = sorted(((str(recent["filingDate"][i]), recent["accessionNumber"][i], i) for i, f in enumerate(recent["form"]) if f in FORM_34 and str(recent["filingDate"][i]) > newest_period), reverse=True); (issues.append({"status": "FORM4_WINDOW_TRUNCATED", "reason_zh": "公開持股異動超過單次讀取上限，不能宣稱完整更新。"}) if len(cands) > FORM_34_LIMIT and issues is not None else None); symbols, events = set(index.values()), []
    for filed, acc, i in cands[:FORM_34_LIMIT]:
        if not (doc := (recent.get("primaryDocument") or [None] * (i + 1))[i]): (issues.append({"form": recent["form"][i], "filed": filed, "status": "DOCUMENT_UNAVAILABLE", "reason_zh": "公開持股異動缺原始文件；不能視為沒有異動。"}) if issues is not None else None); continue
        url = folder_url(acc) + str(doc).rsplit("/", 1)[-1]
        if (parsed := _try(lambda: parse_ownership_document(fetch(url)), exc=(ET.ParseError, OSError, KeyError, ValueError, TypeError))) is None: (issues.append({"form": recent["form"][i], "filed": filed, "status": "DOCUMENT_UNAVAILABLE", "reason_zh": "公開持股異動原文無法讀取或解析；保留未驗證。"}) if issues is not None else None); continue
        if _owned_by_fund(parsed["owners"]): sh, ed = form_34_event_shares(parsed["transactions"]); events.append({"form": recent["form"][i], "accession": acc, "filed": filed, "event_date": ed, "subject": parsed["issuer"] or None, "cusip": None, "ticker": parsed["symbol"] if parsed["symbol"] in symbols else None, "shares": sh, "percent_of_class": None, "source_url": url, "reporting_owner_verified": True})
    return events
def ownership_events(fetch: Fetch, recent: dict[str, list[Any]], newest_period: str, index: dict[str, str], cusip_map: dict[str, dict[str, Any]], issues: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    events = []
    for i, form in enumerate(recent["form"]):
        if form not in OWNERSHIP_FORMS or str(recent["filingDate"][i]) <= newest_period: continue
        acc, filed, doc = recent["accessionNumber"][i], recent["filingDate"][i], (recent.get("primaryDocument") or [None] * (i + 1))[i]; parsed, src = _fetch_event_doc(fetch, acc, doc); parsed = parsed or {"subject": None, "cusip": None, "event_date": None, "shares": None, "percent_of_class": None}; (issues.append({"form": form, "filed": filed, "status": "DOCUMENT_UNAVAILABLE", "reason_zh": "公開 13D／G 原文無法取得；不能宣稱完整更新。"}) if src is None and issues is not None else None); ((parsed.__setitem__("shares", None), parsed.__setitem__("percent_of_class", None), (issues.append({"form": form, "filed": filed, "status": "OWNER_IDENTITY_UNVERIFIED", "reason_zh": "未能從原文確認基金申報人身分，不採用其他申報人的持股數。"}) if src is not None and issues is not None else None)) if not parsed.get("reporting_owner_verified") else None); events.append({"form": form, "accession": acc, "filed": filed, "event_date": parsed["event_date"], "subject": parsed["subject"], "cusip": parsed["cusip"], "ticker": _match_evt(parsed, index, cusip_map), "shares": parsed["shares"], "percent_of_class": parsed["percent_of_class"], "source_url": src, "reporting_owner_verified": parsed.get("reporting_owner_verified", False)})
    return sorted(events + form_34_events(fetch, recent, newest_period, index, issues), key=lambda e: (e["filed"], e["accession"]), reverse=True)
def aggregate_positions(rows: list[dict[str, Any]], index: dict[str, str], cusip_map: dict[str, dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, float]]:
    positions, book = {}, {"long_usd": sum(r["value_usd"] for r in rows if not r["put_call"]), "put_notional_usd": 0.0, "call_notional_usd": 0.0}
    for r in rows:
        ticker, match = resolve_ticker(r["issuer"], r["cusip"], index, cusip_map); it = positions.setdefault(ticker or f"CUSIP:{r['cusip']}", {"ticker": ticker, "issuer": r["issuer"], "cusip": r["cusip"], "match": match, "cusips": [], "long_value_usd": 0.0, "long_shares": 0.0, "call_shares": 0.0, "principal_usd": 0.0, "options": [], "put_notional_usd": 0.0, "call_notional_usd": 0.0}); (it["cusips"].append(r["cusip"]) if r["cusip"] not in it["cusips"] else None)
        if r["put_call"]: it["options"].append({"type": r["put_call"], "value_usd": r["value_usd"], "shares": r["shares"]}); side = "put_notional_usd" if r["put_call"] == "PUT" else "call_notional_usd"; it[side] += r["value_usd"]; book[side] += r["value_usd"]; (it.__setitem__("call_shares", it["call_shares"] + r["shares"]) if r["put_call"] == "CALL" and r.get("prn_type", "SH") != "PRN" else None)
        else: it["long_value_usd"] += r["value_usd"]; it["long_shares" if counts_as_shares(r) else "principal_usd"] += r["shares"] if counts_as_shares(r) else r["value_usd"]
    return positions, book
qoq_action, qoq_transitions = (lambda before, after: ("NEW" if after > 0 else "UNCHANGED") if not before else ("EXIT" if after <= 0 else ("ADD" if (chg := after / before - 1) > QOQ_MIN_CHANGE else "TRIM" if chg < -QOQ_MIN_CHANGE else "UNCHANGED"))), (lambda prior, current: (lambda exp: [{"key": key, "ticker": (a or b)["ticker"], "issuer": (a or b)["issuer"], "action": qoq_action(bsh := exp(b) or None, ash := exp(a)), "shares_before": bsh, "shares_after": ash, "shares_change_pct": None if not bsh else round(ash / bsh - 1, 4), "value_after_usd": a["long_value_usd"] if a else 0.0, "value_before_usd": b["long_value_usd"] if b else 0.0, "put_before_usd": b["put_notional_usd"] if b else 0.0, "put_after_usd": a["put_notional_usd"] if a else 0.0, "call_before_usd": b["call_notional_usd"] if b else 0.0, "call_after_usd": a["call_notional_usd"] if a else 0.0} for key in sorted(set(prior) | set(current)) for b, a in ((prior.get(key), current.get(key)),)])(lambda it: (it["long_shares"] + it["call_shares"]) if it else 0.0))
def filing_lag(period: str, filed: str) -> dict[str, Any]:
    end, fdt = date.fromisoformat(period), date.fromisoformat(filed); ddl = end + timedelta(days=THIRTEEN_F_DEADLINE_DAYS)
    while ddl.weekday() >= 5: ddl += timedelta(days=1)
    return {"days": (fdt - end).days, "deadline": ddl.isoformat(), "late_days": max(0, (fdt - ddl).days), "usable_from": filed}
_merge_archives = lambda fetch, recent, files, *, cik_prefix=None: (_req(isinstance(files, list) and len(files) <= 8, "LEOPOLD_HISTORY_WINDOW_UNVERIFIED"), [(_req(re.fullmatch(r"CIK\d{10}-submissions-\d+\.json", nm := arc.get("name", "")) and (not cik_prefix or nm.startswith(f"CIK{cik_prefix}-")), "LEOPOLD_HISTORY_SOURCE_INVALID"), older := _validated_recent(json.loads(fetch("https://data.sec.gov/submissions/" + nm))), [recent[k].extend(older[k]) for k in recent]) for arc in files]) and None
def build(fetch: Fetch, index: dict[str, str], now: datetime, cusip_map: dict[str, dict[str, Any]] | None = None, regime_events: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    cusip_map, regime_events = (load_cusip_map() if cusip_map is None else cusip_map), (load_regime_events() if regime_events is None else regime_events); sub = json.loads((sub_bytes := fetch(SUBMISSIONS)).decode("utf-8")); _req(sub.get("cik") is None or int(sub["cik"]) == int(CIK), "LEOPOLD_FUND_IDENTITY_MISMATCH"); recent = _validated_recent(sub["filings"]["recent"]); periods = _report_periods(recent, now.date()); newest = sorted(periods, reverse=True)[:2]
    if len(newest) < 2 or any(not any(m[3] == "13F-HR" for m in periods[p]) for p in newest): _merge_archives(fetch, recent, sub["filings"].get("files", []), cik_prefix=CIK); periods = _report_periods(recent, now.date())
    elig = [i for i, f in enumerate(recent["filingDate"]) if date.fromisoformat(f) <= now.date()]; recent = {k: [v[i] for i in elig] for k, v in recent.items()}; times = dict(zip(recent["accessionNumber"], recent["acceptanceDateTime"])); _req(periods, "LEOPOLD_NO_13F"); ordered, recon = sorted(periods, reverse=True), []; latest_p = ordered[0]; l_url, l_rows, amends, (l_acc, l_filed) = period_table(fetch, periods[latest_p], recon, acceptance_times=times); reconciliation, p_recon, p_rows, p_meta = worst_reconciliation(recon), [], [], None
    if len(ordered) > 1: _, p_rows, p_amends, np = period_table(fetch, periods[ordered[1]], p_recon, acceptance_times=times); p_meta = (np[0], np[1], ordered[1]); amends += p_amends
    prior_sh: dict[str, float] = {}; [prior_sh.__setitem__(r["cusip"], prior_sh.get(r["cusip"], 0.0) + (r["shares"] if counts_as_shares(r) else 0.0)) for r in p_rows if not r["put_call"]]; inv_cusips, long_tot, prior_tot = sum(1 for r in l_rows if not valid_cusip(r["cusip"])), sum(r["value_usd"] for r in l_rows if not r["put_call"]), sum(r["value_usd"] for r in p_rows if not r["put_call"]); positions, opt_book = aggregate_positions(l_rows, index, cusip_map); prior_pos, _ = aggregate_positions(p_rows, index, cusip_map); issues = [{"status": "PRIOR_QUARTER_UNVERIFIED", "reason_zh": "前季比較基準未完整核對；不能將持股變動標為完整更新。"}] if p_meta is not None and worst_reconciliation(p_recon)["status"] != "RECON_OK" else []; events, quarter = ownership_events(fetch, recent, latest_p, index, cusip_map, issues), stale_quarter(latest_p, now); applying, today = [e for e in regime_events if latest_p < e["superseded_by_13f_period_on_or_after"] and latest_p < e["date"]], now.strftime("%Y-%m-%d"); issues.extend({"form": e["form"], "filed": e["filed"], "status": "EVENT_DATE_UNVERIFIED", "reason_zh": "持股異動日期晚於申報日期，未核實前不覆寫季末部位線索。"} for e in events if e.get("event_date") and e["event_date"] > e["filed"]); overdue, small_book = any(today > e["review_by"] for e in applying), bool(prior_tot) and long_tot < 0.10 * prior_tot; transitions = qoq_transitions(prior_pos, positions) if p_meta is not None else []; by_key = {r["key"]: r for r in transitions}
    for k, it in positions.items(): it["qoq"], it["long_weight"], it["stale_quarter_factor"] = by_key.get(k), round(it["long_value_usd"] / long_tot, 4) if long_tot else 0.0, quarter["factor"]; seen_sh = [prior_sh[c] for c in it["cusips"] if c in prior_sh]; before = sum(seen_sh) if seen_sh else None; it["prior_shares"], it["shares_change"], it["status"] = before, (None if before is None else it["long_shares"] - before), ("UNKNOWN_PRIOR" if p_meta is None else "NEW" if it["qoq"]["action"] == "NEW" else "HELD"); nw = next((e for e in events if (e["cusip"] == it["cusip"] or (it["ticker"] and e["ticker"] == it["ticker"])) and (e.get("event_date") is None or latest_p < e["event_date"] <= e["filed"])), None); it["post_period_event"] = nw; it["currency_factor"], it["currency_reason"] = currency(it, small_book=small_book, regimes=applying, event=nw, recon_mismatch=reconciliation["status"] == "RECON_MISMATCH")
    regime = {"id": (applying or regime_events)[0]["id"], "applies": bool(applying), "factor": round(math.prod(float(e["factor"]) for e in applying), 6) if applying else 1.0, "review_overdue": overdue} if regime_events else None; caveat = "13F shows quarter-end holdings filed up to 45 days later; later trades are not visible." + (f" Regime event {applying[0]['id']} ({applying[0]['kind']}, {applying[0]['date']}, press reports of one lineage, no primary confirmation) is later than the 13F period: positions are discounted by currency_factor." if applying else ""); (issues.append({"status": reconciliation["status"], "reason_zh": "申報表核對未完整通過或含保密省略，不可宣稱完整持股更新。"}) if reconciliation["status"] in ("RECON_UNKNOWN", "RECON_MISMATCH", "CONFIDENTIAL_OMITTED") else None); (issues.append({"status": "ISSUER_IDENTITY_UNVERIFIED", "reason_zh": "部分申報證券識別碼無法核實，不能自動建立股票身分。"}) if inv_cusips else None); return {"schema_version": 2, "generated_at": cp.utc_iso(now), "submissions_sha256": cp.sha256_hex(sub_bytes), "refresh_status": "PARTIAL" if issues else "COMPLETE", "freshness_status": "NOT_FULLY_VERIFIED" if issues else "VERIFIED_QUARTER_END_ONLY", "source_issues": issues, "stale_quarter": quarter, "fund": "Situational Awareness LP", "cik": CIK, "authority": "LEAD_ONLY_NOT_COMPANY_FACT", "filing": {"accession": l_acc, "filed": l_filed, "period": latest_p, "url": l_url, "reconciliation": reconciliation, "invalid_cusips": inv_cusips}, "prior_filing": None if p_meta is None else {"accession": p_meta[0], "filed": p_meta[1], "period": p_meta[2], "reconciliation": worst_reconciliation(p_recon)}, "filing_lag": filing_lag(latest_p, l_filed), "exits": [r for r in transitions if r["action"] == "EXIT"], "qoq_counts": {n: sum(1 for r in transitions if r["action"] == n) for n in _ACTIONS}, "amendments": amends, "long_book_usd": long_tot, "options_book": opt_book, "positions": sorted(positions.values(), key=lambda x: -x["long_value_usd"]), "events": events, "regime": regime, "regime_review_overdue": overdue, "caveat": caveat}
load_panel = lambda path=PANEL: (panel := _load_json(path), [folder_url("0000000000-00-000000", f["cik"]) for f in panel["filers"]], panel)[2]; _full_recent, cusip_coverage = (lambda fetch, submissions, today: (lambda recent: (lambda keep: {k: [v[i] for i in keep] for k, v in recent.items()})([i for i, f in enumerate(recent["filingDate"]) if date.fromisoformat(f) <= today]))((lambda r: (_merge_archives(fetch, r, submissions["filings"].get("files", [])), r)[1])(_validated_recent(submissions["filings"]["recent"])))), (lambda seen, cusip_map: (lambda valid: (lambda missing: {"cusips": len(seen), "invalid_check_digit": sorted(c for c in seen if c not in valid), "in_map": len(valid) - len(missing), "map_complete": not missing, "not_in_map": [{"cusip": c, "issuer": valid[c]["issuer"], "routed_by": valid[c]["match"], "ticker": valid[c]["ticker"]} for c in missing], "map_null_ticker": sorted(c for c in valid if c in cusip_map and not cusip_map[c].get("ticker"))})(sorted(c for c in valid if c not in cusip_map)))({c: r for c, r in seen.items() if valid_cusip(c)}))
def build_history(fetch: Fetch, recent: dict[str, list[Any]], index: dict[str, str], cusip_map: dict[str, dict[str, Any]], now: datetime) -> tuple[dict[str, Any], dict[str, dict[str, dict[str, Any]]]]:
    periods, times, rows_out, by_p, seen, prev = _report_periods(recent, now.date()), dict(zip(recent["accessionNumber"], recent["acceptanceDateTime"])), [], {}, {}, None
    for p in sorted(periods): recon: list[dict[str, Any]] = []; _, rows, amends, (acc, filed) = period_table(fetch, periods[p], recon, acceptance_times=times); pos, book = aggregate_positions(rows, index, cusip_map); [seen.setdefault(c, {"issuer": it["issuer"], "ticker": it["ticker"], "match": it["match"]}) for it in pos.values() for c in it["cusips"]]; tr = qoq_transitions(prev, pos) if prev is not None else []; rows_out.append({"period": p, "accession": acc, "filed": filed, "lag": filing_lag(p, filed), "rows": len(rows), "positions": len(pos), "long_book_usd": book["long_usd"], "put_notional_usd": book["put_notional_usd"], "call_notional_usd": book["call_notional_usd"], "amendments": len(amends), "reconciliation": worst_reconciliation(recon)["status"], "qoq": {n: sum(1 for r in tr if r["action"] == n) for n in _ACTIONS}}); by_p[p], prev = pos, pos
    return {"periods": rows_out, "cusip_coverage": cusip_coverage(seen, cusip_map)}, by_p
def reconcile_ownership(fetch: Fetch, recent: dict[str, list[Any]], by_period: dict[str, dict[str, dict[str, Any]]], index: dict[str, str], cusip_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    ordered, out = sorted(by_period), []
    for i, form in enumerate(recent["form"]):
        if form not in OWNERSHIP_FORMS: continue
        acc, filed = recent["accessionNumber"][i], recent["filingDate"][i]; parsed, _ = _fetch_event_doc(fetch, acc, (recent.get("primaryDocument") or [None] * (i + 1))[i]); row = {"form": form, "accession": acc, "filed": filed, "subject": (parsed or {}).get("subject"), "event_date": (parsed or {}).get("event_date")}
        if parsed is None: out.append({**row, "status": "DOCUMENT_UNAVAILABLE"}); continue
        ticker = _match_evt(parsed, index, cusip_map); key, day = ticker or (f"CUSIP:{parsed['cusip']}" if parsed["cusip"] else None), parsed["event_date"] or filed; before, after = next((p for p in reversed(ordered) if p <= day), None), next((p for p in ordered if p >= day), None); held = {p: by_period[p][key]["long_shares"] for p in (before, after) if p and key in by_period[p]}; base = {p: held[p] + sum(o["shares"] for o in by_period[p][key]["options"] if o["type"] == "CALL") for p in held}; sh = parsed["shares"] if parsed["reporting_owner_verified"] else None; near = lambda h: h > 0 and abs(sh / h - 1) <= OWNERSHIP_TOLERANCE; st = "SHARES_UNKNOWN" if sh is None else "NO_13F_HOLDING" if not base else "PENDING_13F" if after is None else ("CONSISTENT" if any(near(h) for h in (*held.values(), *base.values())) or (len(base) == 2 and min(base.values()) <= sh <= max(base.values())) else "DIVERGENT"); out.append({**row, "ticker": ticker, "shares": sh, "status": st, "thirteen_f_shares": held, "thirteen_f_shares_with_calls": base})
    return sorted(out, key=lambda r: (r["filed"], r["accession"]), reverse=True)
def build_panel(fetch: Fetch, panel: dict[str, Any], focus: set[str], index: dict[str, str], cusip_map: dict[str, dict[str, Any]], now: datetime) -> dict[str, Any]:
    filers, by_t = [], {}
    for f in panel["filers"]:
        try:
            sub = json.loads(fetch(f"https://data.sec.gov/submissions/CIK{int(f['cik']):010d}.json").decode("utf-8")); _req(int(sub.get("cik", -1)) == int(f["cik"]), "LEOPOLD_PANEL_IDENTITY_MISMATCH"); recent = _validated_recent(sub["filings"]["recent"])
            if len(_report_periods(recent, now.date())) < 2: recent = _full_recent(fetch, sub, now.date())
            periods = _report_periods(recent, now.date()); ordered = sorted(periods, reverse=True)[:2]; _req(len(ordered) >= 2, "LEOPOLD_PANEL_NEEDS_TWO_PERIODS"); times = dict(zip(recent["accessionNumber"], recent["acceptanceDateTime"])); tables = [(p, period_table(fetch, periods[p], acceptance_times=times, cik=f["cik"])) for p in ordered]; tr = qoq_transitions(aggregate_positions(tables[1][1][1], index, cusip_map)[0], (pos0 := aggregate_positions(tables[0][1][1], index, cusip_map)[0]))
        except (OSError, KeyError, ValueError, TypeError, ET.ParseError) as err: filers.append({"cik": f["cik"], "name": f["name"], "status": "UNAVAILABLE", "reason": str(err)[:60] if isinstance(err, ValueError) else type(err).__name__}); continue
        f0 = tables[0][1][3][1]; filers.append({"cik": f["cik"], "name": f["name"], "status": "OK", "period": tables[0][0], "filed": f0, "lag": filing_lag(tables[0][0], f0), "prior_period": tables[1][0], "positions": len(pos0)}); [by_t.setdefault(row["ticker"], []).append({"cik": f["cik"], "action": row["action"], "shares_change_pct": row["shares_change_pct"]}) for row in tr if row["ticker"] in focus]
    return {"version": panel["schema_version"], "filers_ok": sum(x["status"] == "OK" for x in filers), "filers_total": len(filers), "min_filers_for_signal": panel["min_filers_for_signal"], "filers": filers, "by_ticker": {t: {"holders": sum(r["action"] in ("NEW", "ADD", "TRIM", "UNCHANGED") for r in rs), "adds": sum(r["action"] in ("NEW", "ADD") for r in rs), "trims": sum(r["action"] in ("TRIM", "EXIT") for r in rs), "exits": sum(r["action"] == "EXIT" for r in rs), "filers": rs} for t, rs in by_t.items()}}
def build_extras(fetch: Fetch, document: dict[str, Any], submissions: dict[str, Any], index: dict[str, str], now: datetime, cusip_map: dict[str, dict[str, Any]] | None = None, panel: dict[str, Any] | None = None) -> None:
    cusip_map, status, ex_exc = (load_cusip_map() if cusip_map is None else cusip_map), {}, (OSError, KeyError, ValueError, TypeError, ET.ParseError)
    try: recent = _full_recent(fetch, submissions, now.date()); document["history"], by_p = build_history(fetch, recent, index, cusip_map, now); document["ownership_reconciliation"] = reconcile_ownership(fetch, recent, by_p, index, cusip_map); status["history"] = status["ownership_reconciliation"] = "OK"
    except ex_exc as err: status["history"] = status["ownership_reconciliation"] = f"UNAVAILABLE:{type(err).__name__}"
    try: focus = {it["ticker"] for it in document["positions"] if it["ticker"]} | {r["ticker"] for r in document["exits"] if r["ticker"]}; document["panel"] = build_panel(fetch, load_panel() if panel is None else panel, focus, index, cusip_map, now); [it.update({"panel": document["panel"]["by_ticker"].get(it["ticker"]) if it["ticker"] else None}) for it in document["positions"]]; status["panel"] = "OK" if document["panel"]["filers_ok"] == document["panel"]["filers_total"] else "PARTIAL"
    except ex_exc as err: status["panel"] = f"UNAVAILABLE:{type(err).__name__}"
    document["extras_status"] = status
EDGAR, MA_WINDOW_DAYS, MA_PER_NAME, PARSER_VERSION = "https://www.sec.gov/Archives/edgar/data/", 30, 2, 1
def _read(get: Any, url: str) -> bytes | None:
    try: return get(url)
    except (sec_lock.SecLockBusy, TimeoutError): raise
    except (OSError, ValueError): return None
rel_path = lambda cik, accession, document: (lambda doc, acc: f"{int(cik)}/{acc}/{doc}" if re.fullmatch(r"\d{18}", acc) and re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", doc) else None)(str(document).rsplit("/", 1)[-1], str(accession).replace("-", ""))
_rows = lambda recent: [] if not isinstance(recent, dict) or len(cols := [recent.get(k) for k in ("form", "filingDate", "accessionNumber", "primaryDocument")]) != 4 or any(not isinstance(c, list) for c in cols) or len({len(c) for c in cols}) != 1 else [(f, d, a, p, str(i)) for f, d, a, p, i in zip(*cols, recent.get("items") if isinstance(recent.get("items"), list) and len(recent.get("items")) == len(cols[0]) else [""] * len(cols[0])) if all(isinstance(x, str) for x in (f, d, a, p))]
_8K_CONFIG = ROOT / "config" / "v352-8k-items-v1.json"; eight_k_items, _age = (lambda: _rj(_8K_CONFIG)), (lambda filed, today: cp.parse_iso_day(filed) and (today - date.fromisoformat(filed)).days if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(filed or "")) and cp.parse_iso_day(filed) else None)
k8_events = lambda recent, cik, today: (lambda cfg: sorted(sorted(sorted({item: [filed, item, path] for form, filed, accession, primary, items in reversed(sorted(_rows(recent), key=lambda r: (r[1], r[2]), reverse=True)) if form in ("8-K", "8-K/A") and (age := _age(filed, today)) is not None and 0 <= age <= int(cfg["window_days"]) and (path := rel_path(cik, accession, primary)) for item in {i.strip() for i in items.split(",")} & cfg["items"].keys()}.values(), key=lambda r: (r[0], r[1]), reverse=True), key=lambda r: cfg["items"][r[1]]["tag"] != "利空")[: int(cfg["max_per_name"])], key=lambda r: (r[0], r[1]), reverse=True))(eight_k_items())
ma_filings = lambda recent, cik, today, days=MA_WINDOW_DAYS: [[form, filed, path] for form, filed, accession, primary in sorted(__import__("bottleneck_top20_v3").merger_rows(recent, today, days), key=lambda r: r[1], reverse=True) if (path := rel_path(cik, accession, primary))][:MA_PER_NAME]
SHELF_FORMS, SHELF_WINDOW_DAYS, PROSPECTUS_WINDOW_DAYS, QUARTERLY_WINDOW_DAYS, TEXT_MAX_CHARS, ATM_HEAD_CHARS = ("S-3", "S-3ASR"), 3 * 365, 365, 135, 6_000_000, 8_000; _COVER, _SOLD, _MONEY, _PROCEEDS, _TAG = re.compile(r"(?:aggregate\s+(?:initial\s+)?offering\s+price|aggregate\s+amount)\s+(?:of\s+)?(?:up\s+to\s+)?(?:approximately\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I), re.compile(r"\b(?:sold|issued|received|raised|generated|sales\s+of)\b", re.I), re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I), re.compile(r"(?:proceeds\s+(?:to\s+(?:us|the\s+company)\s+)?(?:of|totall?ing|was|were)\s+(?:approximately\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?|\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?\s+(?:in|of)\s+(?:aggregate\s+)?(?:gross\s+|net\s+)?proceeds)", re.I), re.compile(r"AtTheMarket|AtMarket|ATMOffering|AtmOffering|ATMProgram|AtmProgram|ATM[A-Z]"); plain, _usd = (lambda raw: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", (raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw)[:TEXT_MAX_CHARS * 3]))).strip()[:TEXT_MAX_CHARS]), (lambda amount, unit: float(amount.replace(",", "")) * {"million": 1e6, "billion": 1e9}.get((unit or "").lower(), 1.0))
shelf_cap, _newest = (lambda raw: _usd(m[1], m[2]) if (m := _COVER.search(plain(raw)[:60_000])) else None), (lambda recent, forms, today, days: max(rows, key=lambda r: r[1]) if (rows := [r for r in _rows(recent) if r[0] in forms and (age := _age(r[1], today)) is not None and 0 <= age <= days]) else None)
def killers_meta(recent: Any, cik: int, today: date, days: int | None = None) -> list[list[str]]:
    import global_universe as t09a; window, found = (t09a.KILLER_WINDOW_DAYS if days is None else int(days)), {}
    for form, filed, _a, _p, items in sorted(_rows(recent), key=lambda r: (r[1], r[2]), reverse=True):
        if (age := _age(filed, today)) is None or not 0 <= age <= window: continue
        if form in t09a.TERMINAL_FORMS: found.setdefault(("DELISTING_OR_DEREGISTRATION", filed, form), ["DELISTING_OR_DEREGISTRATION", filed, form])
        elif form.startswith("NT "): found.setdefault(("LATE_FILING_NOTICE", filed, form), ["LATE_FILING_NOTICE", filed, form])
        elif form in ("8-K", "8-K/A"): [found.setdefault((t09a.KILLER_ITEMS[item], filed, item), [t09a.KILLER_ITEMS[item], filed, item]) for item in (i.strip() for i in items.split(",")) if item in t09a.KILLER_ITEMS]
    return sorted(found.values(), key=lambda r: (r[1], r[0], r[2]), reverse=True)
def shelf_and_prospectus(recent: Any, cik: int, today: date, get: Any, prev: dict[str, Any] | None = None) -> dict[str, Any]:
    import global_universe as t09a; out: dict[str, Any] = {}; prior = ((prev or {}).get("atm") or {}) if (prev or {}).get("pv") == PARSER_VERSION else {}; (((old := prior.get("sh")), (raw := _read(get, EDGAR + path) if not (old and old[2] == path) and row[0] == "S-3" else b""), (out.__setitem__("sh", old if old and old[2] == path else [row[0], row[1], path, shelf_cap(raw) if row[0] == "S-3" else None]) if raw is not None else None)) if (row := _newest(recent, SHELF_FORMS, today, SHELF_WINDOW_DAYS)) and (path := rel_path(cik, row[2], row[3])) else None); b5_rows = sorted((r for r in _rows(recent) if r[0] == "424B5" and (age := _age(r[1], today)) is not None and 0 <= age <= PROSPECTUS_WINDOW_DAYS), key=lambda r: (r[1], r[2]), reverse=True)
    if (row := b5_rows[0] if b5_rows else None) and (path := rel_path(cik, row[2], row[3])):
        old, old_tx = prior.get("p"), prior.get("tx"); valid_old_tx = isinstance(old_tx, list) and len(old_tx) == 3 and bool(old_tx[2]) and (tx_age := _age(str(old_tx[0]), today)) is not None and 0 <= tx_age <= PROSPECTUS_WINDOW_DAYS
        if old and old[1] == path: out["p"] = old; (out.__setitem__("tx", old_tx) if valid_old_tx else None)
        elif (raw := _read(get, EDGAR + path)) is not None: parsed = t09a.parse_offering_text(plain(raw)[:ATM_HEAD_CHARS], "424B5"); out["p"] = [row[1], path, 1 if parsed["atm"] else 0, parsed["capacity_usd"]]; (out.__setitem__("tx", [row[1], path, list(parsed["toxic_terms"])]) if parsed.get("toxic_terms") else (out.__setitem__("tx", old_tx) if valid_old_tx else None))
        if "tx" not in out and len(b5_rows) > 1 and callable(get):
            for extra in b5_rows[1:6]:
                if (ep := rel_path(cik, extra[2], extra[3])) and not (old and old[1] == ep) and (eraw := _read(get, EDGAR + ep)) is not None and (eparsed := t09a.parse_offering_text(plain(eraw)[:ATM_HEAD_CHARS], "424B5")).get("toxic_terms"): out["tx"] = [extra[1], ep, list(eparsed["toxic_terms"])]; break
    return out
tagged_atm_sales = lambda facts, recent, cik, today: None if (best := max(((r["filed"], float(r["val"]), str(r["accn"])) for concepts in ((facts or {}).get("facts") or {}).values() for name, body in (concepts or {}).items() if _TAG.search(name) for r in ((body or {}).get("units") or {}).get("USD") or [] if r.get("form") == "10-Q" and isinstance(r.get("val"), (int, float)) and r["val"] > 0 and r.get("filed") and r.get("accn") and (age := _age(str(r["filed"]), today)) is not None and 0 <= age <= QUARTERLY_WINDOW_DAYS), key=lambda x: x[0], default=None)) is None else [best[0], None, best[1], "tag", next((rel_path(cik, a, d) for _, _, a, d, _ in _rows(recent) if a == best[2]), None)]; _excerpt = lambda sentence, lo, hi: sentence if len(sentence) <= 200 else (lambda start: (lambda end: (lambda tail: ("…" if start else "") + (tail[:k] if end < len(sentence) and (k := tail.rfind(" ")) >= hi - start else tail) + ("…" if end < len(sentence) else ""))(sentence[start:end]))(start + 200 if hi - start <= 200 else hi))(0 if hi <= 200 else sentence.rfind(" ", 0, max(0, lo - 80)) + 1)
def atm_sales_sentence(raw: bytes | str) -> tuple[str, float | None] | None:
    import global_universe as t09a
    for s in re.split(r"(?<=[.;])\s+(?=[A-Z])", plain(raw)):
        if len(s) <= 700 and t09a._ATM.search(s) and _SOLD.search(s):
            amount, (lo, hi) = (_usd(m[1] or m[3], m[2] or m[4]), m.span()) if (m := _PROCEEDS.search(s)) else (None, (0, 0))
            if amount is not None or _MONEY.search(s): return _excerpt(s, lo, hi), amount
    return None
quarterly_atm_sales = lambda recent, cik, today, facts, get, prev=None: None if (row := _newest(recent, ("10-Q",), today, QUARTERLY_WINDOW_DAYS)) is None else (tagged if (tagged := tagged_atm_sales(facts, recent, cik, today)) else (None if not (path := rel_path(cik, row[2], row[3])) else (old if (old := ((prev or {}).get("atm") or {}).get("q") if (prev or {}).get("pv") == PARSER_VERSION else None) and old[4] == path else ([row[1], hit[0], hit[1], "text", path] if (raw := _read(get, EDGAR + path)) is not None and (hit := atm_sales_sentence(raw)) else None))))
ORDER_ITEMS, NEWS_WINDOW_DAYS, NEWS_FILINGS_MAX, NEWS_PER_NAME, SENTENCE_MAX = ("1.01", "7.01", "8.01"), 60, 4, 2, 240; _ORDER, _NOT_ORDER, _CUSTOMER, _AMOUNT = re.compile(r"\b(?:purchase\s+orders?|(?:new|follow[- ]on|repeat|production|volume)\s+orders?|orders?\s+(?:from|worth|valued|totall?ing)|order\s+backlog|backlog|supply\s+(?:agreements?|contracts?)|(?:was|were|been|being|has|have)\s+awarded|contract\s+awards?|awarded\s+(?:a\s+|an\s+)?(?:\w+\s+){0,3}?(?:contract|order|agreement))", re.I), re.compile(r"financ|credit|\bloans?\b|\bnotes?\b|indenture|debenture|convertible|revolv|underwrit|\boffering|prospectus|registration|\bATM\b|at[\s-]the[\s-]market|equity\s+distribution|sales\s+agreement|\bleas(?:e|es|ed|ing)\b|litigation|lawsuit|plaintiff|\bcourt\b|settlement|arbitration|securities\s+purchase|stock\s+purchase|share\s+purchase|asset\s+purchase|equity\s+purchase|purchase\s+price|repurchase|merger|acquisition|dividend|restricted\s+stock|equity\s+awards?|stock\s+units?|\bRSUs?\b|grants?\s+of|options?\s+to\s+purchase|outlook|guidance|terminat|non-binding|\bMOU\b|memorand|letter\s+of\s+intent", re.I), re.compile(r"\b(?:from|with|by|for|to)\s+((?:[A-Z][\w&.'-]*\s+){0,3}(?:Inc\.?|Corp\.?|Corporation|Co\.|Company|LLC|Ltd\.?|Limited|plc|AG|GmbH|S\.A\.|N\.V\.|B\.V\.|Holdings|Technologies|Systems))\b"), re.compile(r"(?:US)?\$\s?(\d[\d,]*(?:\.\d+)?)\s*(million|billion)?", re.I)
def order_sentences(text: str, registrant: str = "") -> list[tuple[str, float | None, str | None]]:
    out = []
    for raw in re.split(r"(?<=[.;!?])\s+(?=[A-Z\"(])", plain(text)):
        if len(raw) <= 700 and _ORDER.search(raw) and not _NOT_ORDER.search(raw) and raw.count("$") <= 3 and len(re.findall(r"[A-Za-z]{3,}", raw)) >= 8:
            amount, who = (_usd(m[1], m[2]) if (m := _AMOUNT.search(raw)) else None), next((m[1].strip() for m in _CUSTOMER.finditer(raw) if registrant[:12].lower() not in m[1].lower() or not registrant), None)
            if amount is not None or who is not None: out.append((raw if len(raw) <= SENTENCE_MAX else raw[:SENTENCE_MAX].rsplit(" ", 1)[0] + "…", amount, who[:60] if who else None))
    return out
_exhibit = lambda index_json: next((n for n in sorted(_try(lambda: [str(i.get("name", "")) for i in json.loads(index_json.decode("utf-8"))["directory"]["item"]], (), (ValueError, KeyError, TypeError, UnicodeError))) if re.search(r"ex[-_.]?99", n, re.I) and re.fullmatch(r"[A-Za-z0-9_.-]{1,120}\.(?:htm|html|txt)", n)), None)
def order_news(recent: Any, cik: int, today: date, get: Any, registrant: str = "", prev: dict[str, Any] | None = None) -> tuple[list[list[Any]], list[str]]:
    same = (prev or {}).get("pv") == PARSER_VERSION; done, kept = (set((prev or {}).get("nx") or []) if same else set()), [r for r in ((prev or {}).get("on") or []) if same and isinstance(r, list) and len(r) == 5]; rows = sorted((r for r in _rows(recent) if r[0] in ("8-K", "8-K/A") and any(i.strip() in ORDER_ITEMS for i in r[4].split(",")) and (age := _age(r[1], today)) is not None and 0 <= age <= NEWS_WINDOW_DAYS), key=lambda r: r[1], reverse=True)[:NEWS_FILINGS_MAX]; found, retry = [], set()
    for _form, filed, accession, primary, _ in rows:
        acc = accession.replace("-", "")
        if acc in done or not (base := rel_path(cik, accession, primary)): continue
        docs, complete, index = [base], True, _read(get, f"{EDGAR}{cik}/{acc}/index.json"); complete = complete if index is not None else False; (docs.append(f"{cik}/{acc}/{ex}") if index is not None and (ex := _exhibit(index)) else None)
        for path in docs:
            if (raw := _read(get, EDGAR + path)) is None: complete = False
            else: found.extend([filed, sentence, amount, who, path] for sentence, amount, who in order_sentences(raw, registrant)[:NEWS_PER_NAME])
        if not complete: retry.add(acc)
    seen = sorted((done | {r[2].replace("-", "") for r in rows} - retry) & {a.replace("-", "") for _, _, a, _, _ in _rows(recent)}); fresh = [r for r in kept + found if (age := _age(str(r[0]), today)) is not None and 0 <= age <= NEWS_WINDOW_DAYS]; return sorted({(r[0], r[1]): r for r in fresh}.values(), key=lambda r: (r[0], r[4]), reverse=True)[:NEWS_PER_NAME], seen
def company_record(recent: Any, cik: int, today: date, get: Any, facts: Any = None, prev: dict[str, Any] | None = None, registrant: str = "") -> dict[str, Any]: news, seen = order_news(recent, cik, today, get, registrant, prev); rec = {k: v for k, v in (("on", news), ("nx", seen), ("ma", ma_filings(recent, cik, today)), ("k8", k8_events(recent, cik, today)), ("kl", killers_meta(recent, cik, today))) if v}; atm = shelf_and_prospectus(recent, cik, today, get, prev); (atm.__setitem__("q", q) if (atm.get("p", [0, 0, 0])[2] or atm.get("sh") or tagged_atm_sales(facts, recent, cik, today)) and (q := quarterly_atm_sales(recent, cik, today, facts, get, prev)) else None); return {**rec, **({"atm": atm} if atm else {}), **({"pv": PARSER_VERSION} if rec or atm else {})}
CAPITAL_TAGS = {"buyback_usd": ("PaymentsForRepurchaseOfCommonStock", "USD", True), "buyback_shares": ("StockRepurchasedDuringPeriodShares", "shares", True), "auth_usd": ("StockRepurchaseProgramAuthorizedAmount1", "USD", False), "auth_remaining_usd": ("StockRepurchaseProgramRemainingAuthorizedRepurchaseAmount1", "USD", False), "sbc_usd": ("ShareBasedCompensation", "USD", True)}; _BB, _BB_AUTH, _BB_LEFT = re.compile(r"repurchase|buy[\s-]?back", re.I), re.compile(r"(?:authoriz|approv)\w*\s[^.;$]{0,120}?(?:repurchase|buy[\s-]?back)[^.;$]{0,80}?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?|(?:repurchase|buy[\s-]?back)[^.;$]{0,60}?up\s+to\s+(?:an\s+aggregate\s+of\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I), re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?\s+(?:remained|remains|remaining|was\s+available|is\s+available|available\s+for\s+(?:future\s+)?repurchase)", re.I)
def _flow_ttm(rows: list[dict[str, Any]]) -> list[Any] | None:
    if not (facts := cp.latest_facts(rows, duration=True)): return None
    dur = lambda r: (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days; annual, last = sorted((r for r in facts if 350 <= dur(r) <= 380), key=lambda r: r["end"]), max(facts, key=lambda r: (r["end"], dur(r)))
    if 350 <= dur(last) <= 380: return [float(last["val"]), last["end"]]
    for a in reversed(annual):
        if abs((date.fromisoformat(last["start"]) - date.fromisoformat(a["end"])).days) <= 10 and (prior := next((r for r in facts if r["start"] == a["start"] and r is not a and abs(dur(r) - dur(last)) <= 10), None)): return [float(last["val"]) + float(a["val"]) - float(prior["val"]), last["end"]]
    return [float(annual[-1]["val"]), annual[-1]["end"]] if annual else None
capital_facts = lambda facts: (lambda gaap: {key: got for key, (tag, unit, flow) in CAPITAL_TAGS.items() if (rows := [r for r in (((gaap.get(tag) or {}).get("units") or {}).get(unit) or []) if isinstance(r, dict)]) and (got := _flow_ttm(rows) if flow else ((lambda r: [float(r["val"]), r["end"]])(max(inst, key=lambda r: (r["end"], r["filed"]))) if (inst := cp.latest_facts(rows, duration=False)) else None))})(((facts or {}).get("facts") or {}).get("us-gaap") or {})
def buyback_authorization(raw: bytes | str) -> dict[str, list[Any]]: out: dict[str, list[Any]] = {}; [(g := m.groups(), out.__setitem__(key, [_usd(*(g[:2] if g[0] else g[2:])), s if len(s) <= SENTENCE_MAX else s[:SENTENCE_MAX].rsplit(" ", 1)[0] + "…"])) for s in re.split(r"(?<=[.;])\s+(?=[A-Z])", plain(raw)) if len(s) <= 700 and _BB.search(s) for key, rx in (("auth_usd", _BB_AUTH), ("remaining_usd", _BB_LEFT)) if key not in out and (m := rx.search(s))]; return out
def buyback_filings(recent: Any, cik: int, today: date, get: Any, days: int = 400, max_docs: int = 4) -> dict[str, list[Any]]: found: dict[str, list[Any]] = {}; docs = sorted((r for r in _rows(recent) if r[0] in ("10-K", "10-Q", "8-K") and (a := _age(r[1], today)) is not None and 0 <= a <= days), key=lambda r: (r[1], r[2]), reverse=True)[:max_docs]; [[found.setdefault(k, [filed, amt, s, path]) for k, (amt, s) in buyback_authorization(raw).items()] for _f, filed, acc, pri, _i in docs if (path := rel_path(cik, acc, pri)) and (raw := _read(get, EDGAR + path)) is not None]; return found
SEC_BULK_URL, SEC_BULK_ALLOWED_HOSTS, BULK_LOCK_REL, MANIFEST_NAME, ZIP_NAME = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip", frozenset(("www.sec.gov", "data.sec.gov")), "data/v342-publication/sec-bulk-download.lock", "manifest.v1.json", "companyfacts.zip"; MAX_ZIP_BYTES, MAX_MEMBERS, MAX_MEMBER_BYTES, MAX_RATIO, MAX_TOTAL_UNCOMPRESSED, CHUNK_BYTES, WAL_BATCH, CURSOR_CHECKPOINT_EVERY = 2_500_000_000, 30_000, 256 * 1024 * 1024, 300.0, 40 * 1024 ** 3, 1024 * 1024, 5_000, 500; CIK_MEMBER_RE, CCY_RE = re.compile(r"^CIK(\d{10})\.json$"), re.compile(r"^[A-Z]{3}$"); _bad_https = lambda u: (p := urlparse(u)).scheme != "https" or p.hostname not in SEC_BULK_ALLOWED_HOSTS or p.port not in (None, 443) or bool(p.username or p.password)
@contextmanager
def sec_bulk_lock(lock_file: Path, *, wait_seconds: float = 0.0, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep) -> Iterator[None]:
    """Acquire dedicated non-blocking bulk lock separate from sec-fair-access.lock."""; lp = Path(lock_file); sec_lock._safe_path(lp); lp.parent.mkdir(parents=True, exist_ok=True); deadline = clock_fn() + max(0.0, float(wait_seconds))
    while True:
        holder = sec_lock._locked(lp)
        try: holder.__enter__(); break
        except OSError:
            if clock_fn() >= deadline: raise sec_lock.SecLockBusy("SEC_BULK_LOCK_BUSY") from None
            sleep_fn(0.05)
    try: yield
    finally: holder.__exit__(None, None, None)
def download_companyfacts_zip(dest_dir: Path, *, url: str = SEC_BULK_URL, opener: Any = None, force: bool = False, lock_path: Path | None = None, wait_seconds: float = 0.0, headers: dict[str, str] | None = None) -> dict[str, Any]:
    """Conditionally stream SEC companyfacts.zip into dest_dir using 1 MiB chunks and atomic rename."""
    import core_primitives as sch; dest = Path(os.path.abspath(dest_dir)); cp.assert_no_reparse(dest, check_file=False, err="SEC_BULK_UNSAFE_PATH"); _req(not _bad_https(url) and not urlparse(url).fragment, "SEC_BULK_URL_REFUSED"); dest.mkdir(parents=True, exist_ok=True); zpath, mpath, part = dest / ZIP_NAME, dest / MANIFEST_NAME, dest / (ZIP_NAME + ".part"); manifest = m if isinstance(m := cp.safe_read_json(mpath, {}), dict) else {}
    with sec_bulk_lock(lock_path or dest / "sec-bulk-download.lock", wait_seconds=wait_seconds):
        req_headers = dict(headers if headers is not None else sch.sec_identity_headers()); (req_headers.update({"If-None-Match": str(manifest["etag"])} if manifest.get("etag") else {}), req_headers.update({"If-Modified-Since": str(manifest["last_modified"])} if manifest.get("last_modified") else {})) if zpath.is_file() and not force else None; op, req = opener or _no_redirect_opener(lambda u: _req(not _bad_https(u), "SEC_BULK_REDIRECT_REFUSED")), urllib.request.Request(url, headers=req_headers)
        try: resp = op.open(req, timeout=60)
        except urllib.error.HTTPError as err:
            if err.code == 304: return {"status": "NOT_MODIFIED", "zip_path": str(zpath), "manifest": manifest}
            raise
        if getattr(resp, "status", None) == 304: return {"status": "NOT_MODIFIED", "zip_path": str(zpath), "manifest": manifest}
        hasher, size = hashlib.sha256(), 0
        try:
            with part.open("wb") as fh:
                while chunk := resp.read(CHUNK_BYTES): _req((size := size + len(chunk)) <= MAX_ZIP_BYTES, "SEC_BULK_ZIP_TOO_LARGE"); hasher.update(chunk); fh.write(chunk)
            digest, r_hdrs = hasher.hexdigest(), getattr(resp, "headers", {}) or {}; os.replace(part, zpath)
        except Exception: part.unlink(missing_ok=True); raise
        finally: (resp.close() if hasattr(resp, "close") else None)
        same_zip = manifest.get("sha256") == digest; new_m = {"schema": "SEC_BULK_MANIFEST_V1", "etag": r_hdrs.get("ETag") or r_hdrs.get("etag"), "last_modified": r_hdrs.get("Last-Modified") or r_hdrs.get("last-modified"), "sha256": digest, "size_bytes": size, "downloaded_at": cp.utc_iso(), "cursor_cik": int(manifest.get("cursor_cik") or 0) if same_zip else 0, "ingested": int(manifest.get("ingested") or 0) if same_zip else 0, "completed": bool(manifest.get("completed")) if same_zip else False}; cp.atomic_write_json(mpath, new_m, fsync_dir=False); return {"status": "DOWNLOADED", "size_bytes": size, "sha256": digest, "zip_path": str(zpath), "manifest": new_m}
validate_zip_member = lambda info: (name := info.filename, _req(name and not name.startswith(("/", "\\")) and "\\" not in name and ":" not in name and ".." not in name.split("/"), f"ZIP_PATH_TRAVERSAL:{name[:60]}"), _req((info.external_attr >> 16) & 0o170000 != 0o120000, f"ZIP_SYMLINK_FORBIDDEN:{name[:60]}"), _req(m := CIK_MEMBER_RE.fullmatch(name), f"ZIP_MEMBER_NAME_INVALID:{name[:60]}"), _req(0 <= info.file_size <= MAX_MEMBER_BYTES, f"ZIP_MEMBER_TOO_LARGE:{name}"), _req(info.compress_size >= 0 and not (info.compress_size == 0 and info.file_size > 0) and not (info.compress_size > 0 and info.file_size / info.compress_size > MAX_RATIO), f"ZIP_BOMB_RATIO_EXCEEDED:{name}"), int(m.group(1)))[6]
def canonical_fpi_currency(facts: dict[str, Any], ticker: str | None = None) -> tuple[str, list[str]]:
    """Select primary reporting currency without mixing convenience USD translation into non-USD FPI series."""
    import revenue_consensus_quarterly as m351; froot, by_end, units_seen = ((facts or {}).get("facts") or {}), {}, set(); [(units_seen.add(unit), by_end.setdefault(str(r["end"]), set()).add(unit)) for tax, tags in (("us-gaap", m351.TAGS["rev"]), ("ifrs-full", m351.IFRS_TAGS["rev"])) for tag in tags for unit, rows in ((froot.get(tax) or {}).get(tag) or {}).get("units", {}).items() if isinstance(unit, str) and CCY_RE.fullmatch(unit) and isinstance(rows, list) for r in rows if isinstance(r, dict) and r.get("form") in m351.FORMS and r.get("end") and "start" in r and cp.finite_float(r.get("val")) is not None]; pinned, mixed = FPI_CURRENCY.get(str(ticker or "").strip().upper()), any(len(cs) > 1 for cs in by_end.values()); return (pinned if (pinned and (pinned in units_seen or not units_seen)) else (m351.unit_of(facts) if facts else "USD")), (["CURRENCY_MIX_QUARANTINE"] if mixed else [])
_extract_pit_rows = lambda facts, sym, ccy, floor_iso, obs_utc: (lambda m351, froot: [{"symbol": sym, "metric": metric, "period_end": end, "filed_date": filed, "observed_at_utc": obs_utc, "value": val, "ccy": ccy, "tier": 1, "source_id": "sec-edgar-bulk"} for kind, g_tags, i_tags in (("TotalRevenue", m351.TAGS["rev"], m351.IFRS_TAGS["rev"]), ("GrossProfit", m351.TAGS["gp"], m351.IFRS_TAGS["gp"])) for tax, tags in (("us-gaap", g_tags), ("ifrs-full", i_tags)) for tag in tags for r in (((froot.get(tax) or {}).get(tag) or {}).get("units") or {}).get(ccy) or [] if isinstance(r, dict) and r.get("form") in m351.FORMS and cp.canonical_day(end := r.get("end")) and cp.canonical_day(filed := r.get("filed")) and end >= floor_iso and filed >= end and cp.canonical_day(st := r.get("start")) and (val := cp.finite_float(r.get("val"))) is not None and (metric := (f"quarterly{kind}" if 75 <= (days := (date.fromisoformat(end) - date.fromisoformat(st)).days) <= 115 else (f"annual{kind}" if 330 <= days <= 385 else None)))])(__import__("revenue_consensus_quarterly"), (facts or {}).get("facts") or {})
def _read_member_bounded(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    buf, total = bytearray(), 0
    with zf.open(info, "r") as stream:
        while chunk := stream.read(CHUNK_BYTES): _req((total := total + len(chunk)) <= MAX_MEMBER_BYTES, f"ZIP_MEMBER_ACTUAL_SIZE_EXCEEDED:{info.filename}"); _req(not (info.compress_size == 0 and total > 0) and not (info.compress_size > 0 and total / info.compress_size > MAX_RATIO), f"ZIP_BOMB_RATIO_EXCEEDED:{info.filename}"); buf.extend(chunk)
    return bytes(buf)
def stream_ingest_zip(zip_path: Path, pit_dir: Path, *, pit_conn: sqlite3.Connection | None = None, manifest_path: Path | None = None, cik_symbols: Mapping[int, str] | None = None, today: date | None = None, max_members: int | None = None, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, force: bool = False) -> dict[str, Any]:
    """Stream companyfacts.zip member-by-member into sec_pit and batched global_pit.sqlite with resume cursor."""
    import global_universe as gps, global_universe as pit_store; zpath = Path(os.path.abspath(zip_path)); cp.assert_no_reparse(zpath, err="SEC_BULK_UNSAFE_PATH"); day, obs_utc = (today or datetime.now(timezone.utc).date()), cp.utc_iso(); mdoc = m if isinstance(m := (cp.safe_read_json(manifest_path, {}) if manifest_path else {}), dict) else {}; fresh_run = force or mdoc.get("completed") is True; cursor_cik, base_ingested = (0, 0) if fresh_run else (int(mdoc.get("cursor_cik") or 0), int(mdoc.get("ingested") or 0)); processed, written, failed, quarantined, batch, floor_iso = 0, 0, 0, 0, [], (day - timedelta(days=int(365.25 * pit_store.WINDOW_YEARS))).isoformat()
    with zipfile.ZipFile(zpath, "r") as zf:
        infos = zf.infolist(); _req(len(infos) <= MAX_MEMBERS, "ZIP_MEMBER_COUNT_EXCEEDED"); pairs = sorted((validate_zip_member(i), i) for i in infos); _req(sum(i.file_size for _, i in pairs) <= MAX_TOTAL_UNCOMPRESSED, "ZIP_TOTAL_SIZE_EXCEEDED"); mtime_ns, total_members, hit_limit = zpath.stat().st_mtime_ns, len(pairs), False
        for cik, info in pairs:
            if cik <= cursor_cik: continue
            if (max_members is not None and processed >= max_members) or (deadline is not None and clock_fn() >= deadline): hit_limit = True; break
            raw = _read_member_bounded(zf, info)
            try:
                doc = json.loads(raw.decode("utf-8")); _req(isinstance(doc, dict) and (doc.get("cik") is None or int(doc["cik"]) == cik), "SEC_COMPANYFACTS_CIK_MISMATCH"); pit_store.write(pit_dir, pit_store.record(doc, cik, day, mtime_ns)); written += 1; sym = (cik_symbols.get(cik) if cik_symbols else None) or doc.get("ticker") or f"CIK{cik:010d}"; ccy, qflags = canonical_fpi_currency(doc, str(sym)); quarantined += int(bool(qflags))
                if pit_conn is not None:
                    batch.extend(_extract_pit_rows(doc, str(sym).upper(), ccy, floor_iso, obs_utc))
                    if len(batch) >= WAL_BATCH: gps.upsert_fundamentals(pit_conn, batch); batch.clear()
            except (ValueError, UnicodeError, TypeError, KeyError): failed += 1
            processed += 1; cursor_cik = cik; (cp.atomic_write_json(manifest_path, {**mdoc, "cursor_cik": cursor_cik, "ingested": base_ingested + processed, "completed": False}, fsync_dir=False) if manifest_path and processed % CURSOR_CHECKPOINT_EVERY == 0 else None)
        if pit_conn is not None and batch: gps.upsert_fundamentals(pit_conn, batch); batch.clear()
    completed = not hit_limit; (cp.atomic_write_json(manifest_path, {**mdoc, "cursor_cik": cursor_cik, "ingested": base_ingested + processed, "completed": completed, "last_ingest_at": obs_utc}, fsync_dir=False) if manifest_path else None); return {"status": "OK" if completed else "PARTIAL", "total_members": total_members, "processed": processed, "written": written, "failed": failed, "currency_quarantined": quarantined, "cursor_cik": cursor_cik, "completed": completed}
RIGHTS_PIN_PATH, ADR_MAP_PATH = ROOT / "config" / "nonus-revenue-rights-v1.json", ROOT / "config" / "option-adr-map-v1.json"; ALLOWED_HOSTS = frozenset(("data.sec.gov", "www.sec.gov", "openapi.twse.com.tw", "www.tpex.org.tw")); TWSE_MONTHLY_URL, TPEX_MONTHLY_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"; IFRS_REVENUE_TAGS, T04A_FPI_ISSUERS, T04A_TW_ISSUERS, FAIR_INTERVAL_S, MAX_BODY_BYTES, _LAST_FETCH = (("ifrs-full", "Revenue"), ("ifrs-full", "RevenueFromContractsWithCustomers")), {"ASX": 1122411, "CCJ": 1009001, "NBIS": 1513845, "POET": 1437424, "TSM": 1046179}, ("3006.TW", "3363.TWO", "3661.TW", "5351.TWO", "6451.TW"), 0.22, 12_000_000, 0.0; _MONTH_MAP, _QUARTER_BOUNDS, _QUARTER_MONTHS = {**{n: i for i, n in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"), 1)}, **{n: i for i, n in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}, "sept": 9}, {1: ("01-01", "03-31"), 2: ("04-01", "06-30"), 3: ("07-01", "09-30"), 4: ("10-01", "12-31")}, {q: tuple(f"{m:02d}" for m in range(q * 3 - 2, q * 3 + 1)) for q in (1, 2, 3, 4)}
tw_issuers = lambda root: tuple((ap := __import__("core_primitives")).tw_symbols(root)) or (T04A_TW_ISSUERS if ap.load(root) is None else ())
def fpi_issuers(root: Path) -> dict[str, int]:
    import core_primitives as active_pool, global_universe as pit_store, sec_core_b33 as sec_b33
    if (pool := active_pool.load(root)) is None: return dict(T04A_FPI_ISSUERS)
    syms, cbase = set(active_pool.symbols(root)), Path(root).resolve().parent / "Cache"; out = {t: c for t, c in T04A_FPI_ISSUERS.items() if t in syms}; ciks_dir, pit_dir = cbase / "sec_companyfacts" / "ciks", cbase / "sec_pit"; [out.__setitem__(sym, cik_int) for m in pool.get("members", []) if (sym := str(m.get("symbol") or "").upper()) and sym not in out and (cik := m.get("cik")) is not None and (cik_int := _try(lambda c=cik: int(c), None, (TypeError, ValueError))) is not None and (facts := cp.safe_read_json(ciks_dir / f"CIK{cik_int:010d}.json") or ({"cik": cik_int, "facts": rec["facts"]} if pit_dir.is_dir() and (rec := pit_store.read(pit_dir, cik_int)) and isinstance(rec.get("facts"), dict) else None)) and sec_b33._is_ifrs_or_fpi(facts)]; return out
class NonUsSourceError(RuntimeError):
    def __init__(self, reason: str): self.reason = reason; super().__init__(reason)
_sha256, _t04a_req = cp.sha256_hex, (lambda ok, msg, cls=NonUsSourceError: cp.req(ok, msg, cls))
def load_rights_pins(path: Path = RIGHTS_PIN_PATH) -> dict[str, dict[str, Any]]: doc, out = _rj(path), {}; _t04a_req(doc.get("schema") == "nonus-revenue-rights-v1" and isinstance(doc.get("sources"), list), "RIGHTS_PIN_SCHEMA_INVALID"); [(_t04a_req(isinstance(row.get("source_id"), str) and isinstance(row.get("allowed_hosts"), list) and set(row["allowed_hosts"]).issubset(ALLOWED_HOSTS), "RIGHTS_PIN_HOST_INVALID"), _t04a_req(row.get("terms_review_status") == "approved", "RIGHTS_PIN_UNAPPROVED"), out.__setitem__(row["source_id"], row)) for row in doc["sources"] if row.get("module") in (None, "t04a")]; return out
def load_adr_identity_map(path: Path = ADR_MAP_PATH) -> dict[str, dict[str, Any]]: out = {}; [(out.__setitem__(adr, rec := {"adr_symbol": adr, "local_symbol": loc.upper(), "adr_ratio": ratio, "shares_per_adr": ratio, "separate_identity": True, "price_converted": False, "source_form": (row.get("source") or {}).get("form"), "source_filed": (row.get("source") or {}).get("filed")}), out.__setitem__(loc.upper(), rec)) for loc, row in (_rj(path).get("listings") or {}).items() if (adr := str(row.get("adr", "")).strip().upper()) and cp.pos_float(ratio := row.get("ratio"))]; return out
assert_allowed_url = lambda url: (lambda p: _t04a_req(p.scheme == "https" and p.hostname in ALLOWED_HOSTS and not (p.username or p.password) and p.port in (None, 443) and not p.fragment, "NONUS_HOST_NOT_ALLOWED"))(urllib.parse.urlsplit(url))
def fetch_public_bytes(url: str, *, timeout: int = 30) -> tuple[bytes, str]:
    import sec_core_b33 as sec_b32; global _LAST_FETCH; assert_allowed_url(url); ua = sec_b32.declared_agent() if (urllib.parse.urlsplit(url).hostname or "").endswith("sec.gov") else "InvestorIntelligence-T04a/1.0 (public exchange OpenAPI)"; (time.sleep(delay) if (delay := _LAST_FETCH + FAIR_INTERVAL_S - time.monotonic()) > 0 else None); _LAST_FETCH = time.monotonic()
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedir(assert_allowed_url)).open(urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json,text/html,*/*", "Accept-Encoding": "identity"}, method="GET"), timeout=timeout) as resp: _t04a_req(resp.getcode() == 200, "NONUS_HTTP_UNEXPECTED_STATUS"); raw = cp.read_bounded_stream(resp, MAX_BODY_BYTES, err="NONUS_BODY_TOO_LARGE", exc_cls=NonUsSourceError)
    return raw, _sha256(raw)
_quarter_dates, _parse_number, _plain = (lambda year, quarter: (f"{year:04d}-{_QUARTER_BOUNDS[quarter][0]}", f"{year:04d}-{_QUARTER_BOUNDS[quarter][1]}")), (lambda text: None if not (cl := text.replace(",", "").replace("$", "").replace("NT", "").replace("US", "").replace("CA", "").strip()) or cl in ("-", "—", "–", "N/A", "n/a", "n/m") else cp.finite_float("-" + cl[1:-1].strip() if cl.startswith("(") and cl.endswith(")") else cl, allow_str=True)), (lambda s: html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ").replace("\u200b", " ")); _clean_html_text, _extract_html_tables = (lambda raw_html: "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in _plain(re.sub(r"(?i)</(td|th)[^>]*>", " | ", re.sub(r"(?i)</(tr|p|div|li|h[1-6]|br)[^>]*>", "\n", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw_html)))).splitlines() if ln.strip())), (lambda raw_html: [rows for tm in re.finditer(r"(?is)<table\b[^>]*>(.*?)</table>", raw_html) if (rows := [r for rm in re.finditer(r"(?is)<tr\b[^>]*>(.*?)</tr>", tm.group(1)) if (r := [txt for cm in re.finditer(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]>", rm.group(1)) if (txt := re.sub(r"\s+", " ", _plain(cm.group(1))).strip())])])])
def extract_ifrs_companyfacts(facts: dict[str, Any], source_sha256: str, *, report_day: date) -> dict[str, Any]:
    import bottleneck_top20_v3 as rank, sec_core_b33 as sec_b33; ifrs, annual_rows, currencies = (facts.get("facts", {}) if isinstance(facts, dict) else {}).get("ifrs-full") or {}, [], []; [(currencies.append(unit) if unit not in currencies else None, annual_rows.extend({"tag": f"ifrs-full:{tag}", "start": s, "end": e, "filed": r["filed"], "val": float(r["val"]), "unit": unit, "form": r.get("form"), "accession": r.get("accn")} for r in rank._latest_facts(rows, duration=True) if cp.canonical_day(s := r.get("start")) and cp.canonical_day(e := r.get("end")) and 330 <= (date.fromisoformat(e) - date.fromisoformat(s)).days <= 385 and r["val"] > 0)) for _, tag in IFRS_REVENUE_TAGS for units in ((ifrs.get(tag) or {}).get("units", {}),) if isinstance(units, dict) for unit, rows in units.items() if isinstance(unit, str) and cp.CURRENCY.fullmatch(unit) and isinstance(rows, list)]; annual_rows.sort(key=lambda r: (r["end"], r["filed"]), reverse=True); return {"primary_currency": next((c for c in currencies if c != "USD"), currencies[0] if currencies else None), "currencies": currencies, "annual_rows": annual_rows[:6], "direct_quarterly": sec_b33.derive_quarterly_revenue({"cik": facts.get("cik"), "facts": {"ifrs-full": {t: ifrs[t] for _, t in IFRS_REVENUE_TAGS if t in ifrs}}}, source_sha256, report_day=report_day)}
_parse_date_token, _quarter_start_for_end, _scale_unit, _rev_row_nums = (lambda token: (_try(lambda: date(int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0), mon, int(m.group(1))), None, ValueError) if (m := re.fullmatch(r"(\d{1,2})-([A-Za-z]{3,9})-(\d{2,4})", tok := token.strip().replace(",", ""))) and (mon := _MONTH_MAP.get(m.group(2).lower())) else _try(lambda: date(int(m2.group(3)), mon, int(m2.group(2))), None, ValueError) if (m2 := re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})\s+(\d{4})", tok)) and (mon := _MONTH_MAP.get(m2.group(1).lower())) else None)), (lambda end_dt: next((f"{end_dt.year:04d}-{s}" for s, e in _QUARTER_BOUNDS.values() if end_dt.strftime("%m-%d") == e), (end_dt - timedelta(days=90)).isoformat())), (lambda header_flat, plain, default_ccy, mode="p1": ((1e6 if re.search(r"(?i)in\s+millions|\$M\b" if mode == "p2" else r"(?i)millions", header_flat) else 1e3 if re.search(r"(?i)in\s+thousands" if mode == "p2" else r"(?i)thousands", header_flat) else 1.0), ("CAD" if re.search(r"(?i)canadian\s+dollars|CAD|C\$", plain[:8000]) else "TWD" if re.search(r"(?i)NT\$|New\s+Taiwan", header_flat) else "USD" if re.search(r"(?i)U\.?S\.?\s*dollars|USD|US\$", header_flat) else (default_ccy or "USD")) if mode == "p1" else ("USD" if re.search(r"(?i)U\.?S\.?\s*dollars|USD|US\$", header_flat) else (default_ccy or "USD")) if mode == "p2" else ("USD" if re.search(r"(?i)U\.?S\.?\s*dollars|USD|US\$", header_flat) else "TWD" if re.search(r"(?i)NT\$|New\s+Taiwan", header_flat) else "CAD" if re.search(r"(?i)CAD|Canadian", header_flat) else (default_ccy or "USD")))), (lambda rows, need: next((nums for r in rows if r and re.fullmatch(r"(?i)(?:total\s+|net\s+)?revenues?", r[0].strip()) and len(nums := [n for c in r[1:] if (n := _parse_number(c)) is not None]) >= need), None))
def parse_sec_6k_exhibit(raw_bytes: bytes, *, filed: str, source_url: str, accession: str = "", default_currency: str | None = None) -> list[dict[str, Any]]:
    assert_allowed_url(source_url); _t04a_req(urllib.parse.urlsplit(source_url).hostname == "www.sec.gov", "SEC_6K_HOST_MUST_BE_WWW_SEC_GOV"); sha, thtml = _sha256(raw_bytes), raw_bytes.decode("utf-8", errors="replace"); plain, tables, results = _clean_html_text(thtml), _extract_html_tables(thtml), {}; plain_one = re.sub(r"\s+", " ", plain); record = lambda start, end, val, unit: results.__setitem__(end, {"start": start, "end": end, "filed": filed, "val": float(val), "unit": unit, "accession": accession, "source_url": source_url, "source_sha256": sha}) if cp.pos_float(val) and cp.CURRENCY.fullmatch(unit) and all(cp.canonical_day(d) for d in (start, end, filed)) and 80 <= (date.fromisoformat(end) - date.fromisoformat(start)).days <= 100 and filed >= end else None
    if (m_tsm := re.search(r"(?i)consolidated\s+revenue\s+of\s+NT\$\s*([\d,]+(?:\.\d+)?)\s*(billion|million)", plain_one)) and (amt := _parse_number(m_tsm.group(1))) and (mq := re.search(r"(?i)\b(first|second|third|fourth)\s+quarter\b", plain_one[:1500])) and (my := re.search(r"\b(20\d{2})\b", plain_one[:1000])): qn, yr, fdt = {"first": 1, "second": 2, "third": 3, "fourth": 4}[mq.group(1).lower()], int(my.group(1)), date.fromisoformat(filed); yr -= (qn == 4 and yr == fdt.year and fdt.month <= 3); record(*_quarter_dates(yr, qn), round(amt * (1e9 if m_tsm.group(2).lower() == "billion" else 1e6), 2), "TWD"); return sorted(results.values(), key=lambda r: r["end"])
    if (m_asx := re.search(r"(?i)net\s+revenues\s+of\s+NT\$\s*([\d,]+(?:\.\d+)?)\s*(million|billion)\s+for\s+([1-4])Q(\d{2})", plain_one)) and (amt := _parse_number(m_asx.group(1))): record(*_quarter_dates(2000 + int(m_asx.group(4)), int(m_asx.group(3))), round(amt * (1e9 if m_asx.group(2).lower() == "billion" else 1e6), 2), "TWD"); return sorted(results.values(), key=lambda r: r["end"])
    for rows in tables:
        if 3 <= len(rows) <= 35 and (qi := next((i for i, r in enumerate(rows[:4]) if len([c for c in r if re.fullmatch(r"Q[1-4]", c.strip(), re.I)]) >= 4), None)) is not None and (years := [int(c) for r in rows[:qi + 1] for c in r if re.fullmatch(r"20\d{2}", c.strip())]):
            q_toks, (sc, unit), cy, periods, pq = [c.upper() for c in rows[qi] if re.fullmatch(r"Q[1-4]", c.strip(), re.I)], _scale_unit(" ".join(" ".join(r) for r in rows[:qi + 1]), plain, default_currency), years[0], [], None
            for tok in q_toks: qn = int(tok[1]); cy -= (1 if pq is not None and qn > pq else 0); periods.append((cy, qn)); pq = qn
            if nums := _rev_row_nums(rows[qi + 1:], len(periods)): [record(*_quarter_dates(yr, qn), n * sc, unit) for (yr, qn), n in zip(periods, nums)]
            if results: return sorted(results.values(), key=lambda r: r["end"])
    for rows in tables:
        if 2 <= len(rows) <= 40 and (hit := next(((i, dts) for i, r in enumerate(rows[:5]) if len(dts := [d for c in r if (d := _parse_date_token(c))]) >= 4), None)):
            sc, unit = _scale_unit(" ".join(" ".join(r) for r in rows[:hit[0] + 1]), "", default_currency, mode="p2")
            if nums := _rev_row_nums(rows[hit[0] + 1:], len(hit[1])): [record(_quarter_start_for_end(dt), dt.isoformat(), n * sc, unit) for dt, n in zip(hit[1], nums)]
            if results: return sorted(results.values(), key=lambda r: r["end"])
    for rows in tables:
        if 3 <= len(rows) <= 40 and (mp := re.search(r"(?i)three\s+months\s+ended\s+([A-Za-z]{3,9})\.?\s+(\d{1,2})", hf := " ".join(" ".join(r) for r in rows[:6]))) and (mon := _MONTH_MAP.get(mp.group(1).lower())):
            yrs, (sc, unit) = next((ry[:2] for r in rows[:6] if len(ry := [int(re.sub(r"\D", "", c)) for c in r if re.fullmatch(r"20\d{2}\*?", c.strip())]) >= 2), []), _scale_unit(hf, "", default_currency, mode="p3")
            if len(yrs) >= 2 and (nums := _rev_row_nums(rows, 2)): [_try(lambda yr=yr, n=n: (ed := date(yr, mon, int(mp.group(2)))) and record(_quarter_start_for_end(ed), ed.isoformat(), n * sc, unit), None, ValueError) for yr, n in zip(yrs, nums[:2])]
            if results: return sorted(results.values(), key=lambda r: r["end"])
    return []
_unavail = lambda reason, latest=None, unit=None, count=0, adr=None: {"status": "UNAVAILABLE", "reason": reason, "quarter_end": latest, "currency": unit, "quarter_count": count, "revenue_trend_basis": None, "revenue_trend": None, **({"adr_identity": adr} if adr else {})}
def build_basis_from_quarters(observations: Iterable[Mapping[str, Any]], *, report_day: date, source_label: str, source_url: str, adr_identity: dict[str, Any] | None = None) -> dict[str, Any]:
    by_end: dict[str, dict[str, Any]] = {}
    for r in observations:
        e, s, f, u, v, sha = r.get("end"), r.get("start"), r.get("filed"), r.get("unit"), r.get("val"), r.get("source_sha256")
        if all(cp.canonical_day(d) for d in (e, s, f)) and cp.pos_float(v) and isinstance(u, str) and cp.CURRENCY.fullmatch(u) and isinstance(sha, str) and cp.SHA256_RE.fullmatch(sha) and (e not in by_end or f >= by_end[e]["filed"]): by_end[e] = {"start": s, "end": e, "filed": f, "val": float(v), "unit": u, "source_sha256": sha, "source_url": r.get("source_url") or source_url}
    if not by_end: return _unavail("NO_QUARTERLY_OBSERVATIONS", adr=adr_identity)
    latest = max(by_end); unit = by_end[latest]["unit"]; su = {e: r for e, r in by_end.items() if r["unit"] == unit}; qs = cp.quarters_of({e: r["val"] for e, r in su.items()}, latest)
    if not qs: return _unavail("TOO_FEW_QUARTERS" if len(su) < cp.QUARTERS else "GAP", latest, unit, len(su), adr_identity)
    cur, prev = su[latest], cp.near_period(su, latest, 91); yago, pyago = cp.near_period(su, latest, 364), cp.near_period(su, prev["end"], 364) if prev else None; basis = {"quarter_end": latest, "yoy": cp.yoy_ratio(cur["val"], yago["val"]) if yago else None, "yoy_prev": cp.yoy_ratio(prev["val"], pyago["val"]) if prev and pyago else None, "revenue_quarters": qs, "operands": [[{"start": su[q["end"]]["start"], "end": q["end"], "filed": su[q["end"]]["filed"], "val": su[q["end"]]["val"], "unit": unit}] for q in qs], "source_sha256": cur["source_sha256"]}
    if (clean := cp.validate_basis(basis, report_day)) is None: return _unavail("BASIS_VALIDATION_FAILED", latest, unit, len(su), adr_identity)
    if not 0 <= (report_day - date.fromisoformat(latest)).days <= cp.MAX_ANCHOR_DAYS: return _unavail("STALE_ANCHOR", latest, unit, len(su), adr_identity)
    return _unavail("TREND_BUILD_FAILED", latest, unit, len(su), adr_identity) if (tr := cp.build({"source": source_label, "source_url": cur["source_url"], "revenue_trend_basis": clean}, report_day, basis=clean)) is None else {"status": "OK", "reason": None, "quarter_end": latest, "currency": unit, "quarter_count": len(su), "source_sha256": cur["source_sha256"], "exhibit_sha256_by_quarter": {q["end"]: su[q["end"]]["source_sha256"] for q in qs}, "revenue_trend_basis": clean, "revenue_trend": tr, **({"adr_identity": adr_identity} if adr_identity else {})}
_roc_ym_to_iso, _roc_ymd_to_iso, _shift_ym = (lambda roc: f"{y:04d}-{m:02d}" if re.fullmatch(r"\d{4,5}", s := str(roc or "").strip()) and 1990 <= (y := int(s[:-2]) + 1911) <= 2100 and 1 <= (m := int(s[-2:])) <= 12 else None), (lambda roc: s.isoformat() if (s := _roc_ymd(roc)) is not None else None), (lambda ym, delta: f"{(idx := int(ym[:4]) * 12 + int(ym[5:7]) - 1 + delta) // 12:04d}-{idx % 12 + 1:02d}")
def parse_tw_monthly_feed(raw_bytes: bytes, *, source_id: str, source_url: str, symbols: Iterable[str]) -> dict[str, dict[str, Any]]:
    assert_allowed_url(source_url); sha, rows = _sha256(raw_bytes), json.loads(raw_bytes.decode("utf-8-sig")); _t04a_req(isinstance(rows, list), "TW_FEED_SHAPE_INVALID"); code_map, out = {s.upper().partition(".")[0]: s.upper() for s in symbols if (source_id == "TWSE" and s.upper().endswith(".TW")) or (source_id == "TPEX" and s.upper().endswith(".TWO"))}, {}
    for r in rows:
        if not isinstance(r, dict) or not (sym := code_map.get(code := str(r.get("公司代號", "")).strip())): continue
        ym, filed, cur_k = _roc_ym_to_iso(r.get("資料年月", "")), _roc_ymd_to_iso(r.get("出表日期", "")), _parse_number(str(r.get("營業收入-當月營收", ""))); yr, mo = (int(ym[:4]), int(ym[5:7])) if ym else (0, 0)
        if not ym or not filed or not cur_k or cur_k <= 0 or filed < f"{yr:04d}-{mo:02d}-{calendar.monthrange(yr, mo)[1]:02d}": continue
        prev_k, yago_k, ytd_k, ytd_pk = (_parse_number(str(r.get(f, ""))) for f in ("營業收入-上月營收", "營業收入-去年當月營收", "累計營業收入-當月累計營收", "累計營業收入-去年累計營收")); yoy_p, ytd_yp = _parse_number(str(r.get("營業收入-去年同月增減(%)", ""))), _parse_number(str(r.get("累計營業收入-前期比較增減(%)", ""))); months = {m_k: {"ym": m_k, "revenue_twd": round(kv * 1000.0, 2), "filed": filed, "source_url": source_url, "source_sha256": sha} for m_k, kv in ((ym, cur_k), (_shift_ym(ym, -1), prev_k), (_shift_ym(ym, -12), yago_k)) if kv is not None and kv > 0}; out[sym] = {"symbol": sym, "code": code, "source_id": source_id, "source_url": source_url, "source_sha256": sha, "currency": "TWD", "latest_month": ym, "filed": filed, "monthly_revenue_twd": round(cur_k * 1000.0, 2), "monthly_yoy": round(yoy_p / 100.0, 6) if yoy_p is not None else None, "ytd_revenue_twd": round(ytd_k * 1000.0, 2) if ytd_k and ytd_k > 0 else None, "ytd_prior_revenue_twd": round(ytd_pk * 1000.0, 2) if ytd_pk and ytd_pk > 0 else None, "ytd_yoy": round(ytd_yp / 100.0, 6) if ytd_yp is not None else None, "months": months}
    return out
merge_monthly_history = lambda existing, fresh_months: dict(sorted({**{ym: dict(row) for ym, row in (existing or {}).items()}, **{ym: dict(row) for ym, row in fresh_months.items() if re.fullmatch(r"\d{4}-\d{2}", ym) and (ym not in (existing or {}) or str(row.get("filed", "")) >= str((existing or {})[ym].get("filed", "")))}}.items()))
aggregate_tw_monthly_to_trend_basis = lambda symbol, monthly_rows, *, report_day, source_id, source_url, adr_identity=None: (lambda by_ym: (lambda q_obs: {**(_unavail("MONTHLY_HISTORY_INSUFFICIENT", q_obs[-1]["end"] if q_obs else None, "TWD", 0, adr_identity) if len(q_obs) < cp.QUARTERS else build_basis_from_quarters(q_obs, report_day=report_day, source_label=f"{source_id} OpenAPI monthly revenue", source_url=source_url, adr_identity=adr_identity)), "symbol": symbol.upper(), "latest_month": max(by_ym) if by_ym else None, "months_observed": len(by_ym), "complete_quarters": len(q_obs)})([{"start": _quarter_dates(yr, qn)[0], "end": qe, "filed": filed, "val": round(sum(float(by_ym[k]["revenue_twd"]) for k in ks), 2), "unit": "TWD", "source_sha256": by_ym[ks[-1]]["source_sha256"], "source_url": by_ym[ks[-1]].get("source_url") or source_url} for yr in sorted({int(ym[:4]) for ym in by_ym}) for qn, ms in _QUARTER_MONTHS.items() for ks in ([f"{yr:04d}-{m}" for m in ms],) if all(k in by_ym for k in ks) and (filed := max(str(by_ym[k]["filed"]) for k in ks)) >= (qe := _quarter_dates(yr, qn)[1])]))({ym: dict(r) for ym, r in monthly_rows.items() if re.fullmatch(r"\d{4}-\d{2}", ym) and cp.pos_float(r.get("revenue_twd")) and cp.canonical_day(r.get("filed")) and isinstance(r.get("source_sha256"), str) and cp.SHA256_RE.fullmatch(r["source_sha256"])})
summarize_t04a_coverage = lambda results_by_symbol, target_symbols: (lambda ordered: (lambda q_ok, m_only, miss: ([(q_ok.append(sym) if isinstance(rec := results_by_symbol.get(sym), Mapping) and rec.get("status") == "OK" and rec.get("revenue_trend_basis") is not None else (miss.__setitem__(sym, str(rec.get("reason") if isinstance(rec, Mapping) and rec.get("reason") else "NO_DATA")), m_only.append(sym) if isinstance(rec, Mapping) and rec.get("latest_month") else None)) for sym in ordered], n := len(ordered), qn := len(q_ok), any_n := qn + len(m_only), {"quarterly_covered": qn, "monthly_only_covered": len(m_only), "any_revenue_covered": any_n, "total": n, "quarterly_ratio": f"{qn}/{n}", "any_revenue_ratio": f"{any_n}/{n}", "missing_reasons": miss})[4])([], [], {}))(sorted(set(target_symbols)))
TWSE_IS, TWSE_BS, TWSE_EPS, TPEX_IS, TPEX_BS = "https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci", "https://openapi.twse.com.tw/v1/opendata/t187ap07_L_ci", "https://openapi.twse.com.tw/v1/opendata/t187ap14_L", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap06_O_ci", "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap07_O_ci"; PAR_RE, _ROC_YMD_RE, _Q_END = re.compile(r"^\s*新台幣\s*(\d+(?:\.\d+)?)\s*元\s*$"), re.compile(r"^\d{6,7}$"), {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}
_num = lambda val: None if isinstance(val, bool) or val is None else (float(val) if math.isfinite(val) else None) if isinstance(val, (int, float)) else (None if not (s := str(val).replace(",", "").strip()) or s in ("-", "--", "N/A", "n/a", "—", "–") else _try(lambda: v if math.isfinite(v := float(s)) else None, None, ValueError))
parse_par_value_twd = lambda text: v if isinstance(text, str) and (m := PAR_RE.fullmatch(text)) and (v := _try(lambda: float(m.group(1)), None, ValueError)) is not None and math.isfinite(v) and v > 0 else None
_roc_ymd, _filed_day = (lambda raw: _try(lambda: date(int(s[:-4]) + 1911, int(s[-4:-2]), int(s[-2:])), None, ValueError) if _ROC_YMD_RE.fullmatch(s := str(raw or "").strip()) else None), (lambda raw, period_end, q, today: (lambda pe: max(pe, min(roc if (roc := _roc_ymd(raw)) is not None and roc > pe else (pe + timedelta(days=90 if q == 4 else 45)), today)).isoformat())(date.fromisoformat(period_end)))
def _parse_fy_q(r: Mapping[str, Any]) -> tuple[int, int] | None:
    try: y_raw, q_raw = int(str(r.get("年度") or r.get("Year") or "").strip()), int(str(r.get("季別") or r.get("Season") or "").strip()); return (fy, q_raw) if q_raw in _Q_END and 1990 <= (fy := y_raw + 1911 if y_raw < 1900 else y_raw) <= 2100 else None
    except (ValueError, TypeError): return None
_pick, _rows_json = (lambda r, *keys: next((v * 1000.0 for k in keys if (v := _num(r.get(k))) is not None), None)), (lambda raw: [r for r in doc if isinstance(r, dict)] if isinstance(doc := _try(lambda: json.loads(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw), None, (ValueError, UnicodeError)), list) else [])
def collect_tw_quarterly(fetch_fn: Callable[[str], bytes], *, prev_ytd: Mapping[str, Any] | None = None, tw_months: Mapping[str, Mapping[str, Any]] | None = None, today: date | None = None) -> tuple[dict[str, dict[str, list[dict[str, Any]]]], dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """Fetch TWSE/TPEx IS/BS/EPS feeds, apply same-FY YTD de-cumulation and par-value share math."""; asof_d, obs_utc, ytd_state, merged, diag = today or datetime.now(timezone.utc).date(), cp.utc_iso(), {str(k): dict(v) for k, v in (prev_ytd or {}).items() if isinstance(v, dict)}, {}, {"issuers": 0, "quarters_emitted": 0, "missing_prior_ytd": 0, "ytd_rejected": 0, "errors": 0}
    for url, suf, kind in ((TWSE_IS, ".TW", "is"), (TWSE_BS, ".TW", "bs"), (TWSE_EPS, ".TW", "eps"), (TPEX_IS, ".TWO", "is"), (TPEX_BS, ".TWO", "bs")):
        try: rows = _rows_json(fetch_fn(url))
        except Exception: diag["errors"] += 1; continue
        for r in rows:
            code = str(r.get("公司代號") or r.get("SecuritiesCompanyCode") or "").strip().upper()
            if not (re.fullmatch(r"[A-Z0-9]{4,6}", code) and (fq := _parse_fy_q(r))): continue
            sym, (fy, q) = f"{code}{suf}", fq; cur = merged.setdefault((sym, fy, q), {"end": f"{fy:04d}-{_Q_END[q]}"}); cur["filed"] = max(cur.get("filed", ""), _filed_day(r.get("出表日期") or r.get("Date"), cur["end"], q, asof_d))
            if kind in ("is", "eps"):
                [cur.__setitem__(fld, v) for fld, v in (("rev", _pick(r, "營業收入")), ("gp", _pick(r, "營業毛利（毛損）淨額", "營業毛利（毛損）")), ("oi", _pick(r, "營業利益（損失）", "營業利益")), ("ni", _pick(r, "本期淨利（淨損）", "淨利（淨損）歸屬於母公司業主", "稅後淨利"))) if v is not None and (kind == "is" or fld not in cur)]
                if kind == "eps" and (par_raw := str(r.get("普通股每股面額") or "").strip()): cur["par_raw"] = par_raw; (cur.__setitem__("par", par) if (par := parse_par_value_twd(par_raw)) is not None else None)
            else: [cur.__setitem__(fld, v) for fld, v in (("assets", _pick(r, "資產總計", "資產總額")), ("eq", _pick(r, "歸屬於母公司業主之權益合計", "權益總計", "權益總額")), ("cap", _pick(r, "股本"))) if v is not None]
    [ytd_state.__setitem__(f"{sym}|{fy}|Q{q}", {k: rec[k] for k in ("rev", "gp", "oi", "ni", "end", "filed") if k in rec}) for (sym, fy, q), rec in merged.items() if rec.get("rev") is not None]; series_by, pit_rows, syms_seen = {}, [], set()
    for sym, fy, q in sorted(merged):
        rec = merged[(sym, fy, q)]; syms_seen.add(sym); ser, end, filed = series_by.setdefault(sym, {}), rec["end"], rec["filed"]; _add = lambda key, val, metric=None: (ser.setdefault(key, []).append({"asOfDate": end, "currencyCode": "TWD", "reportedValue": {"raw": float(val)}}), pit_rows.append({"symbol": sym, "metric": metric, "period_end": end, "filed_date": filed, "observed_at_utc": obs_utc, "value": float(val), "ccy": "TWD", "tier": 1, "source_id": "tw-mops-openapi"}) if metric else None) if val is not None and math.isfinite(val) else None; [_add(bkey, rec.get(fld), bkey) for bkey, fld in (("quarterlyTotalAssets", "assets"), ("quarterlyStockholdersEquity", "eq"))]; ((_add("quarterlyOrdinarySharesNumber", cap / 10.0, "quarterlyOrdinarySharesNumber"), (_add("quarterlyActualShares", cap / (rec.get("par") or 10.0), "quarterlyActualShares") if rec.get("par") or not rec.get("par_raw") else None), (ser.setdefault("_tw_share_meta", []).append({"asOfDate": end, "par_value_twd": rec["par"], "raw_shares": cap / rec["par"], "econ_shares": cap / 10.0}) if rec.get("par") else None)) if (cap := rec.get("cap")) and cap > 0 else None)
        if (crev := rec.get("rev")) is None: continue
        if q == 1: prev = {"rev": 0.0, "gp": 0.0, "oi": 0.0, "ni": 0.0}
        elif not isinstance(prev := ytd_state.get(f"{sym}|{fy}|Q{q - 1}"), dict) or prev.get("rev") is None: diag["missing_prior_ytd"] += 1; _add(f"ytdTotalRevenue_Q{q}", crev, f"ytdTotalRevenue_Q{q}"); ser.setdefault("_diag", []).append({"asOfDate": end, "code": "MISSING_PRIOR_YTD_OPERAND"}); continue
        q_rev = crev - float(prev["rev"]); m_sum = sum(float(ms[f"{fy:04d}-{3 * (q - 1) + k:02d}"]["revenue_twd"]) for k in (1, 2, 3)) if (tw_months and isinstance(ms := tw_months.get(sym), dict) and all(isinstance((ms.get(f"{fy:04d}-{3 * (q - 1) + k:02d}") or {}).get("revenue_twd"), (int, float)) for k in (1, 2, 3))) else None
        if q_rev <= 0 or (m_sum and m_sum > 0 and abs(q_rev / m_sum - 1.0) > 0.15): diag["ytd_rejected"] += 1; ser.setdefault("_diag", []).append({"asOfDate": end, "code": "YTD_NON_MONOTONE_OR_RESTATED"}); continue
        diag["quarters_emitted"] += 1; _add("quarterlyTotalRevenue", q_rev, "quarterlyTotalRevenue"); [(_add(skey, float(rec[fld]) - float(prev[fld]), skey) if rec.get(fld) is not None and prev.get(fld) is not None else None) for skey, fld in (("quarterlyGrossProfit", "gp"), ("quarterlyOperatingIncome", "oi"), ("quarterlyNetIncome", "ni"))]; ((_add("annualTotalRevenue", crev, "annualTotalRevenue"), [_add(akey, rec.get(fld), akey) for akey, fld in (("annualGrossProfit", "gp"), ("annualOperatingIncome", "oi"), ("annualNetIncome", "ni"))]) if q == 4 and crev > 0 else None)
    diag["issuers"] = len(syms_seen); return {s: {k: sorted(v, key=lambda r: r["asOfDate"]) for k, v in ser.items()} for s, ser in series_by.items()}, ytd_state, pit_rows, diag
NEWS_RADAR_CONFIG, NEWS_RADAR_SCHEMA, MAX_FEED_BYTES, SEC_FEED_URL = "config/news-radar-v1.json", "V352_NEWS_RADAR_V1", 2 * 1024 * 1024, "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type={type}&company=&dateb=&owner=include&start={start}&count={count}&output=atom"; _A, _TITLE, _CASHTAG, _EXCH, _TOKEN, _SUFFIX, _DAY, _UNRESERVED = "{http://www.w3.org/2005/Atom}", re.compile(r"^(?P<form>.+?) - (?P<name>.+) \((?P<cik>\d{10})\) \((?P<role>[^()]+)\)$"), re.compile(r"(?<![\w$])\$([A-Za-z][A-Za-z0-9.\-]{0,7})(?![A-Za-z0-9])"), re.compile(r"\b(?i:NASDAQ|NYSE(?: American| Arca)?|NYSEARCA|NYSEAMERICAN|AMEX|CBOE|OTCMKTS|OTC)\s*:\s*([A-Z][A-Z0-9.\-]{0,7})(?![A-Za-z0-9])"), re.compile(r"[A-Za-z0-9&]+(?:'s)?"), frozenset(("inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc", "llc", "lp", "holdings", "holding", "group", "sa", "nv", "ag")), re.compile(r"^\d{4}-\d{2}-\d{2}\.json$"), frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
class _Bound(Exception): pass
load_config, _h12, _dt, _cache_file = (lambda root: _rj(Path(root) / NEWS_RADAR_CONFIG)), (lambda text: cp.sha256_hex(text)[:12]), cp.parse_utc_flex, (lambda cdir, url: Path(cdir) / (cp.sha256_hex(url)[:32] + ".json")); cache_read, cache_write = (lambda cdir, url, ttl_hours, now: _try(lambda: doc if (at := _parse_utc((doc := _rj(_cache_file(cdir, url))).get("at"))) is not None and 0 <= (now - at).total_seconds() <= ttl_hours * 3600.0 else None, None, (OSError, ValueError, AttributeError))), (lambda cdir, url, now, value: atomic_write_json(_cache_file(cdir, url), {"at": _iso(now), **value})); cached_robots = lambda cdir, url, ttl_hours, now, get: hit["body"] if (hit := cache_read(cdir, url, ttl_hours, now)) is not None and isinstance(hit.get("body"), str) else (body := get(url).decode("utf-8-sig", "replace"), cache_write(cdir, url, now, {"body": body}), body)[2]
def _norm_path(path: str) -> str:
    raw, out, i = path.encode("utf-8"), [], 0
    while i < len(raw):
        c = raw[i]
        if c == 0x25 and i + 2 < len(raw) and re.fullmatch(rb"[0-9A-Fa-f]{2}", raw[i + 1:i + 3]): v = int(raw[i + 1:i + 3], 16); out.append(chr(v) if chr(v) in _UNRESERVED else f"%{v:02X}"); i += 3
        else: out.append(f"%{c:02X}" if c >= 0x80 else chr(c)); i += 1
    return "".join(out)
def robots_allows(body: str, user_agent: str, url: str) -> bool:
    groups, agents, in_rules = {}, [], False
    for field, sep, val in (ln.split("#", 1)[0].partition(":") for ln in body.lstrip("\ufeff").splitlines()):
        if not sep: continue
        field, val = field.strip().lower(), val.strip()
        if field == "user-agent": agents, in_rules = ([], False) if in_rules else (agents, False); agents.append(val.lower()); groups.setdefault(val.lower(), [])
        elif field in ("allow", "disallow") and agents: in_rules = True; [groups[a].append((field == "allow", val)) for a in agents]
    ua, p = user_agent.lower(), urllib.parse.urlparse(url); named = [a for a in groups if a != "*" and a and a in ua]; target, best_len, allowed = _norm_path((p.path or "/") + ("?" + p.query if p.query else "")), -1, True
    for pat, allow in ((_norm_path(pt), al) for al, pt in (groups.get(max(named, key=len)) if named else groups.get("*")) or () if pt):
        if re.match(re.escape(pat.removesuffix("$")).replace("\\*", ".*") + ("$" if pat.endswith("$") else ""), target) and (len(pat) > best_len or (len(pat) == best_len and allow)): best_len, allowed = len(pat), allow
    return allowed
breaker_open = lambda state, now: (u := _parse_utc(state.get("open_until"))) is not None and now < u; breaker_record = lambda state, ok, now, cfg, error=None: state.clear() if ok else (state.update(fails=int(state.get("fails", 0)) + 1, last_error=error or "FAILED"), state.__setitem__("open_until", _iso(now + timedelta(hours=cfg["breaker"]["cooldown_hours"]))) if state["fails"] >= cfg["breaker"]["fail_threshold"] else None) and None; name_key = lambda name: (lambda w: tuple(w[:next((i for i in range(len(w) - 1, -1, -1) if w[i] not in _SUFFIX), -1) + 1]))(re.findall(r"[a-z0-9&]+", name.lower().replace("'", "")))
class Matcher:
    def __init__(self, records: list[dict[str, Any]], cfg: dict[str, Any]) -> None: self.drops, self.t2c, self.names, self.conf_words, conf_names = Counter(), {}, {}, frozenset(cfg["confusable_words"]), frozenset(cfg["confusable_names"]); [([self.t2c.__setitem__(t, rec["cik"] if self.t2c.get(t, rec["cik"]) == rec["cik"] else None) for t in rec["tickers"]], (self.names.setdefault(key, set()).add(rec["cik"]) if (key := name_key(rec["name"])) and not (len(key) == 1 and (len(key[0]) < 5 or key[0] in conf_names)) else None)) for rec in records]; self.maxn, self.trusted = min(4, max((len(k) for k in self.names), default=1)), set()
    cik_of = lambda self, ticker: (lambda u: self.t2c.get(u, self.t2c.get(u.replace(".", "-"))))(ticker.upper().rstrip(".")); _tag = lambda self, raw: cik if (cik := self.cik_of(raw)) is not None else (self.drops.__setitem__(k := ("AMBIGUOUS" if raw.upper().rstrip(".") in self.t2c else "UNMAPPED"), self.drops[k] + 1), None)[1]
    def find(self, text: str, *, names: bool = True) -> set[int]:
        found = {c for rx in (_CASHTAG, _EXCH) for m in rx.finditer(text) if (c := self._tag(m.group(1))) is not None}
        if not names: return found
        believed, tokens = found | self.trusted, [m.group() for m in _TOKEN.finditer(text)]; norm, i = [t.lower().removesuffix("'s") for t in tokens], 0
        while i < len(tokens):
            for n in range(min(self.maxn, len(tokens) - i), 0, -1):
                ciks, raw = self.names.get(tuple(norm[i:i + n])), tokens[i].removesuffix("'s")
                if ciks is None or not raw[0].isupper() or ((norm[i] in self.conf_words or len(norm[i]) <= 3) and raw != raw.upper()): continue
                (self.drops.update(("AMBIGUOUS",)) if len(ciks) != 1 else found.__ior__(ciks) if n > 1 or ciks <= believed else self.drops.update(("SINGLE_WORD_UNCONFIRMED",))); i += n - 1; break
            i += 1
        return found
_xml, _ct = (lambda text: (_ for _ in ()).throw(ValueError("RADAR_XML_DTD_REFUSED")) if ("<!DOCTYPE" in text or "<!ENTITY" in text) else ET.fromstring(text)), (lambda elem, name: next((c.text.strip() for c in elem if c.tag.rsplit("}", 1)[-1] == name and c.text), "")); parse_sec_atom = lambda text, group, roles, now, drops: [rec for e in _xml(text).iter(_A + "entry") if ((title := (e.findtext(_A + "title") or "").strip()), m := _TITLE.match(title)) and ((m is not None and m["role"] in roles) and (rec := (group, _h12((e.findtext(_A + "id") or title).split("accession-number=")[-1]), int(m["cik"]), _iso(_dt(e.findtext(_A + "updated")) or now))) or (drops.__setitem__(k := ("SEC_TITLE" if m is None else "SEC_ROLE"), drops[k] + 1) and False))]; parse_feed = lambda text: [{"title": _ct(elem, "title"), "key": _h12(link or ident), "ts": _dt(stamp)} for elem in _xml(text).iter() if (tag := elem.tag.rsplit("}", 1)[-1]) in ("item", "entry") for link, ident, stamp in ((_ct(elem, "link"), _ct(elem, "guid"), _ct(elem, "pubDate") or _ct(elem, "date")) if tag == "item" else (next((c.get("href", "") for c in elem if c.tag.rsplit("}", 1)[-1] == "link"), ""), _ct(elem, "id"), _ct(elem, "updated") or _ct(elem, "published")),)]
def headline_obs(text: str, group: str, matcher: Matcher, now: datetime, max_age_days: float, drops: Counter[str], strip_publisher: bool) -> list[tuple[str, str, int, str]]:
    out = []
    for r in parse_feed(text): (drops.__setitem__(k := ("NO_TIME" if r["ts"] is None else "OLD_ITEM"), drops[k] + 1) if (ts := r["ts"]) is None or now - ts > timedelta(days=max_age_days) else (ciks := matcher.find(r["title"].rsplit(" - ", 1)[0] if strip_publisher else r["title"]), drops.__setitem__("NO_COMPANY", drops["NO_COMPANY"] + (0 if ciks else 1)), out.extend((group, r["key"], cik, _iso(min(ts, now))) for cik in sorted(ciks))))
    return out
serenity_obs = lambda path, now, matcher, cfg, drops: None if not path.is_file() or path.stat().st_size > cfg["serenity"]["max_bytes"] else (lambda posts, ss: [(cfg["serenity"]["group"], _h12(ss.post_key(post)), cik, _iso(stamp)) for post in (p for p in (posts if isinstance(posts, list) else []) if isinstance(p, dict)) if (stamp := ss.parse_time(post.get("createdAtISO"))) is not None and stamp <= now and now - stamp <= timedelta(days=cfg["window_days"]) and ss.source_kind(post) != "REPOST" for cik in sorted(matcher.find(str(post.get("text") or ""), names=False))])(_rj(path).get("posts", []), __import__("bottleneck_top20_v3"))
def merge_heat(hdir: Path, today: date, window_days: int, new: list[tuple[str, str, int, str]]) -> dict[str, str]:
    hdir.mkdir(parents=True, exist_ok=True); first, held, mine = today - timedelta(days=window_days - 1), {}, {}
    for item in (it for it in sorted(hdir.iterdir()) if _DAY.fullmatch(it.name) and it.is_file()):
        try:
            if date.fromisoformat(item.stem) < first: item.unlink(); continue
            items = _rj(item)["items"]; held.update(items); (mine.update(items) if item.stem == today.isoformat() else None)
        except (OSError, ValueError, KeyError): continue
    [mine.__setitem__(k, held.setdefault(k, ts)) for g, i, c, ts in new if (k := f"{g}|{i}|{c}") not in held]; atomic_write_json(hdir / f"{today.isoformat()}.json", {"schema": NEWS_RADAR_SCHEMA, "day": today.isoformat(), "items": mine}); return held
def heat_rows(items: dict[str, str], cap: int) -> tuple[list[dict[str, Any]], int]:
    by_cik: dict[int, dict[str, Any]] = {}
    for key, ts in items.items(): g, _, c = key.split("|"); r = by_cik.setdefault(int(c), {"cik": int(c), "mentions": 0, "sources": set(), "first_seen": ts, "last_seen": ts}); r["mentions"] += 1; r["sources"].add(g); r["first_seen"], r["last_seen"] = min(r["first_seen"], ts), max(r["last_seen"], ts)
    rows = sorted([{**r, "eight_k": "sec_8k" in r["sources"], "sources": sorted(r["sources"]), "n_sources": len(r["sources"]), "gate_ok": ("sec_8k" in r["sources"]) or len(r["sources"]) >= 2} for r in by_cik.values()], key=lambda r: (not r["gate_ok"], -r["n_sources"], -r["mentions"], r["cik"])); return rows[:cap], max(0, len(rows) - cap)
def http_fetcher(hosts: frozenset[str], user_agent: str) -> Callable[[str], bytes]:
    raw_get = cp.make_https_getter(allowed_hosts=hosts, headers={"User-Agent": user_agent, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, text/plain;q=0.5"}, timeout=20.0, max_bytes=MAX_FEED_BYTES, allow_redirects=True, no_proxy=False, err="RADAR_URL_REFUSED", exc_cls=ValueError)
    def fetch(url: str) -> bytes:
        try: return raw_get(url)
        except ValueError as e: raise ValueError("RADAR_PAYLOAD_TOO_LARGE" if str(e) == "PAYLOAD_TOO_LARGE" else str(e)) from None
    return fetch
_radar_sec_fetcher = lambda: (lambda plain_get, brow_get: (lambda url: plain_get(url) if not (p := urlparse(url)).query and p.hostname == "www.sec.gov" else brow_get(url)))(sec_http_fetcher(), _make_sec_get(lambda p: _req(p.scheme == "https" and p.hostname == "www.sec.gov" and p.port in (None, 443) and not (p.username or p.password or p.fragment) and p.path == "/cgi-bin/browse-edgar" and urllib.parse.parse_qs(p.query).get("action") == ["getcurrent"], "SEC_URL_REFUSED"), err_redir="SEC_REDIRECT_REFUSED", err_size="SEC_PAYLOAD_TOO_LARGE", max_bytes=MAX_FEED_BYTES, timeout=30.0)); candidate_symbols = lambda runtime: sorted({s for s in __import__("core_primitives").symbols(Path(runtime)) if "." not in s})
def collect(root: Path, now: datetime, *, force: bool = False, deadline: float | None = None, clock_fn: Callable[[], float] = time.monotonic, sleep_fn: Callable[[float], None] = time.sleep, fetch: Callable[[str], bytes] | None = None, sec_fetch: Callable[[str], bytes] | None = None, max_rps: float = DEFAULT_SEC_RPS, limit: int | None = None, tickers_file: Path | None = None, candidates: list[str] | None = None, config: dict[str, Any] | None = None) -> dict[str, Any]:
    runtime, cfg = Path(root).resolve(), config or load_config(Path(root).resolve())
    if not force and load_fresh_cache(runtime, "news_radar", now, max_age_hours=cfg["refresh_hours"]) is not None: return {"collector": "news_radar", "status": "SKIPPED_FRESH"}
    base = _assert_inside(runtime, runtime / "data" / "cache" / "news_radar"); http_dir = base / "http"; prev = load_fresh_cache(runtime, "news_radar", now, ignore_age=True); breakers = dict((prev["payload"].get("breakers") or {}) if prev and isinstance(prev.get("payload"), dict) else {}); started, drops, summary, obs, rate, sec = clock_fn(), Counter(), {}, [], SecRateLimiter(max_rps=max_rps), sec_fetch; cap, out_of_time = (lambda n: n if limit is None else min(n, limit)), (lambda: (deadline is not None and clock_fn() >= deadline) or clock_fn() - started > cfg["max_seconds"])
    def sec_get(url: str) -> bytes:
        nonlocal sec; sec = sec or _radar_sec_fetcher(); rate.acquire()
        with sec_lock.sec_fair_access(runtime, wait_seconds=SEC_LOCK_WAIT_SECONDS): return sec(url)
    web = fetch or http_fetcher(frozenset(urllib.parse.urlparse(u).hostname for f in cfg["rss"]["feeds"].values() for u in (f.get("urls") or [f.get("url", "")]) if u), cfg["user_agent"]); last_at: dict[str, float] = {}
    def paced(url: str) -> bytes: h = urllib.parse.urlparse(url).hostname or ""; ((sleep_fn(w) if (w := cfg["rss"]["min_interval_seconds"] - (clock_fn() - last_at.get(h, -1e9))) > 0 else None), last_at.__setitem__(h, clock_fn())); return web(url)
    def run_group(key: str, urls: list[tuple[str, float]], get: Callable[[str], bytes], parse: Callable[[str], list], bound: int) -> None:
        st = breakers.setdefault(key, {})
        if breaker_open(st, now): summary[key] = {"status": "BREAKER_OPEN", "until": st["open_until"]}; return
        s = summary[key] = {"status": "OK", "requests": 0, "cache": 0, "fail": 0, "ok": 0, "items": 0}; consec, err_name = 0, None
        for url, ttl in urls:
            if out_of_time(): s["reason"] = "DEADLINE"; break
            try:
                if (hit := cache_read(http_dir, url, ttl, now)) is not None and isinstance(hit.get("obs"), list): found, how = [tuple(o) for o in hit["obs"]], "cache"
                elif s["requests"] >= bound: raise _Bound()
                else: s["requests"] += 1; found, how = parse(get(url).decode("utf-8", "replace")), "net"; cache_write(http_dir, url, now, {"obs": found})
            except _Bound: s["reason"] = "BOUND"; break
            except sec_lock.SecLockBusy: s["reason"], s["requests"] = "SEC_BUSY", s["requests"] - 1; break
            except Exception as err:
                s["fail"], consec, err_name = s["fail"] + 1, consec + 1, type(err).__name__
                if consec >= cfg["breaker"]["fail_threshold"]: s["reason"] = "RUN_FAIL_LIMIT"; break
                continue
            s["cache" if how == "cache" else "ok"] += 1; consec = 0; s["items"] += len(found); obs.extend(found)
        if s["ok"] + s["fail"]: breaker_record(st, s["ok"] > 0, now, cfg, err_name)
        s["status"] = "FAILED" if s["fail"] and not (s["ok"] or s["cache"]) else "PARTIAL" if s["fail"] else "OK"; (s.__setitem__("error", err_name) if err_name else None)
    lines = Path(tickers_file) if tickers_file else companyfacts_cache_dir(runtime) / "company_tickers_exchange.json"; _try(lambda: None if lines.is_file() and 0 <= (now - datetime.fromtimestamp(lines.stat().st_mtime, timezone.utc)).total_seconds() < 86400 else (parse_sec_universe(raw := sec_get(SEC_TICKERS_EXCHANGE_URL)), atomic_write_bytes(lines, raw)), exc=Exception); matcher = _try(lambda: Matcher(parse_sec_universe(lines.read_bytes()), cfg) if lines.is_file() else None, None, (OSError, ValueError, KeyError)); sec_cfg, budget = cfg["sec"], cfg["sec"]["requests_per_run"]
    for key, feed in sec_cfg["feeds"].items():
        if not feed["enabled"]: summary[key] = {"status": "OFF", "reason": "DISABLED"}; continue
        urls = [(SEC_FEED_URL.format(type=urllib.parse.quote(t), start=i * sec_cfg["feed_count"], count=sec_cfg["feed_count"]), feed["ttl_hours"]) for t in feed["types"] for i in range(feed["pages"])]; run_group(key, urls, sec_get, lambda b, k=key, f=feed: parse_sec_atom(b, k, f["roles"], now, drops), min(budget, cap(len(urls)))); budget = max(0, budget - summary[key].get("requests", 0))
    robots, ua = {}, cfg["user_agent"]
    def robots_ok(url: str) -> bool:
        host = urllib.parse.urlparse(url).hostname or ""
        def rget(u: str) -> bytes:
            try: return paced(u)
            except urllib.error.HTTPError as err:
                if 400 <= err.code < 500: return b"User-agent: *\nDisallow: /\n" if err.code in (401, 403) else b""
                raise
        return robots_allows(robots.setdefault(host, cached_robots(http_dir, f"https://{host}/robots.txt", cfg["rss"]["robots_ttl_hours"], now, rget) if host not in robots else robots[host]), ua, url)
    symbols = candidates if candidates is not None else candidate_symbols(runtime); (setattr(matcher, "trusted", {c for c in map(matcher.cik_of, symbols) if c is not None}) if matcher is not None else None)
    for key, feed in cfg["rss"]["feeds"].items():
        if not feed["enabled"] or matcher is None or breaker_open(breakers.get(key, {}), now) or out_of_time(): summary[key] = {"status": "BREAKER_OPEN", "until": breakers[key]["open_until"]} if feed["enabled"] and matcher is not None and breaker_open(breakers.get(key, {}), now) else {"status": "OFF", "reason": "DISABLED" if not feed["enabled"] else "NO_TICKER_MAP" if matcher is None else "DEADLINE"}; continue
        urls = ([(feed["url"].format(q=urllib.parse.quote_plus(q + " when:2d")), feed["ttl_hours"]) for q in feed["queries"].values()] + [(feed["url"].format(q=urllib.parse.quote_plus(f'"{s}" stock when:2d')), feed["candidate_ttl_hours"]) for s in symbols]) if feed["kind"] == "google_query" else ([(feed["url"].format(s=urllib.parse.quote(s)), feed["ttl_hours"]) for s in symbols] if feed["kind"] == "symbol" else [(u, feed["ttl_hours"]) for u in feed["urls"]])
        try: allowed = [(u, t) for u, t in urls if robots_ok(u)]
        except Exception as err: summary[key] = {"status": "OFF", "reason": "ROBOTS_UNREADABLE", "error": type(err).__name__}; continue
        if not allowed: summary[key] = {"status": "OFF", "reason": "ROBOTS_DISALLOWED"}; continue
        run_group(key, allowed, paced, lambda b, k=key, f=feed: headline_obs(b, f["group"], matcher, now, cfg["item_max_age_days"], drops, k == "google_news"), cap(feed["requests_per_run"]))
        if len(allowed) < len(urls): summary[key]["robots_disallowed"] = len(urls) - len(allowed)
    if cfg["serenity"]["enabled"]: summary["serenity"] = {"status": "OFF", "reason": "NO_TICKER_MAP"} if matcher is None else ({"status": "OFF", "reason": "ARCHIVE_ABSENT"} if (found := serenity_obs(runtime / cfg["serenity"]["archive"], now, matcher, cfg, drops)) is None else {"status": "OK", "items": len(found)}); (obs.extend(found) if matcher is not None and found else None)
    (drops.update(matcher.drops) if matcher is not None else None); [old.unlink() for old in (http_dir.glob("*.json") if http_dir.is_dir() else ()) if now.timestamp() - old.stat().st_mtime > 2 * 86400]; rows, trunc = heat_rows(merge_heat(base / "heat", now.date(), cfg["window_days"], obs), cfg["heat_rows_max"]); payload = {"schema": NEWS_RADAR_SCHEMA, "asof": _iso(now), "window_days": cfg["window_days"], "heat": rows, "heat_truncated": trunc, "sources": summary, "breakers": {k: v for k, v in breakers.items() if v}, "dropped_per_document": dict(sorted(drops.items()))}; write_stamped_cache(runtime, "news_radar", payload, now=now, max_age_hours=COLLECTOR_SPECS["news_radar"]["max_age_hours"]); live = [v for v in summary.values() if v["status"] in ("OK", "PARTIAL")]; return {"collector": "news_radar", "status": "OK" if live else "DEGRADED", "heat_rows": len(rows), "gate_ok": sum(r["gate_ok"] for r in rows), "new_observations": len(obs), "requests": sum(v.get("requests", 0) for v in summary.values()), "sources": {k: v["status"] + (":" + v["reason"] if v.get("reason") else "") for k, v in summary.items()}, "dropped_per_document": dict(sorted(drops.items()))}
if __name__ == "__main__": raise SystemExit(main())
