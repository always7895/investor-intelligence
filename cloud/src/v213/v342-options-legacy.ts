/**
 * R1: preserve the frozen B8.2 options-card renderer and source modules exactly.
 * This gate adds only a truthful source-as-of/coverage refusal in v342 if missing
 * or stale; fresh admitted data delegates to the ORIGINAL unchanged menu path.
 * No model, brokerage calls, API fetch, fallback pricing or synthetic quotes.
 */
import type { ParsedQuery } from "../core";
import type { LineOutboundMessage } from "../line-messages";
import { v213PublicLineAnswer } from "./v342-public-answer";
import { pinPublicSnapshot } from "./public-snapshot";
import type { StorageEnv } from "../storage";
import { V342_OPTIONS_MAX_AGE_MS } from "./options-max-age";
import { parseQuery } from "../core";
import { OPTIONS_SHARD_KEYS, optionTickerKeys } from "./market-observations";
import { hvText, type V349Hv, type V349Options } from "./v349-deep";
import { parseV351CompanyDeepFor, VM_COMPANY_DEEP_KEY } from "./v345-view-models";
import { GLOBAL_SOURCE_STATUS_COMMAND, isGlobalSourceStatusCommand } from "./option-routes";

type Env=StorageEnv&{V213_LINE_PRESENTATION?:string};
// V343: the SEC-only Worker publishes every 8 h, so the v342 option path accepts data up to 8 h 30 min old.
const MAX_OPTIONS_AGE_MS=V342_OPTIONS_MAX_AGE_MS;
const OPTION_EDUCATION=/^(?:期權教學|期權策略教學|期權教學範例|期權策略範例)(?:\s+[a-zA-Z0-9_\u4e00-\u9fa5]+)?(?:\s*文字)?$/i;
const GLOBAL_STATUS_ALIAS=/^(?:全球期權來源狀態|全球期权来源状态)(?:\s*文字)?$/;
export function v342IsLegacyOptionRequest(query:ParsedQuery):boolean{
 const t=query.normalized;
 return /期權|期权|選擇權|选择权|covered\s*call|options?|option\s*data|全球期權/.test(t.toLowerCase());
}
function object(x:unknown):x is Record<string,unknown>{
 return !!x&&typeof x==="object"&&!Array.isArray(x);
}
export function v342OriginalOptionsSourceStatus(body:unknown,now=Date.now()):{
  fresh:boolean;as_of:string|null;reason:"FRESH"|"STALE"|"ABSENT_OR_UNVERIFIED";
}{
 if(!object(body)||typeof body.generated_at!=="string")return {
  fresh:false,as_of:null,reason:"ABSENT_OR_UNVERIFIED",
 };
 const stamp=Date.parse(body.generated_at);
 if(!Number.isFinite(stamp)||!/^\d{4}-\d{2}-\d{2}T/.test(body.generated_at))
  return {fresh:false,as_of:null,reason:"ABSENT_OR_UNVERIFIED"};
 if(stamp>now+300000||now-stamp>MAX_OPTIONS_AGE_MS)
  return {fresh:false,as_of:body.generated_at,reason:"STALE"};
 return {fresh:true,as_of:body.generated_at,reason:"FRESH"};
}
export async function v342LegacyOptionsAnswer(env:Env,query:ParsedQuery):
 Promise<LineOutboundMessage[]|string|null>{
 if(!v342IsLegacyOptionRequest(query))return null;
 const command=query.normalized.replace(/[\s。.!?~～]+$/u,"");
 // Static educational cards and the metadata-only global coverage status work even when option observations are absent or stale.
 if(OPTION_EDUCATION.test(command)||isGlobalSourceStatusCommand(command)||GLOBAL_STATUS_ALIAS.test(command)){
  const mapped=GLOBAL_STATUS_ALIAS.test(command)
   ? {...query,normalized:GLOBAL_SOURCE_STATUS_COMMAND+(/文字\s*$/i.test(command)?" 文字":"")}
   : query;
  return v213PublicLineAnswer(env as Parameters<typeof v213PublicLineAnswer>[0],mapped,{optionsMaxAgeMs:V342_OPTIONS_MAX_AGE_MS});
 }
 const view=await pinPublicSnapshot(env);
 if(view.integrity!=="sealed")
  return "原有期權資料未取得有效封存，報價與覆蓋率不可驗證；不把舊資料冒充當輪資訊。";
 const body=await view.json<unknown>(["v213:options:v2"]);
 const state=v342OriginalOptionsSourceStatus(body);
 if(!state.fresh){
  const at=state.as_of ? "已觀測來源時間："+state.as_of+"；" : "來源日期：UNKNOWN；";
  return "原有 B8.2 期權卡片來源目前 "+state.reason+"。"+at+
    "已暫停新的權利金／Delta／策略行情展示；下一輪封存發布（台北 09:00／17:00／01:00）後恢復。來源名錄不是實際可用覆蓋率。";
 }
 // Original v213 options cards, validators, policies and data keys are used as is; only the age limit is widened for this call.
 const answer=await v213PublicLineAnswer(env as Parameters<typeof v213PublicLineAnswer>[0],query,{optionsMaxAgeMs:V342_OPTIONS_MAX_AGE_MS});
 return Array.isArray(answer)?withHvFallback(view,answer):answer;
}
// The no-quote card announces itself in its altText (flex) or its first line (text); nothing else is stringified or parsed (Neon R1 F7: a quoted card never reaches the deep blob).
const UNAVAILABLE_ALT=/期權報價不可用 · ([A-Za-z0-9][A-Za-z0-9.\-]{0,14}) (每週期權|每月期權|期權)/;
const UNAVAILABLE_COMPACT_ALT=/^([A-Za-z0-9][A-Za-z0-9.\-]{0,14}) (每週期權|每月期權|期權)/;
const UNAVAILABLE_COMPACT_TEXT=/^【期權｜([A-Za-z0-9][A-Za-z0-9.\-]{0,14})】.{0,40}?目前沒有可顯示的公開(每週期權|每月期權|期權)報價/;
// Two cards say 「no quote」: the full one (optionsUnavailableReport) and the compact one of a non-US or Nordic identity-shard path (compactUnavailableReport, altText 「…無公開期權報價…」).
const unavailableOf=(m:LineOutboundMessage):RegExpExecArray|null=>{
 const head=m.type==="flex"?(m as {altText?:string}).altText:m.type==="text"?(m as {text:string}).text.slice(0,160):undefined;
 if(typeof head!=="string")return null;
 return UNAVAILABLE_ALT.exec(head)??(m.type==="flex"&&head.includes("無公開期權報價")?UNAVAILABLE_COMPACT_ALT.exec(head):m.type==="text"?UNAVAILABLE_COMPACT_TEXT.exec(head):null);
};
/** v3.5.8 U1 (master): the standalone option card of a name with no quote that passes shows the sealed HV30 +-1 sigma range (weekly 7 days, monthly 30 days, 歷史波動推估（非期權報價）)
 * in place of 「暫無…候選報價」; the per-strategy reject reasons stay as the card's reason line. The range is read from the sealed company-deep blob (`dc.op` of THIS ticker only), and only
 * on this unavailable path; without it the card is unchanged. Never raises. */
export async function withHvFallback(view:Pick<Awaited<ReturnType<typeof pinPublicSnapshot>>,"hasSealedObject"|"json">,messages:LineOutboundMessage[]):Promise<LineOutboundMessage[]>{
 try{
  const hit=messages.map(unavailableOf);
  const found=hit.find(Boolean);
  if(!found||typeof view.hasSealedObject!=="function"||!view.hasSealedObject(VM_COMPANY_DEEP_KEY))return messages;
  const ticker=found[1]!.toUpperCase(),period=found[2]==="每週期權"?"weekly":found[2]==="每月期權"?"monthly":null;
  const op:V349Options|undefined=parseV351CompanyDeepFor(await view.json<unknown>([VM_COMPANY_DEEP_KEY]).catch(()=>null),ticker)?.op;
  const week:V349Hv|undefined=op?.w?.[0]==="hv"?op.w as V349Hv:op?.v,month:V349Hv|undefined=op?.m?.[0]==="hv"?op.m as V349Hv:undefined;
  const lines=[...(period!=="monthly"&&week?[["每週",hvText(week,7)]]:[]),...(period!=="weekly"&&month?[["每月",hvText(month,30)]]:[])] as string[][];
  if(!lines.length)return messages;
  return messages.map((m,i)=>{
   if(!hit[i])return m;
   if(m.type==="text"){
    const text=(m as {text:string}).text,cut=text.indexOf("\n");
    return {...m,text:text.slice(0,cut)+"\n"+lines.map(([l,v])=>`${l}：${v}`).join("\n")+text.slice(cut)} as LineOutboundMessage;
   }
   // shallow copy of the one bubble body we change; every other node is shared
   const flex=m as unknown as {contents:{contents:Array<{body:{contents:unknown[]}}>}};
   return {...m,contents:{...flex.contents,contents:flex.contents.contents.map(bubble=>({...bubble,body:{...bubble.body,contents:[
    {type:"text",text:"歷史波動推估（非期權報價）",size:"sm",weight:"bold",wrap:true},...lines.map(([l,v])=>({type:"text",text:`${l}：${v}`,size:"xs",wrap:true})),...bubble.body.contents.slice(1)]}}))}} as unknown as LineOutboundMessage;
  });
 }catch{return messages;}
}
/** Option card messages for one ticker, or null when none exists or the source is stale/absent (a bare-ticker lookup
 * never shows a refusal string). Uses the same fresh-source check and card renderer as the "T 期權" command. */
export async function v342OptionCardFor(env:Env,ticker:string):Promise<LineOutboundMessage[]|null>{
 if(!/^[A-Za-z0-9][A-Za-z0-9.\-]{0,14}$/.test(ticker))return null;
 // Membership first: only a symbol that really has a live weekly cycle in the fresh sealed options document gets a card
 // (the renderer would otherwise answer an unknown symbol with an "unavailable" Flex card).
 const view=await pinPublicSnapshot(env);
 if(view.integrity!=="sealed")return null;
 const body=await view.json<unknown>(["v213:options:v2"]);
 if(!v342OriginalOptionsSourceStatus(body).fresh)return null;
 const keys=optionTickerKeys(ticker.toUpperCase());
 let weekly:unknown;
 for(const shardKey of OPTIONS_SHARD_KEYS){
  let doc:unknown=body;
  if(shardKey!==OPTIONS_SHARD_KEYS[0]){
   if(typeof view.hasSealedObject!=="function"||!view.hasSealedObject(shardKey))continue;
   doc=await view.json<unknown>([shardKey]);
  }
  const options=object(doc)?doc.options:undefined;
  if(!object(options))continue;
  weekly=keys.map(k=>options[k]).find(entry=>object(entry)&&object(entry.weekly)&&!("unavailable" in entry.weekly));
  if(weekly)break;
 }
 if(!weekly)return null;
 const answer=await v342LegacyOptionsAnswer(env,parseQuery("期權 "+ticker.toUpperCase()));
 if(!Array.isArray(answer))return null;
 return answer.some(m=>m.type==="flex")?answer:null;
}

/** Bare-ticker fallback for a company that has no option row in this round's sealed option bodies (cap, source error or an
 * unavailable cycle): a short reasoned text with the option data time, never a blank. null when the option source itself is absent
 * or stale (then nothing option-related is claimed, exactly as before). */
export async function v342OptionNotCoveredMessage(env:Env,ticker:string):Promise<LineOutboundMessage|null>{
 if(!/^[A-Za-z0-9][A-Za-z0-9.\-]{0,14}$/.test(ticker))return null;
 const view=await pinPublicSnapshot(env);
 if(view.integrity!=="sealed")return null;
 const body=await view.json<unknown>(["v213:options:v2"]);
 const state=v342OriginalOptionsSourceStatus(body);
 if(!state.fresh||!state.as_of)return null;
 return {type:"text",text:"本輪期權資料未收錄 "+ticker.toUpperCase()+"（期權資料時間 "+state.as_of+"）；公司卡片仍依 SEC 申報提供，下一輪封存發布後再查。"} as LineOutboundMessage;
}
