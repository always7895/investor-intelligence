/** v3.4.2 installed SEC-only Worker, existing LINE access mode and model-free.
 *
 * B38 security invariant: ALL admin test-push aliases perform the exact v213
 * authenticateV21AdminRequest HMAC/time/body/one-use nonce claim BEFORE any
 * pairing, public snapshot, dedupe or LINE transport can be attempted.
 * The verified signed admin request is not a public webhook authorization.
 */
import { authenticateV21AdminRequest } from "../v21/admin";
import { handleV342Line, V342_SEC_CORE, type V211Env } from "./v342-line";
import { lineAccessMode } from "../v211/line-access";
import { friendGateConfigured } from "./friend-qa-gate";
import type { FreeRelayEnv } from "./free-relay";
import type { VersionEnv } from "./readiness";
import { v342SecLineAnswer } from "./v342-sec-growth";
import { renderCheckV346 } from "./v346-render-check";
import { broadcastV342Sec, scheduledV342Sec } from "./v342-broadcast";
import { pinPublicSnapshot } from "./public-snapshot";
import { OPTIONS_SHARD_KEYS } from "./market-observations";
import { v342OriginalOptionsSourceStatus } from "./v342-options-legacy";
// Preserve every B8.2 private Durable Object binding across the v342 entrypoint.
// The two legacy classes are re-exported unchanged; SEC-only disables free-form
// Q&A in the Worker, NOT the friend admission/rate-limit Durable Object.
export { V213BroadcastDedupe } from "./broadcast-dedupe";
export { V213FreeRelayRoute } from "./free-relay";
export { V213FriendQaGate } from "./friend-qa-gate";

type V342Env=V211Env & FreeRelayEnv & VersionEnv & {
  V342_OFFLINE_PREVIEW_ONLY?: string;
  V342_SEC_ONLY_MODE?: string;
  V213_COMPACT_QA_ENABLED?: string;
  V21_SCHEDULED_PUSH_ENABLED?: string;
  V213_LINE_ACCESS_MODE?: string;
};
function safeEnv(env:V342Env):V342Env{
  return {
    ...env,
    V342_SEC_ONLY_MODE:"true",
    V213_COMPACT_QA_ENABLED:"false",
    FREE_RELAY_ENABLED:"false",
    [V342_SEC_CORE]:v342SecLineAnswer,
  };
}
function json(value:unknown,status=200):Response{
  return new Response(JSON.stringify(value),{status,headers:{
    "content-type":"application/json; charset=utf-8",
    "cache-control":"no-store","x-content-type-options":"nosniff",
  }});
}
function errorCode(error:unknown,fallback:string):string{
  return error instanceof Error?error.message:fallback;
}
function validationStatus(code:string):number{
  if(/STATE|POINTER|CONCURRENT|COLLISION|ALREADY|MISMATCH|REPLAY|STALE|EXPIRED/.test(code))return 409;
  return 400;
}
/** Identical check order/status to the v213 production test-push route:
 * signature & freshness & body size -> nonce lookup -> durable one-use claim
 * -> only then invoke the owner-only sealed broadcast. Any auth failure is 401
 * with the original v213 error code. All aliases share the same nonce ledger.
 */
async function authenticatedV342TestPush(request:Request,env:V342Env):Promise<Response>{
  try{
    await authenticateV21AdminRequest(request,env);
  }catch(error){
    return json({ok:false,code:errorCode(error,"V213_AUTH_FAILED")},401);
  }
  try{
    return json(await broadcastV342Sec(safeEnv(env),"test"));
  }catch(error){
    const code=errorCode(error,"V213_TEST_PUSH_FAILED");
    return json({ok:false,code},validationStatus(code));
  }
}
/** Same auth order as test-push (HMAC/time/nonce first); renders every menu route, never calls LINE. */
async function authenticatedRenderCheck(request:Request,env:V342Env):Promise<Response>{
  try{
    await authenticateV21AdminRequest(request,env);
  }catch(error){
    return json({ok:false,code:errorCode(error,"V213_AUTH_FAILED")},401);
  }
  const safe=safeEnv(env);
  return json(await renderCheckV346(safe));
}
async function swedenHealthFlag(env:V342Env):Promise<string>{
  try{
    const view=await pinPublicSnapshot(safeEnv(env));
    if(view.integrity!=="sealed")return "PAUSED";
    const body=await view.json<unknown>(["v213:options:v2"]);
    if(!v342OriginalOptionsSourceStatus(body).fresh)return "PAUSED";
    const hasSweden=(doc:unknown)=>{
      const opts=doc&&typeof doc==="object"&&!Array.isArray(doc)?(doc as Record<string,unknown>).options:null;
      return Boolean(opts&&typeof opts==="object"&&!Array.isArray(opts)&&Object.keys(opts).some(k=>k.toUpperCase().endsWith(".ST")));
    };
    if(hasSweden(body))return "OPTIONS_SEALED_QUOTES_PAUSED";
    const extraKeys=OPTIONS_SHARD_KEYS.slice(1).filter(key=>typeof view.hasSealedObject==="function"&&view.hasSealedObject(key));
    const extraDocs=await Promise.all(extraKeys.map(key=>view.json<unknown>([key])));
    return extraDocs.some(hasSweden)?"OPTIONS_SEALED_QUOTES_PAUSED":"OPTIONS_SEALED_NO_SWEDEN_ROWS";
  }catch{
    return "PAUSED";
  }
}
export default {
  async fetch(request:Request,env:V342Env,ctx:ExecutionContext):Promise<Response>{
    const url=new URL(request.url);
    if(url.pathname==="/health"&&request.method==="GET")return json({
      ok:true,service:"investor-intelligence-v342-sec-only",
      product_version:"3.8.0",owner_only:lineAccessMode(env)==="owner_only",
      line_access_mode:lineAccessMode(env),friend_queue_configured:friendGateConfigured(env),ai_required:false,
      free_form_qa_enabled:false,source_method:"SEC_10K_ACC_BOUND_NO_QUOTE",
      sec_screened_universe:"FROZEN_13_LAYER_SEC_COHORT",
      options_card_code:"FROZEN_B8_2_UNCHANGED",
      options_source_staleness:"CHECKED_ON_EACH_QUERY",
      sweden:await swedenHealthFlag(env),broadcast_enabled:["1","true","yes","on"].includes(String(env.V21_SCHEDULED_PUSH_ENABLED??"").toLowerCase()),
      runtime_publication_supported:true,release_requires_separate_operator_acceptance:true,
    });
    // Disabled routes are side-effect-free; no auth nonce is consumed.
    if(url.pathname.startsWith("/v213/admin/free-relay-"))
      return json({ok:false,code:"V342_FREE_RELAY_DISABLED"},410);
    if(request.method==="POST"&&[
      "/v213/admin/test-push","/v21/admin/test-push",
    ].includes(url.pathname)){
      return authenticatedV342TestPush(request,env);
    }
    if(request.method==="POST"&&url.pathname==="/v213/admin/render-check")return authenticatedRenderCheck(request,env);
    // All remaining administrative and webhook handlers keep the original signed
    // auth, LINE webhook HMAC and owner gates (compact v342 line core).
    return handleV342Line(request,safeEnv(env),ctx);
  },
  async scheduled(controller:ScheduledController,env:V342Env,ctx:ExecutionContext):Promise<void>{
    // Only the original protected scheduled path is admitted; its existing
    // V21_SCHEDULED_PUSH_ENABLED, fresh-seal and owner/DO dedupe gates apply.
    ctx.waitUntil(scheduledV342Sec(safeEnv(env),controller.cron,controller.scheduledTime).then(()=>undefined));
  },
} satisfies ExportedHandler<V342Env>;
