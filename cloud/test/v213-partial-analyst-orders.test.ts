import { describe, expect, it } from "vitest";
import { parseBottleneckV3, buildBottleneckTop20Messages, buildBottleneckDetail, outlookTiles } from "../src/v213/bottleneck-v3";
import { doc, HOUR } from "./bottleneck-v3-fixture";
import actual from "../../tests/fixtures/partial-analyst-outlook.json";
const NOW = Date.parse(actual.generated_at);
function document() {
  const value = doc(NOW);
  (value.top[1] as any).outlook = structuredClone(actual.partial);
  return value;
}
// v3.5.5 (owner U2): analyst target prices, EPS estimates and the price scenarios built from them are withdrawn at the reader; the sealed records still validate.
const GONE = /(?<!非)目標價|EPS|分析師樣本不足|參考性低|位分析師/;
describe("partial analyst actual producer/publisher fields and historical order displays", () => {
  it("a partial analyst record (EPS and target only) still validates but shows no EPS, target or scenario", () => {
    const parsed = parseBottleneckV3(document(), NOW + HOUR)!;
    const detailFlex = JSON.stringify(buildBottleneckDetail(parsed, parsed.top[1]!.symbol, "flex"));
    const detailText = JSON.stringify(buildBottleneckDetail(parsed, parsed.top[1]!.symbol, "text"));
    expect(detailText).not.toMatch(GONE);
    expect(detailText).toContain("分析師共識情境（非訂單）：已撤回，不列推算");
    expect(detailFlex).toContain("瓶頸詳情");
    const topFlex = JSON.stringify(buildBottleneckTop20Messages(parsed, "flex"));
    expect(topFlex).toContain("瓶頸詳情 S1");
    expect(topFlex).not.toMatch(GONE);
    expect(JSON.stringify(buildBottleneckTop20Messages(parsed, "text"))).not.toMatch(GONE);
    expect(parsed.top[1]!.outlook!.scenarios).toEqual([]);
  });
  it("thin or sufficient analyst samples, all-thin and noncomputable rows: nothing of them is shown", () => {
    for (const outlook of [...actual.mixed, actual.all_thin, actual.no_basis]) {
      const value = document();(value.top[1] as any).outlook = structuredClone(outlook);
      const parsed = parseBottleneckV3(value,NOW+HOUR)!;expect(parsed).not.toBeNull();
      for (const style of ["flex", "text"] as const) {
        expect(JSON.stringify(buildBottleneckDetail(parsed,parsed.top[1]!.symbol,style)), style).not.toMatch(GONE);
        expect(JSON.stringify(buildBottleneckTop20Messages(parsed,style)), style).not.toMatch(GONE);
      }
    }
  });
  it("renders real publisher official references in text without inventing recognition horizons", () => {
    for (const [symbol,outlook] of Object.entries(actual.official)) {
      const value = document();value.top[1]!.symbol=symbol;(value.top[1] as any).outlook=structuredClone(outlook);
      const parsed = parseBottleneckV3(value,NOW+HOUR)!;expect(parsed).not.toBeNull();
      const textOutputs = [buildBottleneckTop20Messages(parsed,"text"),buildBottleneckDetail(parsed,symbol,"text")];
      for (const output of textOutputs) {
        const encoded=JSON.stringify(output);
        expect(encoded.includes(symbol === "APLD" ? "初始租期約 US$36B" : "長期投資等級客戶承諾約 US$40B")).toBe(true);
        expect(encoded).not.toContain("\\u");
      }
      // V25's compact Flex cards route complete publisher clauses through the existing text action.
      expect(JSON.stringify(buildBottleneckTop20Messages(parsed,"flex"))).toContain(`瓶頸詳情 ${symbol}`);
      expect(JSON.stringify(buildBottleneckDetail(parsed,symbol,"flex"))).toContain("瓶頸詳情");
      for (const horizon of [outlook.order_forecast.m6,outlook.order_forecast.m12]) {
        expect(horizon.status).toBe("UNAVAILABLE");expect("basis" in horizon).toBe(false);
      }
    }
  });
  it("a negative-baseline EPS record still validates and shows no EPS figure", () => {
    const value = document();(value.top[1] as any).outlook = structuredClone(actual.loss);
    const parsed = parseBottleneckV3(value, NOW + HOUR)!;
    expect(parsed).not.toBeNull();expect(JSON.stringify(buildBottleneckDetail(parsed, parsed.top[1]!.symbol))).not.toMatch(/EPS|未推算成長/);
  });
  it("rejects forged partial fields, counts, source clocks and scenarios", () => {
    const mutations = [
      (o: any) => o.consensus.asof = "2026-10-24", (o: any) => o.consensus.asof = "2026-10-22",
      (o: any) => o.consensus.asof = "2026-02-30", (o: any) => o.consensus.target_analysts = 1.5,
      (o: any) => o.consensus.target_mean = -1, (o: any) => o.consensus.eps_analysts = 0,
      (o: any) => { o.consensus.eps_fy0 = -2; }, (o: any) => o.scenarios[0].change = 999,
      (o: any) => o.consensus.source_url = "https://unreviewed.example/analysis",
    ];
    for (const mutate of mutations) { const value = document();mutate((value.top[1] as any).outlook);expect(parseBottleneckV3(value, NOW + HOUR)).toBeNull(); }
  });
  it("admits actual publisher sanitized order clocks without losing sibling consensus", () => {
    for (const row of actual.order_clocks) {
      const value = document();(value.top[1] as any).outlook = structuredClone(row.outlook);
      const parsed = parseBottleneckV3(value,NOW+HOUR)!;expect(parsed).not.toBeNull();
      expect(parsed.top[1]!.outlook!.consensus!.target_mean).toBeNull();   // withdrawn at the reader, the sibling consensus record is still admitted
      expect(!!parsed.top[1]!.outlook!.orders).toBe(["2026-10-23","2021-04-03"].includes(row.input as string));
    }
  });
  it("labels 2021/2023 RPO as historical across card/text/detail instead of current orders", () => {
    for (const asof of ["2021-04-03", "2023-05-31"]) {
      const value = doc(NOW);(value.top[1] as any).outlook.orders.as_of = asof;
      const parsed = parseBottleneckV3(value, NOW + HOUR)!;
      expect(outlookTiles(parsed, parsed.top[1]!)[0]![0]).toBe("歷史披露（已過期）");
      for (const output of [buildBottleneckTop20Messages(parsed, "flex"), buildBottleneckTop20Messages(parsed, "text"), buildBottleneckDetail(parsed, parsed.top[1]!.symbol)]) {
        expect(JSON.stringify(output)).toContain("歷史披露");expect(JSON.stringify(output)).toContain("不作目前訂單／預測");
      }
    }
  });
  it("keeps the existing200day boundary and refuses future or malformed source days", () => {
    for (const age of [200, 201]) {
      const value = doc(NOW);(value.top[1] as any).outlook.orders.as_of = new Date(NOW - age * 86400000).toISOString().slice(0, 10);
      const parsed = parseBottleneckV3(value, NOW + HOUR)!;
      expect(outlookTiles(parsed, parsed.top[1]!)[0]![0]).toBe(age === 200 ? "現有訂單" : "歷史披露（已過期）");
    }
    for (const asof of ["2026-10-24", "2026-02-30", null]) { const value = doc(NOW);(value.top[1] as any).outlook.orders.as_of = asof;expect(parseBottleneckV3(value,NOW+HOUR)).toBeNull(); }
  });
});

// BEGIN ACTUAL OVERFLOW FIXTURE
const overflowCases = [
  {
    "label": "EPS_OVERFLOW",
    "outlook": {
      "orders": null,
      "consensus": {
        "revenue_fy0": null,
        "revenue_fy1": null,
        "revenue_growth": null,
        "revenue_analysts": null,
        "eps_fy0": 1e-308,
        "eps_fy1": 10.0,
        "eps_growth": null,
        "eps_analysts": 5.0,
        "target_mean": 125.0,
        "target_analysts": 4.0,
        "price": 100.0,
        "target_upside": 0.25,
        "source": "Yahoo Finance analyst estimates (unofficial)",
        "source_url": "https://finance.yahoo.com/quote/SYNTH/analysis",
        "asof": "2026-10-23"
      },
      "scenarios": [
        {
          "kind": "ANALYST_TARGET",
          "change": 0.25
        }
      ],
      "consensus_second": null
    }
  },
  {
    "label": "TARGET_OVERFLOW",
    "outlook": {
      "orders": null,
      "consensus": {
        "revenue_fy0": null,
        "revenue_fy1": null,
        "revenue_growth": null,
        "revenue_analysts": null,
        "eps_fy0": 2.0,
        "eps_fy1": 3.0,
        "eps_growth": 0.5,
        "eps_analysts": 5.0,
        "target_mean": 125.0,
        "target_analysts": 4.0,
        "price": 1e-308,
        "target_upside": null,
        "source": "Yahoo Finance analyst estimates (unofficial)",
        "source_url": "https://finance.yahoo.com/quote/SYNTH/analysis",
        "asof": "2026-10-23"
      },
      "scenarios": [
        {
          "kind": "EPS_CONSTANT_PE",
          "change": 0.5
        }
      ],
      "consensus_second": null
    }
  }
];
// END ACTUAL OVERFLOW FIXTURE

describe("actual producer/publisher derived-ratio overflow", () => {
  it.each(overflowCases)("admits the record and shows no EPS or target in $label across public callers", ({ label, outlook }) => {
    const value = document();
    (value.top[1] as any).outlook = structuredClone(outlook);
    const parsed = parseBottleneckV3(value, NOW + HOUR)!;
    expect(parsed).not.toBeNull();
    const entry = parsed.top[1]!;
    expect(entry.outlook!.consensus).toEqual({ ...outlook.consensus, eps_fy0: null, eps_fy1: null, eps_growth: null, eps_analysts: null, target_mean: null, target_analysts: null, target_upside: null });
    expect(entry.outlook!.scenarios).toEqual([]);
    const topText = buildBottleneckTop20Messages(parsed, "text").map((message: any) => message.text ?? "").join("\n");
    const detailText = JSON.stringify(buildBottleneckDetail(parsed, entry.symbol, "text"));
    for (const encoded of [JSON.stringify(topText), detailText, JSON.stringify(buildBottleneckTop20Messages(parsed, "flex")), JSON.stringify(buildBottleneckDetail(parsed, entry.symbol, "flex"))]) {
      expect(encoded).not.toMatch(GONE);
      expect(encoded).not.toContain("Infinity");
      expect(encoded).not.toContain("NaN");
    }
    expect(detailText).toContain("瓶頸詳情");
  });

  it.each(overflowCases)("still refuses finite mismatches, arbitrary null and transmitted nonfinite values in $label", ({ label, outlook }) => {
    const finiteKey = label === "EPS_OVERFLOW" ? "target_upside" : "eps_growth";
    const overflowKey = label === "EPS_OVERFLOW" ? "eps_growth" : "target_upside";
    const mutations: Array<(outlook: any) => void> = [
      o => o.consensus[finiteKey] = 0.123,
      o => { o.consensus[finiteKey] = null; o.scenarios = []; },
      o => o.consensus[overflowKey] = 0,
      o => o.consensus[overflowKey] = Infinity,
      o => o.consensus[overflowKey] = -Infinity,
      o => o.consensus[overflowKey] = NaN,
      o => o.consensus[finiteKey] = Infinity,
      o => o.consensus.eps_fy0 = Infinity,
      o => o.consensus.eps_fy1 = NaN,
      o => o.consensus.price = Infinity,
      o => o.consensus.target_mean = Infinity,
      o => o.consensus.eps_analysts = 0,
      o => o.consensus.target_analysts = 1.5,
      o => o.consensus.source_url = "https://unreviewed.example/analysis",
      o => o.consensus.asof = "2026-10-24",
      o => o.scenarios.push({ kind: label === "EPS_OVERFLOW" ? "EPS_CONSTANT_PE" : "ANALYST_TARGET", change: 1 }),
    ];
    for (const mutate of mutations) {
      const value = document();
      const bad = structuredClone(outlook);
      mutate(bad);
      (value.top[1] as any).outlook = bad;
      expect(parseBottleneckV3(value, NOW + HOUR)).toBeNull();
    }
  });
});
