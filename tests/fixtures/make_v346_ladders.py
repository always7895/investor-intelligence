"""Deterministic 61-capturer input fixture for scripts/estimate_ladders.py (tests/fixtures/v346-ladders-61.json).

Synthetic numbers, real structure: the 61 symbols come from config/bottleneck-layers-v3.json; coverage tiers are fixed by position
so every ladder level and every named no-data reason is exercised. Run: python tests/fixtures/make_v346_ladders.py"""
import hashlib
import json
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).with_name("v346-ladders-61.json")
AS_OF = "2026-11-28"
ENDS = [date(y, m, d) for y in (2023, 2024, 2025, 2026) for m, d in ((3, 31), (6, 30), (9, 30), (12, 31))][3:15]  # 2023-12-31 .. 2026-09-30
CCY = {".KS": "KRW", ".KQ": "KRW", ".TW": "TWD", ".TWO": "TWD", ".T": "JPY", ".ST": "SEK", ".PA": "EUR", ".DE": "EUR", ".TO": "CAD"}
NO_DATA = {"POET": "NO_PERIODIC_REVENUE_SOURCE", "138080.KQ": "KR_DART_KEY_MISSING", "6268.T": "JP_EDINET_KEY_MISSING"}


def rng(symbol: str, salt: str) -> random.Random:
    return random.Random(int(hashlib.sha256((symbol + salt).encode()).hexdigest()[:12], 16))


def build() -> dict:
    layers = json.loads((ROOT / "config" / "bottleneck-layers-v3.json").read_text(encoding="utf-8"))["layers"]
    out = {}
    for layer in layers:
        for cap in layer["capturers"]:
            sym = cap["symbol"]
            i = len(out)
            r = rng(sym, "q")
            ccy = next((c for s, c in CCY.items() if sym.endswith(s)), "USD")
            if sym == "TSM":
                ccy = "TWD"
            scale = {"KRW": 1e12, "JPY": 1e11, "TWD": 5e10, "SEK": 1e9}.get(ccy, 1e9) * r.uniform(0.5, 6)
            g = r.uniform(-0.05, 0.12)
            rev = [scale * (1 + g) ** k * (1 + r.uniform(-0.04, 0.04)) for k in range(len(ENDS))]
            inp = {"symbol": sym, "layer": layer["id"], "rev_ccy": ccy,
                   "quarters": [{"end": e.isoformat(), "revenue": round(v, 2)} for e, v in zip(ENDS, rev)],
                   "quarters_kind": "FILING" if i % 3 else "MARKET"}
            if sym in NO_DATA:
                inp.update(quarters=[], why_no_data=NO_DATA[sym])
            elif i % 9 == 4:  # annual only
                inp.update(quarters=[], annual={"end": "2026-06-30", "revenue": round(sum(rev[-4:]), 2), "prior": round(sum(rev[-8:-4]), 2)})
            elif i % 11 == 5:  # only four quarters, no yoy: falls to annual then layer median
                inp["quarters"] = inp["quarters"][-4:]
            if inp["quarters"] and i % 8 == 1:
                q1 = rev[-4] * 1.1
                inp["guidance"] = {"period": "Q", "amount": round(q1, 2), "gaap": True, "currency": ccy, "start": "2026-10-01",
                                   "end": "2026-12-31", "published": "2026-11-05"}
            if inp["quarters"] and i % 8 == 2:
                inp["consensus"] = {"symbol": sym, "currency": ccy if ccy in ("USD", "KRW", "TWD", "SEK", "JPY", "EUR") else "USD",
                                    "captured_at": "2026-11-27T20:00:00Z",
                                    "quarters": [{"start": "2026-10-01", "end": "2026-12-31", "revenue": round(rev[-4] * 1.08, 2), "analysts": 5}]}
            if inp["quarters"] and i % 6 == 0:
                inp["orders"] = {"kind": "RPO", "amount": round(sum(rev[-4:]) * 1.5, 2), "as_of": "2026-09-30", "scope_kind": "COMPANY",
                                 **({"share12": 0.45, "share6": 0.22} if i % 12 == 0 else {"share12": round(0.35 + (i % 5) * 0.03, 2)} if i % 18 == 6 else {})}
            if sym.endswith(".KS") or sym == "000660.KS":
                inp["claim"] = {"amount12": round(scale * 2, 2), "currency": "KRW", "as_of": "2026-06-30"} if sym == "298040.KS" else None
            if inp["quarters"] and i % 7 == 3:
                inp["contract_liability"] = {"amount": round(sum(rev[-4:]) * 0.09, 2), "as_of": "2026-09-30"}
            if inp["quarters"] and i % 5 != 2:
                px = [100.0]
                pr = rng(sym, "p")
                for _ in range(104):
                    px.append(px[-1] * (1 + pr.uniform(-0.06, 0.07)))
                last = date(2026, 11, 27)
                inp["price"] = {"last": round(px[-1], 4), "ccy": "USD" if sym == "TSM" or ccy == "USD" else ccy,
                                "closes": [[(last - timedelta(days=7 * (104 - k))).isoformat(), round(v, 4)] for k, v in enumerate(px)],
                                "shares_common": 2e9, "is_ads": sym == "TSM",
                                "fx": {"TWD": 0.0312, "KRW": 0.00072, "JPY": 0.0064, "SEK": 0.095, "EUR": 1.08, "CAD": 0.72}}
                inp["shares"] = {"basic_now": 1.0e9, "diluted_latest": 1.02e9}
            out[sym] = {k: v for k, v in inp.items() if v is not None}
    return out


if __name__ == "__main__":
    OUT.write_text(json.dumps(build(), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
    print(OUT, len(build()))
