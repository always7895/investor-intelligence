export interface SealedHeader { readonly generated_at: string; readonly bodyStart: number; readonly container: string }
export interface MemberIndex { readonly length: number; readonly spans: ReadonlyMap<string, readonly [number, number]> }
const MEMBER_KEY = /^[A-Z0-9][A-Z0-9.\- ]{0,15}$/, MAX_NESTING = 30, MAX_ENTRIES = 4, MAX_CHARS = 6_000_000;
let builds = 0;
export const memberIndexBuilds = () => builds;
export function sealedHeader(text: string, schema: string, container: string): SealedHeader | undefined {
  const head = `{"schema":"${schema}","generated_at":"`, end = text.indexOf('"', head.length), tail = `","${container}":{`;
  if (!text.startsWith(head) || end < 0 || end - head.length > 40) return undefined;
  const generated_at = text.slice(head.length, end);
  return /[\\"]/.test(generated_at) || !text.startsWith(tail, end) ? undefined : { generated_at, bodyStart: end + tail.length, container };
}
export function scanMembers(text: string, start: number): MemberIndex | undefined {
  builds += 1; const n = text.length, spans = new Map<string, readonly [number, number]>(); let i = start;
  if (text.charCodeAt(i) !== 125) for (;;) {
    if (text.charCodeAt(i) !== 34) return undefined;
    const ks = ++i;
    for (;;) { if (i >= n) return undefined; const c = text.charCodeAt(i); if (c === 34) break; if (c === 92) return undefined; i += 1; }
    const key = text.slice(ks, i); if (text.charCodeAt(++i) !== 58) return undefined;
    const vs = ++i, first = text.charCodeAt(i);
    if (first === 123 || first === 91) {
      let kinds = 0, depth = 0, inStr = false;
      for (; i < n; i += 1) {
        const c = text.charCodeAt(i);
        if (inStr) { if (c === 92) i += 1; else if (c === 34) inStr = false; }
        else if (c === 34) inStr = true;
        else if (c === 123 || c === 91) { if (depth >= MAX_NESTING) return undefined; kinds = (kinds << 1) | (c === 91 ? 1 : 0); depth += 1; }
        else if (c === 125 || c === 93) { if ((kinds & 1) !== (c === 93 ? 1 : 0)) return undefined; kinds >>>= 1; depth -= 1; if (depth === 0) { i += 1; break; } }
      }
      if (depth !== 0) return undefined;
    } else if (first === 34) {
      for (i += 1; ;) { if (i >= n) return undefined; const c = text.charCodeAt(i); if (c === 92) i += 2; else { i += 1; if (c === 34) break; } }
    } else {
      if (!(first === 45 || (first >= 48 && first <= 57) || first === 116 || first === 102 || first === 110)) return undefined;
      while (i < n) { const c = text.charCodeAt(i); if (c === 44 || c === 125) break; i += 1; }
      if (i === vs) return undefined;
    }
    if (spans.has(key)) return undefined; spans.set(key, [vs, i]);
    const sep = text.charCodeAt(i); if (sep === 44) { i += 1; continue; } if (sep === 125) break; return undefined;
  }
  return i === n - 2 && text.charCodeAt(i) === 125 && text.charCodeAt(i + 1) === 125 ? { length: n, spans } : undefined;
}
function lruPut<V>(cache: Map<string, { val: V; size: number }>, key: string, val: V, size: number): void {
  cache.delete(key); cache.set(key, { val, size }); let total = 0; for (const e of cache.values()) total += e.size;
  for (const k of cache.keys()) { if (cache.size <= MAX_ENTRIES && total <= MAX_CHARS) break; if (k !== key) { total -= cache.get(k)!.size; cache.delete(k); } }
}
const VERIFIED_LAZY = new Map<string, { val: { body: string; utf8Bytes: number }; size: number }>(), INDEXES = new Map<string, { val: MemberIndex | null; size: number }>();
export const clearMemberIndexes = () => { INDEXES.clear(); }, clearVerifiedLazyBodies = () => { VERIFIED_LAZY.clear(); INDEXES.clear(); };
export const rememberVerifiedLazy = (sha256: string, utf8Bytes: number, body: string) => lruPut(VERIFIED_LAZY, sha256, { body, utf8Bytes }, body.length);
export const knownVerifiedLazy = (sha256: string, utf8Bytes: number): string | undefined => { const h = VERIFIED_LAZY.get(sha256)?.val; return h && h.utf8Bytes === utf8Bytes ? h.body : undefined; };
const parsesAsJson = (text: string) => { try { JSON.parse(text); return true; } catch { return false; } };
export function memberIndexFor(text: string, header: SealedHeader, sha256?: string): MemberIndex | undefined {
  const key = sha256 === undefined ? undefined : `${sha256}:${header.container}`;
  if (key !== undefined) { const known = INDEXES.get(key); if (known) { if (known.val === null && known.size === text.length) return undefined; if (known.val !== null && known.val.length === text.length) return known.val; } }
  let built = scanMembers(text, header.bodyStart);
  if (built !== undefined && !parsesAsJson(text)) built = undefined;
  if (key !== undefined) lruPut(INDEXES, key, built ?? null, text.length);
  return built;
}
export function parseObjectMember(text: string, header: SealedHeader, key: string, sha256?: string): unknown | null | undefined {
  if (!MEMBER_KEY.test(key)) return undefined;
  const idx = memberIndexFor(text, header, sha256), span = idx?.spans.get(key);
  if (!idx) return undefined; if (span === undefined) return null; if (text.charCodeAt(span[0]) !== 123) return undefined;
  try { return JSON.parse(text.slice(span[0], span[1])); } catch { return undefined; }
}
