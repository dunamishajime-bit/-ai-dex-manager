/** GPT02 offline candidate observer. Never loads a runtime runner/client.
 * Reuses frozen source functions. No wallet admission, funding or official fills inferred.
 * Output directory must be new; input market archive is read-only.
 */
import {createHash} from "node:crypto";
import {readFileSync,writeFileSync,mkdirSync,existsSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync} from "node:zlib";
import assert from "node:assert/strict";
import {computeIdlePriorityFeatures,evaluateIdleGenericCandidate,evaluateIdlePriorityShort,type IdleH1Candle} from "../../lib/idle-priority-short-signal";
import {reviewIdleResearchBatch,initialIdleResearch,evaluateIdleLatestFromClosedMarket,type IdleTapeRow} from "../../lib/stable4-idle-research-policy";
import {IDLE_PRIORITY_SHORT_POLICY as I,type IdlePrioritySymbol} from "../../config/idlePriorityShortPolicy";
import {buildFetBrk48Signal,normalizeFetH1} from "../../lib/fet-brk48-signal";
import {FET_BRK48_RESIDUAL as F} from "../../config/fetBrk48Runtime";
import {replayFetBrk48ModeledM5,type FetModeledBar} from "../../lib/stable4-fet-offline-m5-exit";
import {createH48ResearchSequence,advanceH48ResearchSequence} from "../../lib/hype-h48-research-sequence";
import {evaluateH48ResearchEmergencyStop} from "../../lib/hype-h48-emergency-stop-research";
const H=3600000,M=300000,begin=Date.parse("2025-10-01T00:00:00Z"),end=Date.parse("2026-10-01T00:00:00Z");
const [runner,archive,out,sha]=process.argv.slice(2);
assert(["IDLE","FET","HYPE"].includes(runner)&&archive&&out&&/^[a-f0-9]{40}$/.test(sha),"USAGE runner archive new-output-dir baseline-sha");
assert(!existsSync(out),"OUTPUT_EXISTS");
mkdirSync(out,{recursive:true});
const inputHashes:Record<string,string>={};
const read=(p:string)=>{const b=readFileSync(p);inputHashes[p]=createHash("sha256").update(b).digest("hex");return b;};
const lines=(p:string)=>{const b=read(p);return (p.endsWith(".gz")?gunzipSync(b):b).toString("utf8").trim().split(/\r?\n/).filter(Boolean).map(x=>JSON.parse(x));};
const h1=(s:string)=>lines(join(archive,"aster-public-v3-h1",s+"-1h-20250924-20261001.jsonl.gz"));
const idleMap=(s:string)=>new Map<number,IdleH1Candle>(h1(s).map(r=>[+r[0],{ts:+r[0],open:+r[1],high:+r[2],low:+r[3],close:+r[4],quoteVolume:+r[7]}]));
const window=(m:Map<number,IdleH1Candle>,t:number,n:number)=>Array.from({length:n},(_,i)=>m.get(t-(n-i)*H)).filter((r):r is IdleH1Candle=>!!r);
const key=(x:{entryTs:number;symbol:string;route:string})=>[x.entryTs,x.symbol,x.route].join("|");
const err=(e:unknown)=>e instanceof Error?e.message:String(e);
const observations:any[]=[], candidates:any[]=[];
const summary:Record<string,any>={schema:"gpt02-secondary-candidate-observer/v1",runner,sourceSha:sha,periodUtc:[new Date(begin).toISOString(),new Date(end).toISOString()],orderAuthority:false,officialFillsProven:false,completeContinuousWalletBt:false,accountAdmission:"DEFERRED_REQUIRES_PEER_STATE",funding:"NOT_RECONCILED",capitalJpy:10000,feeBps:[10,30],requestedGrossCaps:{crypto:3,stock:4,total:4.25},ddLimitPct:30};
function priceFees(side:string,entry:number,exit:number){const grossReturn=(side==="SHORT"?entry-exit:exit-entry)/entry;return {grossReturn,feeOnlyReturn10:grossReturn-.001,feeOnlyReturn30:grossReturn-.003,excludesFunding:true};}
if(runner==="IDLE"){
 const btc=idleMap("BTCUSDT"),symbols=Object.keys(I.routes) as IdlePrioritySymbol[], data=new Map(symbols.map(s=>[s,idleMap(s)]));
 const tape=lines(join(archive,"DIRECTION_RESEARCH_20261109","IDLE_CURRENT_PRODUCTION_REPLAY_20261110","idle-production-candidates-with-m5-exits.jsonl")).filter(x=>x.entryTs>=begin&&x.entryTs<end);
 const expected=new Map(tape.map(x=>[key(x),x])),seen=new Set<string>(),counts:Record<string,number>={},gaps:Record<string,number>={};
 let state=initialIdleResearch(),latestComparable=0,latestMismatch=0,latestGap=0,featureMismatch=0;
 for(let t=begin;t<end;t+=H){
  const b=window(btc,t,73),rows:IdleTapeRow[]=[],items=new Map<string,any>();
  for(const sym of symbols){
   try{
    const f=computeIdlePriorityFeatures(t,window(data.get(sym)!,t,73),b),g=evaluateIdleGenericCandidate(f),sig=evaluateIdlePriorityShort(sym,f,g);
    const ob={at:t,symbol:sym,generic:g,signal:sig}; observations.push(ob);
    if(sig.accepted){const row={entryTs:t,symbol:sym,route:sig.route,features:f};rows.push(row);items.set(key(row),ob);}
   }catch(e){const reason=err(e);gaps[reason]=(gaps[reason]??0)+1;observations.push({at:t,symbol:sym,status:"MISSING_OR_INVALID_INPUT",reason});}
  }
  const batch=reviewIdleResearchBatch(state,t,rows);state=batch.state;
  for(const d of batch.decisions){
   const k=key(d.row),old=expected.get(k);seen.add(k);counts[d.reason]=(counts[d.reason]??0)+1;
   if(old&&Object.entries(d.row.features).some(([f,v])=>typeof v==="number"?Math.abs(v-old.features[f])>1e-12:v!==old.features[f]))featureMismatch++;
   let latest:any;
   try{latest=evaluateIdleLatestFromClosedMarket({decisionTs:t,tao:window(data.get("TAOUSDT")!,t,84),btc:window(btc,t,84)},items.get(k).signal);latestComparable++;if(latest.retained!==d.retained||latest.reason!==d.reason)latestMismatch++;}
   catch(e){latest={status:"MISSING_OR_INVALID_INPUT",reason:err(e)};latestGap++;}
   const item={runner,symbol:d.row.symbol,route:d.row.route,entryTs:t,side:"SHORT",id:old?.id??k,requestedGross:I.routes[d.row.symbol as IdlePrioritySymbol].gross,cooldownHours:I.cooldownHours,holdHours:items.get(k).signal.holdHours,r26:d,latestGate:latest,archivedModeledExit:old??null,accountAdmission:"DEFERRED_REQUIRES_PEER_STATE",orderAuthority:false};
   candidates.push(item);
  }
 }
 summary.counts=counts;summary.gaps=gaps;summary.expected=tape.length;summary.actual=candidates.length;summary.missing=[...expected.keys()].filter(k=>!seen.has(k));summary.extra=[...seen].filter(k=>!expected.has(k));summary.featureMismatch=featureMismatch;summary.latestGate={comparable:latestComparable,mismatch:latestMismatch,gap:latestGap};summary.exitEvidence="ARCHIVED_M5_MODELED_EXIT_ONLY_NOT_REEXECUTED";
}else if(runner==="FET"){
 const bars=normalizeFetH1(h1("FETUSDT"),end),byHour=new Map(bars.map(b=>[b.openTs,b])),m5=new Map<number,FetModeledBar>();
 for(const [part,suffix] of [["prefix","20250924-20260803"],["suffix","20260803-20261001"]])for(const r of lines(join(archive,"aster-public-v3-5m-"+part,"FETUSDT-5m-"+suffix+".jsonl.gz"))){
  const b={ts:+r[0],open:+r[1],high:+r[2],low:+r[3],close:+r[4],volume:+r[5]};const prior=m5.get(b.ts);if(prior)assert.deepEqual(prior,b,"FET_DUPLICATE_CONFLICT");else m5.set(b.ts,b);
 }
 const tape=JSON.parse(read(join(archive,"native-new-signal-20251001-20261001","native-FET-all-intent-modeled-5m-exit-audit.json")).toString("utf8")).trades;
 const expected=new Map<number,any>(tape.map((x:any)=>[x.entryTs,x]));let exitMatched=0;const mismatches:any[]=[];
 for(let t=begin;t<end;t+=H){
  const hist=Array.from({length:80},(_,i)=>byHour.get(t-(80-i)*H)).filter((x):x is NonNullable<typeof x>=>!!x);
  const sig=buildFetBrk48Signal(hist,t);observations.push({at:t,symbol:"FETUSDT",status:sig?"CANDIDATE":hist.length<73?"INSUFFICIENT_HISTORY":"NO_SIGNAL_NATIVE_GATE",historyCount:hist.length,signal:sig??null});
  if(!sig)continue;
  const open=m5.get(t)?.open;let exit:any;
  try{assert(open&&open>0,"ENTRY_OPEN_MISSING");exit=replayFetBrk48ModeledM5({entryTs:t,entryPrice:open,barAt:x=>m5.get(x)});const ref=expected.get(t);if(ref&&ref.entryPrice===open&&ref.exitTs===exit.ts&&ref.exitReason===exit.reason&&Math.abs(ref.exitPrice-exit.price)<1e-10)exitMatched++;else mismatches.push(t);}
  catch(e){exit={status:"MISSING_OR_INVALID_INPUT",reason:err(e)};}
  candidates.push({runner,symbol:sig.symbol,route:sig.strategyId,side:"LONG",entryTs:t,signal:sig,modelEntryOpen:open??null,modelExit:exit,requestedGross:F.maximumGross,minResidualGross:F.minimumResidualGross,cooldownHours:F.postExitCooldownHours,feeOnly:exit.price&&open?priceFees("LONG",open,exit.price):null,accountAdmission:"DEFERRED_REQUIRES_PEER_STATE",orderAuthority:false});
 }
 summary.expected=tape.length;summary.actual=candidates.length;summary.exitMatched=exitMatched;summary.mismatches=mismatches;summary.missing=[...expected.keys()].filter(t=>!candidates.some(x=>x.entryTs===t));summary.sourceHoldHours=F.holdHours;summary.requestedH48="NOT_PROVEN_BY_CURRENT_FET_CONFIG";summary.currentPolicy=F;
}else{
 const hm=new Map<number,any>(h1("HYPEUSDT").map(r=>[+r[0],r])),bm=new Map<number,any>(h1("BTCUSDT").map(r=>[+r[0],r]));
 const closed=(m:Map<number,any>,t:number)=>Array.from({length:25},(_,i)=>m.get(t-(25-i)*H)).filter(Boolean).map(r=>({openTs:+r[0],close:+r[4]}));
 let state=createH48ResearchSequence(sha),broken=false;
 for(let t=begin;t<end;t+=6*H){
  const b=hm.get(t);if(broken){observations.push({at:t,status:"SEQUENCE_BLOCKED_AFTER_GAP"});continue;}
  try{
   assert(b,"ENTRY_OPEN_MISSING");
   const next=advanceH48ResearchSequence({state,runtimeSha:sha,now:t,entry:{openTs:t,open:+b[1],observedAt:t},hypeClosed:closed(hm,t),btcClosed:closed(bm,t),existingHypePosition:false});state=next.state;observations.push({at:t,...next.decision});
   if(next.decision.status!=="RESEARCH_CANDIDATE")continue;
   const signal=next.decision.signal,exitTs=signal.logicalExitTs,exitOpen=hm.get(exitTs)?.[1];let exit:any;
   try{assert(exitTs<end,"EXIT_OUTSIDE_PERIOD");assert(exitOpen,"TIME_BOUNDARY_OPEN_MISSING");
    const hours=Array.from({length:48},(_,i)=>hm.get(t+i*H)).filter(Boolean).map(r=>({openTs:+r[0],open:+r[1],low:+r[3]}));
    exit={model10:evaluateH48ResearchEmergencyStop({logicalEntryTs:t,entryOpen:+b[1],logicalExitTs:exitTs,exitOpen:+exitOpen,hours,stopPct:8,feeBps:10}),model30:evaluateH48ResearchEmergencyStop({logicalEntryTs:t,entryOpen:+b[1],logicalExitTs:exitTs,exitOpen:+exitOpen,hours,stopPct:8,feeBps:30}),precision:"H1_RESEARCH_PROXY_NOT_RESIDENT_STOP8_TICK_OR_M5_CONFIRMED_FILL"};
   }catch(e){exit={status:"MISSING_OR_INVALID_INPUT",reason:err(e)};}
   candidates.push({runner,symbol:"HYPEUSDT",route:signal.route,side:"LONG",entryTs:t,signal,modelExit:exit,accountAdmission:"DEFERRED_REQUIRES_PEER_STATE",orderAuthority:false});
  }catch(e){observations.push({at:t,status:"MISSING_OR_INVALID_INPUT",reason:err(e)});broken=true;}
 }
 summary.actual=candidates.length;summary.sequenceComplete=!broken;summary.exitEvidence="H1_RESEARCH_STOP8_ONLY_NOT_NATIVE_TICK_M5";
}
summary.observations=observations.length;summary.candidateCount=candidates.length;summary.inputSha256=inputHashes;
for(const [name,rows] of [["observations",observations],["candidates",candidates]] as const){const bytes=rows.map(x=>JSON.stringify(x)).join("\n")+"\n";writeFileSync(join(out,name+".jsonl"),bytes,{flag:"wx"});summary[name+"Sha256"]=createHash("sha256").update(bytes).digest("hex");}
writeFileSync(join(out,"summary.json"),JSON.stringify(summary,null,2)+"\n",{flag:"wx"});
console.log(JSON.stringify(summary));
