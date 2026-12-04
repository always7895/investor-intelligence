#!/usr/bin/env python3
"""v3.4.7 T09a: Serenity data layer that needs no person's pick (SEC filings only)."""
from __future__ import annotations
import gzip, json, re
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "config" / "thesis-phase-policy-v1.json"
PERIODIC_FORMS = frozenset(("10-K", "10-K405", "10-KT", "10-Q", "10-QT", "20-F", "40-F", "10-K/A", "10-Q/A"))
TERMINAL_FORMS = {"25": "FORM_25", "25-NSE": "FORM_25", "15-12B": "FORM_15_12", "15-12G": "FORM_15_12", "15-15D": "FORM_15_12"}
INDEX_FORMS = PERIODIC_FORMS | frozenset(TERMINAL_FORMS) | {"424B5", "S-3", "S-3ASR", "S-3/A", "NT 10-K", "NT 10-Q"}
OFFERING_FORMS = ("424B5", "S-3", "S-3ASR", "S-3/A")
KILLER_ITEMS = {"3.01": "LISTING_DEFICIENCY", "4.02": "NON_RELIANCE_ON_FINANCIALS", "1.03": "BANKRUPTCY", "2.04": "DEBT_ACCELERATION"}
MAX_SILENCE_DAYS, KILLER_WINDOW_DAYS = 550, 365
_MASTER = re.compile(r"^(\d+)\|(.+)\|([^|]+)\|(\d{4}-\d{2}-\d{2})\|")
_AMOUNT = re.compile(r"(?:aggregate\s+offering\s+price|gross\s+proceeds|offering\s+price)\s+(?:of\s+)?(?:up\s+to\s+)?(?:approximately\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I)
_ATM = re.compile(r"at[\s-]the[\s-]market|equity\s+distribution\s+agreement|(?:controlled\s+equity\s+offering|sales\s+agreement)\s+(?:with|sm)|\"?atm\"?\s+(?:offering|program)", re.I)
TOXIC_TERMS = {
    "VARIABLE_CONVERSION": re.compile(r"(?:conversion|exercise)\s+price\s+(?:that\s+)?(?:will\s+)?(?:float|vary|reset|be\s+adjusted\s+based)|variable\s+(?:conversion|exercise)\s+price|floating\s+conversion", re.I),
    "DISCOUNT_TO_MARKET": re.compile(r"\d{2}(?:\.\d+)?\s?%\s+of\s+the\s+(?:lowest|average)\s+(?:daily\s+)?(?:vwap|volume[\s-]weighted|closing)", re.I),
    "PREFUNDED_OR_PENNY_WARRANTS": re.compile(r"pre[\s-]funded\s+warrants?", re.I),
    "RESET_PROVISION": re.compile(r"(?:full[\s-]ratchet|anti[\s-]dilution\s+(?:price\s+)?reset|ratchet\s+provision)", re.I),
}
_day = date.fromisoformat

def parse_master_index(raw: bytes, forms: Iterable[str] = INDEX_FORMS) -> list[tuple[int, str, str, str]]:
    text, wanted = (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("latin-1"), set(forms)
    return [(int(m.group(1)), m.group(3), m.group(4), m.group(2).strip()) for line in text.splitlines() if (m := _MASTER.match(line)) and m.group(3) in wanted]

def build_archive(rows: Iterable[tuple[int, str, str, str]]) -> dict[str, dict[str, Any]]:
    archive: dict[str, dict[str, Any]] = {}
    for cik, form, filed, company in rows:
        e = archive.setdefault(str(cik), {"name": company, "periodic": [], "terminal": [], "offerings": [], "late": []}); e["name"] = company
        if form in PERIODIC_FORMS: e["periodic"].append(filed)
        elif form in TERMINAL_FORMS: e["terminal"].append({"form": form, "filed": filed, "kind": TERMINAL_FORMS[form]})
        elif form in OFFERING_FORMS: e["offerings"].append(filed)
        elif form.startswith("NT "): e["late"].append(filed)
    for e in archive.values():
        for k in ("periodic", "offerings", "late"): e[k] = sorted(set(e[k]))
        e["terminal"] = sorted(e["terminal"], key=lambda ev: ev["filed"])
    return archive

def member_as_of(entry: dict[str, Any], asof: str) -> bool:
    if any(ev["filed"] <= asof for ev in entry["terminal"]): return False
    floor = (_day(asof) - timedelta(days=MAX_SILENCE_DAYS)).isoformat()
    return any(floor <= f <= asof for f in entry["periodic"])

universe_as_of = lambda archive, asof: sorted((cik for cik, e in archive.items() if member_as_of(e, asof)), key=int)
terminal_within = lambda entry, asof, days: next((ev for ev in entry["terminal"] if asof < ev["filed"] <= (_day(asof) + timedelta(days=days)).isoformat()), None)

def survivorship_report(archive: dict[str, dict[str, Any]], asof: str, listed_today: set[str]) -> dict[str, Any]:
    members = set(universe_as_of(archive, asof))
    return {"asof": asof, "members": len(members), "still_listed_today": len(members & listed_today), "gone_since": len(members - listed_today),
            "survivor_share": round(len(members & listed_today) / len(members), 4) if members else None}

load_thresholds = lambda path=POLICY: json.loads(path.read_text(encoding="utf-8"))["thresholds"]

def parse_offering_text(text: str, form: str) -> dict[str, Any]:
    plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)); capacity = None
    if atm := _ATM.search(plain):
        amounts = [float(m.group(1).replace(",", "")) * {"million": 1e6, "billion": 1e9}.get((m.group(2) or "").lower(), 1.0)
                   for m in _AMOUNT.finditer(plain[max(0, atm.start() - 600): atm.end() + 1200])]
        capacity = max(amounts) if amounts else None
    return {"form": form, "atm": bool(atm), "capacity_usd": capacity, "toxic_terms": sorted(n for n, pat in TOXIC_TERMS.items() if pat.search(plain))}

def dilution_flags(offerings: list[dict[str, Any]], market_cap_usd: float | None, shares_yoy: float | None, thresholds: dict[str, float] | None = None) -> dict[str, Any]:
    limits = thresholds or load_thresholds()
    cap = max((x["capacity_usd"] for x in offerings if x.get("atm") and x.get("capacity_usd")), default=None)
    ratio = cap / market_cap_usd * 100 if cap and market_cap_usd else None; flags = []
    if ratio is not None and ratio >= limits["atm_block_pct_of_market_cap"]: flags.append("ATM_BLOCK")
    elif ratio is not None and ratio >= limits["atm_overhang_pct_of_market_cap"]: flags.append("ATM_OVERHANG")
    elif any(x.get("atm") for x in offerings) and ratio is None: flags.append("ATM_CAPACITY_UNKNOWN")
    if shares_yoy is not None and shares_yoy * 100 >= limits["dilution_broken_pct"]: flags.append("SHARES_BROKEN")
    if any(x.get("toxic_terms") for x in offerings): flags.append("TOXIC_FINANCING")
    return {"flags": flags, "atm_capacity_usd": cap, "atm_pct_of_market_cap": None if ratio is None else round(ratio, 2)}

def killer_flags(submission_rows: list[dict[str, str]], asof: str, window_days: int = KILLER_WINDOW_DAYS) -> list[str]:
    floor, flags = (_day(asof) - timedelta(days=window_days)).isoformat(), set()
    for row in submission_rows:
        if not floor <= row["filed"] <= asof: continue
        if row["form"] in TERMINAL_FORMS: flags.add("DELISTING_OR_DEREGISTRATION")
        elif row["form"].startswith("NT "): flags.add("LATE_FILING_NOTICE")
        elif row["form"] in ("8-K", "8-K/A"): flags.update(KILLER_ITEMS[k] for i in str(row.get("items", "")).split(",") if (k := i.strip()) in KILLER_ITEMS)
    return sorted(flags)

submission_rows = lambda recent: [{"form": f, "filed": d, "items": it} for f, d, it in zip(recent["form"], recent["filingDate"], recent.get("items") or [""] * len(recent["form"]))]

def offering_count(entry_or_rows: Any, asof: str, days: int = 365) -> int:
    floor = (_day(asof) - timedelta(days=days)).isoformat()
    filed = entry_or_rows["offerings"] if isinstance(entry_or_rows, dict) else [r["filed"] for r in entry_or_rows if r["form"] in OFFERING_FORMS]
    return sum(1 for d in filed if floor <= d <= asof)
