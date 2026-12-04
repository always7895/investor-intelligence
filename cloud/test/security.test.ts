import { describe, expect, it } from "vitest";
import { decryptTenantJson, deriveTenantId, encryptTenantJson, lineAccessAllowed, lineAccessMode, tenantSecretsConfigured, verifyLineSignature } from "../src/security";

describe("security primitives", () => {
  it("accepts a valid LINE HMAC and rejects a modified body", async () => {
    const body = JSON.stringify({ events: [{ type: "message" }] }), secret = "EXAMPLE_TEST_CHANNEL_SECRET_NOT_REAL";
    const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const sig = btoa(String.fromCharCode(...new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(body)))));
    await expect(verifyLineSignature(body, sig, secret)).resolves.toBe(true); await expect(verifyLineSignature(`${body}x`, sig, secret)).resolves.toBe(false);
  });
  it("derives stable but distinct tenant identifiers", async () => {
    const secret = "EXAMPLE_TENANT_HASH_SECRET_NOT_REAL";
    const [a, a2, b] = await Promise.all([deriveTenantId({ type: "user", userId: "SYNTHETIC-A" }, secret), deriveTenantId({ type: "user", userId: "SYNTHETIC-A" }, secret), deriveTenantId({ type: "user", userId: "SYNTHETIC-B" }, secret)]);
    expect(a).toBe(a2); expect(a).not.toBe(b); expect(a).not.toContain("SYNTHETIC-A");
  });
  it("encrypts tenant data and refuses cross-tenant decryption", async () => {
    const secret = "EXAMPLE_TENANT_ENCRYPTION_KEY_NOT_REAL", envelope = await encryptTenantJson("tenant-A", { value: "synthetic-private-message" }, secret);
    expect(envelope).not.toContain("synthetic-private-message");
    await expect(decryptTenantJson<{ value: string }>("tenant-A", envelope, secret)).resolves.toEqual({ value: "synthetic-private-message" });
    await expect(decryptTenantJson("tenant-B", envelope, secret)).resolves.toBeNull();
  });
  it("requires both tenant secrets before shared-bot admission is operational", () => {
    expect(tenantSecretsConfigured({})).toBe(false); expect(tenantSecretsConfigured({ TENANT_HASH_SECRET: "hash-only" })).toBe(false); expect(tenantSecretsConfigured({ TENANT_HASH_SECRET: "hash-secret", TENANT_DATA_ENCRYPTION_KEY: "data-secret" })).toBe(true);
  });
  it("defaults invalid and former public modes to disabled", () => {
    for (const [env, mode] of [[{}, "disabled"], [{ LINE_ACCESS_MODE: "disabled" }, "disabled"], [{ LINE_ACCESS_MODE: "public" }, "disabled"], [{ LINE_ACCESS_MODE: "unexpected" }, "disabled"], [{ LINE_ACCESS_MODE: "allowlist" }, "allowlist"]] as const) expect(lineAccessMode(env)).toBe(mode);
  });
  it("admits only an HMAC-allowlisted direct user and always denies groups", async () => {
    const tenant = await deriveTenantId({ type: "user", userId: "SYNTHETIC-FRIEND" }, "EXAMPLE_TENANT_HASH_SECRET_NOT_REAL");
    expect(lineAccessAllowed({}, tenant, "user")).toBe(false); expect(lineAccessAllowed({ LINE_ACCESS_MODE: "allowlist", LINE_ALLOWED_TENANT_HASHES: tenant }, tenant, "user")).toBe(true);
    expect(lineAccessAllowed({ LINE_ACCESS_MODE: "allowlist", LINE_ALLOWED_TENANT_HASHES: tenant }, tenant, "group")).toBe(false);
    expect(lineAccessAllowed({ LINE_ACCESS_MODE: "allowlist", LINE_ALLOWED_TENANT_HASHES: "some-other-valid-hash-value-1234567890" }, tenant, "user")).toBe(false);
    expect(lineAccessAllowed({ LINE_ACCESS_MODE: "public", LINE_ALLOWED_TENANT_HASHES: tenant }, tenant, "user")).toBe(false);
  });
});
