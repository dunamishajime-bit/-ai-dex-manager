/** Offline M5 price model only. Never invokes venue clients or changes adopted policy. */
import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {createHash} from "node:crypto";
import {gunzipSync} from "node:zlib";
import assert from "node:assert/strict";
import {IDLE_PRIORITY_SHORT_POLICY as I} from "../../config/idlePriorityShortPolicy";
import {applyIdleProfitTrailBar,type IdleTrailState} from "../../lib/disdex-exit-overlay-contract";
import {evaluateHypeH48TimeOnlyExit} from "../../lib/hype-stable4-time-only-contract";
const [root,evidence,out]=process.argv.slice(2);
assert(root&&evidence&&out);
mkdirSync(out,{recursive:true});
const M=300000,H=3600000,END=Date.parse("2026-10-01T00:00:00Z");
const hashes:Record<string,string>={};
const hash=(b:Buffer|string)=>createHash("sha256").update(b).digest("hex");
const read=(p:string)=>{const b=readFileSync(p);hashes[p]=hash(b);return b;};
const lines=(b:Buffer)=>b.toString("utf8").trim().split(/\r?\n/).filter(Boolean).map(x=>JSON.parse(x));
type Bar={ts:number;open:number;high:number;low:number;close:number;volume:number};
function load(sym:string){
 const map=new Map<number,Bar>();
 for(const [part,date] of [["prefix","20250924-20260803"],["suffix","20260803-20261001"]]){
  for(const r of lines(gunzipSync(read(join(root,"aster-public-v3-5m-"+part,sym+"-5m-"+date+".jsonl.gz"))))){
   const b={ts:+r[0],open:+r[1],high:+r[2],low:+r[3],close:+r[4],volume:+r[5]};
   assert(Number.isSafeInteger(b.ts)&&b.ts%M===0&&+r[6]===b.ts+M-1&&[b.open,b.high,b.low,b.close,b.volume].every(Number.isFinite)&&b.low>0&&b.low<=Math.min(b.open,b.close)&&b.high>=Math.max(b.open,b.close)&&b.volume>=0,"INVALID_BAR");
   if(map.has(b.ts))assert.deepEqual(map.get(b.ts),b,"CONFLICTING_DUPLICATE");else map.set(b.ts,b);
  }
 }
 return map;
}
function idleExit(x:any,map:Map<number,Bar>){
 const t=x.entryTs,first=map.get(t);assert(first,"ENTRY_MISSING");
 const ep=first.open,deadline=t+x.holdHours*H;
 const hard=ep*(1+I.emergencyStopPct/100),tp=ep*(1-I.emergencyTakeProfitPct/100);
 let trail:IdleTrailState|undefined;const marks:any[]=[];
 for(let at=t;at<=deadline&&at<END;at+=M){
  const b=map.get(at);assert(b,"M5_GAP:"+at);
  if(at===deadline)return {entryPrice:ep,exitTs:at,exitPrice:b.open,exitReason:"MAX_HOLD",marks};
  // Previously armed protection is applied before a new completed bar changes trailing state.
  const stop=Math.min(hard,trail?.stopPrice??Infinity);
  marks.push({at:at+M,close:b.close,volume:b.volume});
  if(b.high>=stop)return {entryPrice:ep,exitTs:at+M,exitPrice:Math.max(b.open,stop),exitReason:"IDLE_HARD_STOP",marks};
  if(b.low<=tp)return {entryPrice:ep,exitTs:at+M,exitPrice:Math.min(b.open,tp),exitReason:"IDLE_TAKE_PROFIT",marks};
  if(x.symbol==="DOTUSDT"||x.symbol==="RENDERUSDT"){
   const z=applyIdleProfitTrailBar({side:"SHORT",entryPrice:ep,state:trail,bar:{timestampMs:at,open:b.open,high:b.high,low:b.low,close:b.close}});
   if(z.stopHit)return {entryPrice:ep,exitTs:at+M,exitPrice:z.triggerPrice!,exitReason:"IDLE_NATIVE_TRAIL",marks};trail=z.state;
  }
 }
 throw Error("TERMINAL_CENSORED");
}
function hypeExit(x:any,map:Map<number,Bar>){
 const t=x.entryTs,first=map.get(t);assert(first,"ENTRY_MISSING");
 const ep=first.open,deadline=x.signal.logicalExitTs,stop=ep*.92,marks:any[]=[];
 for(let at=t;at<=deadline&&at<END;at+=M){
  const b=map.get(at);assert(b,"M5_GAP:"+at);
  if(at===deadline){
   // A gap through protection at the deadline is distinguishable from an intrabar stop;
   // historical event ordering at this exact instant cannot be proven.
   const z=evaluateHypeH48TimeOnlyExit(x.signal.contract,at,{openTs:at,open:b.open,observedAt:at});
   assert(z.due);
   return {entryPrice:ep,exitTs:at,exitPrice:b.open,exitReason:"H48_TIME48_NEXTOPEN",stopTimeBoundaryAmbiguous:b.open<=stop,marks};
  }
  marks.push({at:at+M,close:b.close,volume:b.volume});
  if(b.low<=stop)return {entryPrice:ep,exitTs:at+M,exitPrice:Math.min(b.open,stop),exitReason:"H48_STOP8_M5_PROXY",stopTimeBoundaryAmbiguous:at+M===deadline,marks};
 }
 throw Error("TERMINAL_CENSORED");
}
const output:any={schema:"gpt02-secondary-m5-exits/v1",officialFillsProven:false,orderAuthority:false,completeWalletBt:false,model:"M5 confirmed-close stop touch, gap-aware open proxy; not resident tick or signed execution; zero volume not executable evidence",runners:{}};
for(const runner of ["IDLE","HYPE"]){
 const items=lines(read(join(evidence,runner,"candidates.jsonl"))), maps=new Map<string,Map<number,Bar>>();
 const results:any[]=[];const counts:Record<string,number>={};let matched=0,matchedPriceReason=0;
 for(const x of items){
  let result:any;
  try{
   if(!maps.has(x.symbol))maps.set(x.symbol,load(x.symbol));
   const y=runner==="IDLE"?idleExit(x,maps.get(x.symbol)!):hypeExit(x,maps.get(x.symbol)!);
   const prior=x.archivedModeledExit;
   const samePrice=prior&&Math.abs(y.exitPrice-prior.exitPrice)<1e-9&&Math.abs(y.entryPrice-prior.entryPrice)<1e-9;
   const sameReason=prior&&y.exitReason===prior.exitReason;
   const sameTime=prior&&y.exitTs===prior.exitTs;
   if(samePrice&&sameReason)matchedPriceReason++;
   if(samePrice&&sameReason&&sameTime)matched++;
   const raw=(runner==="IDLE"?y.entryPrice-y.exitPrice:y.exitPrice-y.entryPrice)/y.entryPrice;
   result={...y,rawReturn:raw,feeOnly10:raw-.001,feeOnly30:raw-.003,archivedMatch:runner==="IDLE"?{samePrice:!!samePrice,sameReason:!!sameReason,sameTime:!!sameTime,expected:prior}:null};
  }catch(e){result={status:"MISSING_OR_INVALID",reason:String(e)};}
  const k=result.exitReason??result.reason;counts[k]=(counts[k]??0)+1;
  results.push({runner,id:x.id??x.entryTs,symbol:x.symbol,route:x.route,entryTs:x.entryTs,retained:x.r26?.retained??true,model:result,accountAdmission:"DEFERRED",funding:null,officialFill:null});
 }
 const b=results.map(x=>JSON.stringify(x)).join("\n")+"\n";
 writeFileSync(join(out,runner+"-m5-exits.jsonl"),b,{flag:"wx"});
 output.runners[runner]={candidateCount:items.length,counts,matchedArchived:runner==="IDLE"?matched:null,matchedPriceReason:runner==="IDLE"?matchedPriceReason:null,retained:results.filter(x=>x.retained).length,complete:results.filter(x=>x.model.exitTs).length,outputSha256:hash(b),stopTimeBoundaryAmbiguous:results.filter(x=>x.model.stopTimeBoundaryAmbiguous).length};
}
output.inputSha256=hashes;
writeFileSync(join(out,"summary.json"),JSON.stringify(output,null,2)+"\n",{flag:"wx"});
console.log(JSON.stringify(output));
