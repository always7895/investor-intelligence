#!/usr/bin/env python3
"""Local-only SEC growth snapshot, using original pinned v213 seal math without any KV PUT."""
from __future__ import annotations
import hashlib,json,sys
from datetime import datetime,timezone
from pathlib import Path
SCRATCH=Path(__file__).resolve().parents[1]  # installed runtime root
OUT=SCRATCH/"data/v342-sec-core/output"
import publish_sealed_snapshot as pub
def sha(data:bytes):return hashlib.sha256(data).hexdigest()
def jd(x):return json.dumps(x,ensure_ascii=False,separators=(",",":"),allow_nan=False)
def main():
    source=OUT/"v342-sec-growth-report.json"
    report=json.loads(source.read_text(encoding="utf-8"))
    if report["schema"]!="V342_SEC_GROWTH_TOP20_V2" or report.get("published") is not True or len(report["ranks"])!=20 or report.get("records")!=report["ranks"]:
        raise ValueError("SEC_REPORT_INVALID")
    # ASSEMBLY clock is independent of immutable annual filing/as-of evidence
    utc=datetime.now(timezone.utc).replace(microsecond=0)
    now=utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    pub.GENERATED_AT=now
    pub.PUBLISHED_DATA_AS_OF=now
    pub.PROMOTED_AT=now
    pub.CLAIMED_AT=now
    token=sha(source.read_bytes())
    suffix=token[:12]
    run_id=utc.strftime("%Y%m%dT%H%M%SZ")+"-"+suffix
    tx=token[:32]
    hold={"status":"INSUFFICIENT_EVIDENCE","reason":"NO_QUALIFIED_LEGACY_PRICE_DATA"}
    bodies={
        "v21:top20:latest":"[]",
        "scores:latest":"{}",
        "source_views:latest":"[]",
        "source_plan:latest":"[]",
        "reports:latest":jd(hold),
        "reports:morning:latest":jd(hold),
        "reports:evening:latest":jd(hold),
        "last_successful_pipeline_timestamp":now,
        "v212:top20-report:latest":jd({**hold,"records":[]}),
        "v213:top20-report:latest":jd(report),
        "v213:source-federation:latest":jd(hold),
        "v213:source-independence:latest":jd(hold),
        pub.MACRO_KEY:jd(hold)}
    assert all(key in bodies for key in pub.OBJECT_KEYS if key!="v213:activation-claim")
    claim={"schema_version":1,"transaction_id":tx,"run_id":run_id,
           "payload_digests":{name:pub._sha(bodies[pub.PAYLOAD_OBJECT[name]]) for name in pub.PAYLOAD_NAMES},
           "claimed_at":now}
    bodies["v213:activation-claim"]=jd(claim)
    metadata={"run_id":run_id,"transaction_id":tx}
    seal,sealdigest=pub.build_seal(bodies,metadata)
    pointer=pub.pointer_text(metadata,sealdigest)
    prefix="snapshot:"+run_id+":"
    objects={prefix+key:bodies[key] for key in [*pub.OBJECT_KEYS,pub.MACRO_KEY]}
    objects[prefix+pub.SEAL_KEY]=seal
    # The original sync reads immutable objects and pointer separately;
    # snapshot:current is uploaded LAST by the original signed syncer.
    directory=SCRATCH/"data/v342-snapshots"/run_id
    if directory.exists():raise RuntimeError("RUN_DIRECTORY_COLLISION")
    directory.mkdir(parents=True)
    (directory/"objects.json").write_text(jd(objects),encoding="utf-8")
    (directory/"pointer.raw.json").write_text(pointer,encoding="utf-8")
    summary={"schema":"V342_SEC_INSTALLED_SEAL_V1","run_id":run_id,"object_count":len(objects),
             "eager_object_count":len(pub.OBJECT_KEYS)+1,"seal_sha256":sealdigest,
             "report_sha256":sha(source.read_bytes()),"real_kv_puts":0,
             "real_cloudflare_calls":0,"publish_authorized":False,
             "required_runtime_checks":"CADENCE_AND_ORIGINAL_SIGNED_ALLOWANCE_ACCOUNT_PUT_CAP"}
    (directory/"summary.json").write_text(jd(summary)+"\n",encoding="utf-8")
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/"v342-seal-latest.json").write_text(jd({"local_seal_relative":str(directory.relative_to(SCRATCH)),
                    "local_object_count":len(objects),"real_puts":0})+"\n",encoding="utf-8")
    print(json.dumps({"status":"SEALED_OFFLINE_HOLD","eager":len(pub.OBJECT_KEYS)+1,
                      "local_objects":len(objects),"real_puts":0}))
if __name__=="__main__":main()
