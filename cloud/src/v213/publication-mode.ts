import contract from "../../../config/v213-r75-publication-mode-v2.json";
import { claimLineageStructurallyQualified } from "./claim-recount";
import { canonicalJson, failIf, isRecord, sha256Hex } from "./shared-kit";
const EVIDENCE_QUALIFIED = contract.modes.evidence_qualified, LIMITED = contract.modes.limited, LIMITED_CODES = contract.limited_missing_codes, SENSITIVE_FACTORS = contract.sensitive_factors, T = contract.thresholds;
export const R75_PUBLICATION_MODE_CONTRACT_ID = contract.contract_id, r75PublicationModeContractHash = () => sha256Hex(canonicalJson(contract));
const rec = (v: unknown, code: string): Record<string, unknown> => { failIf(!isRecord(v), code); return v as Record<string, unknown>; }, rows = (v: unknown, code: string): unknown[] => { failIf(!Array.isArray(v), code); return v as unknown[]; };
const num = (v: unknown) => { const n = Number(v); return Number.isFinite(n) ? n : 0; }, modeOf = (item: Record<string, unknown>) => String(item.publication_evidence_mode ?? (isRecord(item.freshness_state) ? item.freshness_state.publication_evidence_mode : undefined) ?? (isRecord(item.public_logic_state) ? item.public_logic_state.publication_evidence_mode : undefined) ?? "");
export type R75PublicationModeSummary = { evidenceQualified: number; limited: number; highEligible: number };
export function validateR75PublicationModes(sourceAudit: Record<string, unknown>, top20: Array<Record<string, unknown>>): R75PublicationModeSummary {
  const port = rec(sourceAudit.portfolio, "V213_ACTIVATION_PUBLICATION_MODE_INVALID"), audit = rec(sourceAudit.freshness_audit, "V213_ACTIVATION_PUBLICATION_MODE_INVALID");
  const srcRows = rows(sourceAudit.records, "V213_ACTIVATION_PUBLICATION_MODE_INVALID"), strict = num(port.evidence_qualified_candidate_count), lim = num(port.limited_research_candidate_count);
  failIf(srcRows.length !== T.ticker_count || top20.length !== T.ticker_count || !Number.isInteger(strict) || !Number.isInteger(lim) || strict < 0 || lim < 0 || strict + lim !== T.ticker_count, "V213_ACTIVATION_PUBLICATION_MODE_COUNT_INVALID");
  failIf(audit.status !== "PASS" || num(audit.ticker_count) !== T.ticker_count || num(audit.evidence_qualified_candidate_count) !== strict || num(audit.limited_research_candidate_count) !== lim
    || audit.all_tickers_publication_provenance_multi_source !== true || audit.all_positive_advantages_fresh_multi_source !== true || port.all_rows_publication_provenance_multi_source !== true || num(port.limited_rows_high_confidence_eligible_count) !== 0, "V213_ACTIVATION_PUBLICATION_FRESHNESS_INVALID");
  let evidenceQualified = 0, limited = 0, highEligible = 0;
  srcRows.forEach((raw, i) => {
    const item = rec(raw, "V213_ACTIVATION_PUBLICATION_ROW_INVALID"), top = rec(top20[i], "V213_ACTIVATION_PUBLICATION_ROW_INVALID");
    failIf(String(item.ticker ?? "") !== String(top.ticker ?? ""), "V213_ACTIVATION_PUBLICATION_ORDER_INVALID");
    const metrics = rec(item.source_metrics, "V213_ACTIVATION_PUBLICATION_ROW_INVALID"), state = rec(item.freshness_state, "V213_ACTIVATION_PUBLICATION_ROW_INVALID"), logic = rec(item.public_logic_state, "V213_ACTIVATION_PUBLICATION_ROW_INVALID");
    const missing = rows(item.missing_or_review, "V213_ACTIVATION_PUBLICATION_ROW_INVALID").map(String), mode = modeOf(item), eligible = item.eligible_for_high_confidence_model_inference === true;
    if (eligible) highEligible += 1; failIf(state.status !== "PASS", "V213_ACTIVATION_PUBLICATION_FRESHNESS_INVALID");
    if (mode === EVIDENCE_QUALIFIED) {
      evidenceQualified += 1;
      failIf(num(metrics.claim_relevant_independent_families) < T.min_evidence_claim_families || num(metrics.claim_relevant_independent_domains) < T.min_evidence_claim_domains
        || num(metrics.claim_relevant_primary_sources) < T.min_evidence_primary_sources || num(metrics.claim_dated_evidence_ratio) < T.min_claim_dated_evidence_ratio
        || !claimLineageStructurallyQualified(item, T.min_evidence_claim_families), "V213_ACTIVATION_EVIDENCE_QUALIFIED_INVALID");
      return;
    }
    failIf(mode !== LIMITED, "V213_ACTIVATION_PUBLICATION_MODE_INVALID");
    limited += 1; const factors = rec(top.serenity_factors, "V213_ACTIVATION_TOP20_FACTORS_INVALID");
    failIf(num(state.claim_primary_units) < T.min_limited_claim_primary_units || num(state.publication_provenance_origin_count) < T.min_publication_provenance_origins
      || num(state.publication_provenance_domain_count) < T.min_publication_provenance_domains || eligible || logic.model_inference_confidence !== "LIMITED"
      || logic.validated_company_thesis !== false || LIMITED_CODES.some(c => !missing.includes(c)) || SENSITIVE_FACTORS.some(n => num(factors[n]) > 0), "V213_ACTIVATION_LIMITED_PUBLICATION_INVALID");
  });
  failIf(evidenceQualified !== strict || limited !== lim, "V213_ACTIVATION_PUBLICATION_MODE_COUNT_INVALID");
  failIf(highEligible !== num(port.high_confidence_model_inference_eligible_count), "V213_ACTIVATION_HIGH_CONFIDENCE_COUNT_INVALID");
  return { evidenceQualified, limited, highEligible };
}
