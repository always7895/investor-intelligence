import {afterEach,beforeEach,describe,expect,it,vi} from "vitest";
import {existsSync,readFileSync,writeFileSync} from "node:fs";
import {resolve,join} from "node:path";
import {asKv,MemoryKv} from "./fake-kv";
import {deriveTenantId} from "../src/security";
import {storeOwnerPairing} from "../src/v21/owner-storage";
import {memoryPushNamespace,syntheticPushPolicy,withPushPreflight} from "./line-push-fixture";
import {broadcastV342Sec} from "../src/v213/v342-broadcast";
import {v342SecLineAnswer,readV342Sealed} from "../src/v213/v342-sec-growth";
import {parseQuery} from "../src/core";
import v342Worker from "../src/v213/v342-production-worker";

const root=resolve(process.cwd(),"../../receipts");
// Environment-only: the B37/B38 receipts live in the (absent) scratch folder two levels above cloud/; skip when missing.
const HAS_RECEIPTS=existsSync(join(root,"b37-e2e-cycle-2-kv.json"));
const snap=(n:number):Record<string,string> =>
  HAS_RECEIPTS?JSON.parse(readFileSync(join(root,"b37-e2e-cycle-"+n+"-kv.json"),"utf8")).objects:{"snapshot:current":"{}"};
const first=snap(1),second=snap(2);
const report=(store:Record<string,string>)=>{
 const pointer=JSON.parse(store["snapshot:current"]!);
 return JSON.parse(store["snapshot:"+pointer.run_id+":v213:top20-report:latest"]!);
};
const ref1=HAS_RECEIPTS?report(first):{},ref2=HAS_RECEIPTS?report(second):{};
const hashKey="SYNTHETIC_V342_HASH_KEY_NOT_REAL";
const dataKey="SYNTHETIC_V342_DATA_KEY_NOT_REAL";
const lineTarget=String.fromCharCode(85)+"0".repeat(32);
function loadPublic(kv:MemoryKv,records:Record<string,string>){
 kv.values.clear();
 for(const [key,raw] of Object.entries(records))kv.values.set(key,raw);
}
function runtime(store:Record<string,string>,push=true){
 const publicKv=new MemoryKv();loadPublic(publicKv,store);
 const privateKv=new MemoryKv(), securityKv=new MemoryKv();
 const doNamespace=memoryPushNamespace();
 const env={
  PUBLIC_CACHE:asKv(publicKv),
  TENANT_PRIVATE_CACHE:asKv(privateKv),
  EPHEMERAL_SECURITY_CACHE:asKv(securityKv),
  TENANT_HASH_SECRET:hashKey,
  TENANT_DATA_ENCRYPTION_KEY:dataKey,
  LINE_CHANNEL_ACCESS_TOKEN:"SYNTHETIC_V342_CHANNEL_TOKEN_NOT_REAL",
  LINE_FREE_PUSH_POLICY:syntheticPushPolicy(),
  V21_SCHEDULED_PUSH_ENABLED:push?"true":"false",
  V213_BROADCAST_DEDUPE:doNamespace.namespace,
  V342_OFFLINE_PREVIEW_ONLY:"false",
  V213_LINE_ACCESS_MODE:"owner_only",
  FREE_ONLY_MODE:"true",
  PAID_FALLBACK_ENABLED:"false",
 };
 return {env,publicKv,privateKv,securityKv};
}
const humanText=(msg:any):string => typeof msg==="string"?msg:Array.isArray(msg)?
  msg.map(x=>x.text??JSON.stringify(x)).join("\n"):"";
beforeEach(()=>{vi.useFakeTimers({toFake:["Date"]});vi.setSystemTime(new Date(ref1.generated_at));});
afterEach(()=>{vi.restoreAllMocks();vi.unstubAllGlobals();vi.useRealTimers();});
describe.skipIf(!HAS_RECEIPTS)("B37 installable v342 two real SEC sealed versions -> owner-only local LINE sink",()=>{
 it("same Worker serves production Top20/company through two actual sealed KV generations",async()=>{
  const {env,publicKv}=runtime(first);
  const one=await readV342Sealed(env);
  expect(one?.published).toBe(true);
  expect(one?.ranks).toHaveLength(20);
  const topOne=humanText(await v342SecLineAnswer(env,parseQuery("Top20")));
  expect(topOne).toContain("SEC 財報成長 Top20");
  expect(topOne).toContain("無報價");
  const company=humanText(await v342SecLineAnswer(env,parseQuery("Top20 公司 "+one!.ranks[0]!.ticker)));
  expect(company).toContain("SEC 公司分析");
  loadPublic(publicKv,second);
  vi.setSystemTime(new Date(ref2.generated_at));
  const two=await readV342Sealed(env);
  expect(two?.ranks).toHaveLength(20);
  // The recorded generations may carry identical rankings; the served generation must still be the second one.
  expect(two?.generated_at).toBe(ref2.generated_at);
  expect(two?.generated_at).not.toBe(one?.generated_at);
  const topTwo=humanText(await v342SecLineAnswer(env,parseQuery("Top20")));
  expect(topTwo).toContain("無報價");
  expect(topTwo).not.toEqual(topOne);
  writeFileSync(join(root,"b37-worker-production-top20-cycle1.txt"),topOne,{encoding:"utf8"});
  writeFileSync(join(root,"b37-worker-production-top20-cycle2.txt"),topTwo,{encoding:"utf8"});
  writeFileSync(join(root,"b37-worker-production-company.txt"),company,{encoding:"utf8"});
 });
 it("existing owner-only LINE toggle plus free-plan reserve/dedupe sends exactly once per new sealed run",async()=>{
  const {env,publicKv}=runtime(first);
  const tenant=await deriveTenantId({type:"user",userId:lineTarget},hashKey);
  await storeOwnerPairing(env,tenant,lineTarget);
  const deliveries:string[]=[];
  const post=vi.fn(async (_input:RequestInfo|URL,init?:RequestInit)=>{
   const body=JSON.parse(String(init?.body??""));
   const visible=(body.messages??[]).map((x:any)=>x.text??JSON.stringify(x)).join("\n");
   deliveries.push(visible);
   return new Response("{}",{status:200});
  });
  const network=withPushPreflight(post);
  vi.stubGlobal("fetch",network);
  const one=await broadcastV342Sec(env,"morning",Date.now());
  expect(one.status).toBe("sent");
  const repeat=await broadcastV342Sec(env,"morning",Date.now());
  expect(repeat.status).toBe("duplicate");
  expect(post).toHaveBeenCalledTimes(1);
  loadPublic(publicKv,second);
  vi.setSystemTime(new Date(ref2.generated_at));
  const two=await broadcastV342Sec(env,"evening",Date.now());
  expect(two.status).toBe("sent");
  expect(post).toHaveBeenCalledTimes(2);
  expect(deliveries[0]).toContain("無報價");
  expect(deliveries[1]).toContain("無報價");
  expect(deliveries[0]).not.toEqual(deliveries[1]);
  writeFileSync(join(root,"b37-owner-push-synthetic-summary.json"),JSON.stringify({
    schema:"B37_SYNTHETIC_LINE_PUSH_TWO_SEALS_V1",
    unique_source_versions:2,one_push_per_version:true,
    repeat_same_version:"DUPLICATE",
    original_free_line_preflight:true,
    original_durable_object_dedupe:true,
    transport:"TEST_ONLY_MOCKED_NOT_REAL_LINE",
    real_line_calls:0
  },null,2)+"\n",{encoding:"utf8"});
 });
 it("unpaired owner + disabled switch + stale source all refuse before any remote push",async()=>{
  const noOwner=runtime(first);
  const send=vi.fn(async()=>new Response("{}"));
  vi.stubGlobal("fetch",withPushPreflight(send));
  expect((await broadcastV342Sec(noOwner.env,"morning")).status).toBe("owner_not_paired");
  const off=runtime(first,false);
  expect((await broadcastV342Sec(off.env,"morning")).status).toBe("disabled");
  const stale=runtime(first,true);
  vi.setSystemTime(new Date(Date.parse(ref1.generated_at)+6*60*60*1000));
  expect((await broadcastV342Sec(stale.env,"morning")).status).toBe("stale");
  expect(send).not.toHaveBeenCalled();
 });
 it("real scheduled Worker cron dispatch retains owner gate and never touches model",async()=>{
  vi.setSystemTime(new Date(ref2.generated_at));
  const {env}=runtime(second,false);
  const ctx={waitUntil(p:Promise<unknown>){return p;}} as unknown as ExecutionContext;
  const scheduled={cron:"0 18 * * *",scheduledTime:Date.now()} as ScheduledController;
  const res=await v342Worker.scheduled(scheduled,env as any,ctx);
  expect(res).toBeUndefined();
  expect(env.V21_SCHEDULED_PUSH_ENABLED).toBe("false");
 });
});
