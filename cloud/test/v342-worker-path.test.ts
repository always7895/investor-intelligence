import { describe,it,expect,vi } from "vitest";
import { existsSync,readFileSync,readdirSync,writeFileSync } from "node:fs";
import { join,resolve } from "node:path";
import { V342_SEC_CORE, processAuthorizedLineEvent, type V211Env } from "../src/v213/v342-line";
// v3.8.0: the general Q&A lane is retired; a handler under the old symbol must stay uncalled.
const V211_GENERAL_QA = Symbol("v213.request-scoped-general-qa");
import { v342SecLineAnswer } from "../src/v213/v342-sec-growth";
const scratch=resolve(process.cwd(),"../..");
const receipts=resolve(scratch,"receipts");
// Environment-only: the B37/B38 receipts live in the (absent) scratch folder two levels above cloud/; skip when missing.
const HAS_RECEIPTS=existsSync(join(receipts,"b37-e2e-cycle-2-kv.json"));
const data=(HAS_RECEIPTS?JSON.parse(readFileSync(join(receipts,"b37-e2e-cycle-2-kv.json"),"utf8")).objects:{"snapshot:current":"{}"}) as Record<string,string>;
const pointer=JSON.parse(data["snapshot:current"]!);
const doc=(HAS_RECEIPTS?JSON.parse(data["snapshot:"+pointer.run_id+":v213:top20-report:latest"]!):{generated_at:"",ranks:[]}) as {
  generated_at:string;ranks:{ticker:string}[];
};
function fakeKv(initial:Record<string,string>={}){
  const state=new Map(Object.entries(initial));
  return {
    get:async(key:string,type?:unknown)=>{
      const raw=state.get(key);
      return raw===undefined?null:type==="json"?JSON.parse(raw):raw;
    },
    put:async(key:string,val:string)=>{state.set(key,val);},
    delete:async(key:string)=>{state.delete(key);},
  };
}
describe.skipIf(!HAS_RECEIPTS)("B37 actual v211 LINE event branch with offline stub-only replies",()=>{
  it("Top20 + company + arbitrary free-form never reach gateway/model nor a real LINE endpoint",async()=>{
    vi.useFakeTimers({toFake:["Date"]});vi.setSystemTime(new Date(doc.generated_at));
    const sent:string[]=[];let externalCalls=0;let modelCalls=0;
    const fetchMock=vi.spyOn(globalThis,"fetch").mockImplementation(async (input:RequestInfo|URL, init?:RequestInit)=>{
      const url=String(input);
      if(url!=="https://api.line.me/v2/bot/message/reply")throw new Error("NETWORK_FORBIDDEN");
      externalCalls++;
      const body=JSON.parse(String(init?.body)) as {messages:{text:string}[]};
      sent.push(body.messages.map(x=>x.text??JSON.stringify(x)).join("\n"));
      return new Response("{}",{status:200});
    });
    const env={
      PUBLIC_CACHE:fakeKv(data),
      TENANT_PRIVATE_CACHE:fakeKv(),
      EPHEMERAL_SECURITY_CACHE:fakeKv(),
      V342_SEC_ONLY_MODE:"true",
      V342_OFFLINE_PREVIEW_ONLY:"false",
      LINE_CHANNEL_SECRET:"SYNTHETIC_NOT_REAL",
      LINE_CHANNEL_ACCESS_TOKEN:"SYNTHETIC_NOT_REAL",
      [V342_SEC_CORE]:v342SecLineAnswer,
      [V211_GENERAL_QA]:async()=>{modelCalls++;throw new Error("MODEL_CALLED");},
    } as unknown as V211Env;
    const ctx={waitUntil:(_promise:Promise<unknown>)=>{throw new Error("JOB_LANE_FORBIDDEN");}} as unknown as ExecutionContext;
    const run=async(text:string)=>{
      await processAuthorizedLineEvent(env,ctx,{
        type:"message",replyToken:"SYNTHETIC_NOT_REAL",
        message:{id:"SYNTHETIC_NOT_REAL",type:"text",text},
      },"SYNTHETIC_NOT_REAL");
    };
    try {
      await run("Top20");
      await run("Top20 公司 "+doc.ranks[0]!.ticker);
      await run("請問明年股價會漲多少？");
      await run("期權");
      expect(modelCalls).toBe(0);
      expect(externalCalls).toBe(4);
      expect(sent[0]).toContain("SEC 財報成長 Top20");
      expect(sent[1]).toContain("SEC 公司分析");
      expect(sent[2]).toContain("自由問答已停用");
      expect(sent[3]).toContain("原有 B8.2 期權卡片來源");
      expect(sent[3]).toContain("來源日期：UNKNOWN");
      expect(sent[0]).toContain("無報價");
      writeFileSync(join(receipts,"v342-worker-top20-render.txt"),sent[0]!,{encoding:"utf8"});
      writeFileSync(join(receipts,"v342-worker-company-render.txt"),sent[1]!,{encoding:"utf8"});
      writeFileSync(join(receipts,"v342-worker-qa-disabled-render.txt"),sent[2]!,{encoding:"utf8"});
      writeFileSync(join(receipts,"b37-worker-options-stale-render.txt"),sent[3]!,{encoding:"utf8"});
    } finally {
      fetchMock.mockRestore();vi.useRealTimers();
    }
  });
});
