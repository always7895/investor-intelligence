import { hasOwn, isRecord } from "./shared-kit";
type Json = unknown;
const PY_WHITESPACE = new Set<number>([0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x1c, 0x1d, 0x1e, 0x1f, 0x20, 0x85, 0xa0, 0x1680, 0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009, 0x200a, 0x2028, 0x2029, 0x202f, 0x205f, 0x3000]);
export function pyStrip(text: string): string {
  const pts = Array.from(text); let s = 0, e = pts.length;
  while (s < e && PY_WHITESPACE.has(pts[s]!.codePointAt(0)!)) s++; while (e > s && PY_WHITESPACE.has(pts[e - 1]!.codePointAt(0)!)) e--;
  return pts.slice(s, e).join("");
}
export const pyTruthy = (v: Json): boolean => v === null || v === undefined || v === false || v === 0 || v === "" ? false : Array.isArray(v) ? v.length > 0 : isRecord(v) ? Object.keys(v).length > 0 : true;
export function pyEquals(left: Json, right: Json): boolean {
  const a = left === undefined ? null : left, b = right === undefined ? null : right, num = (v: Json) => typeof v === "boolean" ? (v ? 1 : 0) : typeof v === "number" ? v : undefined;
  const na = num(a), nb = num(b); if (na !== undefined || nb !== undefined) return na !== undefined && nb !== undefined && na === nb;
  if (a === null || b === null) return a === b; if (typeof a === "string" || typeof b === "string") return a === b;
  if (Array.isArray(a) || Array.isArray(b)) return Array.isArray(a) && Array.isArray(b) && a.length === b.length && a.every((x, i) => pyEquals(x, b[i]));
  if (isRecord(a) && isRecord(b)) { const ks = Object.keys(a); return ks.length === Object.keys(b).length && ks.every(k => hasOwn(b, k) && pyEquals(a[k], b[k])); }
  return false;
}
const pyIn = (item: Json, list: Json[]) => list.some(e => pyEquals(item, e)), str = (v: Json) => typeof v === "string" ? pyStrip(v) : "";
export function computeIndependentLineages(observations: Json[]): number {
  let comps: Array<Set<string>> = [];
  for (const obs of observations) {
    if (!isRecord(obs)) continue;
    const indep = str(obs.independence_group); let origRaw: Json = obs.origin_group;
    if (!pyTruthy(origRaw)) { const payload: Json = pyTruthy(obs.payload) ? obs.payload : {}; if (!isRecord(payload)) throw new Error("PAYLOAD_NOT_MAPPING"); origRaw = payload.origin_group; }
    const orig = str(origRaw), sha = str(obs.content_sha256), keys = new Set<string>();
    if (indep) keys.add(`publisher:${indep}`); if (orig) keys.add(`origin:${orig}`); if (sha) keys.add(`hash:${sha}`);
    if (!keys.size) continue;
    const matched = comps.filter(c => [...c].some(k => keys.has(k)));
    matched.forEach(c => c.forEach(k => keys.add(k))); comps = [...comps.filter(c => !matched.includes(c)), keys];
  }
  return comps.length;
}
function claimsQualified(claims: Json[], evidence: Json[], minimum: number): boolean {
  const seen = new Set<string>();
  for (const claim of claims) {
    if (!isRecord(claim) || typeof claim.claim_id !== "string" || !pyStrip(claim.claim_id) || seen.has(claim.claim_id) || claim.status !== "SUPPORTED" || claim.high_confidence_eligible !== true || pyTruthy(claim.conflict_set) || !Array.isArray(claim.evidence_ids)) return false;
    seen.add(claim.claim_id);
    const bound = evidence.filter(r => isRecord(r) && r.admitted === true && r.freshness === "CURRENT" && pyIn(r.observation_id, claim.evidence_ids) && Array.isArray(r.claim_ids) && pyIn(claim.claim_id, r.claim_ids));
    if (computeIndependentLineages(bound) < minimum) return false;
    for (const r of bound as Array<Record<string, Json>>) if (!hasOwn(r, "value") || !hasOwn(claim, "value") || !pyEquals(r.value, claim.value)) return false;
  }
  return true;
}
export function claimLineageStructurallyQualified(auditRow: Json, minimumFamilies: number): boolean {
  try {
    if (!Number.isInteger(minimumFamilies) || minimumFamilies < 2 || !isRecord(auditRow)) return false;
    const a = auditRow.claim_evidence_audit;
    return isRecord(a) && a.schema_version === 2 && a.all_material_claims_supported === true && Array.isArray(a.claims) && a.claims.length > 0 && Array.isArray(a.evidence) && claimsQualified(a.claims, a.evidence, minimumFamilies);
  } catch { return false; }
}
