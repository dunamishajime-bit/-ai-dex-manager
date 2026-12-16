import {open} from "node:fs/promises";
import {constants} from "node:fs";
import {AsterV3Client} from "../lib/aster-v3-client";
import {Stable4LiveDdWriter} from "../lib/stable4-live-dd-writer";
import type {LiveDdBaseline} from "../lib/stable4-live-accounting";
import {readStable4ManualCloseProofs} from "../lib/stable4-live-manual-close";
import {readStable4OperatorRoundTrips} from "../lib/stable4-live-manual-roundtrip";

/** Read-only accounting worker. Root must launch under the lifetime kernel flock. */
async function main(){
 const baselinePath="/etc/disdex/stable4-live-dd-baseline.json";
 const file=await open(baselinePath,constants.O_RDONLY|(constants.O_NOFOLLOW||0));
 let baseline:LiveDdBaseline;
 try{
  const s=await file.stat();
  if(!s.isFile()||s.uid!==0||(s.mode&0o022)!==0||s.size>32000)throw Error("STABLE4_DD_BASELINE_NOT_ROOT_PINNED");
  baseline=JSON.parse(await file.readFile("utf8")) as LiveDdBaseline;
 }finally{await file.close();}
 if(baseline.schema!=="stable4-live-baseline/v1"||!Number.isSafeInteger(baseline.atMs)||baseline.atMs<=0
  ||baseline.atMs>Date.now()||!Number.isFinite(baseline.equityUsd)||baseline.equityUsd<=0
  ||!/^[a-f0-9]{40}$/.test(baseline.releaseSha)||!/^[a-f0-9-]{36}$/.test(baseline.ownerGoalId))
  throw Error("STABLE4_DD_BASELINE_INVALID");
 if(process.env.DISDEX_STABLE4_DD_WRITER_KERNEL_LOCK_REQUIRED!=="true")throw Error("STABLE4_DD_WRITER_LAUNCH_CONTRACT_REQUIRED");
 const signedGetPaths=new Set(["/fapi/v3/balance","/fapi/v3/positionRisk","/fapi/v3/openOrders","/fapi/v3/order","/fapi/v3/userTrades","/fapi/v3/income"]);
 const client=new AsterV3Client({
  userAddress:process.env.ASTER_USER_ADDRESS,privateKey:process.env.ASTER_API_PRIVATE_KEY as `0x${string}`|undefined,
  fetchImpl:(input,init)=>{
   const url=new URL(input);
   if(init?.method!=="GET"||url.origin!=="https://fapi.asterdex.com"||!signedGetPaths.has(url.pathname)||!url.searchParams.has("signature"))
    throw Error("STABLE4_LIVE_WRITER_SIGNED_GET_ONLY");
   return fetch(input,{...init,redirect:"error"});
  },
 });
 if(!client.hasTradingCredentials())throw Error("STABLE4_DD_SIGNED_GET_CREDENTIALS_REQUIRED");
 const manualCloses=await readStable4ManualCloseProofs("/etc/disdex/stable4-dd-owner-manual-close.json",baseline);
 const operatorRoundTrips=await readStable4OperatorRoundTrips("/etc/disdex/stable4-dd-operator-round-trips.json",baseline);
 const worker=new Stable4LiveDdWriter("/var/lib/disdex/shared/stable4-live",baseline,client,manualCloses,operatorRoundTrips,true);
 let stopped=false;
 process.once("SIGTERM",()=>{stopped=true;});process.once("SIGINT",()=>{stopped=true;});
 do{
  try{const result=await worker.step();console.log(JSON.stringify({event:"STABLE4_LIVE_DD_READONLY_MARK",...result,mutationCount:0}));}
  catch(error){
   const message=error instanceof Error?error.message:"";
   const reason=/^(?:STABLE4_LIVE_[A-Z0-9_]+|ASTER_GLOBAL_RATE_BUDGET_[A-Z0-9_]+(?::\d{1,9})?)$/.test(message)
    ?message:"SIGNED_ACCOUNTING_READ_FAILED";
   console.error(JSON.stringify({event:"STABLE4_LIVE_DD_RECONCILIATION_FAILED",status:"UNRECONCILED",reason,mutationCount:0}));
   if(!process.argv.includes("--daemon")){process.exitCode=1;return;}
  }
  if(process.argv.includes("--daemon")&&!stopped)await new Promise(resolve=>setTimeout(resolve,10000));
 }while(process.argv.includes("--daemon")&&!stopped);
}
if(require.main===module)main().catch(()=>{console.error("STABLE4_LIVE_DD_WORKER_STARTUP_FAILED");process.exitCode=1;});
