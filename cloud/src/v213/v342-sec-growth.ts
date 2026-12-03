/**
 * B36 v3.4.2 R1: model-free SEC screened research cohort and NO_QUOTE growth.
 * Strictly separate the original 13-layer SEC cohort from UNCHANGED B8.2 options.
 */
import type { ParsedQuery } from "../core";
import type { LineOutboundMessage } from "../line-messages";
import type { StorageEnv } from "../storage";
import { hasSealedManifestObject, pinPublicSnapshot, type PublicSnapshotView } from "./public-snapshot";
import { dataTimeText } from "./report-age";
import { buildV342CompanyMessages } from "./v342-company-card";
import { v342OptionCardFor, v342OptionNotCoveredMessage, v342OriginalOptionsSourceStatus } from "./v342-options-legacy";
import { V342_COMPANY_USAGE_TEXT, V342_HELP_TEXT, V342_RICH_MENU_ACTIONS, buildV342MenuMessages, buildV342SystemStatusMessages } from "./v342-menu";
import { buildV342Top20FlexMessages } from "./v342-top20-card";
import { uxFromVm, V352_COMPANY_USAGE_TEXT } from "./v352-ux";
import { top20Title } from "./v351-metrics";
import { loadV342MacroSnapshot, v342MacroLineAnswer } from "./v342-macro";
import {
  buildCompanyCardFromViewModel, buildTop20FlexFromViewModel,
  loadSealedCompanyViewModelFor, loadSealedEvictedFor, loadSealedTop20ViewModel,
} from "./v345-view-models";
import { loadSealedLookup, lookupMessages, NON_US_NOTE, SECONDARY_NOTE, secondaryKind, unknownSymbolReason, withNote } from "./v348-lookup";
import { loadIdentityCatalogForQuery } from "./identity-shards";
import { resolveGlobalIdentity } from "./global-identity";
export { V342_HELP_TEXT, V342_RICH_MENU_ACTIONS };

export type V342UniverseState =
  | "SEC_10K_TWO_YEAR_BOUND"
  | "SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"
  | "SEC_US_LISTING_IDENTITY_UNVERIFIED";
export type V342GrowthRow = {
  rank:number;ticker:string;score:number;original_layer:string;
  revenue_yoy:number;net_income_margin:number|null;
  annual_revenue_usd:number;prior_annual_revenue_usd:number;
  filed:string;period_end:string;source_sha256:string;source_acquired_at:string;
  both_revenue_operands_sec_bound:true;no_quote_branch_v1:true;
  no_quote_method:"B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1";
  price_state:"NO_QUOTE";last_price:null;quote_date:null;market_cap:null;long_term_return:null;
};
export type V342UniverseRow = {
  ticker:string;state:V342UniverseState;research_layer_only:true;
  quote_state:"NO_QUOTE";price:null;sec_us_listing_identity_established:boolean;
  exchange?:string;revenue_yoy?:number;net_income_margin?:number|null;
  filed?:string;period_end?:string;source_sha256?:string;
  source_acquired_at?:string;accession_crosschecked?:boolean;
  both_revenue_operands_sec_bound?:boolean;
};
export type V342GrowthReport = {
  schema:"V342_SEC_GROWTH_TOP20_V2";method:"B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1";
  source:"V342_INSTALLED_SEC_REFRESH";
  qualification:"SEC_ACC_BOUND_SOURCE_QUALIFIED";
  publication_status:"QUALIFIED";published:true;
  generated_at:string;source_report_sha256:string;
  price_state:"NO_QUOTE";swedish_market_state:"PAUSED";
  guidance_state:"GUIDANCE_NOT_VERIFIED";model_calls:0;owner_watchlist_inherited:false;
  options_scope:"OUT_OF_V342_FROZEN_B8_2";
  coverage:{
    scope:"US_SEC_ORIGINAL_13_LAYER_SCREENED_COHORT";
    frozen_industry_layer_count:number;screened_symbol_count:number;
    sec_listing_identity_count:number;annual_two_period_sec_bound_count:number;
    sec_identity_without_bound_annual_count:number;
    unverified_sec_listing_identity_count:number;
    typed_status_count:number;ranked_count:20;
    source_basis:"FROZEN_B8_2_13_LAYER_CAPTURERS_AND_SEC_EDGAR";
    sec_identity_retrieved_at:string;sec_annual_retrieved_at:string;
    latest_annual_filed_at:string;latest_annual_period_end:string;
    freshness_semantics:"SEC_ANNUAL_FILING_DATE_NOT_MARKET_QUOTE";
    swedish_status:"PAUSED_WITH_NO_APPROVED_PRICE";
  };
  ranks:V342GrowthRow[];records:V342GrowthRow[];universe:V342UniverseRow[];
};
type Env=StorageEnv&{V342_OFFLINE_PREVIEW_ONLY?:string;V213_LINE_PRESENTATION?:string;V352_UX?:string};
const SHA=/^[0-9a-f]{64}$/;
const TICKER=/^[A-Z0-9][A-Z0-9.-]{0,14}$/;
const DAY=/^\d{4}-\d{2}-\d{2}$/;
const UTC=/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const STATES=new Set<V342UniverseState>([
  "SEC_10K_TWO_YEAR_BOUND","SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS",
  "SEC_US_LISTING_IDENTITY_UNVERIFIED",
]);
function obj(x:unknown):x is Record<string,unknown>{return !!x&&typeof x==="object"&&!Array.isArray(x);}
function finite(x:unknown):x is number{return typeof x==="number"&&Number.isFinite(x);}
function day(x:unknown):x is string{
 if(typeof x!=="string"||!DAY.test(x))return false;
 const d=Date.parse(x+"T00:00:00Z");
 return Number.isFinite(d)&&new Date(d).toISOString().slice(0,10)===x;
}
function instant(x:unknown):x is string{
 if(typeof x!=="string"||!UTC.test(x))return false;
 const d=Date.parse(x);return Number.isFinite(d)&&new Date(d).toISOString().slice(0,19)+"Z"===x;
}
// The signed publication/allowance gate is at the writer; a verified sealed published=true
// report is admitted here without a privileged preview switch.
const MISSING_TEXT="SEC 財報候選資料尚未取得有效封存或已逾有效時效，未以舊報價或未核實資料替代。";
export const V342_NO_FREE_FORM_REPLY="LINE 自由問答已停用。可使用「Top20」、「宏觀產業分析」、「Top20 公司 AAOI」或直接輸入股票代碼（例如 AAOI）查詢已核驗 SEC 年度營收；不提供即時股價與價格預測（Top20 只列日收盤）；期權卡片另依封存來源與時效檢查；輸入「選單」看全部功能。";
export function parseV342SecGrowth(input:unknown):V342GrowthReport|null{
 if(!obj(input)||input.schema!=="V342_SEC_GROWTH_TOP20_V2"||
   input.method!=="B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1"||
   input.source!=="V342_INSTALLED_SEC_REFRESH"||
   input.qualification!=="SEC_ACC_BOUND_SOURCE_QUALIFIED"||
   input.publication_status!=="QUALIFIED"||
   input.published!==true||input.price_state!=="NO_QUOTE"||
   input.swedish_market_state!=="PAUSED"||input.guidance_state!=="GUIDANCE_NOT_VERIFIED"||
   input.model_calls!==0||input.owner_watchlist_inherited!==false||
   input.options_scope!=="OUT_OF_V342_FROZEN_B8_2"||
   !instant(input.generated_at)||typeof input.source_report_sha256!=="string"||
   !SHA.test(input.source_report_sha256)||!obj(input.coverage)||
   !Array.isArray(input.ranks)||input.ranks.length!==20||
   !Array.isArray(input.records)||input.records.length!==20||
   !Array.isArray(input.universe)||input.universe.length<20||input.universe.length>65)return null;   // v3.5.9: the dynamic pool (Top20 + 10 buffer), no longer the 61 hand-listed names
 if(JSON.stringify(input.ranks)!==JSON.stringify(input.records))return null;
 // Prevent new seal clocks from laundering expired SEC-source evidence.
 const generation=Date.parse(input.generated_at as string);
 const maxSourceLag=90*60*1000;
 if(generation-Date.parse((input.coverage as any).sec_identity_retrieved_at)>maxSourceLag||
    generation-Date.parse((input.coverage as any).sec_annual_retrieved_at)>maxSourceLag)return null;
 const cov=input.coverage;
 if(cov.scope!=="US_SEC_ORIGINAL_13_LAYER_SCREENED_COHORT"||
   !Number.isInteger(cov.frozen_industry_layer_count)||(cov.frozen_industry_layer_count as number)<1||
   cov.screened_symbol_count!==input.universe.length||cov.typed_status_count!==input.universe.length||
   cov.ranked_count!==20||
   cov.source_basis!=="FROZEN_B8_2_13_LAYER_CAPTURERS_AND_SEC_EDGAR"||
   cov.freshness_semantics!=="SEC_ANNUAL_FILING_DATE_NOT_MARKET_QUOTE"||
   cov.swedish_status!=="PAUSED_WITH_NO_APPROVED_PRICE"||
   !instant(cov.sec_identity_retrieved_at)||!instant(cov.sec_annual_retrieved_at)||
   !day(cov.latest_annual_filed_at)||!day(cov.latest_annual_period_end))return null;
 if(Date.parse(cov.sec_identity_retrieved_at)>generation+120000||
    Date.parse(cov.sec_annual_retrieved_at)>generation+120000)return null;
 const counts:Record<V342UniverseState,number>={
  SEC_10K_TWO_YEAR_BOUND:0,
  SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS:0,
  SEC_US_LISTING_IDENTITY_UNVERIFIED:0,
 };
 const known=new Set<string>();
 const byTicker=new Map<string,V342UniverseRow>();
 for(const row of input.universe){
  if(!obj(row)||typeof row.ticker!=="string"||!TICKER.test(row.ticker)||
     known.has(row.ticker)||!STATES.has(row.state as V342UniverseState)||
     row.research_layer_only!==true||row.quote_state!=="NO_QUOTE"||row.price!==null||
     typeof row.sec_us_listing_identity_established!=="boolean")return null;
  known.add(row.ticker);counts[row.state as V342UniverseState]++;
  if(row.state==="SEC_US_LISTING_IDENTITY_UNVERIFIED"){
   if(row.sec_us_listing_identity_established!==false||"exchange" in row||"revenue_yoy" in row)return null;
  }else{
   if(row.sec_us_listing_identity_established!==true||typeof row.exchange!=="string"||!row.exchange)return null;
  }
  if(row.state==="SEC_10K_TWO_YEAR_BOUND"){
   if(!finite(row.revenue_yoy)||!(row.net_income_margin===null||finite(row.net_income_margin))||
      !day(row.filed)||!day(row.period_end)||!instant(row.source_acquired_at)||
      typeof row.source_sha256!=="string"||!SHA.test(row.source_sha256)||
      row.accession_crosschecked!==true||row.both_revenue_operands_sec_bound!==true)return null;
  }else if("source_sha256" in row||"revenue_yoy" in row)return null;
  byTicker.set(row.ticker,row as V342UniverseRow);
 }
 if(counts.SEC_10K_TWO_YEAR_BOUND!==cov.annual_two_period_sec_bound_count||
   counts.SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS!==cov.sec_identity_without_bound_annual_count||
   counts.SEC_US_LISTING_IDENTITY_UNVERIFIED!==cov.unverified_sec_listing_identity_count||
   counts.SEC_10K_TWO_YEAR_BOUND+counts.SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS!==cov.sec_listing_identity_count)return null;
 const seen=new Set<string>();
 for(let i=0;i<20;i++){
  const row=input.ranks[i];
  if(!obj(row)||row.rank!==i+1||typeof row.ticker!=="string"||
    seen.has(row.ticker)||byTicker.get(row.ticker)?.state!=="SEC_10K_TWO_YEAR_BOUND"||
    !finite(row.score)||row.score<0||row.score>100||
    !finite(row.revenue_yoy)||!finite(row.annual_revenue_usd)||row.annual_revenue_usd<=0||
    !finite(row.prior_annual_revenue_usd)||row.prior_annual_revenue_usd<=0||
    !(row.net_income_margin===null||finite(row.net_income_margin))||
    typeof row.original_layer!=="string"||!row.original_layer||
    !day(row.filed)||!day(row.period_end)||!instant(row.source_acquired_at)||
    typeof row.source_sha256!=="string"||!SHA.test(row.source_sha256)||
    row.both_revenue_operands_sec_bound!==true||row.no_quote_branch_v1!==true||
    row.no_quote_method!=="B34_SEC_ONLY_EXPLICIT_NO_QUOTE_V1"||
    row.price_state!=="NO_QUOTE"||row.last_price!==null||row.quote_date!==null||
    row.market_cap!==null||row.long_term_return!==null||
    row.filed!==byTicker.get(row.ticker)!.filed||
    row.source_sha256!==byTicker.get(row.ticker)!.source_sha256)return null;
  seen.add(row.ticker);
 }
 return input as V342GrowthReport;
}
function pct(v:number):string{return (v*100).toFixed(1)+"%";}
function usd(v:number):string{return "US$"+Math.round(v).toLocaleString("en-US");}
function reportLines(report:V342GrowthReport,ux=false):string[]{
 const c=report.coverage;
 return [
  `【${top20Title(c.screened_symbol_count)}｜已封存公開研究，非投資建議】`,
  dataTimeText(report.generated_at),
  "本輪計算："+report.generated_at+"｜最新年度申報："+c.latest_annual_filed_at+
    "｜財報所屬期末："+c.latest_annual_period_end,
  `研究範圍：原 B8.2 ${c.frozen_industry_layer_count} 產業層／${c.screened_symbol_count} 候選，
SEC 身分 ${c.sec_listing_identity_count}、年度雙申報可驗證 ${c.annual_two_period_sec_bound_count}、Top20 20；不代表整個美國股市。`,
  ux?"方法：Serenity 原篩選邏輯與 Leopold 13F 保留；只用 SEC 年度財報，不含股價因子。":"方法：Serenity 原篩選邏輯與 Leopold 13F 保留；只用 SEC 財報（不含股價）的明示方法，非含價原策略。",
  ux?"本文字版不含股價；不提供價格預測。":"價格／股價報酬／市值：無報價（沒有已核准來源）；不提供價格預測。",
  ...report.ranks.map(x=>`${x.rank}. ${x.ticker}｜年度營收 YoY ${pct(x.revenue_yoy)}｜申報 ${x.filed}${ux?"":"｜無報價"}`),
 ];
}
function chunks(lines:string[]):LineOutboundMessage[]{
 const messages:LineOutboundMessage[]=[];let t="";
 for(const line of lines){
  if(line.length>4900)throw new Error("V342_ROW_TOO_LARGE");
  if(t&&t.length+line.length+1>4900){messages.push({type:"text",text:t});t="";}
  t+=(t?"\n":"")+line;
 }
 if(t)messages.push({type:"text",text:t});
 if(messages.length>5)throw new Error("V342_MESSAGES_EXCEEDED");
 return messages;
}
export function buildV342Top20Messages(report:V342GrowthReport,ux=false):LineOutboundMessage[]{
 return chunks(reportLines(report,ux));
}
export function formatV342Company(report:V342GrowthReport,raw:string,ux=false):string{
 const symbol=raw.toUpperCase();
 const row=report.universe.find(x=>x.ticker===symbol);
 if(!row)return "此代碼未出現在本輪原始 13 層 SEC 研究候選名單；不代表其他證券未上市或未成長。";
 const summary=row.state==="SEC_10K_TWO_YEAR_BOUND"?"兩年度 SEC 10-K 財報 accession 核對":
  row.state==="SEC_IDENTITY_NO_BOUND_ANNUAL_FACTS"?"有 SEC 掛牌身分，但缺可核對的兩期年度財報":
  "無法確認本輪 SEC 美國上市身分；未補造公司財務。";
 const lines=[`【SEC 公司分析｜${symbol}】`,dataTimeText(report.generated_at),`研究狀態：${summary}`,
   `資料基準：${report.coverage.sec_annual_retrieved_at}（擷取時間，非行情日期）`,
   ux?"本文字版不含股價；不提供價格預測。":"股價／已實現報酬：無報價；不提供價格預測。"];
 if(row.state==="SEC_10K_TWO_YEAR_BOUND"){
  const rank=report.ranks.find(x=>x.ticker===symbol);
  lines.push("年度營收 YoY："+pct(row.revenue_yoy!),"10-K 申報日："+row.filed,
    "財務期間終點："+row.period_end,
    "毛利／淨利率資料："+(row.net_income_margin===null?"未取得相符 SEC 分子":pct(row.net_income_margin!)),
    "原始證據：SEC companyfacts + submissions accession 雙年度匹配");
  if(rank)lines.push("本輪研究排名："+rank.rank+"/20",
    "本年度營收："+usd(rank.annual_revenue_usd),
    "上一年度營收："+usd(rank.prior_annual_revenue_usd),
    "原篩選層："+rank.original_layer);
  else lines.push("本輪未進入 Top20；不能推論公司營收為零。");
 }else lines.push("缺資料≠零成長；不產生推測訂單或價格。");
 lines.push("不包含本期權利金／歷史價格；原期權卡片仍依 B8.2 封存來源與時效獨立判斷。");
 return lines.join("\n");
}
// Ordinary words and command words that must never be read as a bare ticker (checked in every case).
const BARE_STOPLIST=new Set(["HELP","MENU","STATUS","HEALTH","TEST","HELLO","HI","THANKS","THANK","THANKS","PLEASE","OK","OKAY","YES","NO",
 "WHAT","WHEN","WHERE","WHICH","WHO","WHY","HOW","THAT","THIS","WITH","FROM","HAVE","WILL","YOUR","ABOUT","PRICE","STOCK","NEWS","TODAY",
 "TOP","TOP20","OPTION","OPTIONS","CALL","CALLS","PUT","PUTS","WEEKLY","MONTHLY","COVERED","COMPANY","REPORT","RANKING","SCORE","BUY","SELL",
 "DELETE","CLEAR","MEMORY","START","STOP","HEY","BOT","LINE","AI","GPT","CHAT"]);
const BARE_SHAPE=/^[A-Za-z][A-Za-z0-9.-]{0,14}$/;
/** A single ticker-shaped token that may be a symbol. Uppercase as typed: any length. Otherwise at least 4 characters.
 * Shape alone never answers: the caller also requires membership in the SEC universe or the sealed option data. */
export function v342BareTickerToken(text:string):string|null{
 if(!BARE_SHAPE.test(text))return null;
 const up=text.toUpperCase();
 if(BARE_STOPLIST.has(up))return null;
 if(text!==up&&text.length<4)return null;
 return up;
}
export type V342QueryKind={kind:"top20"|"company"|"bare"|"menu"|"company-usage"|"system-status";ticker?:string;text?:boolean};
const TOP20_WORDS=/^(?:(?:sec\s*(?:財報)?成長\s*)?top\s*20(?:\s*榜單)?|每日\s*top\s*20\s*榜單)(?:\s*(文字|text))?$/i;
const COMPANY_USAGE=/^(?:(?:top\s*20\s*)?公司(?:\s*(?:查詢|股票代碼|股票代号|代碼|代号))?|company)$/i;
const MENU_WORDS=/^(?:選單|菜单|menu|功能導覽|功能导航)(?:\s*(文字|text))?$/i;
const SYSTEM_STATUS_WORDS=/^(?:系統狀態|系统状态)(?:\s*(文字|text))?$/i;
const BOTTLENECK_DETAIL=/^(?:瓶頸詳情|瓶颈详情)\s+([A-Z0-9][A-Z0-9.-]{0,14})(?:\s*(?:文字|text))?$/i;
const TICKER_DETAIL=/^([A-Z0-9][A-Z0-9.-]{0,14})\s+(?:詳情|详情)(?:\s*(?:文字|text))?$/i;
export function v342QueryKind(query:ParsedQuery):V342QueryKind|null{
 const t=query.normalized.trim();
 const top=TOP20_WORDS.exec(t);
 if(top)return {kind:"top20",text:top[1]!==undefined};
 const menu=MENU_WORDS.exec(t);
 if(menu)return {kind:"menu",text:menu[1]!==undefined};
 const sys=SYSTEM_STATUS_WORDS.exec(t);
 if(sys)return {kind:"system-status",text:sys[1]!==undefined};
 if(COMPANY_USAGE.test(t))return {kind:"company-usage"};
 const m=/^(?:(?:top\s*20\s*)?公司|top\s*20\s*個股|company)\s+([A-Z0-9][A-Z0-9.-]{0,14})$/i.exec(t)
   ?? BOTTLENECK_DETAIL.exec(t)
   ?? TICKER_DETAIL.exec(t);
 if(m)return {kind:"company",ticker:m[1]!.toUpperCase()};
 const bare=v342BareTickerToken(t);
 return bare?{kind:"bare",ticker:bare}:null;
}
export async function readV342Sealed(env:Env):Promise<V342GrowthReport|null>{
 const view=await pinPublicSnapshot(env);
 if(view.kind!=="snapshot"||view.integrity!=="sealed"||
   !hasSealedManifestObject(view,"v213:top20-report:latest"))return null;
 return parseV342SecGrowth(await view.json(["v213:top20-report:latest"]));
}
/** V352_UX=1 selects the v3.5.2 card design and score-free text (default OFF: the v3.5.1 cards and texts, byte for byte). */
const uxOn=(env:Env)=>env.V352_UX==="1";
const uxOf=(env:Env)=>uxOn(env)?{}:undefined;
/** V352_UX only: the sealed Top20 row of a ticker, so its company card shows the same 12M estimates as its Top20 card (flag OFF reads nothing extra). */
async function uxRowFor(env:Env,view:PublicSnapshotView,ticker:string){
 if(!uxOn(env))return {ux:undefined,row:undefined};
 const vm=await loadSealedTop20ViewModel(view,Date.now()).catch(()=>null);
 return {ux:vm?uxFromVm(vm):{},row:vm?.rows.find(r=>r.ticker===ticker)};   // the same sealed Top20 gives the row's estimates and the r5 cover / potential (B4)
}
/** v3.4.8 T13: a typed symbol, cashtag or company word of the reviewed non-US lookup: the sealed card when the name is covered, else its identity text. */
async function v342LookupAnswer(view:PublicSnapshotView,token:string,now:number):Promise<LineOutboundMessage[]|null>{
 const hit=await loadSealedLookup(view,token,now).catch(()=>null);
 if(!hit)return null;
 if(hit.row.cv){
  const card=await loadSealedCompanyViewModelFor(view,hit.row.s,now).catch(()=>null);
  const built=card?buildCompanyCardFromViewModel(card.shard,hit.row.s):null;
  if(built)return withNote(built,NON_US_NOTE);   // v3.5.6 K3
 }
 return lookupMessages(hit);
}
/** v3.5.9: a symbol that left the dynamic pool within 14 days answers with the day it left and its last sealed rank and value; older or unknown symbols keep the not-found text. */
async function v342EvictedAnswer(view:PublicSnapshotView,ticker:string,now:number):Promise<LineOutboundMessage[]|null>{
 const row=await loadSealedEvictedFor(view,ticker,now).catch(()=>null);
 if(!row)return null;
 const last=[row.rk!=null?`最後封存名次 ${row.rk}`:"",row.v!=null?`SEC 指標值 ${row.v.toFixed(1)}`:""].filter(Boolean).join("，");
 return [{type:"text",text:`${row.symbol}${row.n?`（${row.n}）`:""}已於 ${row.ev} 移出觀察池。${last?last+"。":""}此為研究觀察，非投資建議。`}];
}
/** v3.5.6 K3: a covered non-US card (a sealed lookup row of that exact symbol; every such symbol holds a dot) leads with one fact line. */
async function withNonUsNote(view:PublicSnapshotView,ticker:string,now:number,card:LineOutboundMessage[]|null):Promise<LineOutboundMessage[]|null>{
 if(!card||!ticker.includes("."))return card;
 const hit=await loadSealedLookup(view,ticker,now).catch(()=>null);
 return hit&&hit.row.cv&&hit.row.s===ticker?withNote(card,NON_US_NOTE):card;
}
/** v3.5.6 K2: a preferred / note / warrant / rights code answers with the issuer's common-stock card and one line; null for an ordinary code. */
async function v342SecondaryAnswer(view:PublicSnapshotView,ticker:string,now:number):Promise<LineOutboundMessage[]|null>{
 let title:string|undefined,cls:string|undefined;
 try{
  const cat=await loadIdentityCatalogForQuery(view,ticker);
  const res=cat?resolveGlobalIdentity(cat,ticker):null;
  if(res?.status==="RESOLVED"&&res.record.market!=="US")return null;   // a foreign listing (AI.PA) is never mapped to a US issuer
  if(res?.status==="RESOLVED"){title=res.record.security_name;cls=res.record.security_class;}
 }catch{/* identity shards are optional here: the symbol shape still classifies */}
 const kind=secondaryKind(ticker,title,cls);
 if(!kind)return null;
 const hit=kind.issuer?await loadSealedCompanyViewModelFor(view,kind.issuer,now).catch(()=>null):null;
 const card=hit&&kind.issuer?buildCompanyCardFromViewModel(hit.shard,kind.issuer):null;
 if(card)return withNote(card,SECONDARY_NOTE);
 return null;   // no issuer card: the original unknown-symbol reason, never a preferred line
}
async function v342BareTickerAnswer(env:Env,ticker:string,typed:string):Promise<LineOutboundMessage[]|null>{
 const view=await pinPublicSnapshot(env);
 const now=Date.now();
 const [vmHit,options]=await Promise.all([
  loadSealedCompanyViewModelFor(view,ticker,now).catch(()=>null),
  v342OptionCardFor(env,ticker).catch(()=>null),
 ]);
 if(vmHit){
  const [uxRow,notCovered]=await Promise.all([
   uxRowFor(env,view,ticker),
   options?Promise.resolve(null):v342OptionNotCoveredMessage(env,ticker).catch(()=>null),
  ]);
  const company=await withNonUsNote(view,ticker,now,buildCompanyCardFromViewModel(vmHit.shard,ticker,{hasOptionCard:options!=null,...uxRow}));
  const messages=[...(company??[]),...(options??[]),...(notCovered?[notCovered]:[])];
  return messages.length>0&&messages.length<=5?messages:messages.slice(0,5);
 }
 if(!options){const gone=await v342EvictedAnswer(view,ticker,now);if(gone)return gone;}
 const looked=await v342LookupAnswer(view,ticker,now);
 if(looked){const messages=[...looked,...(options??[])];return messages.length<=5?messages:messages.slice(0,5);}
 const doc=await readV342Sealed(env);
 const fresh=doc!=null&&Date.parse(doc.generated_at)<=now+300000&&Date.parse(doc.generated_at)>=now-14*3600000;
 const inUniverse=fresh&&doc!.universe.some(x=>x.ticker===ticker);
 if(!inUniverse&&!options){const secondary=await v342SecondaryAnswer(view,ticker,now);if(secondary)return secondary;const reason=unknownSymbolReason(typed);return reason?[{type:"text",text:reason}]:null;}
 const company=inUniverse?(uxOn(env)?[{type:"text",text:formatV342Company(doc!,ticker,true)} as LineOutboundMessage]:buildV342CompanyMessages(doc!,ticker,{hasOptionCard:options!=null})):null;
 let notCovered:LineOutboundMessage|null=null;
 if(inUniverse&&!options){try{notCovered=await v342OptionNotCoveredMessage(env,ticker);}catch{notCovered=null;}}
 const messages=[...(company??[]),...(options??[]),...(notCovered?[notCovered]:[])];
 return messages.length>0&&messages.length<=5?messages:messages.slice(0,5);
}
async function readFreshV342Report(env:Env):Promise<V342GrowthReport|null>{
 const doc=await readV342Sealed(env);
 if(!doc)return null;
 const now=Date.now(),generated=Date.parse(doc.generated_at);
 return generated<=now+300000&&generated>=now-14*3600000?doc:null;
}
async function v342SystemStatusAnswer(env:Env,isText:boolean):Promise<LineOutboundMessage[]>{
 const [sec,macro,view]=await Promise.all([
  readFreshV342Report(env),
  loadV342MacroSnapshot(env),
  pinPublicSnapshot(env),
 ]);
 const rawOpt=view.integrity==="sealed"?await view.json<unknown>(["v213:options:v2"]).catch(()=>null):null;
 const opt=v342OriginalOptionsSourceStatus(rawOpt);
 return buildV342SystemStatusMessages({
  version:"3.8.0",
  secStatus:sec?"已封存有效":"未取得有效封存或已逾時",
  secGeneratedAt:sec?.generated_at??null,
  macroStatus:macro.doc?"已封存有效":"本輪資料未收錄",
  macroAsOf:macro.basisAsOf??macro.asOf,
  optionsStatus:opt.fresh?"已封存有效":opt.reason==="STALE"?"已逾時":"本輪未收錄",
  optionsAsOf:opt.as_of,
 },isText);
}
export async function v342SecLineAnswer(env:Env,query:ParsedQuery):Promise<LineOutboundMessage[]|string|null>{
 // v3.4.4: the macro industry product is routed before the bare-ticker shape (TOP5 is ticker-shaped), behind the same gates.
 const macro=await v342MacroLineAnswer(env,query,()=>readFreshV342Report(env));
 if(macro!==null)return macro;
 const action=v342QueryKind(query);
 if(!action)return null;
 if(action.kind==="menu")return buildV342MenuMessages(Boolean(action.text||env.V213_LINE_PRESENTATION==="text"));
 if(action.kind==="system-status")return v342SystemStatusAnswer(env,Boolean(action.text||env.V213_LINE_PRESENTATION==="text"));
 if(action.kind==="company-usage")return uxOn(env)?V352_COMPANY_USAGE_TEXT:V342_COMPANY_USAGE_TEXT;
 if(action.kind==="bare")return v342BareTickerAnswer(env,action.ticker!,query.normalized.trim());
 if(action.kind==="top20"){
  if(!action.text&&env.V213_LINE_PRESENTATION!=="text"){
   const view=await pinPublicSnapshot(env);
   const vm=await loadSealedTop20ViewModel(view,Date.now()).catch(()=>null);
   if(vm){try{return buildTop20FlexFromViewModel(vm,{ux:uxOf(env)});}catch(error){console.error("TOP20_VM_RENDER_FAILED_LEGACY_FALLBACK",error instanceof Error?error.message:String(error));/* last resort: the legacy report */}}
  }
  const doc=await readFreshV342Report(env);
  if(!doc)return MISSING_TEXT;
  if(action.text||env.V213_LINE_PRESENTATION==="text"||uxOn(env))return buildV342Top20Messages(doc,uxOn(env));   // V352_UX: the legacy flex shows the score, so its fallback is the score-free text
  // Flex is the answer; the text chunks stay only as the fallback when the Flex messages cannot be built.
  try{return buildV342Top20FlexMessages(doc);}catch{return buildV342Top20Messages(doc);}
 }
 {
  const view=await pinPublicSnapshot(env);
  const now=Date.now();
  const [vmHit,options]=await Promise.all([
   loadSealedCompanyViewModelFor(view,action.ticker!,now).catch(()=>null),
   v342OptionCardFor(env,action.ticker!).catch(()=>null),
  ]);
  if(vmHit){
   const uxRow=await uxRowFor(env,view,action.ticker!);
   const built=await withNonUsNote(view,action.ticker!,now,buildCompanyCardFromViewModel(vmHit.shard,action.ticker!,{hasOptionCard:options!=null,...uxRow}));
   if(built)return built;
  }
  const gone=await v342EvictedAnswer(view,action.ticker!,Date.now());
  if(gone)return gone;
  const looked=await v342LookupAnswer(view,action.ticker!,Date.now());
  if(looked)return looked;
 }
 const doc=await readFreshV342Report(env);
 if(!doc)return MISSING_TEXT;
 if(!doc.universe.some(x=>x.ticker===action.ticker)){const secondary=await v342SecondaryAnswer(await pinPublicSnapshot(env),action.ticker!,Date.now());if(secondary)return secondary;}
 const options=await v342OptionCardFor(env,action.ticker!).catch(()=>null);
 if(uxOn(env))return formatV342Company(doc,action.ticker!,true);
 return buildV342CompanyMessages(doc,action.ticker!,{hasOptionCard:options!=null})??formatV342Company(doc,action.ticker!);
}
