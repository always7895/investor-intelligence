import { expect, it } from "vitest"; import { uncoveredReason } from "../src/v213/options-products"; import { lookupMessages } from "../src/v213/v348-lookup"; import { clampW, parseV351CompanyDeepFor, sealedGlobalCard } from "../src/v213/v352-ux";
it("v12: width clamp, sealed global card, no self-referential hint, market names", () => {
  expect([clampW("Advanced Micro Devices", 6), clampW("台灣積體電路製造", 6)]).toEqual(["Advanced Mi…", "台灣積體電…"]);
  const dc = parseV351CompanyDeepFor({ schema: "V351_COMPANY_DEEP_VIEW_MODEL_V1", as_of: "2026-12-14", cards: { "NOVO-B.CO": { nm: "Novo Nordisk", mkt: "DK", yoy: 0.25, px: [612.4, "DKK", "2026-12-12"], ind_en: "Biotech", sr: { ar: "BIOTECH_PHARMA_MEDTECH", th: "EXPANSION_THESIS", ec: "NONE" } } } }, "NOVO-B.CO", Date.parse("2026-12-14T09:00:00Z"))!, t = JSON.stringify(sealedGlobalCard("NOVO-B.CO", dc));
  for (const s of ["Novo Nordisk", "+25", "DKK 612.4", "NOVO-B.CO 期權", "Serenity"]) expect(t).toContain(s);
  expect(t).not.toMatch(/分數|評分|目標價|score|"type":"text"[^{}]*"(?:width|height)"/i);
  expect(JSON.stringify(lookupMessages({ row: { s: "X.OL", a: [], n: "X", x: "OSE", c: "NOK", k: "NORWAY", i: null, cv: 1, src: "POOL" }, generatedAt: "2026-12-14T00:00:00Z" }))).not.toContain("Top20 公司");
  expect(uncoveredReason("X.OL", "NORWAY", "OSE")).toContain("在挪威（OSE）");
});
