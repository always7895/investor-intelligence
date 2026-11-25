import {afterEach,beforeEach,describe,expect,it,vi} from "vitest";
import {createHmac} from "node:crypto";
import v342 from "../src/v213/v342-production-worker";
import {FRIEND_A,lineFixture} from "./line-all-friends-fixture";
import {gateReserveV342FriendUtcWrites,V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX} from "../src/v213/friend-qa-gate";
type Fixture=Awaited<ReturnType<typeof lineFixture>>;
let opened: Fixture|undefined;
let seq=0;
async function setup(gate=true){
 opened?.restore();
 opened=await lineFixture({mode:"all_friends",gate:gate?{}:false,
  env:{V342_SEC_ONLY_MODE:"true",V213_COMPACT_QA_ENABLED:"false",GENERAL_QA_ENABLED:"false",
   FREE_RELAY_ENABLED:"false",V21_SCHEDULED_PUSH_ENABLED:"false"}});
 return opened;
}
async function remove(f:Fixture){
 const token="B48_BUDGET_REPLY_"+(++seq);
 const body=JSON.stringify({events:[{type:"message",source:{type:"user",userId:FRIEND_A},
 timestamp:Date.now(),webhookEventId:"B48_DELETE_"+seq,replyToken:token,
 message:{id:"B48_DELETE_MSG_"+seq,type:"text",text:"刪除我的資料"}}]});
 const signature=createHmac("sha256",String(f.env.LINE_CHANNEL_SECRET)).update(body).digest("base64");
 const queue:Promise<unknown>[]=[];
 const response=await v342.fetch(new Request("https://b48.invalid/webhook",
  {method:"POST",headers:{"x-line-signature":signature},body}),f.env as never,
  {waitUntil(p:Promise<unknown>){queue.push(p);}} as unknown as ExecutionContext);
 for(let i=0;i<queue.length;){i=queue.length;await Promise.all(queue);}
 expect(response.status).toBe(200);
 return f.replies.find(x=>x.token===token)?.text??"";
}
beforeEach(()=>{seq=0;vi.useFakeTimers({toFake:["Date"]});vi.setSystemTime(new Date("2026-11-23T12:00:00Z"));});
afterEach(()=>{opened?.restore();opened=undefined;vi.restoreAllMocks();vi.unstubAllGlobals();vi.useRealTimers();});

describe("B48 atomic UTC friend additional-KV guard",()=>{
 it("110 exact global UTC reservations pass and the 111th refuses without KV writes",async()=>{
  const f=await setup();
  expect(await gateReserveV342FriendUtcWrites(f.env as never,100)).toBe(true);
  expect(await gateReserveV342FriendUtcWrites(f.env as never,10)).toBe(true);
  expect(await gateReserveV342FriendUtcWrites(f.env as never,1)).toBe(false);
  expect(f.gate?.values.get("v342-fw:"+Math.floor(Date.now()/86400000))).toMatchObject({n:110});
  expect(f.spies.privatePut).not.toHaveBeenCalled();
  expect(f.spies.securityPut).not.toHaveBeenCalled();
 });
 it("invalid reservations and no binding fail closed",async()=>{
  const f=await setup();
  for(const n of [-1,0,111,1000,1.5])expect(await gateReserveV342FriendUtcWrites(f.env as never,n)).toBe(false);
  const missing=await setup(false);
  expect(await gateReserveV342FriendUtcWrites(missing.env as never,1)).toBe(false);
 });
 it("distinct UTC days reset; cap constant independent of preserved friend job cap",async()=>{
  const f=await setup();
  expect(V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX).toBe(110);
  expect(await gateReserveV342FriendUtcWrites({...f.env,V213_FRIEND_JOB_WRITES_PER_DAY:"1000"} as never,110)).toBe(true);
  expect(await gateReserveV342FriendUtcWrites(f.env as never,1)).toBe(false);
  vi.setSystemTime(new Date("2026-11-24T00:01:00Z"));
  expect(await gateReserveV342FriendUtcWrites(f.env as never,1)).toBe(true);
 });
 it("friend own-tenant deletion preflights and reserves security epoch PUT plus private deletions",async()=>{
  const f=await setup();
  const tenant=await f.tenantOf(FRIEND_A);
  for(let i=0;i<4;i++)f.privateKv.values.set("tenant:"+tenant+":old:job:"+i,"SYNTHETIC_OFFLINE");
  const result=await remove(f);
  expect(result).toContain("已刪除（4 個項目）");
  expect(f.gate?.values.get("v342-fw:"+Math.floor(Date.now()/86400000))).toMatchObject({n:5});
  expect(f.spies.securityPut).toHaveBeenCalledTimes(1);
  expect(f.spies.privateDelete).toHaveBeenCalledTimes(4);
  expect(f.spies.publicPut).not.toHaveBeenCalled();
 });
 it("oversize pre-existing friend deletion is rejected before epoch rotation / KV writes",async()=>{
  const f=await setup();
  const tenant=await f.tenantOf(FRIEND_A);
  for(let i=0;i<110;i++)f.privateKv.values.set("tenant:"+tenant+":old:job:"+i,"SYNTHETIC_OFFLINE");
  const before=f.writes();
  const result=await remove(f);
  expect(result).toContain("服務目前忙碌");
  expect(f.writes()).toBe(before);
  expect(f.gate?.values.has("v342-fw:"+Math.floor(Date.now()/86400000))).toBe(false);
 });
 it("a DO reservation straddling UTC midnight fails closed before any KV mutation",async()=>{
  const f=await setup();
  vi.setSystemTime(new Date("2026-11-23T23:59:59.999Z"));
  const gate=f.gate!;
  const oldStub=gate.namespace.get(gate.namespace.idFromName("B48_SYNTHETIC_GATE"));
  vi.spyOn(gate.namespace,"get").mockImplementation(()=>({
    fetch:async(input:RequestInfo|URL,init?:RequestInit)=>{
      const req=input instanceof Request?input:new Request(input,init);
      const body=await req.clone().json() as Record<string,unknown>;
      const result=await oldStub.fetch(req);
      if(body.action==="v342_friend_utc_writes")
        vi.setSystemTime(new Date("2026-11-24T00:00:00.001Z"));
      return result;
    },
  } as never));
  const before=f.writes();
  const output=await remove(f);
  expect(output).toContain("服務目前忙碌");
  expect(f.writes()).toBe(before);
  expect(f.spies.securityPut).not.toHaveBeenCalled();
 });

 it("exhausted budget rejects even a zero-key deletion before touching KV",async()=>{
  const f=await setup();
  expect(await gateReserveV342FriendUtcWrites(f.env as never,110)).toBe(true);
  const before=f.writes();
  const result=await remove(f);
  expect(result).toContain("服務目前忙碌");
  expect(f.writes()).toBe(before);
 });
});
