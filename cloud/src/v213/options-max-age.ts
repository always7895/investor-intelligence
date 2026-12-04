export const OPTIONS_MAX_AGE_DEFAULT_MS = 6 * 3600_000, V342_OPTIONS_MAX_AGE_MS = 8.5 * 3600_000;
export const optionsMaxAgeHoursText = (maxAgeMs: number = OPTIONS_MAX_AGE_DEFAULT_MS): string => String(maxAgeMs / 3600_000);
