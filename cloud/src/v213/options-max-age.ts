/**
 * Maximum age of sealed option observations. The frozen v213 value is 6 h. The v3.4.3 SEC-only Worker publishes on an
 * 8 h cadence, so ONLY its option path (v342-options-legacy.ts) uses 8 h 30 min. The limit is passed explicitly per
 * call (never a module global), so a concurrent request in the same isolate can never observe another request's limit.
 * Activation, QA and every other caller keep the 6 h default.
 */
export const OPTIONS_MAX_AGE_DEFAULT_MS = 6 * 3600_000;
export const V342_OPTIONS_MAX_AGE_MS = 8.5 * 3600_000;
/** "6" or "8.5" for user-facing stale text. */
export const optionsMaxAgeHoursText = (maxAgeMs: number = OPTIONS_MAX_AGE_DEFAULT_MS): string => String(maxAgeMs / 3600_000);
