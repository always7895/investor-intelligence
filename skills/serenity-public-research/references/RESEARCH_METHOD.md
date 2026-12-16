# Serenity Public Research Lens (`v14.0.0`)

## Identity and Attribution Boundary

Studies **Serenity / `@aleabitoreddit`** from public material only:
- Public posts are attributable **source views**, never company-fact proof, official formulas, portfolios, or advice.
- Company facts require primary statutory filings, official exchange/issuer releases, or counterparty/government disclosures.
- Material from `@stockgodserenity` is quarantined before parsing; shared mirrors/forks count as one lineage.

## 12-Step Research Workflow

1. **System change before ticker**: define dated transitions without permanent sector seeds (`config/markets-v1.json`).
2. **Value-chain layer before ticker**: trace end demand to equipment/grid across 13-layer / 73-capturer `config/bottleneck-layers-v3.json` and 13-theme `config/bottleneck-search-catalog-v1.json`.
3. **Relationship vs scarcity**: require binding lead times, allocation, or low qualified supplier count.
4. **Qualified vs effective substitutes**: `qualified_substitute_exists` does not prove usable current capacity (`SEMI_MONOPOLY`, `QUALIFICATION_CONSTRAINED`, `CAPACITY_BOTTLENECK` fail closed).
5. **Qualification cycle vs realized revenue**: separate signed LTAs, RPO, and prepayments from scenarios.
6. **Operating thesis vs equity capture**: grade financing (`NONE`, `MATERIAL_OVERHANG`, `STRUCTURAL_DISQUALIFIER`, `DESTROYED`) alongside buybacks, dividends, SBC, and period-windowed `config/corporate-actions-v1.json` (`DEAL_PENDING_TARGET`).
7. **Source-view lifecycle**: track URL, timestamp, supersession, and lifecycle (`ACTIVE`, `AGING`, `STALE`, `SUPERSEDED`, `REVERSED`, `ARCHIVE_ONLY`).
8. **Source ladder**: statutory filings > official releases > counterparty > government/standards > media > conveniences.
9. **Multi-axis confidence**: report `factual_evidence_confidence`, `dependency_confidence`, `company_capture_confidence`, `source_view_freshness`, `timing_confidence`, `identity_confidence`.
10. **Claim grounding**: `SUPPORTED`, `INFERENCE`, or `UNSUPPORTED` (`UNSUPPORTED` never enters output).
11. **Information gap vs price**: past price appreciation is never bottleneck evidence.
12. **Explicit falsifiers**: concrete disconfirmation triggers (substitutes, rival capacity, bypass, customer loss, dilution, export limits).

## LINE Top 20 Output Contract

1. 股票 2. 長期投資報酬率（近2年年化） 3. 短期投資報酬率（近6個月） 4. 行業別 5. 獲利簡述 6. 公司現在訂單 7. 未來訂單預估

Lead with latest-quarter YoY (`FYyyyy` secondary). Fail closed with `未揭露（無可靠公開訂單數字）` and `無可靠公開預估` when commitments or estimates lack admitted grounding.
