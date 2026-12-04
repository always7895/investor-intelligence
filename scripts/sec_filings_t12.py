#!/usr/bin/env python3
from __future__ import annotations
import html, json, re
from datetime import date
from pathlib import Path
from typing import Any
import corporate_actions as ca, core_primitives as cp
EDGAR, MA_WINDOW_DAYS, MA_PER_NAME, PARSER_VERSION = "https://www.sec.gov/Archives/edgar/data/", 30, 2, 1
def _read(get: Any, url: str) -> bytes | None:
    import v345_sec_lock as sec_lock
    try: return get(url)
    except (sec_lock.SecLockBusy, TimeoutError): raise
    except (OSError, ValueError): return None
def rel_path(cik: int, accession: str, document: str) -> str | None: doc, acc = str(document).rsplit("/", 1)[-1], str(accession).replace("-", ""); return f"{int(cik)}/{acc}/{doc}" if re.fullmatch(r"\d{18}", acc) and re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", doc) else None
def _rows(recent: Any) -> list[tuple[str, ...]]:
    cols = [recent.get(k) for k in ("form", "filingDate", "accessionNumber", "primaryDocument")] if isinstance(recent, dict) else []
    if len(cols) != 4 or any(not isinstance(c, list) for c in cols) or len({len(c) for c in cols}) != 1: return []
    items = recent.get("items"); items = items if isinstance(items, list) and len(items) == len(cols[0]) else [""] * len(cols[0]); return [(f, d, a, p, str(i)) for f, d, a, p, i in zip(*cols, items) if all(isinstance(x, str) for x in (f, d, a, p))]
_8K_CONFIG = Path(__file__).resolve().parent.parent / "config" / "v352-8k-items-v1.json"; eight_k_items = lambda: json.loads(_8K_CONFIG.read_text(encoding="utf-8")); _age = lambda filed, today: cp.parse_iso_day(filed) and (today - date.fromisoformat(filed)).days if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(filed or "")) and cp.parse_iso_day(filed) else None
def k8_events(recent: Any, cik: int, today: date) -> list[list[str]]:
    cfg = eight_k_items(); known, newest = cfg["items"], {}
    for form, filed, accession, primary, items in sorted(_rows(recent), key=lambda r: (r[1], r[2]), reverse=True):
        if form not in ("8-K", "8-K/A") or (age := _age(filed, today)) is None or not 0 <= age <= int(cfg["window_days"]) or not (path := rel_path(cik, accession, primary)): continue
        for item in {i.strip() for i in items.split(",")} & known.keys(): newest.setdefault(item, [filed, item, path])
    by_date = sorted(newest.values(), key=lambda r: (r[0], r[1]), reverse=True); return sorted(sorted(by_date, key=lambda r: known[r[1]]["tag"] != "利空")[: int(cfg["max_per_name"])], key=lambda r: (r[0], r[1]), reverse=True)
def ma_filings(recent: Any, cik: int, today: date, days: int = MA_WINDOW_DAYS) -> list[list[str]]: return [[form, filed, path] for form, filed, accession, primary in sorted(ca.merger_rows(recent, today, days), key=lambda r: r[1], reverse=True) if (path := rel_path(cik, accession, primary))][:MA_PER_NAME]
SHELF_FORMS, SHELF_WINDOW_DAYS, PROSPECTUS_WINDOW_DAYS, QUARTERLY_WINDOW_DAYS, TEXT_MAX_CHARS, ATM_HEAD_CHARS = ("S-3", "S-3ASR"), 3 * 365, 365, 135, 6_000_000, 8_000; _COVER = re.compile(r"(?:aggregate\s+(?:initial\s+)?offering\s+price|aggregate\s+amount)\s+(?:of\s+)?(?:up\s+to\s+)?(?:approximately\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I); _SOLD, _MONEY = re.compile(r"\b(?:sold|issued|received|raised|generated|sales\s+of)\b", re.I), re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I); _PROCEEDS = re.compile(r"(?:proceeds\s+(?:to\s+(?:us|the\s+company)\s+)?(?:of|totall?ing|was|were)\s+(?:approximately\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?|\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?\s+(?:in|of)\s+(?:aggregate\s+)?(?:gross\s+|net\s+)?proceeds)", re.I); _TAG = re.compile(r"AtTheMarket|AtMarket|ATMOffering|AtmOffering|ATMProgram|AtmProgram|ATM[A-Z]"); plain = lambda raw: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", (raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw)[:TEXT_MAX_CHARS * 3]))).strip()[:TEXT_MAX_CHARS]; _usd = lambda amount, unit: float(amount.replace(",", "")) * {"million": 1e6, "billion": 1e9}.get((unit or "").lower(), 1.0)
def shelf_cap(raw: bytes | str) -> float | None: m = _COVER.search(plain(raw)[:60_000]); return _usd(m[1], m[2]) if m else None
def _newest(recent: Any, forms: tuple[str, ...], today: date, days: int) -> tuple[str, ...] | None: rows = [r for r in _rows(recent) if r[0] in forms and (age := _age(r[1], today)) is not None and 0 <= age <= days]; return max(rows, key=lambda r: r[1]) if rows else None
def killers_meta(recent: Any, cik: int, today: date, days: int | None = None) -> list[list[str]]:
    import serenity_data_t09a as t09a
    window, found = (t09a.KILLER_WINDOW_DAYS if days is None else int(days)), {}
    for form, filed, accession, _primary, items in sorted(_rows(recent), key=lambda r: (r[1], r[2]), reverse=True):
        if (age := _age(filed, today)) is None or not 0 <= age <= window: continue
        if form in t09a.TERMINAL_FORMS: found.setdefault(("DELISTING_OR_DEREGISTRATION", filed, form), ["DELISTING_OR_DEREGISTRATION", filed, form])
        elif form.startswith("NT "): found.setdefault(("LATE_FILING_NOTICE", filed, form), ["LATE_FILING_NOTICE", filed, form])
        elif form in ("8-K", "8-K/A"):
            for item in (i.strip() for i in items.split(",")):
                if item in t09a.KILLER_ITEMS: code = t09a.KILLER_ITEMS[item]; found.setdefault((code, filed, item), [code, filed, item])
    return sorted(found.values(), key=lambda r: (r[1], r[0], r[2]), reverse=True)
def shelf_and_prospectus(recent: Any, cik: int, today: date, get: Any, prev: dict[str, Any] | None = None) -> dict[str, Any]:
    import serenity_data_t09a as t09a
    out: dict[str, Any] = {}; prior = ((prev or {}).get("atm") or {}) if (prev or {}).get("pv") == PARSER_VERSION else {}
    if (row := _newest(recent, SHELF_FORMS, today, SHELF_WINDOW_DAYS)) and (path := rel_path(cik, row[2], row[3])):
        old = prior.get("sh"); raw = _read(get, EDGAR + path) if not (old and old[2] == path) and row[0] == "S-3" else b""
        if raw is not None: out["sh"] = old if old and old[2] == path else [row[0], row[1], path, shelf_cap(raw) if row[0] == "S-3" else None]
    b5_rows = sorted((r for r in _rows(recent) if r[0] == "424B5" and (age := _age(r[1], today)) is not None and 0 <= age <= PROSPECTUS_WINDOW_DAYS), key=lambda r: (r[1], r[2]), reverse=True)
    if (row := b5_rows[0] if b5_rows else None) and (path := rel_path(cik, row[2], row[3])):
        old, old_tx = prior.get("p"), prior.get("tx"); valid_old_tx = isinstance(old_tx, list) and len(old_tx) == 3 and bool(old_tx[2]) and (tx_age := _age(str(old_tx[0]), today)) is not None and 0 <= tx_age <= PROSPECTUS_WINDOW_DAYS
        if old and old[1] == path:
            out["p"] = old
            if valid_old_tx: out["tx"] = old_tx
        elif (raw := _read(get, EDGAR + path)) is not None:
            parsed = t09a.parse_offering_text(plain(raw)[:ATM_HEAD_CHARS], "424B5"); out["p"] = [row[1], path, 1 if parsed["atm"] else 0, parsed["capacity_usd"]]
            if parsed.get("toxic_terms"): out["tx"] = [row[1], path, list(parsed["toxic_terms"])]
            elif valid_old_tx: out["tx"] = old_tx
        if "tx" not in out and len(b5_rows) > 1 and callable(get):
            for extra in b5_rows[1:6]:
                if not (ep := rel_path(cik, extra[2], extra[3])) or (old and old[1] == ep): continue
                if (eraw := _read(get, EDGAR + ep)) is not None and (eparsed := t09a.parse_offering_text(plain(eraw)[:ATM_HEAD_CHARS], "424B5")).get("toxic_terms"): out["tx"] = [extra[1], ep, list(eparsed["toxic_terms"])]; break
    return out
def tagged_atm_sales(facts: Any, recent: Any, cik: int, today: date) -> list[Any] | None:
    best: tuple[str, float, str] | None = None
    for concepts in ((facts or {}).get("facts") or {}).values():
        for name, body in (concepts or {}).items():
            if not _TAG.search(name): continue
            for r in ((body or {}).get("units") or {}).get("USD") or []:
                if r.get("form") == "10-Q" and isinstance(r.get("val"), (int, float)) and r["val"] > 0 and r.get("filed") and r.get("accn") and (age := _age(str(r["filed"]), today)) is not None and 0 <= age <= QUARTERLY_WINDOW_DAYS and (best is None or r["filed"] > best[0]): best = (r["filed"], float(r["val"]), str(r["accn"]))
    return None if best is None else [best[0], None, best[1], "tag", next((rel_path(cik, a, d) for _, _, a, d, _ in _rows(recent) if a == best[2]), None)]
def _excerpt(sentence: str, lo: int, hi: int) -> str:
    if len(sentence) <= 200: return sentence
    start = 0 if hi <= 200 else sentence.rfind(" ", 0, max(0, lo - 80)) + 1; end = start + 200 if hi - start <= 200 else hi; tail = sentence[start:end]
    if end < len(sentence) and (k := tail.rfind(" ")) >= hi - start: tail = tail[:k]
    return ("…" if start else "") + tail + ("…" if end < len(sentence) else "")
def atm_sales_sentence(raw: bytes | str) -> tuple[str, float | None] | None:
    import serenity_data_t09a as t09a
    for sentence in re.split(r"(?<=[.;])\s+(?=[A-Z])", plain(raw)):
        if len(sentence) <= 700 and t09a._ATM.search(sentence) and _SOLD.search(sentence):
            amount, (lo, hi) = (_usd(m[1] or m[3], m[2] or m[4]), m.span()) if (m := _PROCEEDS.search(sentence)) else (None, (0, 0))
            if amount is not None or _MONEY.search(sentence): return _excerpt(sentence, lo, hi), amount
    return None
def quarterly_atm_sales(recent: Any, cik: int, today: date, facts: Any, get: Any, prev: dict[str, Any] | None = None) -> list[Any] | None:
    if (row := _newest(recent, ("10-Q",), today, QUARTERLY_WINDOW_DAYS)) is None: return None
    if tagged := tagged_atm_sales(facts, recent, cik, today): return tagged
    if not (path := rel_path(cik, row[2], row[3])): return None
    old = ((prev or {}).get("atm") or {}).get("q") if (prev or {}).get("pv") == PARSER_VERSION else None; return old if old and old[4] == path else ([row[1], hit[0], hit[1], "text", path] if (raw := _read(get, EDGAR + path)) is not None and (hit := atm_sales_sentence(raw)) else None)
ORDER_ITEMS, NEWS_WINDOW_DAYS, NEWS_FILINGS_MAX, NEWS_PER_NAME, SENTENCE_MAX = ("1.01", "7.01", "8.01"), 60, 4, 2, 240; _ORDER = re.compile(r"\b(?:purchase\s+orders?|(?:new|follow[- ]on|repeat|production|volume)\s+orders?|orders?\s+(?:from|worth|valued|totall?ing)|order\s+backlog|backlog|supply\s+(?:agreements?|contracts?)|(?:was|were|been|being|has|have)\s+awarded|contract\s+awards?|awarded\s+(?:a\s+|an\s+)?(?:\w+\s+){0,3}?(?:contract|order|agreement))", re.I); _NOT_ORDER = re.compile(r"financ|credit|\bloans?\b|\bnotes?\b|indenture|debenture|convertible|revolv|underwrit|\boffering|prospectus|registration|\bATM\b|at[\s-]the[\s-]market|equity\s+distribution|sales\s+agreement|\bleas(?:e|es|ed|ing)\b|litigation|lawsuit|plaintiff|\bcourt\b|settlement|arbitration|securities\s+purchase|stock\s+purchase|share\s+purchase|asset\s+purchase|equity\s+purchase|purchase\s+price|repurchase|merger|acquisition|dividend|restricted\s+stock|equity\s+awards?|stock\s+units?|\bRSUs?\b|grants?\s+of|options?\s+to\s+purchase|outlook|guidance|terminat|non-binding|\bMOU\b|memorand|letter\s+of\s+intent", re.I); _CUSTOMER = re.compile(r"\b(?:from|with|by|for|to)\s+((?:[A-Z][\w&.'-]*\s+){0,3}(?:Inc\.?|Corp\.?|Corporation|Co\.|Company|LLC|Ltd\.?|Limited|plc|AG|GmbH|S\.A\.|N\.V\.|B\.V\.|Holdings|Technologies|Systems))\b"); _AMOUNT = re.compile(r"(?:US)?\$\s?(\d[\d,]*(?:\.\d+)?)\s*(million|billion)?", re.I)
def order_sentences(text: str, registrant: str = "") -> list[tuple[str, float | None, str | None]]:
    out = []
    for raw in re.split(r"(?<=[.;!?])\s+(?=[A-Z\"(])", plain(text)):
        if len(raw) > 700 or not _ORDER.search(raw) or _NOT_ORDER.search(raw) or raw.count("$") > 3 or len(re.findall(r"[A-Za-z]{3,}", raw)) < 8: continue
        amount = _usd(money[1], money[2]) if (money := _AMOUNT.search(raw)) else None; who = next((m[1].strip() for m in _CUSTOMER.finditer(raw) if registrant[:12].lower() not in m[1].lower() or not registrant), None)
        if amount is not None or who is not None: out.append((raw if len(raw) <= SENTENCE_MAX else raw[:SENTENCE_MAX].rsplit(" ", 1)[0] + "…", amount, who[:60] if who else None))
    return out
def _exhibit(index_json: bytes) -> str | None:
    try: names = [str(i.get("name", "")) for i in json.loads(index_json.decode("utf-8"))["directory"]["item"]]
    except (ValueError, KeyError, TypeError, UnicodeError): return None
    return next((n for n in sorted(names) if re.search(r"ex[-_.]?99", n, re.I) and re.fullmatch(r"[A-Za-z0-9_.-]{1,120}\.(?:htm|html|txt)", n)), None)
def order_news(recent: Any, cik: int, today: date, get: Any, registrant: str = "", prev: dict[str, Any] | None = None) -> tuple[list[list[Any]], list[str]]:
    same = (prev or {}).get("pv") == PARSER_VERSION; done, kept = (set((prev or {}).get("nx") or []) if same else set()), [r for r in ((prev or {}).get("on") or []) if same and isinstance(r, list) and len(r) == 5]; rows = sorted((r for r in _rows(recent) if r[0] in ("8-K", "8-K/A") and any(i.strip() in ORDER_ITEMS for i in r[4].split(",")) and (age := _age(r[1], today)) is not None and 0 <= age <= NEWS_WINDOW_DAYS), key=lambda r: r[1], reverse=True)[:NEWS_FILINGS_MAX]; found, retry = [], set()
    for _form, filed, accession, primary, _ in rows:
        acc = accession.replace("-", "")
        if acc in done or not (base := rel_path(cik, accession, primary)): continue
        docs, complete = [base], True; index = _read(get, f"{EDGAR}{cik}/{acc}/index.json")
        if index is None: complete = False
        elif ex := _exhibit(index): docs.append(f"{cik}/{acc}/{ex}")
        for path in docs:
            if (raw := _read(get, EDGAR + path)) is None: complete = False; continue
            found.extend([filed, sentence, amount, who, path] for sentence, amount, who in order_sentences(raw, registrant)[:NEWS_PER_NAME])
        if not complete: retry.add(acc)
    seen = sorted((done | {r[2].replace("-", "") for r in rows} - retry) & {a.replace("-", "") for _, _, a, _, _ in _rows(recent)}); fresh = [r for r in kept + found if (age := _age(str(r[0]), today)) is not None and 0 <= age <= NEWS_WINDOW_DAYS]; return sorted({(r[0], r[1]): r for r in fresh}.values(), key=lambda r: (r[0], r[4]), reverse=True)[:NEWS_PER_NAME], seen
def company_record(recent: Any, cik: int, today: date, get: Any, facts: Any = None, prev: dict[str, Any] | None = None, registrant: str = "") -> dict[str, Any]:
    news, seen = order_news(recent, cik, today, get, registrant, prev); rec = {k: v for k, v in (("on", news), ("nx", seen), ("ma", ma_filings(recent, cik, today)), ("k8", k8_events(recent, cik, today)), ("kl", killers_meta(recent, cik, today))) if v}; atm = shelf_and_prospectus(recent, cik, today, get, prev)
    if (atm.get("p", [0, 0, 0])[2] or atm.get("sh") or tagged_atm_sales(facts, recent, cik, today)) and (q := quarterly_atm_sales(recent, cik, today, facts, get, prev)): atm["q"] = q
    return {**rec, **({"atm": atm} if atm else {}), **({"pv": PARSER_VERSION} if rec or atm else {})}
CAPITAL_TAGS = {"buyback_usd": ("PaymentsForRepurchaseOfCommonStock", "USD", True), "buyback_shares": ("StockRepurchasedDuringPeriodShares", "shares", True), "auth_usd": ("StockRepurchaseProgramAuthorizedAmount1", "USD", False), "auth_remaining_usd": ("StockRepurchaseProgramRemainingAuthorizedRepurchaseAmount1", "USD", False), "sbc_usd": ("ShareBasedCompensation", "USD", True)}; _BB = re.compile(r"repurchase|buy[\s-]?back", re.I); _BB_AUTH = re.compile(r"(?:authoriz|approv)\w*\s[^.;$]{0,120}?(?:repurchase|buy[\s-]?back)[^.;$]{0,80}?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?|(?:repurchase|buy[\s-]?back)[^.;$]{0,60}?up\s+to\s+(?:an\s+aggregate\s+of\s+)?\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?", re.I); _BB_LEFT = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*(million|billion)?\s+(?:remained|remains|remaining|was\s+available|is\s+available|available\s+for\s+(?:future\s+)?repurchase)", re.I)
def _flow_ttm(rows: list[dict[str, Any]]) -> list[Any] | None:
    if not (facts := cp.latest_facts(rows, duration=True)): return None
    dur = lambda r: (date.fromisoformat(r["end"]) - date.fromisoformat(r["start"])).days; annual, last = sorted((r for r in facts if 350 <= dur(r) <= 380), key=lambda r: r["end"]), max(facts, key=lambda r: (r["end"], dur(r)))
    if 350 <= dur(last) <= 380: return [float(last["val"]), last["end"]]
    for a in reversed(annual):
        if abs((date.fromisoformat(last["start"]) - date.fromisoformat(a["end"])).days) <= 10 and (prior := next((r for r in facts if r["start"] == a["start"] and r is not a and abs(dur(r) - dur(last)) <= 10), None)): return [float(last["val"]) + float(a["val"]) - float(prior["val"]), last["end"]]
    return [float(annual[-1]["val"]), annual[-1]["end"]] if annual else None
def capital_facts(facts: Any) -> dict[str, list[Any]]: gaap = (((facts or {}).get("facts") or {}).get("us-gaap") or {}); return {key: got for key, (tag, unit, flow) in CAPITAL_TAGS.items() if (rows := [r for r in (((gaap.get(tag) or {}).get("units") or {}).get(unit) or []) if isinstance(r, dict)]) and (got := _flow_ttm(rows) if flow else ((lambda r: [float(r["val"]), r["end"]])(max(inst, key=lambda r: (r["end"], r["filed"]))) if (inst := cp.latest_facts(rows, duration=False)) else None))}
def buyback_authorization(raw: bytes | str) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {}
    for s in re.split(r"(?<=[.;])\s+(?=[A-Z])", plain(raw)):
        if len(s) > 700 or not _BB.search(s): continue
        for key, rx in (("auth_usd", _BB_AUTH), ("remaining_usd", _BB_LEFT)):
            if key not in out and (m := rx.search(s)): g = m.groups(); out[key] = [_usd(*(g[:2] if g[0] else g[2:])), s if len(s) <= SENTENCE_MAX else s[:SENTENCE_MAX].rsplit(" ", 1)[0] + "…"]
    return out
def buyback_filings(recent: Any, cik: int, today: date, get: Any, days: int = 400, max_docs: int = 4) -> dict[str, list[Any]]:
    found: dict[str, list[Any]] = {}
    for _form, filed, accession, primary, _items in sorted((r for r in _rows(recent) if r[0] in ("10-K", "10-Q", "8-K") and (age := _age(r[1], today)) is not None and 0 <= age <= days), key=lambda r: (r[1], r[2]), reverse=True)[:max_docs]:
        if (path := rel_path(cik, accession, primary)) and (raw := _read(get, EDGAR + path)) is not None:
            for key, (amount, sentence) in buyback_authorization(raw).items(): found.setdefault(key, [filed, amount, sentence, path])
    return found
