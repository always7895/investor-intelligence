// Shared test-only seam for public-option admission (FILES USING THIS MUST mock ../src/v213/public-options-admission with vi.fn(real.admitPublicOption)).
import { vi } from "vitest";
import * as admission from "../src/v213/public-options-admission";

const realAdmission = await vi.importActual<typeof import("../src/v213/public-options-admission")>("../src/v213/public-options-admission");
export const SYNTHETIC_PROVIDER_ID = "synthetic-test-only-not-in-catalog";
function admissionSeam() {
  if (!vi.isMockFunction(admission.admitPublicOption)) throw new Error("public-options-admission is not mocked in this test file");
  return vi.mocked(admission.admitPublicOption);
}
export function resetAdmissionToReal(): void { admissionSeam().mockImplementation(realAdmission.admitPublicOption); }
export function admitSyntheticTickers(...tickers: string[]): void {
  const allowed = new Set(tickers);
  admissionSeam().mockImplementation((subject: unknown, nowMs?: number) => { const ticker = typeof subject === "object" && subject !== null ? (subject as { ticker?: unknown }).ticker : undefined; return typeof ticker === "string" && allowed.has(ticker) ? { ok: true, provider_id: SYNTHETIC_PROVIDER_ID } : realAdmission.admitPublicOption(subject, nowMs); });
}
