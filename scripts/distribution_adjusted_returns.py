"""Cash-held shareholder-entitlement returns, gated by independently reviewed inputs."""
from __future__ import annotations
import json, math, re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any
from urllib.parse import urlsplit
import core_primitives as cp

RESEARCH_BENCHMARK_SHARES, MOD_THERMAL_EX_DATE = 100000, date(2026, 10, 2)
MOD_SOURCE = "https://www.sec.gov/Archives/edgar/data/67347/000110465926112870/tm2626618d1_8k.htm"
MOD_TERMS_SOURCE = "https://www.sec.gov/Archives/edgar/data/67347/000110465926108614/tm2625565d1_ex99-1.htm"
THRM_FINAL_SOURCE = "https://www.sec.gov/Archives/edgar/data/903129/000119312526410776/d214921dex991.htm"
UNAVAILABLE_REASON_ZH = "尚缺可核對的一手歷史收盤價、完整配息與拆股紀錄及衍生報酬公開使用權；零股另須實際淨現金證明，跨配發權益日報酬暫不顯示。"
WINDOWS = {"ret_6m": (182, False), "ret_1y": (365, False), "cagr_2y": (730, True)}
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
RECEIPT_FIELDS = frozenset({"evidence_sha256", "approved_on", "rights_scope", "primary_documents"})
_PRIMARY_HOSTS = {"www.sec.gov", "www.nyse.com", "www.nasdaq.com", "api.nasdaq.com"}
_day = cp.parse_iso_day
_sha_hex = lambda v: isinstance(v, str) and bool(SHA256.fullmatch(v))
_ann = lambda num, days, ann: (1 + num) ** (365.25 / days) - 1 if ann else num
_excerpt_in = lambda ex, body: isinstance(ex, str) and bool(ex) and ex in body

def _decimal(value: Any, *, positive: bool = False) -> Decimal | None:
    if type(value) not in (int, float, str) or len(str(value)) > 64: return None
    try: n = Decimal(str(value))
    except InvalidOperation: return None
    if not n.is_finite() or n < 0 or (positive and n == 0): return None
    return n if n == 0 or -12 <= n.adjusted() <= 12 else None

def _digest(value: Any) -> str | None:
    try: return cp.sha256_hex(cp.canon_bytes(value, ensure_ascii=True, allow_nan=False))
    except (TypeError, ValueError, UnicodeError, RecursionError): return None

def _primary_url(value: Any) -> bool:
    if not isinstance(value, str) or len(value) > 400 or any(ord(c) < 33 for c in value): return False
    try: p = urlsplit(value)
    except ValueError: return False
    return p.scheme == "https" and p.hostname in _PRIMARY_HOSTS and p.port is None and not p.username and not p.password and not p.fragment and bool(p.path)

def entitlement_ex_date(action: dict[str, Any]) -> date | None:
    """Known primary terms, not an ex-date asserted by a caller's pricing file."""
    ok = (action.get("kind") == "DISTRIBUTION" and action.get("status") == "CLOSED" and action.get("target_symbol") == "MOD"
          and action.get("related_symbol") == "THRM" and action.get("distribution_date") == "2026-10-01" and action.get("source_date") == "2026-10-01"
          and action.get("source_url") == MOD_SOURCE and _decimal(action.get("shares_per_share")) == Decimal("0.44619"))
    return MOD_THERMAL_EX_DATE if ok else None

def _crosses(start: date | None, end: date, action: dict[str, Any]) -> bool:
    ex, event = entitlement_ex_date(action), _day(action.get("distribution_date"))
    if ex is not None: return (start is None or start < ex) and ex <= end
    return event is None or (event <= end and (start is None or start <= event))

def suppress_unproven_distribution_returns(market: dict[str, Any], distributions: list[dict[str, Any]]) -> dict[str, Any]:
    """Canonical fail-closed guard, independent of ranking/publisher imports."""
    if not distributions: return dict(market)
    if (asof := _day(market.get("asof"))) is None: raise ValueError("DISTRIBUTION_MARKET_ASOF")
    res = dict(market)
    for k in ("distribution_adjustment", "distribution_evidence", "distribution_adjusted_candidates", "distribution_unavailable_reason_zh"): res.pop(k, None)
    reasons = dict(res.get("return_reasons") or {})
    for act in distributions:
        for k, (days, _) in WINDOWS.items():
            if _crosses(asof - timedelta(days=days), asof, act):
                res[k], reasons[k] = None, "DISTRIBUTION_IN_WINDOW"
                if k == "cagr_2y" and res.get("long_term_basis") == "TWO_YEAR": res["long_term_basis"] = "UNAVAILABLE"
        if (res.get("cagr_listed") is not None or "cagr_listed" in reasons) and _crosses(_day(res.get("cagr_listed_start")), asof, act):
            res.update({"cagr_listed": None, "cagr_listed_start": None, "cagr_listed_span_days": None, "long_term_basis": "UNAVAILABLE"})
            reasons["cagr_listed"] = "DISTRIBUTION_IN_WINDOW"
    if reasons: res["return_reasons"] = reasons
    if any(v == "DISTRIBUTION_IN_WINDOW" for v in reasons.values()): res["distribution_unavailable_reason_zh"] = UNAVAILABLE_REASON_ZH
    return res

def validate_entitlement_receipts(value: Any) -> None:
    """Validate optional installed-registry authority, never evidence-file flags."""
    if type(value) is not list or len(value) > 30: raise ValueError("ENTITLEMENT_RECEIPTS")
    seen: set[str] = set()
    for rec in value:
        if type(rec) is not dict or set(rec) != RECEIPT_FIELDS or not _sha_hex(rec.get("evidence_sha256")) or rec["evidence_sha256"] in seen or _day(rec.get("approved_on")) is None or rec.get("rights_scope") != "PUBLIC_DERIVED_RETURN":
            raise ValueError("ENTITLEMENT_RECEIPT")
        seen.add(rec["evidence_sha256"]); docs = rec.get("primary_documents")
        if type(docs) is not list or not 4 <= len(docs) <= 20: raise ValueError("ENTITLEMENT_RECEIPT_DOCUMENTS")
        urls: set[str] = set()
        for d in docs:
            if type(d) is not dict or set(d) != {"source_url", "sha256"} or not _primary_url(d.get("source_url")) or not _sha_hex(d.get("sha256")) or d["source_url"] in urls:
                raise ValueError("ENTITLEMENT_RECEIPT_DOCUMENT")
            urls.add(d["source_url"])

def _validated_documents(action: dict[str, Any], evidence: dict[str, Any], end: date, *, require_receipt: bool) -> dict[str, dict[str, Any]] | None:
    receipts = action.get("entitlement_receipts", [])
    try: validate_entitlement_receipts(receipts)
    except ValueError: return None
    if (digest := _digest(evidence)) is None: return None
    approved = next((r for r in receipts if r["evidence_sha256"] == digest and _day(r["approved_on"]) <= end), None)
    if (require_receipt and approved is None) or type(raw := evidence.get("primary_documents")) is not list or not 4 <= len(raw) <= 20: return None
    if approved is not None and len(raw) != len(approved["primary_documents"]): return None
    pins = {d["source_url"]: d["sha256"] for d in approved["primary_documents"]} if approved else None
    docs: dict[str, dict[str, Any]] = {}; urls: set[str] = set()
    for d in raw:
        sd = _day(d.get("source_date")) if type(d) is dict else None
        if (type(d) is not dict or set(d) != {"id", "role", "source_url", "source_date", "body", "sha256"}
                or not isinstance(d.get("id"), str) or not 1 <= len(d["id"]) <= 40 or d["id"] in docs
                or not _primary_url(d.get("source_url")) or d["source_url"] in urls
                or not isinstance(d.get("role"), str) or d["role"] not in {"PRICE", "TERMS", "RIGHTS", "ACTION_LEDGER", "CASH_IN_LIEU"}
                or not isinstance(d.get("body"), str) or not 1 <= len(d["body"]) <= 256 * 1024
                or sd is None or sd > end or (approved is not None and sd > _day(approved["approved_on"]))): return None
        actual = cp.sha256_hex(d["body"])
        if d.get("sha256") != actual or (pins is not None and pins.pop(d["source_url"], None) != actual): return None
        docs[d["id"]] = d; urls.add(d["source_url"])
    if pins or not {"PRICE", "TERMS", "RIGHTS", "ACTION_LEDGER"} <= {d["role"] for d in docs.values()}: return None
    return docs if {MOD_SOURCE, MOD_TERMS_SOURCE, THRM_FINAL_SOURCE} <= {d["source_url"] for d in docs.values() if d["role"] == "TERMS"} else None

def _observation(raw: Any, *, symbol: str, day: date, documents: dict[str, dict[str, Any]]) -> Decimal | None:
    if type(raw) is not dict or set(raw) != {"symbol", "security_id", "day", "currency", "price_basis", "split_basis", "close", "document_id", "source_excerpt"}: return None
    doc = documents.get(raw.get("document_id")) if isinstance(raw.get("document_id"), str) else None
    ident, hosts = {"MOD": "CIK:0000067347", "THRM": "CIK:0000903129"}, {"MOD": {"www.nyse.com"}, "THRM": {"www.nasdaq.com", "api.nasdaq.com"}}
    if (doc is None or doc["role"] != "PRICE" or raw.get("symbol") != symbol or raw.get("security_id") != ident.get(symbol)
            or raw.get("day") != day.isoformat() or raw.get("currency") != "USD" or raw.get("price_basis") != "UNADJUSTED_OFFICIAL"
            or raw.get("split_basis") != "AS_TRADED" or urlsplit(doc["source_url"]).hostname not in hosts.get(symbol, set())
            or _day(doc["source_date"]) < day or not _excerpt_in(raw.get("source_excerpt"), doc["body"])): return None
    return _decimal(raw.get("close"), positive=True)

def calculate_entitled_return(action: dict[str, Any], evidence: dict[str, Any], *, start_day: date, end_day: date) -> dict[str, Any] | None:
    """Calculate a research scenario; a result alone NEVER authorizes publication."""
    if type(action) is not dict or type(evidence) is not dict or type(start_day) is not date or type(end_day) is not date or start_day >= end_day or (ex := entitlement_ex_date(action)) is None:
        return None
    req = {"schema": "distribution-entitlement-input-v2", "target_symbol": "MOD", "related_symbol": "THRM", "start_day": start_day.isoformat(), "end_day": end_day.isoformat(),
           "currency": "USD", "method": "CASH_HELD_NO_REINVESTMENT", "ex_date": ex.isoformat(), "record_date": "2026-09-28", "due_bill_start": "2026-09-28", "due_bill_end": "2026-10-01",
           "ledger_start": start_day.isoformat(), "ledger_end": end_day.isoformat()}
    if not (start_day < ex <= end_day and all(evidence.get(k) == v for k, v in req.items())): return None
    if (docs := _validated_documents(action, evidence, end_day, require_receipt=False)) is None: return None
    ledger = docs.get(evidence.get("ledger_document_id")) if isinstance(evidence.get("ledger_document_id"), str) else None
    prices, shares, events, cil = evidence.get("prices"), evidence.get("benchmark_target_shares"), evidence.get("cash_and_split_events"), evidence.get("cash_in_lieu")
    if ledger is None or ledger["role"] != "ACTION_LEDGER" or type(prices) is not dict or set(prices) != {"start_target", "end_target", "end_related"}: return None
    sp, et, er = _observation(prices["start_target"], symbol="MOD", day=start_day, documents=docs), _observation(prices["end_target"], symbol="MOD", day=end_day, documents=docs), _observation(prices["end_related"], symbol="THRM", day=end_day, documents=docs)
    if any(x is None for x in (sp, et, er)) or type(shares) is not int or not 1 <= shares <= 1000000 or type(events) is not list or len(events) > 300: return None
    ordered, seen = [], set()
    for ev in events:
        if type(ev) is not dict or set(ev) != {"symbol", "kind", "ex_date", "value", "source_excerpt"}: return None
        day, kind, sym, val = _day(ev.get("ex_date")), ev.get("kind"), ev.get("symbol"), _decimal(ev.get("value"), positive=ev.get("kind") == "SPLIT")
        if (day is None or not start_day < day <= end_day or not isinstance(sym, str) or sym not in {"MOD", "THRM"} or not isinstance(kind, str) or kind not in {"SPLIT", "DIVIDEND"}
                or val is None or not _excerpt_in(ev.get("source_excerpt"), ledger["body"]) or (sym, kind, day) in seen
                or (sym == "THRM" and (day <= ex or (kind == "DIVIDEND" and day == date(2026, 10, 7)))) or (sym == "MOD" and kind == "SPLIT" and day == ex)): return None
        seen.add((sym, kind, day)); ordered.append((day, 0 if kind == "SPLIT" else 2, sym, kind, val))
    ordered.append((ex, 1, "MOD", "DISTRIBUTION", Decimal("0.44619")))
    if type(cil) is not dict or set(cil) != {"amount", "currency", "paid_on", "document_id", "source_excerpt"} or (cash_total := _decimal(cil.get("amount"))) is None or cil.get("currency") != "USD": return None
    with localcontext() as ctx:
        ctx.prec = 40; q, cash, delivered, whole = {"MOD": Decimal(shares), "THRM": Decimal(0)}, Decimal(0), Decimal(0), 0
        for _, _, sym, kind, val in sorted(ordered):
            if kind == "SPLIT":
                q[sym] *= val
                if q[sym] != q[sym].to_integral_value(): return None
            elif kind == "DIVIDEND": cash += q[sym] * val
            else: delivered = q["MOD"] * val; whole = int(delivered); q["THRM"] = Decimal(whole)
        if delivered - whole:
            paid, doc = _day(cil.get("paid_on")), docs.get(cil.get("document_id")) if isinstance(cil.get("document_id"), str) else None
            if paid is None or not ex <= paid <= end_day or doc is None or doc["role"] != "CASH_IN_LIEU" or not _excerpt_in(cil.get("source_excerpt"), doc["body"]): return None
        elif cash_total != 0 or any(cil.get(k) is not None for k in ("paid_on", "document_id", "source_excerpt")): return None
        number = float((q["MOD"] * et + q["THRM"] * er + cash + cash_total) / (Decimal(shares) * sp) - 1)
    if not math.isfinite(number): return None
    return {"status": "CALCULATED_RESEARCH_ONLY", "return": number, "start_day": start_day.isoformat(), "end_day": end_day.isoformat(),
            "benchmark_shares": shares, "distributed_whole_shares": whole, "cash_in_lieu_total": float(cash_total), "currency": "USD",
            "price_basis": "UNADJUSTED_OFFICIAL", "method": "CASH_HELD_NO_REINVESTMENT", "evidence_sha256": _digest(evidence)}

def restore_crossing_returns(market: dict[str, Any], action: dict[str, Any], evidences: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Research projection still guards numeric windows; it never bypasses approval."""
    res, asof, cands = suppress_unproven_distribution_returns(market, [action]), _day(market.get("asof")), {}
    for name, (days, ann) in WINDOWS.items():
        ev = evidences.get(name) if isinstance(evidences, dict) else None
        if asof and isinstance(ev, dict) and (calc := calculate_entitled_return(action, ev, start_day=asof - timedelta(days=days), end_day=asof)) is not None:
            cands[name] = _ann(calc["return"], days, ann)
    res["distribution_adjusted_candidates"] = cands
    return res

def apply_qualified_market(market: dict[str, Any], distributions: list[dict[str, Any]], reviewed: dict[str, Any] | None) -> dict[str, Any]:
    """Atomic restoration of every crossing window using controlled registry pins."""
    guarded, asof = suppress_unproven_distribution_returns(market, distributions), _day(market.get("asof"))
    if not asof or type(reviewed) is not dict or len(distributions) != 1: return guarded
    act, rev_at = distributions[0], _day(reviewed.get("reviewed_at"))
    if not (reviewed.get("schema") == "distribution-entitlement-reviewed-v2" and reviewed.get("target_symbol") == act.get("target_symbol")
            and reviewed.get("related_symbol") == act.get("related_symbol") and reviewed.get("asof") == asof.isoformat()
            and rev_at is not None and rev_at <= asof and type(reviewed.get("windows")) is dict): return guarded
    values: dict[str, float] = {}
    for name, (days, ann) in WINDOWS.items():
        if not _crosses(start := asof - timedelta(days=days), asof, act): continue
        ev = reviewed["windows"].get(name)
        if type(ev) is not dict or _validated_documents(act, ev, asof, require_receipt=True) is None: return guarded
        if (calc := calculate_entitled_return(act, ev, start_day=start, end_day=asof)) is None or not math.isfinite(num := _ann(calc["return"], days, ann)): return guarded
        values[name] = round(num, 10)
    if not values: return guarded
    res, reasons = dict(guarded), dict(guarded.get("return_reasons") or {})
    for name, val in values.items(): res[name] = val; reasons.pop(name, None)
    if reasons: res["return_reasons"] = reasons
    else: res.pop("return_reasons", None); res.pop("distribution_unavailable_reason_zh", None)
    if "cagr_2y" in values: res["long_term_basis"] = "TWO_YEAR"
    rev_sha = _digest(reviewed)
    res["distribution_evidence"] = {"schema": "distribution-entitlement-receipt-v2", "input_sha256": rev_sha}
    res["distribution_adjustment"] = {"status": "REVIEWED_PRIMARY_INPUTS", "source_url": act["source_url"], "distribution_date": act["distribution_date"],
                                    "related_symbol": act["related_symbol"], "shares_per_share": act["shares_per_share"], "evidence_sha256": rev_sha,
                                    "values": values, "method": "SHAREHOLDER_ENTITLEMENT_TOTAL_RETURN"}
    return res

def load_evidence_document(source: Any) -> dict[str, dict[str, Any]]:
    """Bounded untrusted input catalog; loading never confers review authority."""
    if source is None or not source.exists(): return {}
    raw = source.read_bytes()
    if type(raw) is not bytes or not 1 <= len(raw) <= 2 * 1024 * 1024: raise ValueError("ENTITLEMENT_EVIDENCE_SIZE")
    def pairs(items):
        out = {}
        for k, v in items:
            if k in out: raise ValueError("ENTITLEMENT_EVIDENCE_DUPLICATE_KEY")
            out[k] = v
        return out
    try: doc = json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("NONFINITE_JSON")))
    except (ValueError, UnicodeDecodeError) as exc: raise ValueError("ENTITLEMENT_EVIDENCE_JSON") from exc
    rows = doc.get("rows") if type(doc) is dict and doc.get("schema") == "distribution-evidence-catalog-v1" else None
    if type(rows) is not list or len(rows) > 30: raise ValueError("ENTITLEMENT_EVIDENCE_CATALOG")
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        sym = row.get("target_symbol") if type(row) is dict else None
        if not isinstance(sym, str) or not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,14}", sym) or sym in out: raise ValueError("ENTITLEMENT_EVIDENCE_ROW")
        out[sym] = row
    return out
