// v3.5.3 (S16): with the flag OFF the builders print exactly what the live 3.5.2 release (14bfc4d, taken from git) prints: Top20 and company cards, byte for byte.
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { afterAll, beforeAll, beforeEach, afterEach, describe, expect, it, vi } from "vitest";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel } from "../src/v213/v345-view-models";
import { resetAdmissionToReal } from "./synthetic-option-admission";
import { fakeNow } from "./v352-world";
import { uxWorld } from "./v352-ux-world";

vi.mock("../src/v213/public-options-admission", async importOriginal => {
  const real = await importOriginal<typeof import("../src/v213/public-options-admission")>();
  return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) };
});
beforeEach(() => { resetAdmissionToReal(); fakeNow(); });
afterEach(() => { vi.useRealTimers(); });

const REPO = resolve(__dirname, "../..").replace(/[\\]/g, "/");
let dir = "", old: any;
beforeAll(async () => {
  dir = mkdtempSync(join(tmpdir(), "reader-14bfc4d-")).replace(/[\\]/g, "/");
  execFileSync("tar", ["-x", "-C", dir], { input: execFileSync("git", ["-C", REPO, "archive", "--format=tar", "14bfc4d", "cloud/src", "config"], { maxBuffer: 1 << 28 }) });
  old = await import(/* @vite-ignore */ pathToFileURL(join(dir, "cloud/src/v213/v345-view-models.ts")).href);
}, 120_000);
afterAll(() => { if (dir) rmSync(dir, { recursive: true, force: true }); });

describe("flag OFF: v3.5.3 equals 14bfc4d", () => {
  it("Top20 and company cards (with and without joined cards and ux = false) are byte-identical", async () => {
    const { top20, ux, shardOf } = await uxWorld();
    expect(JSON.stringify(buildTop20FlexFromViewModel(top20))).toBe(JSON.stringify(old.buildTop20FlexFromViewModel(top20)));
    expect(JSON.stringify(buildTop20FlexFromViewModel(top20, { ux: false } as any))).toBe(JSON.stringify(old.buildTop20FlexFromViewModel(top20, { ux: false })));
    for (const t of ["MU", "SNDK", "AAOI"]) {
      const { shard } = await shardOf(t);
      shard.cards[t] = ux.cards![t];
      expect(JSON.stringify(buildCompanyCardFromViewModel(shard, t, {})), t).toBe(JSON.stringify(old.buildCompanyCardFromViewModel(shard, t, {})));
    }
  });
});
