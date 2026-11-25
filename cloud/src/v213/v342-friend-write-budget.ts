/** B48 v342-only: bound friend own-data deletion by the accepted 950 UTC-day
 * account envelope WITHOUT changing the B8.2 owner and older friend lanes.
 * Old DO implementations fail closed. No second authorization or public endpoint.
 */
import { deleteTenantData, type StorageEnv } from "../storage";
import {
  gateReserveV342FriendUtcWrites, V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX,
  type FriendQaGateEnv,
} from "./friend-qa-gate";
const DAY_MS=86_400_000;
type Env=StorageEnv&FriendQaGateEnv;
export type GuardedDeleteResult={ok:true;deleted:number}|{ok:false};
export async function guardedV342FriendDeletion(
  env:Env, tenantId:string,
):Promise<GuardedDeleteResult>{
  if (!env.V213_FRIEND_QA_GATE || !tenantId) return {ok:false};
  const prefix=`tenant:${tenantId}:`;
  const seen=new Set<string>();
  let cursor:string|undefined;
  // Read-only preflight. Reject oversized/ambiguous pagination BEFORE epoch rotation.
  try{
    for(let pages=0;pages<V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX;pages++){
      const page=await env.TENANT_PRIVATE_CACHE.list({prefix,cursor});
      if(!page || !Array.isArray(page.keys) || typeof page.list_complete!=="boolean")
        return {ok:false};
      for(const row of page.keys){
        if(!row.name.startsWith(prefix)||seen.has(row.name))return {ok:false};
        seen.add(row.name);
        // 1 additional security epoch PUT plus N private deletes.
        if(seen.size>=V342_FRIEND_ADDITIONAL_UTC_WRITES_MAX)return {ok:false};
      }
      if(page.list_complete){cursor=undefined;break;}
      if(!page.cursor || page.cursor===cursor)return {ok:false};
      cursor=page.cursor;
    }
    if(cursor)return {ok:false};
    const count=seen.size+1;
    // Freeze the UTC bucket BEFORE asynchronous DO reservation. If midnight
    // passes during the round trip, the first mutation refuses rather than
    // writing on a day for which this operation has no reservation.
    const day=Math.floor(Date.now()/DAY_MS);
    if(!(await gateReserveV342FriendUtcWrites(env,count)))return {ok:false};
    let written=0;
    const counted=(fn:(...args:any[])=>Promise<unknown>)=>
      async(...args:any[])=>{
        if(Math.floor(Date.now()/DAY_MS)!==day || written>=count)
          throw new Error("V342_FRIEND_WRITE_BUDGET_EXHAUSTED_OR_DAY_CHANGED");
        written++;
        return fn(...args);
      };
    // Wrap only the two mutators that this existing B8.2 deletion uses.
    // An observed concurrent new key cannot exceed the previously reserved plan.
    const privateCache=new Proxy(env.TENANT_PRIVATE_CACHE,{
      get(target,key){
        if(key==="delete")return counted((...args)=>target.delete(...args as [string]));
        const value=Reflect.get(target,key);
        return typeof value==="function"?value.bind(target):value;
      },
    });
    const securityCache=new Proxy(env.EPHEMERAL_SECURITY_CACHE,{
      get(target,key){
        if(key==="put")return counted((...args)=>target.put(...args as [string,string]));
        const value=Reflect.get(target,key);
        return typeof value==="function"?value.bind(target):value;
      },
    });
    const deleted=await deleteTenantData({...env,
      TENANT_PRIVATE_CACHE:privateCache,EPHEMERAL_SECURITY_CACHE:securityCache},tenantId);
    return {ok:true,deleted};
  }catch{
    // Never claim deletion completed after a failed preflight or write. Epoch
    // rotation makes preceding private data unreachable if a concurrent race
    // exhausted the conservative allowance mid-delete.
    return {ok:false};
  }
}
