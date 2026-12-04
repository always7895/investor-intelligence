import { describe, expect, it } from "vitest";
import { conversation, deleteTenantData, getJob, memoryEnabled, publicJson, putJob, saveConversation, setMemoryEnabled, tenantWriteEpoch, type StorageEnv } from "../src/storage";
import { MemoryKv, asKv } from "./fake-kv";

const env = (publicKv: MemoryKv, privateKv: MemoryKv, overrides: Partial<StorageEnv> = {}, securityKv = new MemoryKv()): StorageEnv => ({ PUBLIC_CACHE: asKv(publicKv), TENANT_PRIVATE_CACHE: asKv(privateKv), EPHEMERAL_SECURITY_CACHE: asKv(securityKv), TENANT_HASH_SECRET: "EXAMPLE_TENANT_HASH_SECRET_NOT_REAL", TENANT_DATA_ENCRYPTION_KEY: "EXAMPLE_TENANT_DATA_KEY_NOT_REAL", MEMORY_FEATURE_AVAILABLE: "false", PRIVATE_MEMORY_MAX_TTL_SECONDS: "86400", JOB_RESULT_TTL_SECONDS: "3600", ...overrides });
const mk = (overrides: Partial<StorageEnv> = {}) => { const pub = new MemoryKv(), priv = new MemoryKv(), sec = new MemoryKv(); return { pub, priv, sec, rt: env(pub, priv, overrides, sec) }; };
describe("physically separated public and tenant storage", () => {
  it("reads public snapshots only from PUBLIC_CACHE", async () => {
    const { pub, priv, rt } = mk(); pub.values.set("snapshot:current", JSON.stringify({ run_id: "RUN1" })); pub.values.set("snapshot:RUN1:scores:latest", JSON.stringify([{ ticker: "PUBLIC" }]));
    pub.values.set("scores:latest", JSON.stringify([{ ticker: "LEGACY_PUBLIC" }])); priv.values.set("scores:latest", JSON.stringify([{ ticker: "PRIVATE_SENTINEL" }]));
    await expect(publicJson(rt, ["scores:latest"])).resolves.toEqual([{ ticker: "PUBLIC" }]); expect(JSON.stringify(await publicJson(rt, ["scores:latest"]))).not.toContain("PRIVATE_SENTINEL");
  });
  it("keeps memory unavailable and leaves no private state by default", async () => {
    const { pub, priv, rt } = mk(); expect(await memoryEnabled(rt, "tenant-A")).toBe(false); await setMemoryEnabled(rt, "tenant-A", true);
    await saveConversation(rt, "tenant-A", [{ role: "user", content: "private text", timestamp: "now" }]); expect([priv.values.size, pub.values.size]).toEqual([0, 0]);
  });
  it("encrypts explicitly available memory only in TENANT_PRIVATE_CACHE", async () => {
    const { pub, priv, rt } = mk({ MEMORY_FEATURE_AVAILABLE: "true" }); await setMemoryEnabled(rt, "tenant-A", true); await saveConversation(rt, "tenant-A", [{ role: "user", content: "private text", timestamp: "now" }]);
    expect(priv.values.get("tenant:tenant-A:0:conversation") ?? "").not.toContain("private text"); expect([...pub.values.values()].join("\n")).not.toContain("private text");
    await expect(conversation(rt, "tenant-A")).resolves.toEqual([{ role: "user", content: "private text", timestamp: "now" }]); await expect(conversation(rt, "tenant-B")).resolves.toEqual([]);
  });
  it("encrypts long-job results only in TENANT_PRIVATE_CACHE", async () => {
    const { pub, priv, rt } = mk(); await putJob(rt, "tenant-A", "REF123", { status: "complete", createdAt: "2026-08-24T00:00:00Z", result: "tenant-only result" });
    expect([...priv.values.values()].join("\n")).not.toContain("tenant-only result"); expect(pub.values.size).toBe(0);
    await expect(getJob(rt, "tenant-A", "REF123")).resolves.toMatchObject({ status: "complete", result: "tenant-only result" }); await expect(getJob(rt, "tenant-B", "REF123")).resolves.toBeNull();
  });
  it("deletes one tenant namespace without touching public or other-tenant data", async () => {
    const { pub, priv, rt } = mk(); pub.values.set("reports:latest", "PUBLIC"); priv.values.set("tenant:tenant-A:memory:enabled", "1"); priv.values.set("tenant:tenant-A:job:ABC", "encrypted"); priv.values.set("tenant:tenant-B:memory:enabled", "1");
    expect(await deleteTenantData(rt, "tenant-A")).toBe(2); expect([priv.values.has("tenant:tenant-A:memory:enabled"), priv.values.has("tenant:tenant-B:memory:enabled"), pub.values.get("reports:latest")]).toEqual([false, true, "PUBLIC"]);
    expect(await tenantWriteEpoch(rt, "tenant-A")).not.toBe("0");
  });
  it("prevents an in-flight retry from resurrecting data after tenant deletion", async () => {
    const { priv, sec, rt } = mk(), oldEpoch = await tenantWriteEpoch(rt, "tenant-A"), createdAt = new Date(Date.now() - 1000).toISOString();
    expect(await putJob(rt, "tenant-A", "OLDREF", { status: "pending", createdAt }, oldEpoch)).toBe(true); await deleteTenantData(rt, "tenant-A");
    expect(await putJob(rt, "tenant-A", "OLDREF", { status: "complete", createdAt, completedAt: new Date().toISOString(), result: "MUST_NOT_RESURRECT" }, oldEpoch)).toBe(false);
    await expect(getJob(rt, "tenant-A", "OLDREF")).resolves.toBeNull(); expect([...priv.values.values()].join("\n")).not.toContain("MUST_NOT_RESURRECT");
    const newEpoch = await tenantWriteEpoch(rt, "tenant-A"); expect(newEpoch).not.toBe(oldEpoch); expect(await putJob(rt, "tenant-A", "NEWREF", { status: "complete", createdAt: new Date().toISOString(), result: "new-generation result" }, newEpoch)).toBe(true);
    await expect(getJob(rt, "tenant-A", "NEWREF")).resolves.toMatchObject({ result: "new-generation result" }); expect([...sec.values.values()].join("\n")).not.toContain("new-generation result");
  });
  it("fails closed on a dangling snapshot pointer instead of using direct fallback", async () => {
    const { pub, rt } = mk(); pub.values.set("snapshot:current", JSON.stringify({ run_id: "MISSING" })); pub.values.set("scores:latest", JSON.stringify([{ ticker: "STALE" }]));
    await expect(publicJson(rt, ["scores:latest"])).resolves.toBeNull();
  });
});
