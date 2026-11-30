import { afterEach,beforeEach,describe,expect,it,vi } from "vitest";
import {createHmac} from "node:crypto";
import {existsSync,readFileSync} from "node:fs";
import {join,resolve} from "node:path";
import v342Worker from "../src/v213/v342-production-worker";
import {broadcastV342Sec} from "../src/v213/v342-broadcast";
import {asKv,MemoryKv} from "./fake-kv";
import {deriveTenantId} from "../src/security";
import {storeOwnerPairing} from "../src/v21/owner-storage";
import {memoryPushNamespace,syntheticPushPolicy,withPushPreflight} from "./line-push-fixture";

const ROOT=resolve(process.cwd(),"../../receipts");
// Environment-only: the B37/B38 receipts live in the (absent) scratch folder two levels above cloud/; skip when missing.
const HAS_RECEIPTS=existsSync(join(ROOT,"b38-e2e-cycle-1-kv.json"));
const RECORDS=(HAS_RECEIPTS?JSON.parse(readFileSync(join(ROOT,"b38-e2e-cycle-1-kv.json"),"utf8")).objects:{"snapshot:current":"{}"}) as Record<string,string>;
const POINTER=JSON.parse(RECORDS["snapshot:current"]!);
const REPORT=HAS_RECEIPTS?JSON.parse(RECORDS["snapshot:"+POINTER.run_id+":v213:top20-report:latest"]!):{};
const ADMIN_KEY="B38_SYNTHETIC_ADMIN_HMAC_64_CHAR_NOT_REAL_AAAABBBBCCCCDDDDEEEE";
const TENANT_KEY="B38_SYNTHETIC_TENANT_KEY_NOT_REAL";
const DATA_KEY="B38_SYNTHETIC_DATA_KEY_NOT_REAL";
const CHANNEL_SECRET="B38_SYNTHETIC_LINE_WEBHOOK_SECRET_NOT_REAL";
const OWNER_TARGET=String.fromCharCode(85)+"0".repeat(32);
const FOREIGN_TARGET=String.fromCharCode(85)+"1".repeat(32);
const ADMIN_ALIASES=["/v213/admin/test-push","/v21/admin/test-push"] as const;
const ctx={waitUntil(p:Promise<unknown>){ pending.push(p); }} as unknown as ExecutionContext;
let pending:Promise<unknown>[]=[];

class CountKv extends MemoryKv {
 writes=0;
 async put(key:string,value:string|ArrayBuffer|ArrayBufferView){
  this.writes++;return super.put(key,value);
 }
 async delete(key:string){
  this.writes++;return super.delete(key);
 }
}
function makeEnv(pushEnabled="false"){
 const publicKv=new CountKv(),privateKv=new CountKv(),securityKv=new CountKv();
 for(const [key,value] of Object.entries(RECORDS))publicKv.values.set(key,value);
 const env={
  PUBLIC_CACHE:asKv(publicKv),
  TENANT_PRIVATE_CACHE:asKv(privateKv),
  EPHEMERAL_SECURITY_CACHE:asKv(securityKv),
  TENANT_HASH_SECRET:TENANT_KEY,
  TENANT_DATA_ENCRYPTION_KEY:DATA_KEY,
  LINE_CHANNEL_SECRET:CHANNEL_SECRET,
  LINE_CHANNEL_ACCESS_TOKEN:"B38_SYNTHETIC_LINE_TRANSPORT_TOKEN_NOT_REAL",
  LINE_FREE_PUSH_POLICY:syntheticPushPolicy(),
  V21_SCHEDULED_PUSH_ENABLED:pushEnabled,
  V213_BROADCAST_DEDUPE:memoryPushNamespace().namespace,
  V21_SYNC_HMAC_SECRET:ADMIN_KEY,
  V342_OFFLINE_PREVIEW_ONLY:"false",
  V213_LINE_ACCESS_MODE:"owner_only",
  FREE_ONLY_MODE:"true",
  PAID_FALLBACK_ENABLED:"false",
  V213_ACTIVATION_COMMIT_ENABLED:"false",
 } as const;
 return {env,publicKv,privateKv,securityKv};
}
async function pairOwner(env:ReturnType<typeof makeEnv>["env"],target=OWNER_TARGET){
 const id=await deriveTenantId({type:"user",userId:target},TENANT_KEY);
 await storeOwnerPairing(env,id,target);
}
function wireCounts(s:ReturnType<typeof makeEnv>){
 return {public:s.publicKv.writes,private:s.privateKv.writes,security:s.securityKv.writes};
}
function expectNoNewWrites(s:ReturnType<typeof makeEnv>,before:ReturnType<typeof wireCounts>){
 expect(wireCounts(s)).toEqual(before);
}
function makeRequest(path:string,options:{
 method?:string;body?:string;ts?:number;nonce?:string;
 sign?:boolean;badSignature?:boolean;headers?:Record<string,string>;
}={}):Request{
 const method=options.method??"POST",body=options.body??"{}";
 const headers:Record<string,string>={...(options.headers??{})};
 if(options.sign){
  const stamp=String(options.ts??Math.floor(Date.now()/1000));
  const nonce=options.nonce??"1".repeat(32);
  const mac=createHmac("sha256",ADMIN_KEY).update(stamp+"."+nonce+"."+body).digest("hex");
  headers["x-ii-v21-timestamp"]=stamp;
  headers["x-ii-v21-nonce"]=nonce;
  headers["x-ii-v21-signature"]=options.badSignature?"0".repeat(64):mac;
 }
 return new Request("https://b38.unit.invalid"+path,
  {method,headers,...(method==="POST"?{body}:{})});
}
function setupTransport(){
 const outbound=vi.fn(async (input:RequestInfo|URL,init?:RequestInit)=>{
  expect(String(input)).toBe("https://api.line.me/v2/bot/message/push");
  const payload=JSON.parse(String(init?.body??""));
  expect(Array.isArray(payload.messages)).toBe(true);
  return new Response("{}",{status:200});
 });
 const total=withPushPreflight(outbound);
 vi.stubGlobal("fetch",total);
 return {outbound,total};
}
function lineWebhook(userId:string,signature:"none"|"invalid"|"valid",bodyText="Top20"){
 const body=JSON.stringify({events:[{
  type:"message",webhookEventId:"B38_SYNTHETIC_EVENT_1",timestamp:Date.now(),
  source:{type:"user",userId},replyToken:"B38_SYNTHETIC_REPLY_TOKEN",
  message:{id:"B38_SYNTHETIC_MESSAGE_1",type:"text",text:bodyText},
 }]});
 const headers:Record<string,string>={};
 if(signature==="invalid")headers["x-line-signature"]="INVALID_NOT_A_MAC";
 if(signature==="valid")headers["x-line-signature"]=createHmac("sha256",CHANNEL_SECRET).update(body).digest("base64");
 return new Request("https://b38.unit.invalid/webhook",{method:"POST",headers,body});
}
async function flush(){await Promise.all(pending);pending=[];}
beforeEach(()=>{
 pending=[];
 vi.useFakeTimers({toFake:["Date"]});
 vi.setSystemTime(new Date(REPORT.generated_at));
});
afterEach(()=>{
 pending=[];vi.unstubAllGlobals();vi.restoreAllMocks();vi.useRealTimers();
});

describe.skipIf(!HAS_RECEIPTS)("B38 P0: original authenticatedBody HMAC/time/one-use nonce BEFORE any owner push",()=>{
 it.each(ADMIN_ALIASES)("anonymous POST %s is 401; even with owner pairing and scheduled push OFF, no writes or transport",async path=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport(),before=wireCounts(s);
  const result=await v342Worker.fetch(makeRequest(path),s.env as any,ctx);
  expect(result.status).toBe(401);
  expect(await result.json()).toEqual({ok:false,code:"V21_SYNC_AUTH_INVALID"});
  expect(result.headers.get("x-content-type-options")).toBe("nosniff");
  expectNoNewWrites(s,before);
  expect(transport.total).not.toHaveBeenCalled();
  expect(transport.outbound).not.toHaveBeenCalled();
 });
 it.each(ADMIN_ALIASES)("invalid HMAC %s cannot even claim a security nonce",async path=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport(),before=wireCounts(s);
  const result=await v342Worker.fetch(makeRequest(path,{sign:true,badSignature:true}),s.env as any,ctx);
  expect(result.status).toBe(401);
  expect(await result.json()).toEqual({ok:false,code:"V21_SYNC_SIGNATURE_INVALID"});
  expectNoNewWrites(s,before);
  expect(transport.total).not.toHaveBeenCalled();
 });
 it.each(ADMIN_ALIASES)("stale admin timestamp %s is denied before any lookup, nonce claim or send",async path=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport(),before=wireCounts(s);
  const old=Math.floor(Date.now()/1000)-3600;
  const result=await v342Worker.fetch(makeRequest(path,{sign:true,ts:old}),s.env as any,ctx);
  expect(result.status).toBe(401);
  expect(await result.json()).toEqual({ok:false,code:"V21_SYNC_REQUEST_STALE"});
  expectNoNewWrites(s,before);
  expect(transport.total).not.toHaveBeenCalled();
 });
 it.each(ADMIN_ALIASES)("malformed nonce and signature syntax %s denied before any side effect",async path=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport(),before=wireCounts(s);
  const result=await v342Worker.fetch(makeRequest(path,{headers:{
   "x-ii-v21-timestamp":String(Math.floor(Date.now()/1000)),
   "x-ii-v21-nonce":"NOT_A_VALID_NONCE",
   "x-ii-v21-signature":"0".repeat(64),
  }}),s.env as any,ctx);
  expect(result.status).toBe(401);
  expect(await result.json()).toEqual({ok:false,code:"V21_SYNC_AUTH_INVALID"});
  expectNoNewWrites(s,before);
  expect(transport.total).not.toHaveBeenCalled();
 });
 it.each(ADMIN_ALIASES)("valid admin HMAC %s succeeds using original free LINE gate even when scheduled switch false",async path=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport();
  const result=await v342Worker.fetch(makeRequest(path,{sign:true,nonce:"2".repeat(32)}),s.env as any,ctx);
  expect(result.status).toBe(200);
  expect(await result.json()).toMatchObject({status:"sent",model_calls:0});
  expect(transport.outbound).toHaveBeenCalledTimes(1);
  expect(s.securityKv.writes).toBe(1);
  expect(s.publicKv.writes).toBe(0);
 });
 it("same signed nonce cannot replay on same alias or across both aliases",async()=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport();
  const original=makeRequest(ADMIN_ALIASES[0],{sign:true,nonce:"3".repeat(32)});
  const first=await v342Worker.fetch(original,s.env as any,ctx);
  expect((await first.json() as any).status).toBe("sent");
  const prior=wireCounts(s);
  for(const path of ADMIN_ALIASES){
   const second=await v342Worker.fetch(makeRequest(path,{sign:true,nonce:"3".repeat(32)}),s.env as any,ctx);
   expect(second.status).toBe(401);
   expect(await second.json()).toEqual({ok:false,code:"V21_SYNC_REPLAY"});
   expectNoNewWrites(s,prior);
  }
  expect(transport.outbound).toHaveBeenCalledTimes(1);
 });
 it("different signed nonce on other alias cannot resend same sealed run",async()=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport();
  const first=await v342Worker.fetch(makeRequest(ADMIN_ALIASES[0],{sign:true,nonce:"4".repeat(32)}),s.env as any,ctx);
  expect((await first.json() as any).status).toBe("sent");
  const second=await v342Worker.fetch(makeRequest(ADMIN_ALIASES[1],{sign:true,nonce:"5".repeat(32)}),s.env as any,ctx);
  expect((await second.json() as any).status).toBe("duplicate");
  expect(transport.outbound).toHaveBeenCalledTimes(1);
 });
 it("valid HMAC but no paired owner refuses push without public/private side effects",async()=>{
  const s=makeEnv("false"),transport=setupTransport();
  const before=wireCounts(s);
  const res=await v342Worker.fetch(makeRequest(ADMIN_ALIASES[0],{sign:true,nonce:"6".repeat(32)}),s.env as any,ctx);
  expect((await res.json() as any).status).toBe("owner_not_paired");
  expect(s.publicKv.writes).toBe(before.public);
  expect(s.privateKv.writes).toBe(before.private);
  expect(s.securityKv.writes).toBe(before.security+1);
  expect(transport.total).not.toHaveBeenCalled();
 });
 it.each(ADMIN_ALIASES)("forged owner field in unsigned POST %s has no privilege",async path=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport(),before=wireCounts(s);
  const req=makeRequest(path,{body:JSON.stringify({owner:OWNER_TARGET})});
  const res=await v342Worker.fetch(req,s.env as any,ctx);
  expect(res.status).toBe(401);expectNoNewWrites(s,before);
  expect(transport.total).not.toHaveBeenCalled();
 });
});

describe.skipIf(!HAS_RECEIPTS)("B38 adjacent public, admin and webhook routes preserve auth-before-effects",()=>{
 it.each([
  "/v21/admin/status",
  "/v213/admin/activation-rollback",
  "/v213/admin/activation-finalize",
 ])("unsigned admin POST %s is 401 and zero storage/LINE writes",async path=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport(),before=wireCounts(s);
  const res=await v342Worker.fetch(makeRequest(path),s.env as any,ctx);
  expect(res.status).toBe(401);
  expectNoNewWrites(s,before);
  expect(transport.total).not.toHaveBeenCalled();
 });
 it.each([
  ["/v21/admin/public-snapshot",410],
  ["/v212/admin/top20-report",410],
  ["/v213/admin/top20-report",410],
  ["/v213/admin/free-relay-route",410],
  ["/v213/admin/free-relay-smoke",410],
  ["/v213/admin/activation-bundle",409],
 ] as const)("retired/disabled/precondition route %s returns %s with no writes",async(path,status)=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport(),before=wireCounts(s);
  const res=await v342Worker.fetch(makeRequest(path),s.env as any,ctx);
  expect(res.status).toBe(status);
  expectNoNewWrites(s,before);
  expect(transport.total).not.toHaveBeenCalled();
 });
 it.each(["none","invalid"] as const)("unsigned/malformed LINE webhook signature %s is 401, zero writes",async kind=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport(),before=wireCounts(s);
  const res=await v342Worker.fetch(lineWebhook(OWNER_TARGET,kind),s.env as any,ctx);
  expect(res.status).toBe(401);
  expect(await res.text()).toBe("invalid signature");
  expectNoNewWrites(s,before);
  expect(transport.total).not.toHaveBeenCalled();
 });
 it("valid LINE HMAC from a non-owner is silently ignored without writes or replies",async()=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport(),before=wireCounts(s);
  const res=await v342Worker.fetch(lineWebhook(FOREIGN_TARGET,"valid"),s.env as any,ctx);
  expect(res.status).toBe(200);
  await flush();
  expectNoNewWrites(s,before);
  expect(transport.total).not.toHaveBeenCalled();
 });
 it("scheduled path cannot push with switch disabled; new seal alone does not grant permission",async()=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport(),before=wireCounts(s);
  const result=await broadcastV342Sec(s.env as any,"morning",Date.now());
  expect(result.status).toBe("disabled");expect(result.sent).toBe(0);
  await v342Worker.scheduled({cron:"0 2 * * *",scheduledTime:Date.now()} as ScheduledController,s.env as any,ctx);
  await flush();
  expectNoNewWrites(s,before);
  expect(transport.total).not.toHaveBeenCalled();
 });
 it("health GET is read-only; unsupported GET admin path cannot send",async()=>{
  const s=makeEnv("false");await pairOwner(s.env);
  const transport=setupTransport(),before=wireCounts(s);
  const health=await v342Worker.fetch(new Request("https://b38.unit.invalid/health"),s.env as any,ctx);
  expect(health.status).toBe(200);
  const get=await v342Worker.fetch(makeRequest(ADMIN_ALIASES[0],{method:"GET"}),s.env as any,ctx);
  expect([404,405]).toContain(get.status);
  expectNoNewWrites(s,before);
  expect(transport.total).not.toHaveBeenCalled();
 });
});
