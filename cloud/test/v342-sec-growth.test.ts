import { afterEach,beforeEach,describe,expect,it,vi } from "vitest";
import { existsSync, readFileSync } from "node:fs";
import { resolve,join } from "node:path";
import { parseQuery } from "../src/core";
import { clearVerifiedLazyBodies } from "../src/v213/public-snapshot";
import { parseV342SecGrowth,readV342Sealed,v342SecLineAnswer } from "../src/v213/v342-sec-growth";
import { broadcastV342Sec } from "../src/v213/v342-broadcast";
import v342Worker from "../src/v213/v342-production-worker";
import { asKv, MemoryKv } from "./fake-kv";

const receipts=resolve(process.cwd(),"../../receipts");
// Environment-only: the B37/B38 receipts live in the (absent) scratch folder two levels above cloud/; skip when missing.
const HAS_RECEIPTS=existsSync(join(receipts,"b37-e2e-cycle-2-kv.json"));
const stored=(HAS_RECEIPTS?JSON.parse(readFileSync(join(receipts,"b37-e2e-cycle-2-kv.json"),"utf8")).objects:{"snapshot:current":"{}"}) as Record<string,string>;
const pointer=JSON.parse(stored["snapshot:current"]!);
const source=(HAS_RECEIPTS?JSON.parse(stored["snapshot:"+pointer.run_id+":v213:top20-report:latest"]!):{}) as Record<string,any>;
function envFrom(data:Record<string,string>=stored){
 const kv=new MemoryKv();
 for(const [key,raw] of Object.entries(data))kv.values.set(key,raw);
 return {PUBLIC_CACHE:asKv(kv),V342_OFFLINE_PREVIEW_ONLY:"false",V21_SCHEDULED_PUSH_ENABLED:"false"} as any;
}
function textOf(result:any):string{
 return typeof result==="string"?result:Array.isArray(result)?result.map(x=>x.text??JSON.stringify(x)).join("\n"):"";
}
beforeEach(()=>{
 vi.useFakeTimers({toFake:["Date"]});
 vi.setSystemTime(new Date(source.generated_at));
});
afterEach(()=>{vi.useRealTimers();vi.restoreAllMocks();});
describe.skipIf(!HAS_RECEIPTS)("v3.4.2 installed B37 published=true SEC reader",()=>{
 it("accepts source-qualified screened SEC cohort with published=true and no invented market quote",()=>{
  const doc=parseV342SecGrowth(source);
  expect(doc).not.toBeNull();
  expect(doc?.published).toBe(true);
  expect(doc?.publication_status).toBe("QUALIFIED");
  expect(doc?.coverage.screened_symbol_count).toBe(61);
  expect(doc?.coverage.sec_listing_identity_count).toBeGreaterThanOrEqual(20);
  expect(doc?.coverage.sec_listing_identity_count).toBeLessThanOrEqual(40);
  expect(doc?.coverage.annual_two_period_sec_bound_count).toBeGreaterThanOrEqual(20);
  expect(doc?.coverage.annual_two_period_sec_bound_count).toBeLessThanOrEqual(40);
  expect(doc?.ranks).toHaveLength(20);
  expect(doc?.records).toEqual(doc?.ranks);
  expect(doc?.ranks.every(row=>row.last_price===null&&row.quote_date===null&&row.market_cap===null)).toBe(true);
 });
 it("refuses tampered price, false published flag, incomplete records and stale source clock",()=>{
  const a=structuredClone(source);
  a.ranks[0].last_price=100;
  expect(parseV342SecGrowth(a)).toBeNull();
  a.ranks[0].last_price=null;
  a.published=false;
  expect(parseV342SecGrowth(a)).toBeNull();
  a.published=true;
  a.records=a.records.slice(1);
  expect(parseV342SecGrowth(a)).toBeNull();
  a.records=structuredClone(a.ranks);
  a.coverage.sec_annual_retrieved_at="2020-01-01T00:00:00Z";
  expect(parseV342SecGrowth(a)).toBeNull();
 });
 it("actual sealed reader and Top20 / company work without offline preview switch",async()=>{
  clearVerifiedLazyBodies();
  const env=envFrom();
  const report=await readV342Sealed(env);
  expect(report).not.toBeNull();
  const ranking=textOf(await v342SecLineAnswer(env,parseQuery("Top20")));
  expect(ranking).toContain("SEC 財報成長 Top20");
  expect(ranking).toContain("無報價");
  const company=textOf(await v342SecLineAnswer(env,parseQuery("Top20 公司 "+report!.ranks[0]!.ticker)));
  expect(company).toContain("SEC 公司分析");
  expect(company).toContain("年度營收 YoY");
 });
 it("verified seal tamper causes unavailable, never model or legacy price fallback",async()=>{
  const key="snapshot:"+pointer.run_id+":v213:top20-report:latest";
  const bad={...stored,[key]:stored[key]+" "};
  const env=envFrom(bad);
  expect(await readV342Sealed(env)).toBeNull();
  const unavailable=textOf(await v342SecLineAnswer(env,parseQuery("Top20")));
  expect(unavailable).toContain("尚未取得有效封存");
 });
 it("broadcast remains disabled under preserved production setting false",async()=>{
  const res=await broadcastV342Sec(envFrom(),"morning");
  expect(res.status).toBe("disabled");
  expect(res.sent).toBe(0);
 });
 it("new production health truthfully declares on-switch and no model",async()=>{
  const env=envFrom();
  const res=await v342Worker.fetch(new Request("https://unit.test.invalid/health"),env,{} as ExecutionContext);
  const health=await res.json() as any;
  expect(health.owner_only).toBe(true);
  expect(health.free_form_qa_enabled).toBe(false);
  expect(health.runtime_publication_supported).toBe(true);
  expect(health.broadcast_enabled).toBe(false);
  const forbidden=await v342Worker.fetch(new Request("https://unit.test.invalid/v213/admin/free-relay-route",{method:"POST"}),env,{} as ExecutionContext);
  expect(forbidden.status).toBe(410);
 });
});
