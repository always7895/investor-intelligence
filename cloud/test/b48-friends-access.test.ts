import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createHmac } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import v342 from "../src/v213/v342-production-worker";
import { FRIEND_A, OWNER_USER, lineFixture } from "./line-all-friends-fixture";

// Environment-only: the B37/B38 receipts live in the (absent) scratch folder two levels above cloud/; skip when missing.
const RECEIPT = join(resolve(process.cwd(),"../../receipts"),"b38-e2e-cycle-1-kv.json");
const HAS_RECEIPTS = existsSync(RECEIPT);
const snapshot = (HAS_RECEIPTS ? JSON.parse(readFileSync(RECEIPT,"utf8")).objects : {"snapshot:current":"{}"}) as Record<string,string>;
const pointer = JSON.parse(snapshot["snapshot:current"]!);
const report = (HAS_RECEIPTS ? JSON.parse(snapshot["snapshot:"+pointer.run_id+":v213:top20-report:latest"]!) : {generated_at:"",ranks:[]}) as {generated_at:string;ranks:{ticker:string}[]};
type Fixture=Awaited<ReturnType<typeof lineFixture>>;
let current: Fixture|undefined;
let next=0;
async function open(mode?: string,ownerPaired=true,gate=true):Promise<Fixture>{
 current?.restore();
 const f=await lineFixture({mode,ownerPaired,gate:gate?{}:false,env:{
  V342_SEC_ONLY_MODE:"true", V213_COMPACT_QA_ENABLED:"false", GENERAL_QA_ENABLED:"false",
  FREE_RELAY_ENABLED:"false",V21_SCHEDULED_PUSH_ENABLED:"false"
 }});
 for (const [k,v] of Object.entries(snapshot))f.publicKv.values.set(k,v);
 current=f;
 return f;
}
async function webhook(f:Fixture,userId:string,message:string,kind:"valid"|"invalid"|"absent"="valid",sourceType="user"){
 const replyToken="B48_TEST_REPLY_"+(++next);
 const body=JSON.stringify({events:[{type:"message",webhookEventId:"B48_TEST_EVENT_"+next,
  timestamp:Date.now(),source:sourceType==="user"?{type:"user",userId}:{type:sourceType,groupId:"B48_SYNTHETIC_GROUP"},
  replyToken,message:{id:"B48_SYNTHETIC_MESSAGE_"+next,type:"text",text:message}}]});
 const h:Record<string,string>={};
 if(kind==="valid")h["x-line-signature"]=createHmac("sha256",String(f.env.LINE_CHANNEL_SECRET)).update(body).digest("base64");
 if(kind==="invalid")h["x-line-signature"]="NOT_A_VALID_SIGNATURE";
 const tasks:Promise<unknown>[]=[];
 const ctx={waitUntil(p:Promise<unknown>){tasks.push(p);}} as unknown as ExecutionContext;
 const result=await v342.fetch(new Request("https://b48.synthetic.invalid/webhook",{method:"POST",headers:h,body}),
  f.env as never,ctx);
 for(let checked=0;checked<tasks.length;){checked=tasks.length;await Promise.all(tasks);}
 return {result,reply:f.replies.find(r=>r.token===replyToken)?.text??null};
}
beforeEach(()=>{next=0;vi.useFakeTimers({toFake:["Date"]});vi.setSystemTime(new Date(report.generated_at));});
afterEach(()=>{current?.restore();current=undefined;vi.restoreAllMocks();vi.unstubAllGlobals();vi.useRealTimers();});

describe.skipIf(!HAS_RECEIPTS)("B48 preserved B8.2 all_friends access on the REAL v342 Worker",()=>{
 it("validly signed friend Top20 and company card use the sealed SEC source with zero KV writes",async()=>{
  const f=await open("all_friends");
  const before=f.writes();
  const top=await webhook(f,FRIEND_A,"Top20");
  const company=await webhook(f,FRIEND_A,"Top20 公司 "+report.ranks[0]!.ticker);
  expect(top.result.status).toBe(200);
  expect(top.reply).toContain("SEC 財報成長 Top20");
  expect(top.reply).toContain("無報價");
  expect(company.reply).toContain("SEC 公司分析");
  expect(company.reply).toContain("無報價");
  expect(f.writes()).toBe(before);
  expect(f.prompts).toHaveLength(0);
  expect(f.urls.some(x=>x.endsWith("/push"))).toBe(false);
  expect(f.gate?.calls.some(x=>x.action==="admit")).toBe(true);
 });
 it("all_friends unknown/unpaired direct-chat friend still gets public SEC Top20, not owner privileges",async()=>{
  const f=await open("all_friends",false);
  const before=f.writes();
  const top=await webhook(f,FRIEND_A,"Top20");
  expect(top.reply).toContain("SEC 財報成長 Top20");
  const deny=await webhook(f,FRIEND_A,"通知狀態");
  expect(deny.reply).toContain("僅限服務擁有者");
  expect(f.writes()).toBe(before);
 });
 it("unrecognized friend questions never touch free-form Q&A, even with a model binding",async()=>{
  const f=await open("all_friends");
  const before=f.writes();
  const result=await webhook(f,FRIEND_A,"請預測我的股票明天會漲多少");
  expect(result.reply).toContain("自由問答已停用");
  expect(f.prompts).toHaveLength(0);
  expect(f.writes()).toBe(before);
 });
 it.each([undefined,"owner_only","ALL_FRIENDS"," all_friends"])("mode %j denies nonowner silently; owner can still read SEC",async mode=>{
  const f=await open(mode);
  const before=f.writes();
  expect((await webhook(f,FRIEND_A,"Top20")).reply).toBeNull();
  expect(f.writes()).toBe(before);
  expect((await webhook(f,OWNER_USER,"Top20")).reply).toContain("SEC 財報成長 Top20");
 });
 it("missing/invalid raw signature is refused before any DO, KV or reply",async()=>{
  const f=await open("all_friends");
  const before=f.writes();
  for(const kind of ["absent","invalid"] as const){
   const bad=await webhook(f,FRIEND_A,"Top20",kind);
   expect(bad.result.status).toBe(401);
   expect(bad.reply).toBeNull();
  }
  expect(f.writes()).toBe(before);
  expect(f.gate?.calls).toHaveLength(0);
 });
 it("group requests cannot use friends path; no KV, DO or LINE traffic",async()=>{
  const f=await open("all_friends");
  const before=f.writes();
  const bad=await webhook(f,FRIEND_A,"Top20","valid","group");
  expect(bad.reply).toBeNull();
  expect(f.writes()).toBe(before);
  expect(f.gate?.calls).toHaveLength(0);
 });
 it("unbound friend gate refuses friend requests before SEC read or KV writes",async()=>{
  const f=await open("all_friends",true,false);
  const before=f.writes();
  expect((await webhook(f,FRIEND_A,"Top20")).reply).toContain("服務目前忙碌");
  expect(f.writes()).toBe(before);
  expect(f.prompts).toHaveLength(0);
 });
 it("health reports effective all_friends or owner_only (read-only); scheduled broadcast stays disabled",async()=>{
  for(const mode of ["all_friends","owner_only",undefined]){
   const f=await open(mode);
   const before=f.writes();
   const h=await v342.fetch(new Request("https://b48.synthetic.invalid/health"),f.env as never,{waitUntil(){}} as unknown as ExecutionContext);
   const data=await h.json() as Record<string,unknown>;
   expect(data.line_access_mode).toBe(mode==="all_friends"?"all_friends":"owner_only");
   expect(data.owner_only).toBe(mode!=="all_friends");
   expect(data.free_form_qa_enabled).toBe(false);
   const pending:Promise<unknown>[]=[];
   await v342.scheduled({cron:"0 2 * * *",scheduledTime:Date.now()} as ScheduledController,
    f.env as never,{waitUntil(p:Promise<unknown>){pending.push(p);}} as unknown as ExecutionContext);
   await Promise.all(pending);
   expect(f.writes()).toBe(before);
   expect(f.urls.some(x=>x.endsWith("/push"))).toBe(false);
  }
 });
 it("unsigned administrative test-push aliases remain 401 without side effects in friend mode",async()=>{
  const f=await open("all_friends");
  for(const route of ["/v21/admin/test-push","/v213/admin/test-push"]){
   const before=f.writes();
   const res=await v342.fetch(new Request("https://b48.synthetic.invalid"+route,{method:"POST",body:"{}"}),
    f.env as never,{waitUntil(){}} as unknown as ExecutionContext);
   expect(res.status).toBe(401);
   expect(f.writes()).toBe(before);
  }
  expect(f.urls.some(x=>x.endsWith("/push"))).toBe(false);
 });
});
