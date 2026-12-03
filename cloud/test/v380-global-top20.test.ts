import { describe, expect, it } from "vitest";
import denylist from "../../config/denylist-v1.json";
import { assertLineMessages } from "../src/line-messages";
import { parseV345Top20ViewModel, sealedReportSha, VM_TOP20_KEY, type V345Top20ViewModel } from "../src/v213/v345-view-models";
import { buildTop20UxBubbles, buildTop20UxMessages, V352_COMPANY_USAGE_TEXT, V352_FREE_FORM_REPLY } from "../src/v213/v352-ux";
import { buildV342MenuMessages, buildV342SystemStatusMessages, V342_HELP_TEXT } from "../src/v213/v342-menu";
import { V342_NO_FREE_FORM_REPLY } from "../src/v213/v342-sec-growth";
import { NOW, sealedEnvWithViewModels } from "./v345-vm-fixture";
import { pinPublicSnapshot as pin } from "../src/v213/public-snapshot";

const BANNED = denylist.words.map(w => new RegExp(w));

describe("v3.8.0 global Serenity Top20 additive block (gt20)", () => {
  it("validates valid gt20, drops malformed gt20 without failing the view model, and renders denylist-clean global leaders", async () => {
    const env = await sealedEnvWithViewModels({});
    const view = await pin(env);
    const rawVm = (await (view as any).json([VM_TOP20_KEY])) as Record<string, unknown>;
    const sha = (await sealedReportSha(view as any))!;

    const validGt20 = {
      v: 1,
      asof: "2026-12-01",
      cov: [14935, 680, 42, 26, 8],
      mkts: { US: 15, KR: 2, TW: 2, JP: 1 },
      rows: [
        [1, "MU", "US", 3.79, "BOTTLENECK_THESIS", "NONE", "COMMERCIAL_VALIDATION", "記憶體"],
        [2, "000660.KS", "KR", 0.95, "BOTTLENECK_THESIS", "NONE", "COMMERCIAL_VALIDATION", "記憶體"],
        [3, "3661.TW", "TW", 0.58, "HYBRID", "NONE", "EARLY_VALIDATION", "客製晶片"],
      ],
    };

    const parsed = parseV345Top20ViewModel({ ...structuredClone(rawVm), gt20: validGt20 }, sha, NOW);
    expect(parsed).not.toBeNull();
    expect(parsed!.gt20?.mkts).toEqual({ US: 15, KR: 2, TW: 2, JP: 1 });

    const msgs = buildTop20UxMessages(parsed!, {});
    assertLineMessages(msgs);
    const bubbles = buildTop20UxBubbles(parsed!, {});
    const serialized = JSON.stringify(bubbles);
    expect(serialized).toContain("全球動態 Top20（Serenity 嚴格標準，2026-12-01）");
    expect(serialized).toContain("全球 14,935 檔掃描");
    expect(serialized).toContain("000660.KS");
    expect(serialized).toContain("3661.TW");
    for (const re of BANNED) {
      expect(re.test(serialized), `banned pattern ${re}`).toBe(false);
    }
    const headTexts: string[] = [];
    const walk = (n: unknown): void => {
      if (Array.isArray(n)) n.forEach(walk);
      else if (n && typeof n === "object") {
        const o = n as Record<string, unknown>;
        if (o.type === "text" && typeof o.text === "string") headTexts.push(o.text);
        for (const [k, v] of Object.entries(o)) if (k !== "action" && k !== "uri") walk(v);
      }
    };
    walk(bubbles[0]);
    const headJoined = headTexts.join("\n");
    expect(/N\/A|待補|待確認|\bundefined\b|\bNaN\b|\bnull\b/.test(headJoined)).toBe(false);
    expect(/\b[A-Z][A-Z0-9]{1,}(?:_[A-Z0-9]+)+\b/.test(headJoined)).toBe(false);

    // Malformed gt20 must be dropped cleanly without rejecting the sealed Top20 view model
    const parsedBad = parseV345Top20ViewModel(
      { ...structuredClone(rawVm), gt20: { v: 1, asof: "bad-date", cov: [1], mkts: {}, rows: [] } },
      sha,
      NOW,
    );
    expect(parsedBad).not.toBeNull();
    expect(parsedBad!.gt20).toBeUndefined();

    // Older seals without gt20 remain valid, omit the global line, and keep original coverage ending
    const parsedOld = parseV345Top20ViewModel(structuredClone(rawVm), sha, NOW) as V345Top20ViewModel;
    expect(parsedOld).not.toBeNull();
    const oldBubbles = JSON.stringify(buildTop20UxBubbles(parsedOld, {}));
    expect(oldBubbles).not.toContain("全球動態 Top20");
    expect(oldBubbles).toContain("不代表整個美國股市。");
  });

  it("uses refreshed v3.8.0 global dynamic copy across menu, help, status, free-text, and usage strings", () => {
    const samples = [
      V342_HELP_TEXT,
      V352_COMPANY_USAGE_TEXT,
      V352_FREE_FORM_REPLY,
      V342_NO_FREE_FORM_REPLY,
      JSON.stringify(buildV342MenuMessages(false)),
      JSON.stringify(buildV342MenuMessages(true)),
      JSON.stringify(buildV342SystemStatusMessages({
        version: "3.8.0",
        secStatus: "已封存有效",
        secGeneratedAt: "2026-12-03T08:00:00Z",
        macroStatus: "已封存有效",
        macroAsOf: "2026-12-03",
        optionsStatus: "已封存有效",
        optionsAsOf: "2026-12-03T07:55:00Z",
      }, false)),
      JSON.stringify(buildV342SystemStatusMessages({
        version: "3.8.0",
        secStatus: "已封存有效",
        secGeneratedAt: "2026-12-03T08:00:00Z",
        macroStatus: "已封存有效",
        macroAsOf: "2026-12-03",
        optionsStatus: "已封存有效",
        optionsAsOf: "2026-12-03T07:55:00Z",
      }, true)),
    ];
    for (const s of samples) {
      expect(s).not.toContain("原始 13 層");
      expect(s).not.toContain("v2.1.3");
      for (const re of BANNED) {
        expect(re.test(s), `banned pattern ${re}`).toBe(false);
      }
    }
    expect(V352_FREE_FORM_REPLY).toContain("全球動態成長榜");
    expect(JSON.stringify(buildV342MenuMessages(false))).toContain("全球動態觀察池");
    expect(JSON.stringify(buildV342MenuMessages(false))).toContain("不自動下單");
    expect(JSON.stringify(buildV342MenuMessages(false))).toContain("不提供價格預測");
    expect(JSON.stringify(buildV342SystemStatusMessages({
      version: "3.8.0", secStatus: "已封存有效", secGeneratedAt: null,
      macroStatus: "已封存有效", macroAsOf: null, optionsStatus: "已封存有效", optionsAsOf: null,
    }, false))).toContain("全球動態 Top20 封存");
  });
});
