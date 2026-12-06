import {constants} from "node:fs";
import {open,lstat,realpath} from "node:fs/promises";
import {createHash} from "node:crypto";
import {AsterV3Client} from "../lib/aster-v3-client";
import {buildFlatLiveDdBaseline,type FlatBaselineObservation} from "../lib/stable4-live-dd-baseline";
const BASELINE="/etc/disdex/stable4-live-dd-baseline.json";
async function present(path:string){try{await lstat(path);return true;}catch(e){if(e&&typeof e==="object"&&"code"in e&&e.code==="ENOENT")return false;throw e;}}
async function rootJson(path:string){
 const file=await open(path,constants.O_RDONLY|constants.O_NOFOLLOW);
 try{const s=await file.stat();if(!s.isFile()||s.uid!==0||(s.mode&0o022)!==0||s.size>8_000_000)throw Error("BASELINE_ROOT_INPUT_UNSAFE");return JSON.parse(await file.readFile("utf8"));}
 finally{await file.close();}
}
async function main(){
 if(process.platform!=="linux"||process.getuid?.()!==0)throw Error("BASELINE_ROOT_REQUIRED");
 const sha=String(process.env.DISDEX_RELEASE_SHA||""),goal=String(process.env.DISDEX_OWNER_GOAL_ID||"");
 if(!/^[a-f0-9]{40}$/.test(sha)||!goal||await realpath(process.cwd())!=="/home/deploy/disdex-trading/releases/"+sha)throw Error("BASELINE_EXACT_RELEASE_REQUIRED");
 if(await present(BASELINE)){
  const existing=await rootJson(BASELINE);
  if(existing.schema!=="stable4-live-baseline/v1"||existing.releaseSha!==sha||!Number.isSafeInteger(existing.atMs)||existing.equityUsd<=0)throw Error("BASELINE_MIGRATION_REQUIRED");
  console.log(JSON.stringify({status:"EXISTING_BASELINE_PRESERVED",atMs:existing.atMs,releaseSha:sha,ordersSent:0}));return;
 }
 // Never initialize over any known cumulative accounting generation.
 for(const path of ["/var/lib/disdex/shared/stable4-live/dd-ledger.json","/var/lib/disdex/shared/stable4-live/private-book.json",
  "/var/lib/disdex/shared/stable4-cumulative-dd.json","/var/lib/disdex/shared/stable4-runner-cumulative-dd.json","/var/lib/disdex/shared/runner-cumulative-dd.json"])
  if(await present(path))throw Error("EXISTING_DD_MIGRATION_REQUIRED");
 const holdBytes=await (await import("node:fs/promises")).readFile("/var/lib/disdex/shared/kill-switch.json");
 const hold=JSON.parse(holdBytes.toString()),expected=process.env.DISDEX_STABLE4_EXPECTED_HOLD_SHA256;
 if(!expected||createHash("sha256").update(holdBytes).digest("hex")!==expected||hold.active!==true||hold.action!=="HOLD_PROTECTED"||hold.scope!=="GLOBAL")throw Error("BASELINE_APPROVED_GLOBAL_HOLD_REQUIRED");
 const plan=await rootJson("/var/lib/disdex/unified-deploy/current-plan.json");
 if(plan.ordersEnabled!==false)throw Error("BASELINE_MONITOR_ONLY_REQUIRED");
 const client=new AsterV3Client({userAddress:process.env.ASTER_USER_ADDRESS,privateKey:process.env.ASTER_API_PRIVATE_KEY as `0x${string}`|undefined});
 if(!client.hasTradingCredentials())throw Error("BASELINE_SIGNED_GET_REQUIRED");
 const samples:FlatBaselineObservation[]=[];
 for(let cycle=0;cycle<3;cycle++){
  const balances=await client.getBalances(),positions=await client.getPositions(),openOrders=await client.getOpenOrders();
  samples.push({observedAt:Date.now(),balances,positions,openOrders,signedGet:true,mutationCount:0});
  if(cycle<2)await new Promise(resolve=>setTimeout(resolve,100));
 }
 const baseline=buildFlatLiveDdBaseline(samples,sha,goal);
 // The signed account stays flat under the existing no-order monitor contract.
 const after=await (await import("node:fs/promises")).readFile("/var/lib/disdex/shared/kill-switch.json");
 if(!after.equals(holdBytes))throw Error("BASELINE_HOLD_CHANGED");
 const directory=await lstat("/etc/disdex");
 if(!directory.isDirectory()||directory.isSymbolicLink()||directory.uid!==0||(directory.mode&0o022)!==0)throw Error("BASELINE_PARENT_UNSAFE");
 const file=await open(BASELINE,constants.O_WRONLY|constants.O_CREAT|constants.O_EXCL|constants.O_NOFOLLOW,0o440);
 try{await file.chown(0,1000);await file.writeFile(JSON.stringify(baseline)+"\n");await file.sync();}
 finally{await file.close();}
 console.log(JSON.stringify({status:"FIRST_NATIVE_BASELINE_CREATED_NOT_HISTORICAL_CERTIFICATION",atMs:baseline.atMs,releaseSha:sha,evidenceSha256:baseline.venueEvidenceSha256,ordersSent:0,cancelsSent:0,positionChangesSent:0}));
}
if(require.main===module)main().catch(()=>{console.error("STABLE4_DD_BASELINE_PREPARATION_FAILED_CLOSED");process.exitCode=1;});
