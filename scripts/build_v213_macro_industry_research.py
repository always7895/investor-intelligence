#!/usr/bin/env python3
"""v2.1.3 Macro Industry Research Builder & Candidate Ranker."""
from __future__ import annotations

import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import core_primitives as cp  # noqa: E402

DEFAULT_POLICY_PATH = Path(__file__).resolve().parent.parent / "config" / "v213-macro-industry-policy-v1.json"

def _synth(iid, name, state, outlook, gspec, drivers, choke, pricing, vchain, sup, cat, risk, scores, conf):
    g = None if gspec is None else dict(zip(("rate_pct", "units", "period", "type", "publisher", "date", "source_id", "url", "raw_passage"), gspec))
    return {
        "industry_id": iid, "industry_name": name, "current_state": state, "outlook_12_36m": outlook, "growth": g,
        "demand_drivers": drivers, "supply_constraint_chokepoint": choke, "pricing": pricing, "value_chain_position": vchain,
        "beneficiaries_key_suppliers": sup, "catalysts": dict(zip(("m6", "y1", "y2"), cat)), "risks_lifecycle": risk,
        "scores": dict(zip(("demand", "chokepoint", "pricing", "value_chain", "catalysts"), scores)),
        "confidence": dict(zip(("data_completeness", "source_independence", "verification_status"), conf)),
    }

_SYNTHETIC_CONTRACT_UNIVERSE = [
    _synth("advanced_packaging_hbm", "先進封裝與高頻寬記憶體 (Advanced Packaging & HBM)",
           "AI 晶片對 2.5D/3D 封裝與 HBM3e/HBM4 需求爆發，產能持續滿載配置。",
           "隨雲端資料中心與推論晶片架構迭代，記憶體頻寬成為算力關鍵瓶頸，預期未來2年維持極高景氣度。",
           (250.0, "% YoY", "2026", "forecast", "World Semiconductor Trade Statistics (WSTS)", "2026-06", "wsts-outlook", "https://www.wsts.org/76/Recent-News-Release", "Memory segment is forecast to surge by around 250 percent year over year, reaching more than USD 800 billion in 2026."),
           ["AI 加速器叢集規模化擴展", "LLM 參數量與記憶體頻寬牆 (Memory Wall)", "次世代伺服器架構換裝"],
           "TSV 矽穿孔良率、CoWoS/先進封裝設備機台產能、高階基板層數瓶頸", "強定價權；記憶體原廠具長約定價優勢，高階封裝具技術溢價",
           "半導體後段高階封裝與高頻寬記憶體製造，緊密結合 Foundry 與 Hyperscalers", ["TSMC", "SK Hynix", "Micron", "ASE Technology", "Advantest"],
           ("次世代 AI 晶片放量拉動 HBM3e 12-Hi 認證", "HBM4 混合鍵合 (Hybrid Bonding) 技術試產驗收", "3D 晶圓級整合封裝進入主流雲端算力中心"),
           "處於高速成長至成熟前中期；主要風險為主要雲端業者資本支出下修與同業激進擴產後的供需反轉。", (24, 24, 19, 14, 14), (92, 88, "OFFICIAL_PROSE_VERIFIED")),
    _synth("robotics_automation", "工業與智慧型機器人 (Robotics & Industrial Automation)",
           "製造業與物流自動化推進，但目前缺乏公認統一之 12-36M 全球市場複合年增率數值。",
           "人口結構老化與缺工驅動長期導入，AI 具身智慧為長期潛力方向。", None,
           ["全球製造業勞動力短缺", "工廠柔性製造與供應鏈在地化", "具身智能技術實驗進展"],
           "減速機高精度加工、諧波減速機壽命、即時控制感測晶片交期", "普通工業機械手臂面臨激烈價格競爭；高階減速機與精密感測具備部分定價權",
           "中游機器人本體製造與上游關鍵精密零組件", ["Fanuc", "Keyence", "Harmonic Drive", "Yaskawa"],
           ("國際機器人展新型雙臂協作機型發布", "AI 視覺指引搬運機器人在主流物流倉儲滲透率翻倍", "人形機器人在特定封閉場景商業試點驗收"),
           "處於成長早期過渡期；受整體製造業 Capex 景氣週期波動影響大。", (16, 14, 11, 10, 11), (55, 70, "QUALITATIVE_ONLY_GROWTH_UNAVAILABLE")),
    _synth("optical_networking", "高速光通訊與 CPO (Optical Networking & CPO)",
           "800G 光模組進入大規模部署，1.6T 光模組展開樣品認證與小批量導入。",
           "資料中心內部機櫃互聯與交換機算力叢集頻寬翻倍，矽光子與 CPO 成為光電整合必然趨勢。",
           (38.5, "% CAGR", "2025-2027", "forecast", "LightCounting Market Research", "2026-05", "lightcounting-optical-forecast", "https://www.lightcounting.com", "Datacenter optical transceiver revenue is projected to expand at 38.5% CAGR from 2025 through 2027."),
           ["AI 叢集超大規模 Scale-out 互聯", "低延遲與低功耗傳輸需求", "PCIe 6.0/7.0 與 Ultra Ethernet 升級"],
           "磷化銦 (InP) 晶圓基板供應、EML/CW 外部光源激光器產能、高精光學耦合封裝", "先進 800G/1.6T 短期具技術溢價；成熟 400G 價格隨規模平穩年降",
           "上游光晶片/基板至中游高階收發模組封裝", ["Coherent", "Lumentum", "AXT Inc", "Innolight", "Fabrinet"],
           ("1.6T 光模組在大型雲端客戶完成互通性驗收", "商用 CPO 交換機小批量出貨", "共封裝光學進入主流量產產線"),
           "成長期加速階段；主要風險為架構切換延遲與光晶片良率拉升不及預期。", (23, 22, 17, 14, 13), (88, 85, "INDEPENDENT_RESEARCH_VERIFIED")),
    _synth("grid_power_infrastructure", "電網與電力基礎設施 (Grid & Power Infrastructure)",
           "大型資料中心並網申請排隊長達 3-5 年，高壓變壓器與開關設備嚴重缺貨。",
           "算力擴張最大物理限制轉移至電網接入與輸配電設備，長期剛性合約支撐強勁能見度。",
           (21.0, "% YoY", "2026", "forecast", "Federal Energy Regulatory Commission (FERC) / DOE", "2026-04", "ferc-doe-transmission", "https://www.energy.gov/gdo/national-transmission-needs-study", "High-voltage transformer and substation infrastructure capex is expected to grow 21% year-over-year in 2026."),
           ["AI 算力中心 GW 級電力負荷要求", "老舊電網現代化更新", "再生能源並網消納需求"],
           "方向性電磁鋼片 (GOES) 特殊材料短缺、高壓變壓器繞線產能、變電站建設審批週期", "強議價權；交期拉長至 120-180 週，買方接受附帶原物料價格連動條款之長約",
           "重型電力設備製造、特高壓輸變電零件與電網工程總承包", ["Eaton", "Schneider Electric", "Siemens Energy", "Hitachi Energy"],
           ("美國 FERC 電網互聯審批加速新規落地", "新建 GOES 電磁鋼片專用產線完工調試", "多座 1GW+ 專用核能/微電網供電中心併網供電"),
           "成熟轉向超級資本週期復甦；主要風險為環評訴訟延宕、大宗原物料銅鋼劇烈震盪。", (22, 23, 18, 13, 13), (86, 84, "OFFICIAL_PROSE_VERIFIED")),
    _synth("thermal_cooling_systems", "先進散熱與液冷系統 (Advanced Thermal & Liquid Cooling)",
           "單晶片 TDP 突破 1000W，傳統風冷接近物理散熱極限，冷板式液冷全面加速標配。",
           "機櫃功率密度從 20kW 邁向 100kW+，水冷冷卻液分配單元 (CDU) 與歧管成為標準配備。",
           (45.0, "% CAGR", "2025-2027", "forecast", "Omdia / Informa Tech Datacenter Thermal Research", "2026-03", "omdia-cooling-research", "https://omdia.tech.informa.com", "Direct-to-chip liquid cooling market is projected to expand at 45% CAGR through 2027."),
           ["GPU/ASIC 熱設計功耗 (TDP) 持續攀升", "資料中心綠色能源效率 PUE <= 1.15 強制監管", "高密度伺服器機櫃空間節省需求"],
           "快接頭 (Quick Disconnects) 無洩漏密封專利與精密加工良率、CDU 幫浦可靠性測試", "具驗證門檻產品具高毛利；客製化水冷板與分流管具較高定價彈性",
           "資料中心機電散熱設備、伺服器內部冷板與流體循環控制模組", ["Vertiv", "Cooler Master", "Auras Technology", "Boyd", "Parker Hannifin"],
           ("下一代伺服器機櫃全面出貨標配直達晶片冷板", "全浸沒式液冷在特定高算力叢集取得規模商業訂單", "無水式兩相相變散熱技術完成大型資料中心場域長期可靠度驗證"),
           "導入成長初期至放量期；主要風險為冷卻液外洩造成短路損害之保固責任、冷卻液法規管制。", (21, 19, 16, 13, 13), (84, 80, "INDEPENDENT_RESEARCH_VERIFIED")),
    _synth("semiconductor_equipment_materials", "半導體前段設備與關鍵特用化學材料 (Semiconductor Equipment & Materials)",
           "EUV 微影、原子層沉積 (ALD)、先進蝕刻與極高深寬比設備需求穩定，國產化與多極供應鏈重組加速。",
           "2nm 節點邁向 GAAFET / RibbonFET 架構，沉積蝕刻道數倍增，帶動關鍵特殊化學品與耗材用量擴張。",
           (14.2, "% YoY", "2026-2027", "forecast", "Semiconductor Equipment and Materials International (SEMI)", "2026-05", "semi-equipment-market-data", "https://www.semi.org/en/news-resources/press-releases", "Global total semiconductor manufacturing equipment sales are expected to increase 14.2% year-over-year."),
           ["先進邏輯 2nm/A16 晶圓廠資本支出", "高階記憶體產線轉型", "各國半導體自主供應鏈補貼建設"],
           "極紫外光光學鏡頭鏡組產能、電子級特氣/高純化學品認證週期、多重曝光光罩檢測時間", "極高技術壁壘造就寡占定價權，機台價格隨技術難度自然調漲",
           "半導體製造最上游生產工具與核心化學消耗品", ["ASML", "Applied Materials", "Lam Research", "Tokyo Electron", "Entegris"],
           ("High-NA EUV 商用機台進入客戶量產晶圓廠試運轉", "GAAFET 2nm 晶圓進入正式商業產線量產", "背部供電 (Backside Power Delivery) 設備訂單迎來採購高峰"),
           "成熟資本密集產業；主要風險為地緣政治出口管制擴大、終端消費性電子復甦疲弱對晶圓廠擴產節奏之壓抑。", (19, 23, 18, 14, 12), (90, 89, "OFFICIAL_PROSE_VERIFIED")),
]
SYNTHETIC_FIVE_QUALIFIED = [_SYNTHETIC_CONTRACT_UNIVERSE[i] for i in (0, 2, 3, 4, 5)]

def load_policy(policy_path: Path) -> dict:
    return json.loads(policy_path.read_text(encoding="utf-8")) if policy_path.exists() else {}

def validate_candidate(candidate: dict) -> tuple[bool, str]:
    g = candidate.get("growth")
    if not g: return False, "GROWTH_RATE_MISSING_UNAVAILABLE"
    u, p = str(g.get("units", "")).lower(), str(g.get("raw_passage", "")).lower()
    if any(t in u or t in p for t in ("company", "companies", "ticker", "家數", "候選家數", "candidates percentage")):
        return False, "COMPANY_COUNT_PERCENTAGE_CANNOT_BE_MARKET_GROWTH"
    rp = g.get("rate_pct")
    if rp is None or not isinstance(rp, (int, float)): return False, "INVALID_NUMERIC_GROWTH_RATE"
    if not all(g.get(k) for k in ("units", "period", "publisher", "date")): return False, "INCOMPLETE_GROWTH_METADATA"
    if not g.get("source_id"): return False, "UNADMITTED_GROWTH_SOURCE"
    return True, "QUALIFIED"

def calculate_opportunity_score(candidate: dict) -> int:
    s = candidate.get("scores", {})
    return sum(min(cap, max(0, int(s.get(k, 0)))) for k, cap in (("demand", 25), ("chokepoint", 25), ("pricing", 20), ("value_chain", 15), ("catalysts", 15)))

def evaluate_candidates(candidates: list[dict]) -> tuple[list[dict], list[dict]]:
    qual, disq = [], []
    for cand in candidates:
        ok, reason = validate_candidate(cand)
        c = json.loads(json.dumps(cand))
        c["opportunity_score"] = int(c["data_strength"]) if "data_strength" in c else calculate_opportunity_score(c)
        if ok: c["admission_status"] = "ADMITTED"; qual.append(c)
        else: c.update({"admission_status": "NOT_PUBLICATION_QUALIFIED", "disqualification_reason": reason, "rank": None, "growth": None}); disq.append(c)
    qual.sort(key=lambda c: (-c["opportunity_score"], c.get("rotation_rank", 0)))
    for idx, c in enumerate(qual, 1): c["rank"] = idx
    return qual, disq

def load_rotation_candidates(path: Path | None = None) -> tuple[list[dict], dict, dict | None]:
    import industry_rotation
    doc = industry_rotation.load_rotation(path or industry_rotation.OUTPUT_PATH)
    if not doc: return [], {}, None
    cands, deep = list(doc.get("macro_candidates", [])), dict(doc.get("deep_analyses", {}))
    seen, cfg = {c.get("industry_id") for c in cands if isinstance(c, dict)}, None
    for row in doc.get("emerging_clusters") or ():
        if not isinstance(row, dict) or not row.get("industry_id") or row["industry_id"] in seen: continue
        cfg = cfg or industry_rotation.load_config()
        card = row if "growth" in row and "opportunity_score" in row else industry_rotation.to_macro_card(row, None, cfg)
        cands.append({**card, "emerging": True}); seen.add(row["industry_id"])
        if row["industry_id"] not in deep and "revenue" in row: deep[row["industry_id"]] = industry_rotation.to_deep_analysis(row, cfg)
    return cands, deep, doc

def potential_ranking(rotation: dict | None) -> dict | None:
    if not rotation or not rotation.get("company_ranking"): return None
    import company_deep_report
    fields = ("rank", "ticker", "name", "industry_name", "phase", "strength", "revenue_yoy_pct", "rpo_yoy_pct",
              "gross_margin_change_pp", "operating_margin_change_pp", "dilution_yoy_pct", "next_review_at")
    records = [{k: row.get(k) for k in fields} for row in rotation["company_ranking"]]
    reports = company_deep_report.load_reports(tickers=[r["ticker"] for r in records])
    for rec in records:
        if orders := (reports.get(rec["ticker"]) or {}).get("orders"): rec["orders"] = orders
    return {"as_of": rotation.get("as_of"), "quarter": rotation.get("quarter"), "records": records,
            "method": "members of admitted industries; phase gate, confirmed tier first, published strength, at most five per industry", "reports": reports}

def validated_phase_knowledge_withheld(rotation):
    if not isinstance(rotation, dict) or "phase_knowledge_withheld" not in rotation: return None
    v = rotation["phase_knowledge_withheld"]
    if not isinstance(v, dict) or set(v) != {"affected_industries", "signals"}: raise ValueError("INVALID_PHASE_KNOWLEDGE_WITHHELD")
    a, s = v["affected_industries"], v["signals"]
    if any(type(n) is not int or not 0 <= n <= 9007199254740991 for n in (a, s)) or (a == 0) != (s == 0) or a > s:
        raise ValueError("INVALID_PHASE_KNOWLEDGE_WITHHELD")
    return {"affected_industries": a, "signals": s}

def validate_overview_rows(qualified: list[dict]) -> None:
    seen: set[str] = set()
    for row in qualified:
        rid = row.get("industry_id") if isinstance(row, dict) else None
        if not isinstance(rid, str) or not rid.strip(): raise ValueError("OVERVIEW_INDUSTRY_ID_INVALID")
        if (k := rid.strip()) in seen: raise ValueError("OVERVIEW_INDUSTRY_ID_DUPLICATE")
        seen.add(k)

def build_macro_overview_output(qualified: list[dict], disqualified: list[dict], is_synthetic=False,
                                deep_analyses: dict | None = None, rotation: dict | None = None, *,
                                generated_at: str | None = None, rotation_history: dict | None = None) -> dict:
    stamp = generated_at if generated_at is not None else cp.utc_iso()
    validate_overview_rows(qualified)
    visible = qualified[:5]
    for pos, row in enumerate(visible, 1):
        rk = row.get("rank")
        if row.get("admission_status") != "ADMITTED" or isinstance(rk, bool) or not isinstance(rk, int) or rk != pos:
            raise ValueError("OVERVIEW_VISIBLE_RANK_INVALID")
    qc = len(visible); shortfall = max(0, 5 - qc); top5 = shortfall == 0 and qc >= 5
    report: dict = {
        "schema_version": 1, "title": "TOP5產業總覽", "generated_at": stamp, "horizon": "12-36M",
        "qualified_count": qc, "shortfall": shortfall, "status": "ADMITTED_TOP5" if top5 else "SHORTFALL_NOT_QUALIFIED",
        "publication_qualified": top5 and not is_synthetic, "synthetic_contract_fixture": is_synthetic,
        "candidate_pool_size": len(qualified) + len(disqualified), "industries": visible,
        "deep_analyses": {c["industry_id"]: (deep_analyses or {})[c["industry_id"]] for c in visible if c.get("industry_id") in (deep_analyses or {})},
        "data_basis": {"method": rotation.get("method"), "as_of": rotation.get("as_of"), "quarter": rotation.get("quarter"), "receipt_count": len(rotation.get("receipts", []))} if rotation else None,
        "potential_ranking": potential_ranking(rotation),
        "excluded_candidates": [{"industry_id": c.get("industry_id"), "industry_name": c.get("industry_name"), "reason": c.get("disqualification_reason")} for c in disqualified],
    }
    if shortfall > 0:
        report["shortfall_report"] = f"短缺通報：符合完整可查證成長率、供給瓶頸與價值鏈證據之合格產業僅 {qc} 個，距 TOP5 門檻尚缺 {shortfall} 個。依規範拒絕湊數假裝滿額。"
    em_src = (rotation or {}).get("emerging_clusters") if isinstance(rotation, dict) else None
    em_raw = em_src if em_src else [c for c in qualified if c.get("emerging") or str(c.get("industry_id") or "").startswith("emerging_sic_")]
    if em_raw:
        report["emerging_clusters"] = [{"industry_id": e.get("industry_id"), "sic": e.get("sic"), "discovery_track": e.get("discovery_track"), "phase": e["phase"]["phase"] if isinstance(e.get("phase"), dict) else e.get("phase"), "z_score": e.get("z_score"), "breadth": e.get("breadth"), "top1_share": e.get("top1_share"), "evidence_families": e.get("evidence_families"), "data_strength": e.get("strength", e.get("data_strength"))} for e in em_raw[:5] if isinstance(e, dict)]
    if (kw := validated_phase_knowledge_withheld(rotation)) is not None: report["phase_knowledge_withheld"] = kw
    if rotation_history is not None: report["rotation_history"] = rotation_history
    return report

def main():
    ap = argparse.ArgumentParser(description="v2.1.3 Macro Industry Research Builder")
    ap.add_argument("--input", type=str); ap.add_argument("--output", type=str)
    ap.add_argument("--policy", type=str, default=str(DEFAULT_POLICY_PATH))
    ap.add_argument("--synthetic-fixture", action="store_true")
    args = ap.parse_args()
    deep, rotation, is_syn = {}, None, bool(args.synthetic_fixture)
    if is_syn: candidates = SYNTHETIC_FIVE_QUALIFIED
    elif args.input: candidates = json.loads(Path(args.input).read_text(encoding="utf-8"))
    else: candidates, deep, rotation = load_rotation_candidates()
    qual, disq = evaluate_candidates(candidates)
    out = json.dumps(build_macro_overview_output(qual, disq, is_synthetic=is_syn, deep_analyses=deep, rotation=rotation), ensure_ascii=False, indent=2)
    if args.output: Path(args.output).parent.mkdir(parents=True, exist_ok=True); Path(args.output).write_text(out, encoding="utf-8"); print(f"Wrote output to {args.output}")
    else: print(out)

if __name__ == "__main__":
    main()
