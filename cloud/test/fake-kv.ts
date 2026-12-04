export class MemoryKv {
  values = new Map<string, string>();
  async get<T = string>(key: string, type?: "text" | "json"): Promise<T | string | null> {
    const v = this.values.get(key);
    return v === undefined ? null : type === "json" ? (JSON.parse(v) as T) : v;
  }
  async put(key: string, value: string | ArrayBuffer | ArrayBufferView): Promise<void> {
    const s = typeof value === "string" ? value : new TextDecoder().decode(value instanceof ArrayBuffer ? new Uint8Array(value) : new Uint8Array(value.buffer, value.byteOffset, value.byteLength));
    this.values.set(key, s);
  }
  async delete(key: string): Promise<void> { this.values.delete(key); }
  async list(options: { prefix?: string; cursor?: string } = {}): Promise<{ keys: Array<{ name: string }>; list_complete: boolean; cursor: string }> {
    const p = options.prefix ?? "";
    return { keys: [...this.values.keys()].filter(k => k.startsWith(p)).map(name => ({ name })), list_complete: true, cursor: "" };
  }
}
export const asKv = (value: MemoryKv): KVNamespace => value as unknown as KVNamespace;
