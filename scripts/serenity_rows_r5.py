#!/usr/bin/env python3
"""v3.5.1-r T2 B1/B2: point-in-time rows of the r5 validation, one row per (CIK, quarter) as of the filing date + 1 business day.

Inputs are local only: the compact PIT store (scripts/pit_store.py, first-filed values), the PIT universe members + price state written by the universe_prices job
(`members`, `names`, `terms`), the daily bars it cached, optional SIC and filing-event maps. Nothing is fetched. A row at day D reads companyfacts rows filed on or before D
(serenity_rules_r4.pit_facts) and bars up to D only; the forward outcomes (revenue, 6M / 12M total return) and the terminal class are stored RAW beside it and are
read by serenity_backtest_r5, never by a feature (lookahead trap tests in tests/test_v351_serenity_r5.py).

Row = {cik, asof, q (calendar quarter end), qe (fiscal quarter end of the owning report), ff (form of the owning filing), tk (price line), bt, elig, lk (eligibility from the last liquid bar of an already ended series, failures only), pe (eligibility from the PIT proxy: no price at the as-of day), ep (the path that admitted the row: price | last_bar | proxy | None), px, dv60, f (features), rev, r6, r12 (raw forward outcomes, None until the horizon is covered), tc (FAIL | EXCL), td (terminal day)}.
Terminal class: BANKRUPTCY / DELISTED = FAIL (-100 % in the primary treatment), MERGER / DEREGISTERED / SPAC_SHELL = EXCL (excluded); UNK = a terminal candidate with no class (series, listing or filing stream ended, no SEC reason known): no outcome value, but counted by the survivor gate; LIVE_OTC and a live name = none.

shortcut: SIC 3674 only marks a semiconductor name (R08), upgrade with a SOXX holdings list; the quarter bucket mixes as-of days of one quarter, upgrade with a per-day benchmark.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import bottleneck_top20_v3 as top20  # noqa: E402
import serenity_rules_r4 as r4  # noqa: E402
import universe_pit as pit  # noqa: E402
import universe_prices as up  # noqa: E402
from serenity_build_rows_r4 import ttm  # noqa: E402

ROOT = SCRIPT_DIR.parent
CONFIG = ROOT / "config" / "serenity-rules-r5-v1.json"
GAP_DAYS = 10            # a bar this far before the wanted day still stands for it (weekends, holidays, one missed day)
FEATURE_KEYS = ("revenue_yoy", "revenue_acceleration", "gross_margin_change", "rpo_yoy", "shares_yoy", "offerings_12m", "late_notices_12m", "capture_score")
PRICE_KEYS = ("rel_qqq_6m", "cagr_2y", "rel_soxx_6m", "max_drawdown_12m")


def load_config(path: Path = CONFIG) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def config_sha256(path: Path = CONFIG) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def quarter_end(d: date) -> date:
    m = (d.month - 1) // 3 * 3 + 3
    return date(d.year, m, 1).replace(day=(31, 30, 30, 31)[m // 3 - 1])


class Series:
    """Daily bars [yyyymmdd, close, adj_close, volume] with lookups by day (bisect)."""

    def __init__(self, bars: list[list[Any]]):
        self.bars = bars
        self.days = [b[0] for b in bars]

    def idx(self, day: date, gap: int = GAP_DAYS) -> int | None:
        """Index of the last bar on or before `day`, only if it is at most `gap` days older."""
        i = bisect.bisect_right(self.days, up.day_int(day)) - 1
        return i if i >= 0 and (day - up.int_day(self.days[i])).days <= gap else None

    def ret(self, day: date, days: int) -> float | None:
        """Adjusted total return from day - days to day (bars up to `day` only)."""
        a, b = self.idx(day - timedelta(days=days)), self.idx(day)
        return None if a is None or b is None or self.bars[a][2] <= 0 else self.bars[b][2] / self.bars[a][2] - 1

    def forward(self, day: date, days: int) -> float | None:
        """Adjusted total return from `day` to day + days; None unless the series reaches the end of the horizon (outcome only, never a feature)."""
        end = day + timedelta(days=days)
        if up.day_int(end) > self.days[-1]:
            return None   # the horizon ends after the last bar: a shorter return must not stand for it (R25 P3-05)
        a, b = self.idx(day), self.idx(end)
        return None if a is None or b is None or self.bars[a][2] <= 0 else self.bars[b][2] / self.bars[a][2] - 1

    def max_drawdown(self, day: date, days: int = 365) -> float | None:
        a, b = self.idx(day - timedelta(days=days)), self.idx(day)
        if a is None or b is None:
            return None
        peak, worst = 0.0, 0.0
        for bar in self.bars[a:b + 1]:
            peak = max(peak, bar[2])
            worst = min(worst, bar[2] / peak - 1)
        return worst


def price_features(series: Series | None, qqq: Series | None, soxx: Series | None, semi: bool, day: date) -> dict[str, float | None]:
    out: dict[str, float | None] = dict.fromkeys(PRICE_KEYS)
    if series is None or series.idx(day) is None:
        return out
    r6, q6 = series.ret(day, 182), qqq.ret(day, 182) if qqq else None
    out["rel_qqq_6m"] = None if r6 is None or q6 is None else r6 - q6
    out["cagr_2y"] = series.ret(day, 730)
    s6 = soxx.ret(day, 182) if soxx else None
    out["rel_soxx_6m"] = None if not semi or r6 is None or s6 is None else r6 - s6   # a non-semiconductor name has no R08 input: NEUTRAL, not a failure
    out["max_drawdown_12m"] = series.max_drawdown(day)
    return out


def event_counts(events: dict[str, dict[str, list[str]]] | None, cik: int, day: date) -> tuple[int | None, int | None]:
    """(offering filings, NT late notices) in the 365 days up to `day` from the events map {cik: {"offerings": [iso], "late": [iso]}}; (None, None) without an events map."""
    if events is None:
        return None, None
    entry = events.get(str(cik)) or {}
    floor, end = (day - timedelta(days=365)).isoformat(), day.isoformat()
    return (sum(floor <= x <= end for x in entry.get("offerings", [])), sum(floor <= x <= end for x in entry.get("late", [])))


SILENT_FILER_DAYS = 550   # no periodic filing for this long = the filer stopped filing (serenity_data_t09a.MAX_SILENCE_DAYS)


def terminal_of(member: dict[str, Any], names: dict[str, dict[str, Any]], terms: dict[str, dict[str, Any]], last_filing: str | None = None, today: date | None = None) -> tuple[str | None, str | None]:
    """(class, day) of the member's terminal event. FAIL / EXCL = classified (failure or delisting / merger and the like) with the day the listing or price series ended. UNK = a terminal
    CANDIDATE with no usable class: the price series ended, the exchange listing ended (xd) or the filer went silent for SILENT_FILER_DAYS, and no SEC reason is known (pending lookup,
    NO_TERMINAL_FORM). UNK rows never get a value but count in the survivor gate (R26 P2-A). (None, None) for a live name or a still-trading OTC member."""
    state = [names[t] for t in member["lines"] if t in names]
    entry = (terms.get(f"{member['cik']:010d}") or {}) if member.get("bt") else next((s for s in state if s.get("term") not in (None, "NO_TERMINAL_FORM")), {})
    reason = entry.get("term")
    last = next((s.get("last") for s in state if s.get("last")), None)
    if reason in up.TERMINAL_TREATMENT:
        klass = "FAIL" if up.TERMINAL_TREATMENT[reason] == "MINUS_100" else "EXCL"
        # never None (R29 P3-G): a failure with no day would escape the horizon test and the survivor gate. A failure: the bankruptcy 8-K day, else the end of its listing, else the last bar,
        # else its last filing; a merger / other: the delisting day, else the last bar, else the end of the listing, else its last filing.
        if klass == "FAIL":
            return klass, (entry.get("x103d") or listing_end(member, terms) or entry.get("xd") or last or last_filing)
        return klass, (entry.get("xd") or last or listing_end(member, terms) or last_filing)
    if reason == up.LIVE_OTC:
        return None, None
    if member.get("bt"):
        return "UNK", listing_end(member, terms)
    if state and not any(up.is_live(s) for s in state if s.get("s") == "OK") and last:
        return "UNK", max(s["last"] for s in state if s.get("last"))
    if last_filing and today and (today - date.fromisoformat(last_filing)).days > SILENT_FILER_DAYS:
        return "UNK", (date.fromisoformat(last_filing) + timedelta(days=SILENT_FILER_DAYS)).isoformat()
    return None, None


def unplaced_ending(member: dict[str, Any], names: dict[str, dict[str, Any]]) -> bool:
    """A current member whose every line is known to the provider as having no data at all (an ended name that cannot be dated): a terminal candidate that no row can carry."""
    state = [names[t] for t in member["lines"] if t in names]
    return bool(state) and all(s.get("s") == "NO_YAHOO_DATA" for s in state) and not member.get("bt")


PROXY_FORMS = frozenset(("10-K", "10-K405", "10-KT", "20-F", "40-F"))


def listing_evidence(member: dict[str, Any], terms: dict[str, dict[str, Any]]) -> str | None:
    """Evidence that the member had an exchange listing, from files already in hand (companyfacts carries no exchange tag): TICKER_FILE = a current member, i.e. a non-OTC exchange line in the SEC
    ticker file; FORM_25 = its own filing history holds a Form 25 / 25-NSE / 15-12B (removal from an exchange listing: xd); ITEM_3_01 = an 8-K item 3.01 (delisting notice). None = no evidence."""
    if not member.get("bt"):
        return "TICKER_FILE"
    entry = terms.get(f"{member['cik']:010d}") or {}
    if entry.get("xd"):
        return "FORM_25"
    return "ITEM_3_01" if entry.get("x301d") else ("FORM_25" if member.get("xd") else None)


def listing_end(member: dict[str, Any], terms: dict[str, dict[str, Any]]) -> str | None:
    """The day a backtest member's membership ends: its Form 25 day, else the first 8-K item 3.01 (the delisting notice): a member with only a 3.01 reaches the evidence check instead of being dropped."""
    entry = terms.get(f"{member['cik']:010d}") or {}
    return member.get("xd") or entry.get("xd") or entry.get("x301d")


def stop_day(member: dict[str, Any], names: dict[str, dict[str, Any]], terms: dict[str, dict[str, Any]]) -> str | None:
    """The first day the member stops being proxy-eligible: its earliest 8-K item 3.01 (delisting / listing-rule notice) or item 1.03 (bankruptcy), as stored by the terminal lookup (terms for a
    backtest member, the price line state for a current one). A priced name fails the price floors by then; the proxy must not carry it past the same point. A going-concern warning has no 8-K item
    of its own and is not seen here."""
    entries = [terms.get(f"{member['cik']:010d}") or {}] if member.get("bt") else [names[t] for t in member["lines"] if t in names]
    days = [e[k] for e in entries for k in ("x301d", "x103d") if e.get(k)]
    return min(days) if days else None


def proxy_eligible(compact: dict[str, Any], day: date, min_float: float, evidence: str | None, stop: str | None = None, max_float_age_days: int = 456) -> bool:
    """PIT eligibility proxy for a member with NO price at the as-of day (a delisted name Yahoo has no history of; a survivor the provider lacks): exchange-listing `evidence` (listing_evidence) AND
    dei:EntityPublicFloat >= `min_float` USD on the latest annual cover (10-K / 20-F / 40-F or an amendment) filed on or before `day`, whose period end is within `max_float_age_days` (15 months) of
    `day`, and `day` before `stop` (stop_day). One rule for failures and survivors alike, aligned with the price path (a name below the floors or in distress is not admitted)."""
    if stop and day.isoformat() >= stop:
        return False
    best = None
    for rows in ((((compact or {}).get("dei") or {}).get("EntityPublicFloat") or {}).get("units") or {}).values():
        for r in rows:
            if r.get("val") is not None and r.get("filed", "9999") <= day.isoformat() and pit.base_form(str(r.get("form") or "")) in PROXY_FORMS and (best is None or (r["filed"], r["end"]) > (best["filed"], best["end"])):
                best = r
    return (bool(evidence) and best is not None and isinstance(best["val"], (int, float)) and best["val"] >= min_float
            and best.get("end", "") >= (day - timedelta(days=max_float_age_days)).isoformat())


def rev_due(row: dict[str, Any], cfg: dict[str, Any]) -> str:
    """The day the report four quarters on is due: the fiscal quarter end of the row + 365 days + the filing deadline of the form of the row's own report (10-Q 45, 10-K 90, 20-F / 40-F 120 days:
    the same fiscal slot a year on files the same form). Without `qe` the as-of day stands in (a filing comes about 40 days after its quarter end)."""
    base = date.fromisoformat(row["qe"]) if row.get("qe") else date.fromisoformat(row["asof"]) - timedelta(days=40)
    return (base + timedelta(days=365 + cfg["protocol"]["revenue_filing_deadlines"].get(row.get("ff") or "10-Q", 45))).isoformat()


def revenue_outcome(series: dict[str, Any], quarter: str) -> float | None:
    """Forward four-quarter revenue growth (TTM ending four quarters after `quarter` over TTM at `quarter`), first-filed values; None until the forward TTM exists."""
    now_t = ttm({e: v for e, v in series.items() if e <= quarter}, quarter)
    q = date.fromisoformat(quarter)
    # the forward TTM must end four quarters on: the newest TTM ending within q + 384 days, accepted only from q + 344 days. (q + 364 as the limit, as in r4, picked the TTM three quarters on
    # for every calendar-quarter filer, because the quarter ends 365 days later; ttm's own 140-day tolerance also let a short series pass: R25 P3-04)
    fwd_t = ttm(series, (q + timedelta(days=384)).isoformat())
    if not (now_t and fwd_t and now_t[0] > 0 and q + timedelta(days=344) <= date.fromisoformat(fwd_t[1]) <= q + timedelta(days=384)):
        return None
    return round(fwd_t[0] / now_t[0] - 1, 6)


def _r(v: float | None) -> float | None:
    return None if v is None else round(v, 6)


def member_rows(member: dict[str, Any], rec: dict[str, Any], ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Every PIT row of one member. ctx: cfg, today, get_series(ticker), names, terms, sic, events, counts (a Counter the caller reads)."""
    cik, counts = member["cik"], ctx["counts"]
    facts = {"cik": cik, "facts": rec.get("facts") or {}}
    try:
        _, series = top20._quarter_series(facts, top20.REVENUE_TAGS)
    except Exception:  # noqa: BLE001 - an unreadable facts tree has no revenue basis
        series = {}
    if not series:
        counts["no_revenue_basis"] += 1
        return []
    end = listing_end(member, ctx["terms"]) if member.get("bt") else None
    if member.get("bt") and not end:
        counts["bt_without_listing_evidence"] += 1   # pending or never exchange-listed: not a member the live strategy could have held
        return []
    semi = (ctx["sic"].get(cik) or "") in ctx["cfg"]["semiconductor_sic"]
    tc, td = terminal_of(member, ctx["names"], ctx["terms"], max((f for f, _ in rec.get("i", [])), default=None), ctx["today"])
    if tc is None and unplaced_ending(member, ctx["names"]):
        counts["terminal_candidates_unplaced"] += 1   # in the denominator of the survivor gate for every horizon
    floor = (date.fromisoformat(min(w["fit"][0] for w in ctx["cfg"]["protocol"]["windows"].values())) - timedelta(days=100)).isoformat()   # the earliest fit window needs the filing of its first quarter
    lines = [(t, s) for t in member["lines"] if (s := ctx["get_series"](t)) is not None]
    form_on: dict[str, str] = {}
    for f, form in rec.get("i", []):   # the form that owns a filing day (annual beats quarterly), for the filing deadline of the report four quarters on
        form_on[f] = form if form in ("10-K", "10-K405", "10-KT", "20-F", "40-F") or f not in form_on else form_on[f]
    rows, seen = [], set()
    for filed in sorted({f for f, _ in rec.get("i", []) if f >= floor}):
        day = pit.usable_day(date.fromisoformat(filed))
        if day > ctx["today"] or (member.get("bt") and day.isoformat() > end) or (tc and td and day.isoformat() > td):
            continue   # not yet usable, or the name had already left the exchange / ended
        offerings, late = event_counts(ctx["events"], cik, day)
        feats = r4.features(facts, cik, day.isoformat(), offerings_12m=offerings, late_notices_12m=late)
        if feats is None or feats["quarter_end"] in seen:   # the first filing that makes a quarter visible owns its row
            continue
        seen.add(feats["quarter_end"])
        best = min(((-(liq["dv60"]), t, s, liq) for t, s in lines if (liq := up.liquidity(s.bars, day)) and s.idx(day) is not None), default=None, key=lambda x: x[:2])
        t, s, liq = (best[1], best[2], best[3]) if best else (None, None, None)
        last_known = proxy = False
        if best is None and tc == "FAIL":   # the series stopped before the as-of day (a halt) and the failure follows: eligibility is the last liquid state of the line (R25 P2-03)
            ended = [(-(lq["dv60"]), tk, sr, lq) for tk, sr in lines if sr.days and (lq := up.liquidity(sr.bars, up.int_day(sr.days[-1]))) and up.int_day(sr.days[-1]) < day]
            if ended:
                t, s, liq = (lambda b: (b[1], b[2], b[3]))(min(ended, key=lambda x: x[:2]))
                last_known = True
        if best is None and not last_known:   # no price at the as-of day at all: the PIT eligibility proxy (cover data filed by then), used for nothing else (R27, master decision)
            proxy = proxy_eligible(rec.get("facts") or {}, day, ctx["cfg"]["protocol"]["eligibility_proxy"]["min_public_float_usd"], listing_evidence(member, ctx["terms"]),
                                  stop_day(member, ctx["names"], ctx["terms"]), ctx["cfg"]["protocol"]["eligibility_proxy"]["max_float_age_days"])
        f = {k: _r(feats.get(k)) for k in FEATURE_KEYS} | {k: _r(v) for k, v in price_features(s, ctx["get_series"]("QQQ"), ctx["get_series"]("SOXX"), semi, day).items()}
        row = {"cik": cik, "asof": day.isoformat(), "q": quarter_end(day).isoformat(), "tk": t, "bt": bool(member.get("bt")), "elig": bool(liq and liq["price_ok"] and liq["dv_ok"]) or proxy, "lk": last_known, "pe": proxy, "ep": "proxy" if proxy else ("last_bar" if last_known and (liq and liq["price_ok"] and liq["dv_ok"]) else ("price" if liq and liq["price_ok"] and liq["dv_ok"] else None)), "qe": feats["quarter_end"], "ff": form_on.get(filed, "10-Q"),
               "px": liq and liq["px"], "dv60": liq and liq["dv60"], "semi": semi, "f": f, "rev": revenue_outcome(series, feats["quarter_end"]),
               "r6": _r(s.forward(day, 182)) if s else None, "r12": _r(s.forward(day, 365)) if s else None, "tc": tc, "td": td}
        if row["rev"] is None and row["r6"] is None and row["r12"] is None and not tc:
            counts["rows_without_outcome"] += 1   # the newest filings: kept out of the file, counted
            counts["rev_due_without_forward_report"] += rev_due(row, ctx["cfg"]) <= ctx["today"].isoformat()   # the forward report is due and not on file (a late or silent filer)
            continue
        rows.append(row)
    counts["members_with_rows"] += bool(rows)
    return rows


def build_rows(members: Iterable[dict[str, Any]], read_record: Callable[[int], dict[str, Any] | None], ctx: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """All rows of all members, sorted by (asof, cik): deterministic, independent of the member order. Counts: members, no_record, ... (see member_rows)."""
    ctx = {**ctx, "counts": Counter()}
    rows: list[dict[str, Any]] = []
    for m in sorted(members, key=lambda x: x["cik"]):
        ctx["counts"]["members"] += 1
        rec = read_record(m["cik"])
        if not rec or not rec.get("i"):
            ctx["counts"]["no_record"] += 1
            continue
        rows += member_rows(m, rec, ctx)
    rows.sort(key=lambda r: (r["asof"], r["cik"]))
    return rows, dict(sorted(ctx["counts"].items()))


def rows_sha256(rows: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
