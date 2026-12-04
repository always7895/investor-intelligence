#!/usr/bin/env python3
"""v3.4.9 (items 9, 10, 12): what the SEC filings of the screened cohort say, read from each company's own submissions and filing documents.

Pure functions over already-fetched SEC data (the off-slot job `sec_filings` in v345_collect.py does the fetching under the SEC lock, limiter and
deadline). Every row keeps its form, its filing date and the EDGAR document path (cik/accession/document); nothing is inferred from a form type
alone. A merger form is a filing, not a completed deal; a prospectus is not a sale; an 8-K sentence is an excerpt of the company's own announcement.
"""
from __future__ import annotations

import html
import re
from datetime import date
from typing import Any

import json
from pathlib import Path

import corporate_actions as ca

EDGAR = "https://www.sec.gov/Archives/edgar/data/"
MA_WINDOW_DAYS = 30        # the same window as corporate_actions.discover_filings
MA_PER_NAME = 2
PARSER_VERSION = 1         # a stored record from another parser version is never reused (its documents are read again)


def _read(get: Any, url: str) -> bytes | None:
    """The bytes of one filing document, or None when this one document cannot be read (HTTP error, bad payload): the company keeps its other facts and the
    document is tried again next run. A busy SEC lock and an exhausted request budget still stop the company (they are not a bad document)."""
    import v345_sec_lock as sec_lock
    try:
        return get(url)
    except (sec_lock.SecLockBusy, TimeoutError):
        raise
    except (OSError, ValueError):
        return None


def rel_path(cik: int, accession: str, document: str) -> str | None:
    """'cik/accession18/document' of one EDGAR document, or None when any part is not what EDGAR serves."""
    doc, acc = str(document).rsplit("/", 1)[-1], str(accession).replace("-", "")
    return f"{int(cik)}/{acc}/{doc}" if re.fullmatch(r"\d{18}", acc) and re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", doc) else None


def _rows(recent: Any) -> list[tuple[str, ...]]:
    """(form, filed, accession, primary document, items) per filing of a submissions `recent` block; [] for any other shape."""
    names = ("form", "filingDate", "accessionNumber", "primaryDocument")
    cols = [recent.get(k) for k in names] if isinstance(recent, dict) else []
    if len(cols) != 4 or any(not isinstance(c, list) for c in cols) or len({len(c) for c in cols}) != 1:
        return []
    items = recent.get("items")
    items = items if isinstance(items, list) and len(items) == len(cols[0]) else [""] * len(cols[0])
    return [(f, d, a, p, str(i)) for f, d, a, p, i in zip(*cols, items) if all(isinstance(x, str) for x in (f, d, a, p))]


_8K_CONFIG = Path(__file__).resolve().parent.parent / "config" / "v352-8k-items-v1.json"


def eight_k_items() -> dict[str, Any]:
    """config/v352-8k-items-v1.json: the item table, its window and its per-name cap (read from disk each call: a few hundred bytes, once per company per run)."""
    return json.loads(_8K_CONFIG.read_text(encoding="utf-8"))


def k8_events(recent: Any, cik: int, today: date) -> list[list[str]]:
    """[[filed, item, path]] of the 8-K and 8-K/A rows that carry a classified item (config table) in the window, at most max_per_name, newest first. One item takes one slot
    (its newest row, so an amendment and its original count once); under the cap the bad-news items come first, each group by date, newest first; [] when there is none.
    The item code comes from the submissions `items` column of the filing itself: the text of the filing is never read or paraphrased."""
    cfg = eight_k_items()
    known = cfg["items"]
    newest: dict[str, list[str]] = {}
    for form, filed, accession, primary, items in sorted(_rows(recent), key=lambda r: (r[1], r[2]), reverse=True):
        age = _age(filed, today)
        if form not in ("8-K", "8-K/A") or age is None or not 0 <= age <= int(cfg["window_days"]) or not (path := rel_path(cik, accession, primary)):
            continue
        for item in {i.strip() for i in items.split(",")} & known.keys():
            newest.setdefault(item, [filed, item, path])   # rows run newest first
    by_date = sorted(newest.values(), key=lambda r: (r[0], r[1]), reverse=True)
    return sorted(sorted(by_date, key=lambda r: known[r[1]]["tag"] != "利空")[: int(cfg["max_per_name"])], key=lambda r: (r[0], r[1]), reverse=True)   # bad news first, so a cap never crowds it out


def _age(filed: str, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(filed)).days
    except ValueError:
        return None


def ma_filings(recent: Any, cik: int, today: date, days: int = MA_WINDOW_DAYS) -> list[list[str]]:
    """[[form, filed, path]] of the newest merger forms (425, DEFM14A, PREM14A, S-4, SC TO-T, SC 14D9) in the window; [] when there is none."""
    rows = sorted(ca.merger_rows(recent, today, days), key=lambda r: r[1], reverse=True)
    out = [[form, filed, path] for form, filed, accession, primary in rows if (path := rel_path(cik, accession, primary))]
    return out[:MA_PER_NAME]


# ---------------------------------------------------------------------------------------------- shelf, 424B5 and ATM sales (item 10)
SHELF_FORMS = ("S-3", "S-3ASR")
SHELF_WINDOW_DAYS = 3 * 365         # a shelf registration statement is effective for at most three years
PROSPECTUS_WINDOW_DAYS = 365
QUARTERLY_WINDOW_DAYS = 135         # the current-state window of config/thesis-phase-policy-v1.json
TEXT_MAX_CHARS = 6_000_000
ATM_HEAD_CHARS = 8_000     # shortcut: an ATM program is recognised only when its words sit in the first 8,000 characters (the cover), where a real supplement states it; upgrade if a supplement is found that states it later
_COVER = re.compile(r"(?:aggregate\s+(?:initial\s+)?offering\s+price|aggregate\s+amount)\s+(?:of\s+)?(?:up\s+to\s+)?(?:approximately\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I)
_SOLD = re.compile(r"\b(?:sold|issued|received|raised|generated|sales\s+of)\b", re.I)
_MONEY = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I)
_PROCEEDS = re.compile(r"(?:proceeds\s+(?:to\s+(?:us|the\s+company)\s+)?(?:of|totall?ing|was|were)\s+(?:approximately\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?"
                       r"|\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?\s+(?:in|of)\s+(?:aggregate\s+)?(?:gross\s+|net\s+)?proceeds)", re.I)
_TAG = re.compile(r"AtTheMarket|AtMarket|ATMOffering|AtmOffering|ATMProgram|AtmProgram|ATM[A-Z]")


def plain(raw: bytes | str) -> str:
    """Tag-stripped, whitespace-collapsed text of one filing document (bounded)."""
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text[:TEXT_MAX_CHARS * 3]))).strip()[:TEXT_MAX_CHARS]


def _usd(amount: str, unit: str | None) -> float:
    return float(amount.replace(",", "")) * {"million": 1e6, "billion": 1e9}.get((unit or "").lower(), 1.0)


def shelf_cap(raw: bytes | str) -> float | None:
    """The amount the cover of an S-3 states as its aggregate offering price (first match in the first 60k characters); None when the cover does not state one.
    shortcut: this is the registered ceiling, never what is still unsold (no remaining-balance math); upgrade when a reviewed source for sold amounts exists."""
    m = _COVER.search(plain(raw)[:60_000])
    return _usd(m[1], m[2]) if m else None


def _newest(recent: Any, forms: tuple[str, ...], today: date, days: int) -> tuple[str, ...] | None:
    rows = [r for r in _rows(recent) if r[0] in forms and (age := _age(r[1], today)) is not None and 0 <= age <= days]
    return max(rows, key=lambda r: r[1]) if rows else None


def killers_meta(recent: Any, cik: int, today: date, days: int | None = None) -> list[list[str]]:
    """[[code, filed, detail]] of Serenity thesis killers in the look-back window up to `today`: delisting/deregistration forms, NT late-filing notices, and 8-K killer items (1.03, 2.04, 3.01, 4.02). Empty when clean."""
    import serenity_data_t09a as t09a
    window = t09a.KILLER_WINDOW_DAYS if days is None else int(days)
    found: dict[tuple[str, str, str], list[str]] = {}
    for form, filed, accession, _primary, items in sorted(_rows(recent), key=lambda r: (r[1], r[2]), reverse=True):
        age = _age(filed, today)
        if age is None or not 0 <= age <= window:
            continue
        if form in t09a.TERMINAL_FORMS:
            found.setdefault(("DELISTING_OR_DEREGISTRATION", filed, form), ["DELISTING_OR_DEREGISTRATION", filed, form])
        elif form.startswith("NT "):
            found.setdefault(("LATE_FILING_NOTICE", filed, form), ["LATE_FILING_NOTICE", filed, form])
        elif form in ("8-K", "8-K/A"):
            for item in (i.strip() for i in items.split(",")):
                if item in t09a.KILLER_ITEMS:
                    code = t09a.KILLER_ITEMS[item]
                    found.setdefault((code, filed, item), [code, filed, item])
    return sorted(found.values(), key=lambda r: (r[1], r[0], r[2]), reverse=True)


def shelf_and_prospectus(recent: Any, cik: int, today: date, get: Any, prev: dict[str, Any] | None = None) -> dict[str, Any]:
    """{"sh": [form, filed, path, cap|None], "p": [filed, path, atm 0/1, program size|None]} for the newest S-3 / S-3ASR (3 years) and 424B5 (1 year).
    S-3ASR states no ceiling (automatic shelf), so its cap stays None. When toxic financing terms are detected in any 424B5 within the window, "tx": [filed, path, terms] is recorded. A document already read for the same path is not read again (prev)."""
    import serenity_data_t09a as t09a
    out: dict[str, Any] = {}
    prior = ((prev or {}).get("atm") or {}) if (prev or {}).get("pv") == PARSER_VERSION else {}
    row = _newest(recent, SHELF_FORMS, today, SHELF_WINDOW_DAYS)
    if row and (path := rel_path(cik, row[2], row[3])):
        old = prior.get("sh")
        raw = _read(get, EDGAR + path) if not (old and old[2] == path) and row[0] == "S-3" else b""
        if raw is not None:
            out["sh"] = old if old and old[2] == path else [row[0], row[1], path, shelf_cap(raw) if row[0] == "S-3" else None]
    b5_rows = sorted(
        (r for r in _rows(recent) if r[0] == "424B5" and (age := _age(r[1], today)) is not None and 0 <= age <= PROSPECTUS_WINDOW_DAYS),
        key=lambda r: (r[1], r[2]),
        reverse=True,
    )
    row = b5_rows[0] if b5_rows else None
    if row and (path := rel_path(cik, row[2], row[3])):
        old = prior.get("p")
        old_tx = prior.get("tx")
        valid_old_tx = (
            isinstance(old_tx, list)
            and len(old_tx) == 3
            and bool(old_tx[2])
            and (tx_age := _age(str(old_tx[0]), today)) is not None
            and 0 <= tx_age <= PROSPECTUS_WINDOW_DAYS
        )
        if old and old[1] == path:
            out["p"] = old
            if valid_old_tx:
                out["tx"] = old_tx
        elif (raw := _read(get, EDGAR + path)) is not None:
            parsed = t09a.parse_offering_text(plain(raw)[:ATM_HEAD_CHARS], "424B5")
            out["p"] = [row[1], path, 1 if parsed["atm"] else 0, parsed["capacity_usd"]]
            if parsed.get("toxic_terms"):
                out["tx"] = [row[1], path, list(parsed["toxic_terms"])]
            elif valid_old_tx:
                out["tx"] = old_tx
        if "tx" not in out and len(b5_rows) > 1 and callable(get):
            for extra in b5_rows[1:6]:
                if not (ep := rel_path(cik, extra[2], extra[3])):
                    continue
                if old and old[1] == ep:
                    continue
                if (eraw := _read(get, EDGAR + ep)) is not None:
                    eparsed = t09a.parse_offering_text(plain(eraw)[:ATM_HEAD_CHARS], "424B5")
                    if eparsed.get("toxic_terms"):
                        out["tx"] = [extra[1], ep, list(eparsed["toxic_terms"])]
                        break
    return out


def tagged_atm_sales(facts: Any, recent: Any, cik: int, today: date) -> list[Any] | None:
    """[filed, None, amount, 'tag', path|None] from a 10-Q-reported XBRL concept whose name says at-the-market (any namespace); the newest one inside the window."""
    best: tuple[str, float, str] | None = None
    for concepts in ((facts or {}).get("facts") or {}).values():
        for name, body in (concepts or {}).items():
            if not _TAG.search(name):
                continue
            for r in ((body or {}).get("units") or {}).get("USD") or []:
                if r.get("form") == "10-Q" and isinstance(r.get("val"), (int, float)) and r["val"] > 0 and r.get("filed") and r.get("accn"):
                    age = _age(str(r["filed"]), today)
                    if age is not None and 0 <= age <= QUARTERLY_WINDOW_DAYS and (best is None or r["filed"] > best[0]):
                        best = (r["filed"], float(r["val"]), str(r["accn"]))
    if best is None:
        return None
    path = next((rel_path(cik, a, d) for _, _, a, d, _ in _rows(recent) if a == best[2]), None)
    return [best[0], None, best[1], "tag", path]


def _excerpt(sentence: str, lo: int, hi: int) -> str:
    """At most ~200 characters of the sentence cut at word boundaries with an ellipsis, always containing sentence[lo:hi] (the shown amount)."""
    if len(sentence) <= 200:
        return sentence
    start = 0 if hi <= 200 else sentence.rfind(" ", 0, max(0, lo - 80)) + 1
    end = start + 200 if hi - start <= 200 else hi
    tail = sentence[start:end]
    if end < len(sentence) and (k := tail.rfind(" ")) >= hi - start:
        tail = tail[:k]
    return ("…" if start else "") + tail + ("…" if end < len(sentence) else "")


def atm_sales_sentence(raw: bytes | str) -> tuple[str, float | None] | None:
    """The first sentence of a 10-Q that names an at-the-market / sales-agreement program and says shares were sold or proceeds received; else None.
    The amount is the one tied to sold / gross-proceeds wording, never the program cap ("up to $500 million"); no such wording means no amount."""
    import serenity_data_t09a as t09a
    for sentence in re.split(r"(?<=[.;])\s+(?=[A-Z])", plain(raw)):
        if len(sentence) <= 700 and t09a._ATM.search(sentence) and _SOLD.search(sentence):
            if m := _PROCEEDS.search(sentence):
                amount, (lo, hi) = _usd(m[1] or m[3], m[2] or m[4]), m.span()
            else:
                amount, lo, hi = None, 0, 0
            if amount is None and not _MONEY.search(sentence):
                continue
            return _excerpt(sentence, lo, hi), amount
    return None


def quarterly_atm_sales(recent: Any, cik: int, today: date, facts: Any, get: Any, prev: dict[str, Any] | None = None) -> list[Any] | None:
    """The ATM sales the newest 10-Q (window 135 days) discloses: [filed, sentence|None, amount|None, 'tag'|'text', path|None]; the XBRL tag wins over the text.
    The 10-Q text is not read again for the same document (prev)."""
    row = _newest(recent, ("10-Q",), today, QUARTERLY_WINDOW_DAYS)
    if row is None:
        return None
    tagged = tagged_atm_sales(facts, recent, cik, today)
    if tagged:
        return tagged
    path = rel_path(cik, row[2], row[3])
    old = ((prev or {}).get("atm") or {}).get("q") if (prev or {}).get("pv") == PARSER_VERSION else None
    if not path:
        return None
    if old and old[4] == path:
        return old
    raw = _read(get, EDGAR + path)
    hit = atm_sales_sentence(raw) if raw is not None else None
    return [row[1], hit[0], hit[1], "text", path] if hit else None


# ---------------------------------------------------------------------------------------------- order announcements (item 12)
ORDER_ITEMS = ("1.01", "7.01", "8.01")
NEWS_WINDOW_DAYS = 60
NEWS_FILINGS_MAX = 4        # 8-Ks opened per company per run (newest first)
NEWS_PER_NAME = 2
SENTENCE_MAX = 240
# A sentence must say the company got an order, a supply agreement, a backlog or an award ...
_ORDER = re.compile(
    r"\b(?:purchase\s+orders?|(?:new|follow[- ]on|repeat|production|volume)\s+orders?|orders?\s+(?:from|worth|valued|totall?ing)|order\s+backlog|backlog"
    r"|supply\s+(?:agreements?|contracts?)|(?:was|were|been|being|has|have)\s+awarded|contract\s+awards?|awarded\s+(?:a\s+|an\s+)?(?:\w+\s+){0,3}?(?:contract|order|agreement))", re.I)
# ... and say nothing about money raised, credit, property, a court or a share sale (any one of these words drops the sentence)
_NOT_ORDER = re.compile(
    r"financ|credit|\bloans?\b|\bnotes?\b|indenture|debenture|convertible|revolv|underwrit|\boffering|prospectus|registration|\bATM\b|at[\s-]the[\s-]market|"
    r"equity\s+distribution|sales\s+agreement|\bleas(?:e|es|ed|ing)\b|litigation|lawsuit|plaintiff|\bcourt\b|settlement|arbitration|"
    r"securities\s+purchase|stock\s+purchase|share\s+purchase|asset\s+purchase|equity\s+purchase|purchase\s+price|repurchase|merger|acquisition|dividend|"
    r"restricted\s+stock|equity\s+awards?|stock\s+units?|\bRSUs?\b|grants?\s+of|options?\s+to\s+purchase|outlook|guidance|terminat|non-binding|\bMOU\b|memorand|letter\s+of\s+intent", re.I)
_CUSTOMER = re.compile(r"\b(?:from|with|by|for|to)\s+((?:[A-Z][\w&.'-]*\s+){0,3}(?:Inc\.?|Corp\.?|Corporation|Co\.|Company|LLC|Ltd\.?|Limited|plc|AG|GmbH|S\.A\.|N\.V\.|B\.V\.|Holdings|Technologies|Systems))\b")
_AMOUNT = re.compile(r"(?:US)?\$\s?(\d[\d,]*(?:\.\d+)?)\s*(million|billion)?", re.I)


def order_sentences(text: str, registrant: str = "") -> list[tuple[str, float | None, str | None]]:
    """[(sentence, amount USD | None, customer | None)] of the sentences that report an order, supply agreement, backlog or award, carry an amount or a named
    customer, and contain none of the financing / credit / loan / notes / underwriting / ATM / lease / litigation words. The registrant itself is never the customer."""
    out = []
    for raw in re.split(r"(?<=[.;!?])\s+(?=[A-Z\"(])", plain(text)):
        if len(raw) > 700 or not _ORDER.search(raw) or _NOT_ORDER.search(raw):
            continue
        if raw.count("$") > 3 or len(re.findall(r"[A-Za-z]{3,}", raw)) < 8:   # a table row or a figure list is no sentence
            continue
        money = _AMOUNT.search(raw)
        amount = _usd(money[1], money[2]) if money else None
        who = next((m[1].strip() for m in _CUSTOMER.finditer(raw) if registrant[:12].lower() not in m[1].lower() or not registrant), None)
        if amount is None and who is None:
            continue
        out.append((raw if len(raw) <= SENTENCE_MAX else raw[:SENTENCE_MAX].rsplit(" ", 1)[0] + "…", amount, who[:60] if who else None))
    return out


def _exhibit(index_json: bytes) -> str | None:
    """The first Ex.99 file name of a filing's index.json, or None."""
    import json
    try:
        names = [str(i.get("name", "")) for i in json.loads(index_json.decode("utf-8"))["directory"]["item"]]
    except (ValueError, KeyError, TypeError, UnicodeError):
        return None
    return next((n for n in sorted(names) if re.search(r"ex[-_.]?99", n, re.I) and re.fullmatch(r"[A-Za-z0-9_.-]{1,120}\.(?:htm|html|txt)", n)), None)


def order_news(recent: Any, cik: int, today: date, get: Any, registrant: str = "", prev: dict[str, Any] | None = None) -> tuple[list[list[Any]], list[str]]:
    """([[filed, sentence, amount|None, customer|None, path]] newest first (at most 2), processed accession18 list): the 8-Ks of the last 60 days with
    Item 1.01 / 7.01 / 8.01, their primary document and Ex.99. An accession read before is not read again (prev["nx"]); its kept sentences carry over."""
    same = (prev or {}).get("pv") == PARSER_VERSION
    done = set((prev or {}).get("nx") or []) if same else set()
    kept = [r for r in ((prev or {}).get("on") or []) if same and isinstance(r, list) and len(r) == 5]
    rows = sorted((r for r in _rows(recent) if r[0] in ("8-K", "8-K/A") and any(i.strip() in ORDER_ITEMS for i in r[4].split(","))
                   and (age := _age(r[1], today)) is not None and 0 <= age <= NEWS_WINDOW_DAYS), key=lambda r: r[1], reverse=True)[:NEWS_FILINGS_MAX]
    found, retry = [], set()
    for form, filed, accession, primary, _ in rows:
        acc = accession.replace("-", "")
        if acc in done or not (base := rel_path(cik, accession, primary)):
            continue
        docs, complete = [base], True
        index = _read(get, f"{EDGAR}{cik}/{acc}/index.json")
        if index is None:
            complete = False   # tried again next run; the primary document is still read now
        elif ex := _exhibit(index):
            docs.append(f"{cik}/{acc}/{ex}")
        for path in docs:
            raw = _read(get, EDGAR + path)
            if raw is None:
                complete = False
                continue
            for sentence, amount, who in order_sentences(raw, registrant)[:NEWS_PER_NAME]:
                found.append([filed, sentence, amount, who, path])
        if not complete:
            retry.add(acc)
    listed = {a.replace("-", "") for _, _, a, _, _ in _rows(recent)}
    seen = sorted((done | {r[2].replace("-", "") for r in rows} - retry) & listed)   # an accession that left the submissions list is forgotten; one not fully read is read again
    fresh = [r for r in kept + found if (age := _age(str(r[0]), today)) is not None and 0 <= age <= NEWS_WINDOW_DAYS]
    merged = sorted({(r[0], r[1]): r for r in fresh}.values(), key=lambda r: (r[0], r[4]), reverse=True)
    return merged[:NEWS_PER_NAME], seen


def company_record(recent: Any, cik: int, today: date, get: Any, facts: Any = None, prev: dict[str, Any] | None = None, registrant: str = "") -> dict[str, Any]:
    """The sealed facts of one company from its submissions `recent` block (get(url) -> bytes opens a filing document under the job's limits; facts is its
    companyfacts document when cached; prev is its last record, so a document already read is not read again)."""
    rec: dict[str, Any] = {}
    news, seen = order_news(recent, cik, today, get, registrant, prev)
    if news:
        rec["on"] = news
    if seen:
        rec["nx"] = seen
    ma = ma_filings(recent, cik, today)
    if ma:
        rec["ma"] = ma
    k8 = k8_events(recent, cik, today)
    if k8:
        rec["k8"] = k8
    kl = killers_meta(recent, cik, today)
    if kl:
        rec["kl"] = kl
    atm = shelf_and_prospectus(recent, cik, today, get, prev)
    if atm.get("p", [0, 0, 0])[2] or atm.get("sh") or tagged_atm_sales(facts, recent, cik, today):   # an ATM prospectus, a shelf or a tagged ATM concept: the 10-Q is worth reading
        q = quarterly_atm_sales(recent, cik, today, facts, get, prev)
        if q:
            atm["q"] = q
    if atm:
        rec["atm"] = atm
    if rec:
        rec["pv"] = PARSER_VERSION   # stored with the facts, so a record of another parser version is read again
    return rec



# ---------------------------------------------------------------------------------------------- v4.0 buyback and SBC (additive; Owner Workbench only)
CAPITAL_TAGS = {"buyback_usd": ("PaymentsForRepurchaseOfCommonStock", "USD", True), "buyback_shares": ("StockRepurchasedDuringPeriodShares", "shares", True),
                "auth_usd": ("StockRepurchaseProgramAuthorizedAmount1", "USD", False),
                "auth_remaining_usd": ("StockRepurchaseProgramRemainingAuthorizedRepurchaseAmount1", "USD", False),
                "sbc_usd": ("ShareBasedCompensation", "USD", True)}
_BB = re.compile(r"repurchase|buy[\s-]?back", re.I)
_BB_AUTH = re.compile(r"(?:authoriz|approv)\w*\s[^.;$]{0,120}?(?:repurchase|buy[\s-]?back)[^.;$]{0,80}?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?"
                      r"|(?:repurchase|buy[\s-]?back)[^.;$]{0,60}?up\s+to\s+(?:an\s+aggregate\s+of\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I)
_BB_LEFT = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?\s+(?:remained|remains|remaining|was\s+available|is\s+available|available\s+for\s+(?:future\s+)?repurchase)", re.I)


def _flow_ttm(rows: list[dict[str, Any]]) -> list[Any] | None:
    """[TTM value, period end] of a year-to-date cash-flow concept: the newest annual value, else newest YTD + prior annual - prior same YTD, else the newest annual."""
    import core_primitives as cp
    facts = cp.latest_facts(rows, duration=True)
    if not facts:
        return None
    dur = lambda r: (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days   # noqa: E731
    annual = sorted((r for r in facts if 350 <= dur(r) <= 380), key=lambda r: r["end"])
    last = max(facts, key=lambda r: (r["end"], dur(r)))
    if 350 <= dur(last) <= 380:
        return [float(last["val"]), last["end"]]
    for a in reversed(annual):
        if abs((date.fromisoformat(last["start"]) - date.fromisoformat(a["end"])).days) <= 10:
            prior = next((r for r in facts if r["start"] == a["start"] and r is not a and abs(dur(r) - dur(last)) <= 10), None)
            if prior:
                return [float(last["val"]) + float(a["val"]) - float(prior["val"]), last["end"]]
    return [float(annual[-1]["val"]), annual[-1]["end"]] if annual else None


def capital_facts(facts: Any) -> dict[str, list[Any]]:
    """{key: [value, period end]} of the us-gaap buyback / SBC concepts of CAPITAL_TAGS: flows as TTM, instants (authorisation, remaining) as the newest value."""
    import core_primitives as cp
    gaap, out = (((facts or {}).get("facts") or {}).get("us-gaap") or {}), {}
    for key, (tag, unit, flow) in CAPITAL_TAGS.items():
        rows = [r for r in (((gaap.get(tag) or {}).get("units") or {}).get(unit) or []) if isinstance(r, dict)]
        if flow:
            got = _flow_ttm(rows)
        else:
            inst = cp.latest_facts(rows, duration=False)
            got = (lambda r: [float(r["val"]), r["end"]])(max(inst, key=lambda r: (r["end"], r["filed"]))) if inst else None
        if got:
            out[key] = got
    return out


def buyback_authorization(raw: bytes | str) -> dict[str, list[Any]]:
    """{"auth_usd" | "remaining_usd": [amount USD, sentence]} of the first 10-Q / 10-K / 8-K sentence stating a repurchase authorisation or its unused balance."""
    out: dict[str, list[Any]] = {}
    for s in re.split(r"(?<=[.;])\s+(?=[A-Z])", plain(raw)):
        if len(s) > 700 or not _BB.search(s):
            continue
        for key, rx in (("auth_usd", _BB_AUTH), ("remaining_usd", _BB_LEFT)):
            if key not in out and (m := rx.search(s)):
                g = m.groups()
                amount, unit = (g[0], g[1]) if g[0] else (g[2], g[3])
                out[key] = [_usd(amount, unit), s if len(s) <= SENTENCE_MAX else s[:SENTENCE_MAX].rsplit(" ", 1)[0] + "…"]
    return out


def buyback_filings(recent: Any, cik: int, today: date, get: Any, days: int = 400, max_docs: int = 4) -> dict[str, list[Any]]:
    """{key: [filed, amount USD, sentence, path]} from the newest 10-K / 10-Q / 8-K documents in the window (the newest statement of each key wins)."""
    found: dict[str, list[Any]] = {}
    rows = sorted((r for r in _rows(recent) if r[0] in ("10-K", "10-Q", "8-K") and (age := _age(r[1], today)) is not None and 0 <= age <= days),
                  key=lambda r: (r[1], r[2]), reverse=True)[:max_docs]
    for _form, filed, accession, primary, _items in rows:
        if (path := rel_path(cik, accession, primary)) and (raw := _read(get, EDGAR + path)) is not None:
            for key, (amount, sentence) in buyback_authorization(raw).items():
                found.setdefault(key, [filed, amount, sentence, path])
    return found
