import {createHash} from "node:crypto";
import {readFileSync,writeFileSync} from "node:fs";
import {join} from "node:path";
import {AsterV3Client} from "../../../lib/aster-v3-client";
import {exactVenueId,type LiveDdBaseline} from "../../../lib/stable4-live-accounting";
import {attestStable4ExternalOrder} from "../../../lib/stable4-live-external-order";
import {parseStable4ManualCloseProofs,verifyStable4ManualClose,type Stable4ManualCloseProof} from "../../../lib/stable4-live-manual-close";
import {reconcileV4ExternalFlatClose} from "../../../lib/v12-v4-venue-exit";

type Settlement = {
  symbol: string;
  storeSha256: string;
  entryOrderSha256: string;
  stopOrderSha256: string;
  closeOrderSha256: string;
  fillSha256s: string[];
  lastFillAt: number;
};

const hashId=(id:unknown)=>createHash("sha256").update(exactVenueId(id)).digest("hex");

async function main(){
 const [directory,rawPlan,runId]=process.argv.slice(2);
 const plan=JSON.parse(rawPlan) as {v4RuntimeSha:string;closeRecovery:Settlement};
 const recovery=plan.closeRecovery;
 if(!/^\/tmp\/disdex-sol-signed-[A-Za-z0-9_]+$/.test(directory)||!/^\d{1,20}$/.test(runId)
    ||!(/^[a-f0-9]{40}$/.test(plan.v4RuntimeSha))||recovery.symbol!=="SOLUSDT"||recovery.fillSha256s.length!==3)
  throw Error("STABLE4_LIVE_SOL_RECOVERY_CONTEXT_INVALID");

 const input=join(directory,"v4-before.json");
 if(createHash("sha256").update(readFileSync(input)).digest("hex")!==recovery.storeSha256)
  throw Error("STABLE4_LIVE_SOL_NATIVE_STORE_CHANGED");
 const native="/home/deploy/disdex-trading/releases/"+plan.v4RuntimeSha+"/lib/v12-v4-execution-store.ts";
 const {V4ExecutionStore}=require(native) as typeof import("../../../lib/v12-v4-execution-store");
 // Commit only to the isolated copy, through the installed Runner's store API.
 const store=new V4ExecutionStore(input,plan.v4RuntimeSha);
 const doc=store.read();
 const legs=Object.values(doc.state.legs).filter(l=>l.status!=="CLOSED"&&l.status!=="CANCELLED");
 const [leg]=legs;
 if(legs.length!==1||leg.status!=="OPEN"||leg.candidate.symbol!==recovery.symbol||leg.candidate.effectiveSide!=="SHORT")
  throw Error("STABLE4_LIVE_SOL_V4_OWNER_UNVERIFIED");
 const symbol=leg.candidate.symbol,protection=doc.protections[leg.id];
 const entry=Object.values(doc.intents).filter(row=>row.action==="ENTRY"&&row.legId===leg.id);
 const stop=doc.intents[protection?.stopClientOrderId??""];
 if(entry.length!==1||hashId(entry[0].venueOrderId)!==recovery.entryOrderSha256
    ||!stop||stop.stage!=="TERMINAL"||hashId(stop.venueOrderId)!==recovery.stopOrderSha256)
  throw Error("STABLE4_LIVE_SOL_STOP_OWNER_UNVERIFIED");

 const baseline=JSON.parse(readFileSync("/etc/disdex/stable4-live-dd-baseline.json","utf8")) as LiveDdBaseline;
 const old=parseStable4ManualCloseProofs(
  JSON.parse(readFileSync("/etc/disdex/stable4-dd-owner-manual-close.json","utf8")),baseline,
 );
 const allowed=new Set(["/fapi/v3/positionRisk","/fapi/v3/openOrders","/fapi/v3/order","/fapi/v3/userTrades","/fapi/v3/income"]);
 const client=new AsterV3Client({
  userAddress:process.env.ASTER_USER_ADDRESS,privateKey:process.env.ASTER_API_PRIVATE_KEY as `0x${string}`|undefined,
  readOnlyRateLimitMaxRetries:0,
  fetchImpl:(input,init)=>{
   const url=new URL(input);
   if(init?.method!=="GET"||url.origin!=="https://fapi.asterdex.com"||!allowed.has(url.pathname)||!url.searchParams.has("signature"))
    throw Error("STABLE4_LIVE_SOL_SIGNED_GET_ONLY");
   return fetch(input,{...init,redirect:"error"});
  },
 });
 if(!client.hasTradingCredentials())throw Error("STABLE4_LIVE_SOL_SIGNED_GET_CREDENTIALS");
 const requestAt=Date.now();
 const trades=await client.getUserTrades(symbol,{startTime:leg.entryTs,endTime:requestAt,limit:1000});
 const entryFills=trades.filter(f=>hashId(f.orderId)===recovery.entryOrderSha256);
 const closing=trades.filter(f=>hashId(f.orderId)===recovery.closeOrderSha256)
  .sort((a,b)=>Number(a.time)-Number(b.time)||(BigInt(exactVenueId(a.id))<BigInt(exactVenueId(b.id))?-1:1));
 if(trades.length!==4||entryFills.length!==1||closing.length!==3||closing.at(-1)?.time!==recovery.lastFillAt
    ||[...closing.map(f=>hashId(f.id))].sort().some((hash,i)=>hash!==recovery.fillSha256s[i])
    ||new Set(closing.map(f=>exactVenueId(f.id))).size!==3)
  throw Error("STABLE4_LIVE_SOL_FILL_HISTORY_CHANGED");

 const closedOrder=await client.getOrderByVenueId(symbol,exactVenueId(closing[0].orderId));
 const signedStop=await client.getOrderByVenueId(symbol,exactVenueId(stop.venueOrderId));
 const funding=await client.getIncomeHistory({symbol,incomeType:"FUNDING_FEE",startTime:leg.entryTs,
  endTime:recovery.lastFillAt,limit:1000});
 const positions=await client.getPositions();
 const openOrders=await client.getOpenOrders();
 const observedAt=Date.now();
 const close=attestStable4ExternalOrder(closedOrder,symbol,exactVenueId(closing[0].orderId),
  closing.map(f=>({...f})),baseline.atMs,observedAt);
 if(!close.reduceOnly||signedStop.status!=="EXPIRED"||funding.length!==0)
  throw Error("STABLE4_LIVE_SOL_VENUE_SETTLEMENT_CHANGED");
 const proof:Stable4ManualCloseProof={
  schema:"stable4-dd-owner-manual-close/v1",baselineAt:baseline.atMs,runner:"V4",symbol,
  clientOrderId:close.clientOrderId,orderId:close.orderId,fillId:exactVenueId(closing[0].id),atMs:recovery.lastFillAt,
  side:close.side,quantity:Number(close.executedQty),price:Number(closedOrder.avgPrice),reconciliationRunId:runId,
  fills:closing.map(f=>({fillId:exactVenueId(f.id),atMs:Number(f.time),quantity:Number(f.qty),price:Number(f.price)})),
 };
 const bundle={schema:"stable4-dd-owner-manual-close-set/v1",proofs:[...old,proof]};
 parseStable4ManualCloseProofs(bundle,baseline);
 verifyStable4ManualClose(proof,{...closedOrder},closing.map(fill=>({...fill})));

 const next=reconcileV4ExternalFlatClose(doc,{positions,openOrders,pendingCount:0,stop:signedStop,trades,
  funding,observedAt,closeOrder:closedOrder});
 const applied=store.commit(doc.revision,next);
 const fills=applied.state.journal.slice(doc.state.journal.length).filter(e=>e.type==="EXIT_FILL"&&e.id===leg.id);
 if(applied.state.legs[leg.id].status!=="CLOSED"||applied.protections[leg.id].phase!=="CLOSED"
    ||fills.length!==closing.length||applied.intents[stop.clientOrderId].stage!=="TERMINAL")
  throw Error("STABLE4_LIVE_SOL_NATIVE_SETTLEMENT_INVALID");
 writeFileSync(join(directory,"manual-after.json"),JSON.stringify(bundle)+"\n",{mode:0o600,flag:"wx"});
 console.log(JSON.stringify({status:"V4_SOL_SIGNED_CLOSE_PREPARED",closeFills:fills.length,
  originalRevision:doc.revision,newRevision:applied.revision,ordersSent:0,cancelsSent:0,positionChangesSent:0}));
}
main().catch((error:unknown)=>{
 const reason=error instanceof Error?error.message:"";
 console.error(/^(?:STABLE4_LIVE_[A-Z0-9_]+|V4_EXTERNAL_CLOSE_[A-Z0-9_]+|ASTER_GLOBAL_RATE_BUDGET_[A-Z0-9_]+(?::\d{1,9})?)$/.test(reason)
  ?reason:"STABLE4_LIVE_SOL_SIGNED_PREPARATION_FAILED");
 process.exitCode=1;
});
