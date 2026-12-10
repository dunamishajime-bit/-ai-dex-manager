"""Reconcile the stopped V4's single proven unsent BNB entry."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from disdex_aster_capacity_config_packet import immutable_bytes
from disdex_aster_capacity_recovery_files import capture_known_files, read_known_file, restore_one
from disdex_h48_stop8_permit_renewal import RenewalUnsettled, renewal_lease
from disdex_owner_approval import acquire_deployment_lock
from disdex_v4_budget_repair_live import BOOT_PATH, COUNTERS, HOLD, STATE, authorize, boot, emit, gate, quiescent, read_token

SOURCE = "feb2a1de035ec3f504049398876c28ccef6136f4"
UNIT = f"disdex-v12-v4@{SOURCE}.service"
SCOPE = "V12_V4"
PENDING = Path("/var/lib/disdex/shared/pending-exposure.json")
OPS = boot.OPS / "v4-bnb-unsent-reconcile"
RELEASE = gate.RELEASE_ROOT / SOURCE
BUDGET_PROJECTION = Path("/etc/disdex/v4-budget-projection/ea31c4f61415d671c157c15111edc793db9f54ba")
MODE = "reconcile-v4-bnb-unsent"
STATUS = "V4_BNB_UNSENT_RECONCILED"
READY = "V4_BNB_READY_FOR_SIGNATURE"
PLAN_ROOT = Path("docs/implementation/v4-bnb-unsent-reconcile")
EXECUTOR = Path(__file__).name

BUILD = r"""
import {readFileSync,writeFileSync} from "node:fs";
import {AsterApiError,AsterV3Client} from "./lib/aster-v3-client.ts";
import {normalizePendingExposureRegistry} from "./lib/disdex-pending-exposure-registry.ts";
import {V4ExecutionStore,appendV4ExecutionEvent,advanceV4Intent,advanceV4Protection} from "./lib/v12-v4-execution-store.ts";
async function run(){
 const [root,sha,cid,startedAt]=process.argv.slice(1);
 const journal=root+"/000.bin", pending=root+"/001.bin";
 const store=new V4ExecutionStore(journal,sha);
 const doc=store.read(), intent=doc.intents[cid];
 const leg=intent&&doc.state.legs[intent.legId];
 if(!intent||intent.stage!=="ACKNOWLEDGED"||intent.action!=="ENTRY"||intent.venueOrderId!==undefined||
    !leg||leg.status!=="PENDING_ENTRY"||leg.qty!==0||doc.protections[leg.id]?.phase!=="ENTRY_SENT"||
    doc.protections[leg.id].protectedQty!==0||doc.protections[leg.id].stopClientOrderId!==undefined)
  throw Error("V4_BNB_UNKNOWN_ENTRY_SCOPE_CHANGED");
 const intents=readFileSync("/var/lib/disdex/shared/stable4-live/intents.jsonl","utf8").split("\n")
  .filter(Boolean).map(row=>JSON.parse(row));
 if(intents.some(row=>row.clientOrderId===cid))throw Error("V4_BNB_TRANSMISSION_INTENT_EXISTS");
 const allowed=new Set(["time","positionRisk","openOrders","order","userTrades"]);
 const fetchImpl=(input,opts)=>{
  const u=new URL(input instanceof Request?input.url:String(input));
  if((opts?.method??"GET")!=="GET"||opts?.body||u.origin!=="https://fapi.asterdex.com"||
     !u.pathname.startsWith("/fapi/v3/")||!allowed.has(u.pathname.slice(9)))throw Error("V4_BNB_GET_ONLY");
  return fetch(input,{...opts,redirect:"error"});
 };
 const client=new AsterV3Client({fetchImpl,baseUrl:process.env.ASTER_FUTURES_BASE_URL,userAddress:process.env.ASTER_USER_ADDRESS,
   privateKey:process.env.ASTER_API_PRIVATE_KEY,readOnlyRateLimitMaxRetries:0,requestTimeoutMs:12000});
 if(!client.hasTradingCredentials())throw Error("V4_BNB_SIGNED_ACCOUNT_REQUIRED");
 for(let round=0;round<3;round++){
 const positions=await client.getPositions(),open=await client.getOpenOrders();
 if(!Array.isArray(positions)||positions.some(p=>!Number.isFinite(Number(p.positionAmt))||Number(p.positionAmt)!==0)||
    !Array.isArray(open)||open.length!==0)throw Error("V4_BNB_VENUE_NONFLAT");
 let absent=false;
 try{await client.getOrder("BNBUSDT",cid);}
 catch(e){if(e instanceof AsterApiError&&e.status===400&&e.code===-2013)absent=true;else throw e;}
 if(!absent)throw Error("V4_BNB_UNEXPECTED_VENUE_ORDER");
 const trades=await client.getUserTrades("BNBUSDT",{startTime:Number(startedAt)-1000,limit:1000});
 if(!Array.isArray(trades)||trades.length!==0)throw Error("V4_BNB_TRADE_HISTORY_NOT_EMPTY");
 }
 const now=Date.now();
 if(now-Number(startedAt)>86_400_000||now-Number(startedAt)<0)throw Error("V4_BNB_INCIDENT_WINDOW_INVALID");
 let next=appendV4ExecutionEvent(doc,{type:"ENTRY_TERMINAL",eventId:"local-presubmit-rejected:"+cid,ts:now,id:leg.id});
 next=advanceV4Intent(next,cid,"TERMINAL",now);
 next=advanceV4Protection(next,leg.id,"CLOSED",now,0);
 const output=root+"/orders.next";
 writeFileSync(output,readFileSync(journal),{flag:"wx",mode:0o600});
 const work=new V4ExecutionStore(output,sha);
 work.commit(doc.revision,next);
 const registry=normalizePendingExposureRegistry(JSON.parse(readFileSync(pending,"utf8")));
 const nextRegistry=normalizePendingExposureRegistry({...registry,updatedAt:now,entries:registry.entries.map(
   row=>row.reservationId===cid?{...row,status:"RELEASED",updatedAt:now}:row)});
 writeFileSync(root+"/pending.next",JSON.stringify(nextRegistry)+"\n",{flag:"wx",mode:0o600});
 console.log("V4_BNB_SIGNED_ABSENCE_PROVED");
}
run().catch(e=>{const m=String(e?.message??""); console.error(/^V4_BNB_[A-Z_]+$/.test(m)||/^ASTER_GLOBAL_RATE_BUDGET_(?:SATURATED:\d+|LOCK_TIMEOUT)$/.test(m)?m:"V4_BNB_SIGNED_PROOF_FAILED");process.exitCode=2;});
"""

def validate_plan(raw, stage):
    plan = json.loads(raw)
    gate.require(plan.get("schema") == "disdex-v4-bnb-unsent-reconcile/v1"
                 and plan.get("scope") == SCOPE and plan.get("sourceSha") == SOURCE
                 and plan.get("ordersEnabled") is False and plan.get("killSwitchSha256") == HOLD
                 and plan.get("operation") == MODE and plan.get("symbol") == "BNBUSDT",
                 "V4_BNB_PLAN_SCOPE_INVALID")
    for name in ("bootSha256", "journalSha256", "clientOrderIdSha256", "reservationSha256", "fatalSha256",
                 "budgetOverlaySha256", "budgetProxySha256"):
        gate.require(gate.SHA256_RE.fullmatch(str(plan.get(name))), "V4_BNB_PLAN_DIGEST_INVALID")
    gate.require(plan.get("fatalAt") == 1796860888 and type(plan.get("intentCreatedAt")) is int,
                 "V4_BNB_INCIDENT_TIME_INVALID")
    files = plan["executorsSha256"]
    gate.require(EXECUTOR in files and len(files) <= 40, "V4_BNB_EXECUTOR_MANIFEST_INVALID")
    for name, digest in files.items():
        gate.require(re.fullmatch(r"disdex_[a-z0-9_]+\.py", name)
                     and gate.sha256(immutable_bytes(stage/name, 0o400)) == digest,
                     "V4_BNB_EXECUTOR_CHANGED")
    return plan

def bound_budget_source(properties, filename="disdex-aster-global-rate-budget.ts"):
    overlay = BUDGET_PROJECTION / (filename + ".src")
    target = RELEASE / "lib" / filename
    matches = [part for part in properties.split() if part.split(":")[1:2] == [target.as_posix()]]
    return len(matches) == 1 and matches[0] in (f"{overlay.as_posix()}:{target.as_posix()}", f"{overlay.as_posix()}:{target.as_posix()}:rbind")


def prove_local_dd_hold():
    # The pinned executor checks this shared mark before calling any venue
    # endpoint that could submit a new order. A -2013 alone is insufficient.
    unit = boot.sysctl("cat", UNIT)
    for name, value in (
        ("DISDEX_STABLE4_DD_PREORDER_REQUIRED", "true"),
        ("DISDEX_STABLE4_DD_RUNNER", "V4"),
        ("DISDEX_STABLE4_DD_STATE_PATH", "/var/lib/disdex/shared/stable4-live/dd-ledger.json"),
    ):
        found = re.findall(r"(?:^|[ \"'])" + name + r"=([^ \"'\n]+)", unit, re.MULTILINE)
        gate.require(found and all(v == value for v in found), "V4_BNB_LIVE_DD_CONTRACT_CHANGED")
    gate.require("DISDEX_STABLE4_INTENT_PATH=" not in unit, "V4_BNB_INTENT_PATH_OVERRIDE")
    reports = subprocess.check_output(
        ["journalctl", "-u", "disdex-stable4-live-dd-writer.service", "--since", "@1796860868",
         "--until", "@1796860895", "--no-pager", "-o", "cat"], text=True, timeout=18)
    rows = [json.loads(line) for line in reports.splitlines() if line.startswith("{")]
    gate.require(len(rows) >= 2 and all(row.get("status") == "UNRECONCILED"
                 and row.get("event") == "STABLE4_LIVE_DD_RECONCILIATION_FAILED" for row in rows),
                 "V4_BNB_HISTORICAL_DD_HOLD_NOT_PROVEN")


def validate_incident(plan, *, reconciled=False):
    cfg = boot.load_plan(BOOT_PATH)
    gate.require(gate.sha256(immutable_bytes(BOOT_PATH, 0o444)) == plan["bootSha256"]
                 and cfg["holdSha256"] == HOLD, "V4_BNB_BOOT_CHANGED")
    if reconciled:
        boot.verify_shared(cfg)
    else:
        boot.verify_shared_identity(cfg)
        gate._validate_shared_risk_and_margin()
        read_target(plan)
    states = boot.verify_units({**cfg, "runners": [row for row in cfg["runners"] if row["scope"] == SCOPE]})
    prior = states[SCOPE]
    gate.require(quiescent(UNIT) and prior["ActiveState"] == "failed"
                 and gate._service_property(UNIT, "ExecMainStatus") == "2"
                 and not boot.sysctl("list-units", "--plain", "--no-legend", "--state=active,activating",
                                     "disdex-v12-v4@*.service", "disdex-v12-v4-monitor@*.service"),
                 "V4_BNB_STOPPED_INSTANCE_NOT_PROVEN")
    reports = subprocess.check_output(["journalctl","-u",UNIT,"--since","@"+str(plan["fatalAt"]-12),
        "--until","@"+str(plan["fatalAt"]+15),"--no-pager","-n","35","-o","cat"], text=True, timeout=18)
    matches = [line for line in reports.splitlines() if gate.sha256(line.encode()) == plan["fatalSha256"]]
    gate.require(len(matches) == 1, "V4_BNB_FATAL_RECORD_CHANGED")
    fatal = json.loads(matches[0])
    gate.require(fatal.get("status") == "V4_RUNNER_FAILED_CLOSED"
                 and fatal["error"] == "V4_AMBIGUOUS_ENTRY_NOT_ABSENT_PROOF",
                 "V4_BNB_PRESUBMIT_REJECTION_REQUIRED")
    prove_local_dd_hold()
    binds = gate._service_property(UNIT, "BindReadOnlyPaths")
    for filename, key in (("disdex-aster-global-rate-budget.ts", "budgetOverlaySha256"),
                          ("disdex-v4-rate-budget-proxy.ts", "budgetProxySha256")):
        gate.require(bound_budget_source(binds, filename), "V4_BNB_BOUND_BUDGET_SOURCE_CHANGED")
        immutable_bytes(BUDGET_PROJECTION / (filename + ".src"), mode=0o444, release_digest=plan[key])
    return cfg, states

def read_target(plan):
    meta, raw = read_known_file(STATE, 1000)
    pmeta, praw = read_known_file(PENDING,1000)
    doc, registry = json.loads(raw),json.loads(praw)
    gate.require(meta["sha256"] == plan["journalSha256"] and doc["releaseSha"] == SOURCE
                 and doc["schema"] == 2 and not doc["state"].get("executionReview"), "V4_BNB_JOURNAL_CHANGED")
    own = [(cid,row) for cid,row in doc["intents"].items() if row["stage"] != "TERMINAL"]
    gate.require(len(own) == 1, "V4_BNB_UNKNOWN_NOT_UNIQUE")
    cid, intent = own[0]
    leg = doc["state"]["legs"][intent["legId"]]
    others = [x for x in doc["state"]["legs"].values() if x["status"] not in ("CANCELLED","CLOSED")]
    gate.require(re.fullmatch(r"v12-v4-[a-f0-9]{28}",cid) and gate.sha256(cid.encode()) == plan["clientOrderIdSha256"]
                 and intent["createdAt"] == plan["intentCreatedAt"] and intent["stage"] == "ACKNOWLEDGED"
                 and intent["action"] == "ENTRY" and intent.get("venueOrderId") is None
                 and intent["command"]["symbol"] == leg["candidate"]["symbol"] == "BNBUSDT"
                 and others == [leg] and leg["status"] == "PENDING_ENTRY" and leg["qty"] == 0
                 and doc["protections"][leg["id"]]["phase"] == "ENTRY_SENT"
                 and doc["protections"][leg["id"]]["protectedQty"] == 0
                 and doc["protections"][leg["id"]].get("stopClientOrderId") is None,
                 "V4_BNB_LOCAL_LIFECYCLE_CHANGED")
    active = [row for row in registry["entries"] if row["status"] != "RELEASED"]
    gate.require(registry["accountScope"] == "ASTER_FUTURES" and len(active) == 1
                 and active[0]["reservationId"] == active[0]["idempotencyKey"] == cid
                 and active[0]["strategyId"] == SCOPE and active[0]["runtimeSha"] == SOURCE
                 and active[0]["symbol"] == "BNBUSDT" and active[0]["status"] == "PENDING"
                 and gate.sha256(gate.canonical(active[0])) == plan["reservationSha256"],
                 "V4_BNB_RESERVATION_CHANGED")
    return cid, (meta,raw),(pmeta,praw)

def build(directory,cid,started_at):
    tsx=gate._validate_tsx_runtime_for_release(release=RELEASE,tsx=RELEASE/"node_modules/.bin/tsx")
    shell=('set -ae; . /etc/disdex/disdex-v13d-v11eq-v96.env; . /etc/disdex/disdex-v12-pengu-v2-v52.env; '
           '. /etc/disdex/disdex-v12-v4.env; set +a; export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH='
           '/var/lib/disdex/shared/aster-rate-budget.json; exec "$@"')
    gate.wait_for_aster_rate_budget_quiet()
    r=subprocess.run(["/bin/bash","-c",shell,"v4-bnb","/usr/bin/node",str(tsx),"-e",BUILD,str(directory),SOURCE,cid,
                      str(started_at)],cwd=RELEASE,timeout=155,capture_output=True,text=True,check=False)
    if r.returncode or r.stdout.strip() != "V4_BNB_SIGNED_ABSENCE_PROVED":
        reason=r.stderr.strip()
        raise ValueError(reason if re.fullmatch(r"V4_BNB_[A-Z_]+|ASTER_GLOBAL_RATE_BUDGET_(?:SATURATED:[0-9]+|LOCK_TIMEOUT)",reason)
                         else "V4_BNB_SIGNED_PROOF_FAILED")
    return tuple(read_known_file(directory/name,0)[1] for name in ("orders.next","pending.next"))

def validate_delta(cid,before,after):
    old,new=map(json.loads,(before[0],after[0]))
    legid=old["intents"][cid]["legId"]
    gate.require(new["releaseSha"] == old["releaseSha"] == SOURCE and new["revision"] == old["revision"]+1
                 and new["intents"][cid]["stage"] == "TERMINAL"
                 and new["state"]["legs"][legid]["status"] == "CANCELLED"
                 and new["protections"][legid]["phase"] == "CLOSED"
                 and new["state"]["journal"][:-1] == old["state"]["journal"]
                 and new["state"]["journal"][-1]["eventId"] == "local-presubmit-rejected:"+cid,
                 "V4_BNB_JOURNAL_DELTA_INVALID")
    for k in ("intents","protections"):
        key=cid if k=="intents" else legid
        gate.require({i:r for i,r in old[k].items() if i!=key}=={i:r for i,r in new[k].items() if i!=key},
                     "V4_BNB_OTHER_LOCAL_INTENT_CHANGED")
    pn,qn=map(json.loads,(before[1],after[1]))
    oldrows={x["reservationId"]:x for x in pn["entries"]}
    newrows={x["reservationId"]:x for x in qn["entries"]}
    gate.require(len(newrows)==len(qn["entries"])==len(pn["entries"]) and oldrows.keys()==newrows.keys()
                 and newrows[cid] == {**oldrows[cid],"status":"RELEASED","updatedAt":newrows[cid]["updatedAt"]}
                 and qn["accountScope"]==pn["accountScope"]=="ASTER_FUTURES"
                 and all(newrows[k]==r for k,r in oldrows.items() if k!=cid), "V4_BNB_RESERVATION_DELTA_INVALID")

def main():
    candidate,run,ci,campaign,mode=sys.argv[1:]
    gate.require(os.geteuid()==0 and mode==MODE and gate.SHA_RE.fullmatch(candidate)
                 and all(gate.RUN_ID_RE.fullmatch(k) for k in (run,ci)) and gate.SHA256_RE.fullmatch(campaign),
                 "V4_BNB_ROOT_ARGUMENTS_INVALID")
    stage=Path(__file__).resolve().parent
    gate.trusted_dir(stage,0o700)
    raw=immutable_bytes(stage/"plan.json",0o400)
    plan=validate_plan(raw,stage)
    lock=boot.OPS/"deployment-execution.lock"
    boot.trusted(lock)
    with os.fdopen(os.open(lock,os.O_RDONLY|os.O_NOFOLLOW),"rb") as guard:
        acquire_deployment_lock(guard.fileno())
        validate_incident(plan)
        with renewal_lease(run) as lease:
            cid,old_state,old_pending=read_target(plan)
            OPS.mkdir(mode=0o700,exist_ok=True)
            gate.trusted_dir(OPS,0o700)
            directory=OPS/run
            snapshot=capture_known_files(directory,[STATE,PENDING],1000)
            after=build(directory,cid,plan["intentCreatedAt"])
            validate_delta(cid,(old_state[1],old_pending[1]),after)
            gate.require(read_target(plan)==(cid,old_state,old_pending),"V4_BNB_SNAPSHOT_CHANGED")
            validate_incident(plan)
            lease.assert_held()
            emit(READY, sourceSha=SOURCE)
            authorize(read_token(),candidate,run,ci,campaign,gate.sha256(raw),consume=True,orders_enabled=False)
            lease.assert_held()
            try:
                for path,previous,next_bytes in zip((STATE,PENDING),(old_state,old_pending),after,strict=True):
                    gate.require(read_known_file(path,1000)==previous,"V4_BNB_STATE_CHANGED_BEFORE_PUBLICATION")
                    restore_one(path,next_bytes,previous[0])
                    gate.require(read_known_file(path,1000)[1]==next_bytes,"V4_BNB_PUBLICATION_READBACK_FAILED")
            except BaseException:
                try:
                    lease.assert_held()
                    for path,previous,next_bytes in zip((PENDING,STATE),(old_pending,old_state),reversed(after),strict=True):
                        meta,cur=read_known_file(path,1000)
                        gate.require(cur in (previous[1],next_bytes),"V4_BNB_ROLLBACK_CONFLICT")
                        if cur!=previous[1]:
                            restore_one(path,previous[1],previous[0])
                        gate.require(read_known_file(path,1000)==previous,"V4_BNB_ROLLBACK_FAILED")
                except BaseException as e:
                    raise RenewalUnsettled("V4_BNB_ROLLBACK_NEEDS_AUDIT") from e
                raise
        validate_incident(plan, reconciled=True)
        emit(STATUS,sourceSha=SOURCE,ordersEnabled=False,positions=0,openOrders=0,recentBnbFills=0,
             orderNotFoundCode=-2013,reconciledEntries=1,releasedReservations=1,snapshotSha256=snapshot,**COUNTERS)

if __name__=="__main__":
    try:
        main()
    except (ValueError,KeyError,TypeError,OSError,RuntimeError,subprocess.SubprocessError) as error:
        message=str(error)
        sys.exit(message if re.fullmatch(r"[A-Z][A-Z_0-9]{3,95}(:[0-9]{1,8})?",message) else "V4_BNB_RECONCILE_BLOCKED")
