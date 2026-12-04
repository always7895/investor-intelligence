"""Synthetic industry-rotation fixture for the V344 macro tests (offline; mirrors the field shapes of scripts/industry_rotation.py
to_macro_card / to_deep_analysis, nothing is computed from real data). `build_body` runs the REAL v342_sec_seal.macro_body over it
so the same bytes feed the Python seal tests and the TypeScript Worker tests (cloud/test/fixtures/v344-macro-body.json).

    python tests/macro_rotation_fixture.py --write cloud/test/fixtures/v344-macro-body.json
"""
from __future__ import annotations
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import v342_sec_seal as seal  # noqa: E402

FIXTURE_STAMP = "2026-11-26T09:00:00Z"
FIXTURE_AS_OF = "2026-11-26"
IDS = ["semiconductors", "networking", "power_equipment", "aerospace", "specialty_chemicals", "medical_devices", "data_storage"]


def card(index: int, industry_id: str) -> dict:
    return {
        "rank": None, "industry_id": industry_id, "industry_name": f"合成產業{index} (Synthetic {industry_id})",
        "current_state": "BLS 生產者物價指數年增 +4.2%（合成資料）；申報企業剩餘履約義務年增 +31.0%", "outlook_12_36m": "合成資料階段：驗證中（雙來源確認）",
        "growth": {"rate_pct": 20.0 + index, "units": "% YoY", "period": "2026 Q2", "type": "actual",
                   "publisher": "U.S. SEC EDGAR XBRL frames (issuer filings)", "date": "2026-06-30", "source_id": "sec-xbrl-frames-revenue",
                   "url": "https://data.sec.gov/api/xbrl/frames/us-gaap/RevenueFromContractWithCustomerExcludingAssessedTax/USD/CY2026Q2.json",
                   "raw_passage": "Summed quarterly revenue of 12 SIC 3674 issuers: 1000 -> 1200 USD"},
        "demand_drivers": ["合成需求訊號"], "supply_constraint_chokepoint": "合成瓶頸（存貨與剩餘履約義務）", "pricing": "合成 PPI 價格訊號",
        "value_chain_position": "合成 SIC 分類", "beneficiaries_key_suppliers": ["Synthetic Issuer A", "Synthetic Issuer B"],
        "catalysts": {"m6": "下次資料檢查 2026-12-15（BLS PPI 每月、SEC 財報每季）", "y1": "每季 10-Q／10-K 的 XBRL 更新後自動重算",
                      "y2": "無已公告的兩年期催化劑（不捏造）"},
        "risks_lifecycle": "合成風險；合成存貨風險", "opportunity_score": 80 - index, "data_strength": 80 - index,
        "confidence": {"data_completeness": 100, "source_independence": 100, "verification_status": "OFFICIAL_DATA_COMPUTED"},
        "phase": "EARLY_VALIDATION",
    }


def deep(index: int, industry_id: str) -> dict:
    return {
        "industry_id": industry_id, "industry_name": f"合成產業{index} (Synthetic {industry_id})", "demand": "合成需求", "supply": "合成供給",
        "bottleneck": "合成瓶頸", "pricing": "合成定價", "capex": "本資料集未量測買方資本支出；不以推估代替", "competition": "合成競爭",
        "beneficiaries": ["Synthetic Issuer A"], "catalysts": {"m6": "下次資料檢查", "y1": "每季財報 XBRL 更新後自動重算", "y2": "無已公告的兩年期催化劑（不捏造）"},
        "risks": ["合成風險"], "killers": ["合成證偽"],
        "source_references": [{"source": "BLS PPI PCU3674", "url": "https://data.bls.gov/timeseries/PCU3674", "period": "2026-09", "passage": "100 -> 104 (+4.00% YoY)"},
                              {"source": "SEC XBRL frames Revenue", "url": "https://data.sec.gov/api/xbrl/frames/x.json", "period": "2026 Q2", "passage": "12 matched issuers"}],
    }


def rotation(count: int = 5, as_of: str = FIXTURE_AS_OF, pad: int = 0) -> dict:
    ids = IDS[:count]
    doc = {"schema_version": 1, "policy_id": "industry-rotation-v1", "generated_at": as_of + "T08:00:00Z", "as_of": as_of, "quarter": "2026 Q2",
           "status": "COMPUTED", "publication_eligible": False,
           "method": "BLS PPI + SEC XBRL frames by SIC membership + TWSE/TPEx monthly revenue -> thesis_phase(industry) -> data strength",
           "macro_candidates": [card(i, x) for i, x in enumerate(ids)], "deep_analyses": {x: deep(i, x) for i, x in enumerate(ids)},
           "company_ranking": [{"rank": 1, "ticker": "SYNA", "name": "Synthetic SYNA Corp."}], "receipts": [{"id": i} for i in range(3)],
           "industries": [], "unavailable_sic": []}
    if pad:
        doc["deep_analyses"][ids[0]]["pad"] = "x" * pad
    return doc


def build_body(count: int = 5, stamp: str = FIXTURE_STAMP, as_of: str = FIXTURE_AS_OF, pad: int = 0) -> str | None:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        target = base / "data/v342-macro/industry_rotation_latest.json"
        target.parent.mkdir(parents=True)
        target.write_text(json.dumps(rotation(count, as_of, pad), ensure_ascii=False), encoding="utf-8")
        with patch.object(seal, "SCRATCH", base):
            return seal.macro_body(stamp)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--write":
        body = build_body()
        assert body is not None
        Path(sys.argv[2]).write_text(body, encoding="utf-8", newline="\n")
        print("WROTE", len(body.encode("utf-8")))
