/** Design tokens (v3.5.0b P0.5): the one place the LINE card colours are named. Taiwan convention: up red, down green (紅漲綠跌).
 * Red means up and nothing else: alert/risk/shortfall text uses the amber `alert` tokens (v3.5.0b-r1).
 * Every text/ground pair stays at WCAG AA (4.5:1) on white and on the soft tints. The sign stays in the text; colour never replaces it.
 * line-theme.ts builds LINE_THEME from these; nothing else may hard-code an up/down colour. */
export const TOKENS = Object.freeze({
  up: "#C62828", down: "#1B7A2B", neutral: "#5F6670",
  alert: "#92400E", alertTint: "#FFFBEB", alertOnDark: "#FCD34D",
  headerDark: "#000000", card: "#FFFFFF", note: "#5F6670",
  // v3.5.1: grey pill badge (marker / metric chip) on the white card: text 5.6:1 on its ground
  pill: "#F1F2F4", pillText: "#4A5058",
  // v3.5.2 (V352_UX): row tints of an up / down event tag; the tag text on its tint is 4.9:1 (up) and 4.8:1 (down)
  upTint: "#FDECEC", downTint: "#E6F4EA",
});

/** Blob contract (core/deep company view models): each blob carries its own schema id and its own per-key as_of; the renderer checks each key's
 * schema and freshness on its own. There is NO cross-key version lock: a stale deep block never withholds a fresh core card, and the reverse. */
export const BLOB_CONTRACT = "per-key schema id + per-key as_of; no cross-key version lock";
