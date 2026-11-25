/**
 * R1: preserve the frozen B8.2 options-card renderer and source modules exactly.
 * This gate adds only a truthful source-as-of/coverage refusal in v342 if missing
 * or stale; fresh admitted data delegates to the ORIGINAL unchanged menu path.
 * No model, brokerage calls, API fetch, fallback pricing or synthetic quotes.
 */
import type { ParsedQuery } from "../core";
import type { LineOutboundMessage } from "../line-messages";
import { v213PublicLineAnswer } from "./rich-menu";
import { pinPublicSnapshot } from "./public-snapshot";
import type { StorageEnv } from "../storage";

type Env=StorageEnv&{V213_LINE_PRESENTATION?:string};
const MAX_OPTIONS_AGE_MS=6*60*60*1000;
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
 const view=await pinPublicSnapshot(env);
 if(view.integrity!=="sealed")
  return "原有期權資料未取得有效封存，報價與覆蓋率不可驗證；不把舊資料冒充當輪資訊。";
 const body=await view.json<unknown>(["v213:options:v2"]);
 const state=v342OriginalOptionsSourceStatus(body);
 if(!state.fresh){
  const at=state.as_of ? "已觀測來源時間："+state.as_of+"；" : "來源日期：UNKNOWN；";
  return "原有 B8.2 期權卡片來源目前 "+state.reason+"。"+at+
    "已暫停新的權利金／Delta／策略行情展示。來源名錄不是實際可用覆蓋率，且瑞典市場缺核准最新報價則 PAUSED。";
 }
 // Original v213 options cards, validators, policies and data keys are NOT modified.
 return v213PublicLineAnswer(env as Parameters<typeof v213PublicLineAnswer>[0],query);
}
