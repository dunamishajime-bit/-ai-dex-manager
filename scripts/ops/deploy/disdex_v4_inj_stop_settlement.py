"""Settle the exact, fully filled resident V4 STOP before a flat recovery."""
import json
import re
import subprocess

import disdex_runner_scoped_order_enable as gate
import disdex_stable4_pinned_boot_restore as boot


PROBE = r"""
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {AsterV3Client} from "./lib/aster-v3-client.ts";
import {advanceV4Intent, advanceV4Protection, V4ExecutionStore} from "./lib/v12-v4-execution-store.ts";
import {reconcileV4Funding} from "./lib/v12-v4-funding-ledger.ts";
import {applyProductionEvent} from "./lib/v12-v4-production-lifecycle.ts";
import {reconcileV4ExitTrades} from "./lib/v12-v4-venue-exit.ts";

const [sha, mode, path, specJson, expectedEvidence, deadlineMs] = process.argv.slice(1);
const spec=JSON.parse(specJson);
const hash=value=>createHash("sha256").update(value).digest("hex");
const requireValue=(ok, reason)=>{if(!ok) throw Error("V4_INJ_STOP_"+reason);};
const sameQuantity=(a,b)=>Number.isFinite(Number(a))&&Math.abs(Number(a)-b)<=1e-10;
const exactId=x=>typeof x==="number"?Number.isSafeInteger(x)&&x>0:typeof x==="string"&&/^[1-9][0-9]*$/.test(x);
const readOnly=async (input, init)=>{
  const u=new URL(String(input));
  requireValue(init?.method==="GET"&&!init.body&&u.origin==="https://fapi.asterdex.com"&&
    /^\/fapi\/v3\/(positionRisk|openOrders|order|userTrades|income)$/.test(u.pathname)&&u.searchParams.has("signature")&&
    (!/\/(order|userTrades|income)$/.test(u.pathname)||u.searchParams.get("symbol")==="INJUSDT"),"GET_ONLY");
  return fetch(input,{...init,redirect:"error"});
};

async function main(){
  requireValue(process.getuid?.()===1000&&["preview","apply","resume"].includes(mode),"INVOCATION");
  const prior=hash(readFileSync(path));
  const resuming=mode==="resume";
  requireValue(prior===(resuming?spec.committedLedgerSha256:spec.beforeSha256),"LEDGER_CHANGED");
  const store=new V4ExecutionStore(path,sha);
  const current=store.read();
  const archived=resuming?readFileSync(0):undefined;
  requireValue(!resuming||(expectedEvidence&&hash(archived)===spec.beforeSha256),"ARCHIVE_CHANGED");
  const doc=resuming?JSON.parse(archived.toString("utf8")):current;
  requireValue(doc.releaseSha===sha&&(!resuming||current.revision===doc.revision+1),"REVISION_CHANGED");
  const activeLegs=Object.values(doc.state.legs).filter(leg=>!["CLOSED","CANCELLED"].includes(leg.status));
  const [leg]=activeLegs;
  const protection=doc.protections[leg?.id];
  const cid=protection?.stopClientOrderId;
  const ownedStop=doc.intents[cid];
  const liveIntents=Object.values(doc.intents).filter(intent=>intent.stage!=="TERMINAL");
  const entryIntents=Object.values(doc.intents).filter(intent=>intent.legId===leg?.id&&intent.action==="ENTRY");
  const [entry]=entryIntents;
  requireValue(activeLegs.length===1&&leg?.status==="OPEN"&&leg.id===spec.legId&&
    leg.candidate.symbol==="INJUSDT"&&leg.candidate.effectiveSide==="LONG"&&leg.qty===3.5&&
    !leg.plannedExit&&leg.reservationUsd===0&&leg.exitRemainingQty===0&&
    !doc.state.executionReview&&!doc.state.foreign.length&&protection?.phase==="STOP_CONFIRMED"&&
    protection.protectedQty===leg.qty&&ownedStop?.clientOrderId===cid&&ownedStop.legId===leg.id&&
    liveIntents.length===1&&liveIntents[0]===ownedStop&&ownedStop.action==="STOP"&&
    ownedStop.stage==="ACKNOWLEDGED"&&exactId(ownedStop.venueOrderId)&&hash(cid)===spec.stopIdSha256&&
    hash(ownedStop.venueOrderId)===spec.venueIdSha256&&entryIntents.length===1&&
    entry.stage==="TERMINAL"&&exactId(entry.venueOrderId),"OWNER_CHANGED");

  const client=new AsterV3Client({baseUrl:process.env.ASTER_FUTURES_BASE_URL,
    userAddress:process.env.ASTER_USER_ADDRESS,privateKey:process.env.ASTER_API_PRIVATE_KEY,
    fetchImpl:readOnly,requestTimeoutMs:10000,readOnlyRateLimitMaxRetries:0});
  requireValue(client.hasTradingCredentials(),"AUTHORITY");
  async function get(read) {
    for(let attempt=0;;attempt++){
      try{return await read();}
      catch(error){
        const wait=/^ASTER_GLOBAL_RATE_BUDGET_SATURATED:([0-9]{1,4})$/.exec(error?.message??"");
        if(!wait||attempt===3||+wait[1]>8000)throw error;
        await new Promise(resolve=>setTimeout(resolve,+wait[1]+600));
      }
    }
  }
  const stop=await get(()=>client.getOrder("INJUSDT",cid));
  requireValue(stop.symbol==="INJUSDT"&&stop.clientOrderId===cid&&exactId(stop.orderId)&&
    String(stop.orderId)===ownedStop.venueOrderId&&stop.status==="FILLED"&&stop.side==="SELL"&&
    (stop.type==="STOP_MARKET"||(stop.type==="MARKET"&&stop.origType==="STOP_MARKET"))&&
    stop.reduceOnly===true&&stop.closePosition!==true&&sameQuantity(stop.origQty,leg.qty)&&
    sameQuantity(stop.executedQty,leg.qty),"TERMINAL_PROOF");
  const fills=await get(()=>client.getUserTrades("INJUSDT",{startTime:leg.entryTs,limit:1000}));
  const orders=new Set([entry.venueOrderId,ownedStop.venueOrderId]);
  requireValue(fills.length>1&&fills.length<1000&&new Set(fills.map(fill=>String(fill.id))).size===fills.length&&
    fills.every(fill=>fill.symbol==="INJUSDT"&&fill.positionSide==="BOTH"&&exactId(fill.id)&&exactId(fill.orderId)&&
      orders.has(String(fill.orderId))&&Number.isSafeInteger(fill.time)&&fill.time>=leg.entryTs&&
      Number(fill.qty)>0&&Number.isFinite(Number(fill.qty))&&Number(fill.price)>0&&Number.isFinite(Number(fill.price))&&
      fill.commissionAsset==="USDT"&&typeof fill.commission==="string"&&fill.commission.trim()&&
      Number.isFinite(Number(fill.commission))&&Number(fill.commission)>=0),"FILL_HISTORY");
  const sorted=[...fills].sort((a,b)=>a.time-b.time||String(a.id).localeCompare(String(b.id)));
  const opened=sorted.filter(fill=>String(fill.orderId)===entry.venueOrderId);
  const closed=sorted.filter(fill=>String(fill.orderId)===ownedStop.venueOrderId);
  const sum=(rows,amount)=>rows.reduce((total,row)=>total+amount(row),0);
  requireValue(opened.length&&closed.length&&opened.every(fill=>fill.side==="BUY")&&closed.every(fill=>fill.side==="SELL")&&
    opened.at(-1).time<closed[0].time&&sameQuantity(sum(opened,fill=>Number(fill.qty)),leg.qty)&&
    sameQuantity(sum(opened,fill=>Number(fill.qty)*Number(fill.price)),leg.entryNotional)&&
    sameQuantity(sum(opened,fill=>Number(fill.commission)),leg.feesUsd),"FILL_OWNERSHIP");
  const end=closed.at(-1).time;
  const funding=await get(()=>client.getIncomeHistory({symbol:"INJUSDT",incomeType:"FUNDING_FEE",startTime:opened[0].time,endTime:end,limit:1000}));
  requireValue(funding.length<1000&&funding.every(row=>row.symbol==="INJUSDT"&&
    row.time>=opened[0].time&&row.time<=end&&exactId(row.tranId)),"FUNDING_WINDOW");
  const positions=await get(()=>client.getPositions());
  const workingOrders=await get(()=>client.getOpenOrders());
  const at=Date.now();
  requireValue(positions.every(row=>typeof row.positionAmt==="string"&&row.positionAmt.trim()&&Number(row.positionAmt)===0)&&
    workingOrders.length===0&&end<=at&&hash(readFileSync(path))===prior,"FLAT_CHANGED");
  const evidence=hash(JSON.stringify([
    String(stop.orderId),stop.clientOrderId,stop.status,stop.type,stop.origType??null,stop.origQty,stop.executedQty,
    sorted.map(row=>[String(row.id),String(row.orderId),row.side,row.qty,row.price,row.commission,row.time]),
    [...funding].sort((a,b)=>a.time-b.time||String(a.tranId).localeCompare(String(b.tranId)))
      .map(row=>[String(row.tranId),row.time,row.income,row.asset]),
  ]));
  requireValue(!expectedEvidence||evidence===expectedEvidence,"SIGNED_PROOF_CHANGED");
  const eventId="venue-protection-close:"+cid;
  const recordedAt=resuming?current.state.journal.slice(doc.state.journal.length)
    .find(event=>event.type==="EXIT_REQUEST"&&event.id===leg.id&&event.eventId===eventId)?.ts:at;
  requireValue(Number.isSafeInteger(recordedAt)&&recordedAt>=end&&recordedAt<=at,"SETTLEMENT_TIME_CHANGED");
  const withFunding=reconcileV4Funding(doc.state,funding,recordedAt);
  const requested=applyProductionEvent(withFunding,{type:"EXIT_REQUEST",eventId,ts:recordedAt,id:leg.id,qty:leg.qty});
  const order={symbol:stop.symbol,clientOrderId:cid,orderId:stop.orderId,status:stop.status,side:stop.side,
    reduceOnly:stop.reduceOnly,quantity:Number(stop.origQty),executedQuantity:Number(stop.executedQty),
    averagePrice:Number(stop.avgPrice),averagePriceText:stop.avgPrice,quoteQuantity:Number(stop.cumQuote??0)};
  const result=reconcileV4ExitTrades(requested,leg.id,cid,order,closed,recordedAt,recordedAt);
  requireValue(!result.requiresReview&&result.state.legs[leg.id].status==="CLOSED"&&result.remainingQty===0,"SETTLEMENT_INCOMPLETE");
  const settled=advanceV4Protection(advanceV4Intent({...doc,state:result.state},cid,"TERMINAL",recordedAt),leg.id,"CLOSED",recordedAt);
  if(resuming){
    const replayed={...settled,revision:doc.revision+1};
    requireValue(hash(JSON.stringify(replayed)+"\n")===prior,"COMMITTED_SETTLEMENT_CHANGED");
  }
  if(mode==="apply"){
    requireValue(expectedEvidence&&Number.isSafeInteger(Number(deadlineMs))&&Date.now()<Number(deadlineMs)&&
      hash(readFileSync(path))===prior,"COMMIT_CHANGED");
    store.commit(doc.revision,settled);
    const current=store.read();
    requireValue(current.revision===doc.revision+1&&current.state.legs[leg.id]?.status==="CLOSED"&&
      current.intents[cid]?.stage==="TERMINAL"&&current.protections[leg.id]?.phase==="CLOSED","COMMIT_READBACK");
  }
  console.log(JSON.stringify({beforeSha256:spec.beforeSha256,evidenceSha256:evidence,observedAt:at,
    ledgerSha256:hash(readFileSync(path)),revision:doc.revision+(mode==="preview"?0:1)}));
}
main().catch(error=>{
  const reason=String(error?.message??"").split(":")[0];
  console.error(/^(V4_[A-Z_]+|ASTER_[A-Z_]+)$/.test(reason)?reason:"V4_INJ_STOP_WITNESS_FAILED");
  process.exitCode=1;
});
"""


def witness(release, source, state, spec, lease, *, evidence=None, archive=None):
    mode = "resume" if archive is not None else ("preview" if evidence is None else "apply")
    if archive is not None:
        gate.require(gate.SHA256_RE.fullmatch(evidence or ""), "V4_INJ_STOP_RESUME_EVIDENCE_REQUIRED")
    command = (
        'set -ae; for f in /etc/disdex/disdex-v13d-v11eq-v96.env '
        '/etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do . "$f"; done; set +a; '
        'export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json; '
        'exec /usr/sbin/runuser -u deploy --preserve-environment -- '
        '/usr/bin/node node_modules/tsx/dist/cli.mjs -e "$1" -- "${@:2}"'
    )
    gate.wait_for_aster_rate_budget_quiet()
    # The existing broker grants 120 seconds per renewal. Bound the entire
    # signed read and optional store commit inside this ownership interval.
    lease.assert_held()
    args = ["/bin/bash", "-c", command, "v4-inj-stop-witness", PROBE, source, mode,
            str(state), json.dumps(spec), evidence or "", str(boot.now() + 75_000)]
    result = subprocess.run(args, cwd=release, capture_output=True, text=True, timeout=85,
                            input=archive.decode("utf-8") if archive is not None else None)
    lease.assert_held()
    reason = result.stderr.strip()
    if result.returncode != 0 and re.fullmatch(r"(?:V4_INJ_STOP|ASTER)_[A-Z_]{1,65}", reason):
        raise ValueError(reason)
    gate.require(result.returncode == 0, "V4_INJ_STOP_WITNESS_FAILED")
    observed = json.loads(result.stdout)
    expected_ledger = spec["beforeSha256"] if mode == "preview" else spec.get("committedLedgerSha256")
    gate.require(observed["beforeSha256"] == spec["beforeSha256"] and
                 gate.SHA256_RE.fullmatch(observed["evidenceSha256"]) and
                 gate.SHA256_RE.fullmatch(observed["ledgerSha256"]) and
                 type(observed["observedAt"]) is int and 0 <= boot.now() - observed["observedAt"] <= 30_000 and
                 (observed["ledgerSha256"] == expected_ledger if mode != "apply" else
                  observed["ledgerSha256"] != spec["beforeSha256"]) and
                 (evidence is None or observed["evidenceSha256"] == evidence),
                 "V4_INJ_STOP_WITNESS_INVALID")
    return observed
