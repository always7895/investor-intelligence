/** v3.4.2 owner-only SEC growth push.
 * Original V213 signed seal and Durable Object dedupe precede every LINE action.
 * Runtime retains the existing V21_SCHEDULED_PUSH_ENABLED switch; no forced toggle.
 */
import type { V213BroadcastEnv, V213BroadcastSlot } from "./broadcast";
import { readV342Sealed, buildV342Top20Messages } from "./v342-sec-growth";
import { pinPublicSnapshot } from "./public-snapshot";
import { runV213BroadcastOnce } from "./broadcast-dedupe";
import { getOwnerPushTarget } from "../v21/owner-storage";
import { pushMessages } from "../v21/line-push";
import { localDate } from "../v21/line-push-policy";
import { SEAL_STALE_AFTER_MS } from "./report-age";

export type V342BroadcastEnv = V213BroadcastEnv & {
  V21_SCHEDULED_PUSH_ENABLED?: string;
  V213_BROADCAST_DEDUPE?: DurableObjectNamespace;
};
const enabled=(value:string|undefined):boolean =>
  ["1","true","yes","on"].includes((value??"").trim().toLowerCase());
const MAX_PUSH_DATA_AGE=4*60*60*1000;
/** Confirm a fresh, *sealed*, independently admitted v342 report before send. */
export async function broadcastV342Sec(
  env:V342BroadcastEnv,
  slot:V213BroadcastSlot,
  now=Date.now(),
):Promise<Record<string,unknown>>{
  if(!["morning","evening","test"].includes(slot))return {status:"unsupported_slot"};
  if(slot!=="test"&&!enabled(env.V21_SCHEDULED_PUSH_ENABLED))return {status:"disabled",sent:0};
  const view=await pinPublicSnapshot(env);
  if(view.kind!=="snapshot"||view.integrity!=="sealed"||!view.runId)
    return {status:"sealed_source_unavailable",sent:0};
  const report=await readV342Sealed(env);
  if(!report||report.published!==true||report.publication_status!=="QUALIFIED")
    return {status:"qualified_sec_report_unavailable",sent:0};
  const generated=Date.parse(report.generated_at);
  if(!Number.isFinite(generated)||generated>now+120000||generated<now-MAX_PUSH_DATA_AGE)
    return {status:"stale",sent:0};
  const owner=await getOwnerPushTarget(env);
  if(!owner)return {status:"owner_not_paired",sent:0};
  if(!env.V213_BROADCAST_DEDUPE)return {status:"dedupe_unavailable",sent:0};
  const messages=buildV342Top20Messages(report);
  const runId=view.runId;
  // A new seal is a new message; repeated cron/test executions cannot re-send.
  const key="v342:sec-growth:"+runId;
  const date=localDate(now);
  const result=await runV213BroadcastOnce(env.V213_BROADCAST_DEDUPE,key,
    ()=>pushMessages(env,owner.lineUserId,messages,slot==="test"?undefined:{date,slot}));
  return {status:result.status,slot,run_id:runId,format:"v342_sec_growth_no_quote",
    sent:result.status==="sent"?messages.length:0,model_calls:0};
}
/** T14: statuses that mean a scheduled slot published nothing because the pipeline failed (not a switch or pairing state). */
const SLOT_FAILURES=new Set(["sealed_source_unavailable","qualified_sec_report_unavailable","stale","dedupe_unavailable","delivery_unknown"]);
/** One owner-only text push per DO key (the claim is permanent once sent); friends are never touched; no ids in the text or result. */
async function pushOwnerOnce(env:V342BroadcastEnv,key:string,text:string):Promise<string>{
 try{
  const owner=await getOwnerPushTarget(env);
  if(!owner||!env.V213_BROADCAST_DEDUPE)return "alert_skipped";
  const r=await runV213BroadcastOnce(env.V213_BROADCAST_DEDUPE,key,()=>pushMessages(env,owner.lineUserId,[{type:"text",text}]));
  return r.status==="sent"?"alert_sent":"alert_"+r.status;
 }catch{return "alert_error";}
}
/** Owner-only failure alert, at most one per UTC hour+slot (DO claim; 10Z and 18Z are both 'evening'). */
export async function alertOwnerSlotFailure(
 env:V342BroadcastEnv,slot:V213BroadcastSlot,reason:string,now=Date.now(),
):Promise<string>{
 const hour=new Date(now).toISOString().slice(0,13);   // the text carries the UTC hour so the push gate does not treat 10Z and 18Z as one message
 return pushOwnerOnce(env,"v346:slot-fail:"+hour+":"+slot,"【排程失敗】"+slot+"（"+hour.slice(11)+"Z）時段未送出："+reason+"。請查看 state/STATUS.md。");
}
/** v3.4.8 heartbeat (hourly cron): the sealed pointer is older than SEAL_STALE_AFTER_MS (9 h = one missed slot plus an hour, the same limit as the 舊資料 banner),
 * which means the local machine stopped sealing. ONE owner push per stale episode: the DO key is the pointer run id plus the UTC hour in which it first went stale
 * (v3.4.9; the episode ends when a new seal lands); same V21_SCHEDULED_PUSH_ENABLED switch as the slots. A KV read failure or a missing/unparseable pointer has no
 * run id, so it is one episode per UTC day (reason named in the status, never an id). */
export const HEARTBEAT_CRON="40 * * * *";
export async function heartbeatV342(env:V342BroadcastEnv,now=Date.now()):Promise<Record<string,unknown>>{
 if(!enabled(env.V21_SCHEDULED_PUSH_ENABLED))return {status:"disabled",sent:0};
 let pointer:Record<string,unknown>|null=null,readFailed=false;
 try{
  const text=await env.PUBLIC_CACHE.get("snapshot:current","text");
  try{
   const raw:unknown=typeof text==="string"&&text.length<=2048?JSON.parse(text):null;
   pointer=raw&&typeof raw==="object"&&!Array.isArray(raw)?raw as Record<string,unknown>:null;
  }catch{pointer=null;}
 }catch{readFailed=true;}
 const stamp=Date.parse(String(pointer?.promoted_at??pointer?.public_data_as_of??""));
 const run=typeof pointer?.run_id==="string"&&/^[A-Za-z0-9._:-]{1,64}$/.test(pointer.run_id)?pointer.run_id:null;
 if(run&&Number.isFinite(stamp)&&now-stamp<=SEAL_STALE_AFTER_MS)return {status:"fresh",age_hours:Math.max(0,Math.floor((now-stamp)/36e5)),sent:0};
 const readable=run!==null&&Number.isFinite(stamp);
 const hours=readable?Math.floor((now-stamp)/36e5):null;
 const text="【排程中斷】已封存資料"+(readable?"自 "+new Date(stamp).toISOString().slice(0,16)+"Z 起已 "+hours+" 小時未更新":"無法讀取封存指標")+"，本機排程可能已停止。請查看 state/STATUS.md。";
 const key=readable?"v349:heartbeat:"+run+":"+new Date(stamp+SEAL_STALE_AFTER_MS).toISOString().slice(0,13)
   :"v349:heartbeat:none:"+new Date(now).toISOString().slice(0,10);
 return {status:readable?"stale_pointer":readFailed?"kv_read_failed":"pointer_unreadable",age_hours:hours,sent:0,alert:await pushOwnerOnce(env,key,text)};
}
/** Dispatch one hour after UTC 01/09/17 sealed publication. */
export async function scheduledV342Sec(
 env:V342BroadcastEnv,cron:string,now:number
):Promise<Record<string,unknown>>{
 if(cron===HEARTBEAT_CRON)return heartbeatV342(env,now);
 const slot:V213BroadcastSlot|undefined=cron==="0 2 * * *"?"morning":
   (cron==="0 10 * * *"||cron==="0 18 * * *")?"evening":undefined;
 if(!slot)return {status:"unsupported_cron",sent:0};
 let result:Record<string,unknown>;
 try{result=await broadcastV342Sec(env,slot,now);}
 catch(error){
  result={status:"slot_error",sent:0,reason:error instanceof Error?error.message.slice(0,60):"UNKNOWN"};
 }
 const status=String(result.status);
 if(status==="slot_error"||SLOT_FAILURES.has(status))
  result.alert=await alertOwnerSlotFailure(env,slot,String(result.reason??status),now);
 return result;
}
