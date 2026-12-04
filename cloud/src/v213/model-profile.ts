import { hasExactKeys, inInt, isRecord, sha256Hex } from "./shared-kit";
export interface ModelProfile { schema_version: 1; model: string; enable_thinking: boolean; reasoning_effort: string; max_output_tokens: number; smoke_output_tokens: number; timeout_ms: number }
export type ModelProfileEnv = { V213_MODEL_PROFILE_JSON?: string };
const fields = ["schema_version", "model", "enable_thinking", "reasoning_effort", "max_output_tokens", "smoke_output_tokens", "timeout_ms"] as const;
export function validateModelProfile(raw: unknown): ModelProfile {
  const fail = (): never => { throw new Error("MODEL_PROFILE_INVALID"); };
  if (!isRecord(raw) || !hasExactKeys(raw, fields) || raw.schema_version !== 1 || typeof raw.model !== "string" || raw.model !== raw.model.trim() || !/^[A-Za-z0-9][A-Za-z0-9._:/+\-]{0,199}$/.test(raw.model)) return fail();
  if (typeof raw.enable_thinking !== "boolean" || typeof raw.reasoning_effort !== "string" || !["none", "minimal", "low", "medium", "high", "xhigh", "max"].includes(raw.reasoning_effort) || raw.enable_thinking === (raw.reasoning_effort === "none")) return fail();
  for (const [key, low, high] of [["max_output_tokens", 1, 8192], ["smoke_output_tokens", 1, 8192], ["timeout_ms", 1000, 20000]] as const) if (!inInt(raw[key], low, high)) return fail();
  if ((raw.smoke_output_tokens as number) > (raw.max_output_tokens as number)) return fail();
  return Object.fromEntries(fields.map(k => [k, raw[k]])) as unknown as ModelProfile;
}
export function configuredModelProfile(env: ModelProfileEnv): ModelProfile | undefined {
  if (env.V213_MODEL_PROFILE_JSON === undefined) return undefined;
  const raw = env.V213_MODEL_PROFILE_JSON;
  try {
    if (raw.length > 4096) throw new Error();
    const value = validateModelProfile(JSON.parse(raw)), numericLexemes = raw.match(/:\s*(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(?=\s*[,}])/g) ?? [];
    if (numericLexemes.some(l => /[.eE]/.test(l)) || (raw.match(/"(?:[^"\\]|\\.)*"\s*:/g) ?? []).length !== fields.length) throw new Error();
    return value;
  } catch { throw new Error("MODEL_PROFILE_INVALID"); }
}
export const modelProfileSha256 = (profile: ModelProfile): Promise<string> => { const v = validateModelProfile(profile); return sha256Hex(JSON.stringify(fields.map(k => v[k]))); };
