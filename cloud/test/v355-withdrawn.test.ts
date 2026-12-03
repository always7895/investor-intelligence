// v3.5.5 (S19, owner decision U2): analyst target prices, EPS scenarios, 「爆發力」 and every other forecast price or score figure are withdrawn on every path.
// L3 proof: every entry the live Worker router can reach (v342SecLineAnswer and the cards, text answers and constants behind it) and the legacy bottleneck product
// (unreachable from the v342 router, but withdrawn on every path) render with none of the words below. 「非目標價」 is a disclaimer and stays.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { buildCompanyCardFromViewModel, buildTop20FlexFromViewModel } from "../src/v213/v345-view-models";
import { buildV342Top20FlexMessages } from "../src/v213/v342-top20-card";
import { V342_NO_FREE_FORM_REPLY, buildV342Top20Messages, formatV342Company, readV342Sealed, v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { V342_COMPANY_USAGE_TEXT, V342_HELP_TEXT, buildV342MenuMessages } from "../src/v213/v342-menu";
import { V352_COMPANY_USAGE_TEXT, V352_FREE_FORM_REPLY } from "../src/v213/v352-ux";
import { buildMacroTop5OverviewText } from "../src/v213/macro-industry-product";
import { buildEducationalStrategyFlex, buildEducationalStrategyText } from "../src/v213/educational-options";
import { resetAdmissionToReal } from "./synthetic-option-admission";
import { fakeNow, macroMessages, macroOverview, world351 } from "./v352-world";
import { uxWorld } from "./v352-ux-world";

vi.mock("../src/v213/public-options-admission", async importOriginal => {
  const real = await importOriginal<typeof import("../src/v213/public-options-admission")>();
  return { ...real, admitPublicOption: vi.fn(real.admitPublicOption) };
});
beforeEach(() => { resetAdmissionToReal(); fakeNow(); });
afterEach(() => { vi.useRealTimers(); });

/** The owner's banned list (S19 L3). Counts are per word, after the disclaimer 「非目標價」 is set aside. */
const BANNED = ["目標價", "EPS 情境", "爆發力", "成長分", "機會分", "分數", "評分", "熊", "牛"] as const;
const counts = (text: string) => Object.fromEntries(BANNED.map(w => [w, text.replaceAll("非目標價", "").split(w).length - 1]));
const flat = (v: unknown) => typeof v === "string" ? v : JSON.stringify(v);
const clean = (name: string, v: unknown) => { expect(counts(flat(v)), name).toEqual(Object.fromEntries(BANNED.map(w => [w, 0]))); };

describe("live router entries render none of the banned words (flag OFF and ON)", () => {
  it("the Worker answers for every command of the menu, both flag states", async () => {
    const { env } = await world351();
    const asks = ["Top20", "Top20 文字", "Top20 公司 MU", "Top20 公司 MU 文字", "MU", "瓶頸詳情 MU", "MU 詳情", "公司", "選單", "選單 文字", "系統狀態", "宏觀產業分析", "產業爆發榜",
      "當輪產業分布", "宏觀資料說明", "潛力榜", "訂單實現榜", "潛力報告 MU", "TOP5產業總覽"];
    for (const flag of [undefined, "0", "1"]) for (const q of asks) {
      const out = await v342SecLineAnswer({ ...env, ...(flag ? { V352_UX: flag } : {}) } as any, { normalized: q, raw: q } as any);
      clean(`${q} / V352_UX=${flag}`, out);
    }
  });

  it("cards, text answers and constants", async () => {
    const { env, top20 } = await world351();
    const sealed = (await readV342Sealed(env))!;
    clean("legacy flex", buildV342Top20FlexMessages(sealed));
    clean("top20 text", buildV342Top20Messages(sealed));
    clean("top20 text ux", buildV342Top20Messages(sealed, true));
    for (const t of ["MU", "NVDA", "ZZZZ"]) { clean(`company text ${t}`, formatV342Company(sealed, t)); clean(`company text ux ${t}`, formatV342Company(sealed, t, true)); }
    const { top20: uxTop, ux, shardOf } = await uxWorld();
    clean("top20 flex OFF", buildTop20FlexFromViewModel(top20));
    clean("top20 flex ON", buildTop20FlexFromViewModel(uxTop, { ux }));
    for (const t of ["MU", "SNDK", "ALAB", "AAOI", "NVDA", "BE", "MTSI"]) {
      const { shard } = await shardOf(t);
      shard.cards[t] = ux.cards![t];
      clean(`company card OFF ${t}`, buildCompanyCardFromViewModel(shard, t, {}));
      clean(`company card ON ${t}`, buildCompanyCardFromViewModel(shard, t, { ux }));
    }
    clean("macro flex", macroMessages());
    clean("macro text", buildMacroTop5OverviewText(macroOverview()));
    clean("menu flex", buildV342MenuMessages(false));
    clean("menu text", buildV342MenuMessages(true));
    for (const [name, v] of Object.entries({ V342_HELP_TEXT, V342_NO_FREE_FORM_REPLY, V342_COMPANY_USAGE_TEXT, V352_COMPANY_USAGE_TEXT, V352_FREE_FORM_REPLY })) clean(name, v);
    clean("educational flex", buildEducationalStrategyFlex());
    clean("educational text", buildEducationalStrategyText());
  });
});

