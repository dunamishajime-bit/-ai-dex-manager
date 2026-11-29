/** Offline, exact adopted P91 hourly review, candidates independent of wallet admission. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync,gzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";
import {reviewAdoptedP91Offline} from "../../lib/stable4-adopted-offline-entry-review";
import {type Raw,closedRows} from "../../lib/stable4-public-market-reconstruction";
import {buildPenguDualLsV2EvaluationSeries,evaluatePenguDualLsV2PositionBar,isPenguV8V64DynamicLongSignal,cooldownHoursForPenguExit,type PenguDualLsV2Position,type PenguDualLsV2ExitDecision} from "../../lib/pengu-dual-ls-v2";
import {createPenguShortV20State} from "../../lib/pengu-short-v20";
import {advancePenguShortV20TimedStops} from "../../lib/pengu-short-v20-timed-stop";
import {evaluateRecoveryV8PositionBar} from "../../lib/pengu-recovery-v8";
import {PENGU_DUAL_LS_V2} from "../../config/penguDualLsV2Runtime";
import {PENGU_RECOVERY_V8} from "../../config/penguRecoveryV8";
import {createPenguRiskOverlayState,evaluatePenguNewEntryGate,recordPenguHardStop,recordPenguClosedTrade,routeForPenguEntryVersion} from "../../lib/pengu-route-quarantine-dd-governor";
const H=3600000,M=300000,START=Date.UTC(2025,9,1),END=Date.UTC(2026,9,1),PIN="41a7674285f6db85714d7030beac9c7c458655ff";
const [input,out,mode]=process.argv.slice(2);const strictGross=mode==="STRICT_FIXED_GROSS";assert.ok(input&&out);mkdirSync(out,{recursive:true});
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
const buf=readFileSync(input),data=JSON.parse(gunzipSync(buf).toString("utf8"));
const paths=["lib/stable4-adopted-offline-entry-review.ts","lib/stable4-public-market-reconstruction.ts","lib/pengu-adopted-p91.ts","lib/stable4-research-decision-observation.ts","lib/pengu-dual-ls-v2.ts","lib/pengu-short-v20.ts","lib/pengu-short-v20-timed-stop.ts","lib/pengu-recovery-v8.ts","lib/pengu-route-quarantine-dd-governor.ts","config/penguDualLsV2Runtime.ts","config/penguRecoveryV8.ts","lib/pengu-dual-ls-v2-portfolio-runner.ts"];
const sourcePins=Object.fromEntries(paths.map(p=>{const b=execFileSync("git",["show",PIN+":"+p]);assert.equal(readFileSync(p,"utf8").replace(/\r\n/g,"\n"),b.toString().replace(/\r\n/g,"\n"));return [p,sha(b)];}));
const names=["asterPengu","asterBtc","binancePengu","binanceBtc","binanceEth","asterM5"] as const;
const tapes=Object.fromEntries(names.map(n=>[n,new Map<number,Raw>((data[n] as Raw[]).map(r=>[Number(r[0]),r]))])) as Record<typeof names[number],Map<number,Raw>>;
const reject:Record<string,number>={};
for(const n of names){const a=tapes[n],w=n==="asterM5"?M:H;let k=0;for(const [t,r] of a){try{assert.equal(closedRows([r],t+w,w).length,1);}catch{a.delete(t);k++;}}reject[n]=k;}
const funding=(data.funding as {fundingTime:number;fundingRate:number}[]).sort((a,b)=>a.fundingTime-b.fundingTime);
const hist=(t:number)=>{
 const get=(n:typeof names[number])=>Array.from({length:1344},(_,i)=>tapes[n].get(t-(1344-i)*H)).filter((r):r is Raw=>!!r);
 return {asterPengu:get("asterPengu"),asterBtc:get("asterBtc"),binancePengu:get("binancePengu"),binanceBtc:get("binanceBtc"),binanceEth:get("binanceEth"),asterM5:[tapes.asterM5.get(t)].filter((r):r is Raw=>!!r)};
};
const history=(t:number)=>{const z=hist(t);return {pengu1h:closedRows(z.asterPengu,t),btc1h:closedRows(z.asterBtc,t),penguFunding:funding.filter(f=>f.fundingTime<t)};};
type Review=ReturnType<typeof reviewAdoptedP91Offline>;
type Fill={ts:number;price:number;fraction:number;reason:string};
type Model={id:string;review:Review;entryTs:number;entryPrice:number|null;exits:Fill[];observedThrough:number;status:string;cooldownUntilTs:number;funding:{ts:number;rate:number;mark:number}[];hardStop:boolean};
const bar=(t:number)=>{const r=tapes.asterM5.get(t);if(!r)return;const [ts,open,high,low,close,volume]=r.map(Number);return {ts,open,high,low,close,volume};};
function model(o:Review):Model{
 const t=o.modelEntryEarliestTs!,r:Model={id:[o.route,t].join("|"),review:o,entryTs:t,entryPrice:null,exits:[],observedThrough:t,status:"ENTRY_M5_UNAVAILABLE",cooldownUntilTs:0,funding:[],hardStop:false};
 const first=bar(t);if(!first)return r;
 const seed=buildPenguDualLsV2EvaluationSeries(history(t-M),t).at(-1)?.features;
 if(!seed){r.status="EXIT_SEED_UNAVAILABLE";return r;}
 const route=o.route as PenguDualLsV2Position["entryVersion"],ep=first.open,sg=o.side as 1|-1;
 const gross=strictGross?PENGU_DUAL_LS_V2.fixedEntryGross:route==="RECOVERY_V8"?PENGU_RECOVERY_V8.initialGross:o.gross;
 let p:PenguDualLsV2Position={side:sg,entryTs:t,entryPrice:ep,quantity:1,gross,highWaterMark:ep,lowWaterMark:ep,entryVersion:route};
 if(route==="SHORT_V20")p.shortV20=createPenguShortV20State({entryPrice:ep,requestedGross:gross,entryAtr24Ratio:seed.atr24Ratio,btcEma168Distance:seed.btcEma168Distance,btcReturn24h:seed.btcReturn24h});
 if(route==="RECOVERY_V8")p.recoveryV8={version:"RECOVERY_V8",side:1,entryTs:t,entryPrice:ep,quantity:1,originalQuantity:1,originalGross:gross,remainingGross:gross,partialDefenseTriggered:false,highWaterMark:ep,logicalEntryPrice:ep,recoveryExecutionPrice:ep,protectionLifecycle:"MANUAL_REVIEW"};
 r.entryPrice=ep;r.status="PERIOD_END_OPEN";
 let left=1;
 const finish=(at:number,price:number,reason:PenguDualLsV2ExitDecision["reason"],reference:number)=>{
  if(at>=END)return;r.exits.push({ts:at,price,fraction:left,reason});left=0;r.status="MODELED_EXIT_NOT_FILL";r.hardStop=reason.includes("HARD_STOP");r.cooldownUntilTs=reference+cooldownHoursForPenguExit(reason)*H;
 };
 const hard=ep*(1-sg*(route==="RECOVERY_V8"?PENGU_RECOVERY_V8.exit.hardStopPct:sg===1?PENGU_DUAL_LS_V2.long.hardStopPct:PENGU_DUAL_LS_V2.short.hardStopPct));
 for(let k=t;k<END&&left>0;k+=M){
  const b=bar(k);if(!b){r.status="HOLD_M5_UNAVAILABLE";break;}const at=k+M;r.observedThrough=at;
  const ref=Math.floor(at/H)*H-H;
  if(sg===1?b.low<=hard:b.high>=hard){
   if(b.volume<=0){r.status="ZERO_VOLUME_STOP_TOUCH_UNPROVEN";break;}
   const why=route==="RECOVERY_V8"?"RECOVERY_V8_HARD_STOP":sg===1?"LONG_HARD_STOP":"SHORT_HARD_STOP";
   finish(at,sg===1?Math.min(b.open,hard):Math.max(b.open,hard),why,at);break;
  }
  let timed:PenguDualLsV2ExitDecision["reason"]|undefined;
  if(p.shortV20){const z=advancePenguShortV20TimedStops({position:p,state:p.shortV20,bars:[{timestampMs:k,open:b.open,high:b.high,low:b.low,close:b.close}]});p={...p,shortV20:z.state};if(z.action)timed=z.action.kind==="TIMED_NEGATIVE_3H_EXIT"?"SHORT_V20_TIMED_NEGATIVE_3H_EXIT":"SHORT_V20_TIMED_NEGATIVE_8H_EXIT";}
  let why:PenguDualLsV2ExitDecision["reason"]|undefined;
  if(at%H===0&&ref>=t){
   const h=history(at);if(h.pengu1h.length!==1344||h.btc1h.length!==1344){r.status="EXIT_H1_HISTORY_MISSING";break;}
   const rows=buildPenguDualLsV2EvaluationSeries(h,at),row=rows.at(-1);
   if(!row?.features||row.features.referenceTs!==ref){r.status="EXIT_H1_FEATURES_MISSING";break;}
   if(route==="RECOVERY_V8"){
    if(!p.recoveryV8||!row.recoveryV8){r.status="RECOVERY_STATE_MISSING";break;}
    const v64=isPenguV8V64DynamicLongSignal(rows,rows.length-1);
    const z=evaluateRecoveryV8PositionBar(p.recoveryV8,{...row.recoveryV8,ordinaryLongEligible:v64,baseLongSignal:v64});
    if(z.events.includes("PARTIAL_DEFENSE")){const next=bar(at);if(!next||!z.partialQuantity){r.status="PARTIAL_MODEL_PRICE_UNAVAILABLE";break;}r.exits.push({ts:at,price:next.open,fraction:z.partialQuantity,reason:"RECOVERY_V8_PARTIAL_DEFENSE"});left-=z.partialQuantity;}
    p={...p,quantity:z.updatedPosition.quantity,recoveryV8:{...p.recoveryV8,...z.updatedPosition}};
    why=z.kind==="HARD_STOP"?"RECOVERY_V8_HARD_STOP":z.kind==="TRAILING_STOP"?"RECOVERY_V8_TRAILING_STOP":z.kind==="MAX_HOLD"?"RECOVERY_V8_MAX_HOLD":z.kind==="YIELD_BASE_LONG"?"RECOVERY_V8_YIELD_BASE_LONG":undefined;
   }else{const z=evaluatePenguDualLsV2PositionBar(p,row.features);p=z.updatedPosition;why=z.exit?.reason;}
  }
  why=why??timed;
  if(why){const next=bar(at);if(!next){r.status="EXIT_M5_OPEN_UNAVAILABLE";break;}finish(at,next.open,why,ref);break;}
 }
 const until=r.exits.reduce((a,x)=>Math.max(a,x.ts),r.observedThrough);
 for(const f of funding){if(f.fundingTime<=t||f.fundingTime>=until)continue;const b=bar(Math.floor(f.fundingTime/M)*M-M);if(!b){r.status="FUNDING_MARK_UNAVAILABLE";break;}r.funding.push({ts:f.fundingTime,rate:f.fundingRate,mark:b.close});}
 return r;
}
const decisions:Review[]=[],models:Model[]=[];
for(let t=START;t<END;t+=H){
 const raw=hist(t),o=reviewAdoptedP91Offline({sourceReleaseSha:PIN,asof:t+M,raw,funding:funding.filter(f=>f.fundingTime<t),options:{recoveryV8Enabled:true,v64DynamicLongEnabled:true},hasPosition:false,cooldownUntilTs:0});
 decisions.push(o);
 if(o.status==="MODEL_ENTRY_CANDIDATE")models.push(model(o));
 if(t% (24*H)===0&&new Date(t).getUTCDate()===1)console.log("P91_MONTH",new Date(t).toISOString(),models.length);
}
const gz=(n:string,v:unknown)=>writeFileSync(join(out,n),gzipSync(Buffer.from(JSON.stringify(v)+"\n"),{level:9}));
gz("T04-candidates-and-exits.json.gz",{decisions,models,orderAuthority:false,venueFillCertified:false});
const byTime=new Map(models.map(m=>[m.entryTs,m]));
type Position={m:Model;qty:number;remaining:number;entryFee:number;fund:number;realized:number;exitFees:number;fi:number;ei:number;basis:number;notional:number;gross:number};
const results=[];
for(const bps of [10,30])for(const sizing of ["FIXED_INITIAL","CURRENT_EQUITY"] as const){
 let cash=10000,equity=10000,peak=10000,dd=0,latched=false,unknown=false,cooldown=0,risk=createPenguRiskOverlayState(),pos:Position|null=null;
 const fee=bps/20000,ledger:any[]=[],marks:any[]=[],admission:any[]=[],fundEvents:any[]=[],partialEvents:any[]=[];
 const obs=(e:number)=>{peak=Math.max(peak,e);dd=Math.max(dd,1-e/peak);if(dd>.3+1e-12)latched=true;};
 for(let t=START;t<=END;t+=M){
  if(pos){
   const p:Position=pos,m=p.m,sg=m.review.side;
   while(p.fi<m.funding.length&&m.funding[p.fi].ts<=t){const f=m.funding[p.fi++],amount=-sg*p.remaining*f.rate*f.mark;cash+=amount;p.fund+=amount;fundEvents.push({id:m.id,...f,amount});}
   while(p.ei<m.exits.length&&m.exits[p.ei].ts===t){
    const x=m.exits[p.ei++],q=Math.min(p.remaining,p.qty*x.fraction),pnl=sg*q*(x.price-m.entryPrice!),f=q*x.price*fee;cash+=pnl-f;p.realized+=pnl;p.exitFees+=f;p.remaining-=q;partialEvents.push({id:m.id,...x,quantity:q,pnl,fee:f});
    if(p.remaining<=p.qty*1e-9){
     const net=p.realized-p.entryFee-p.exitFees+p.fund,route=routeForPenguEntryVersion(m.review.route as any);
     ledger.push({id:m.id,route:m.review.route,side:sg,entryTs:m.entryTs,exitTs:t,entryPrice:m.entryPrice,entryFee:p.entryFee,exitFee:p.exitFees,funding:p.fund,netPnl:net,notional:p.notional,reason:x.reason,capitalLockMs:t-m.entryTs,modelOnly:true});
     risk=recordPenguClosedTrade(risk,route,net/p.basis,t);if(m.hardStop)risk=recordPenguHardStop(risk,route,t);cooldown=m.cooldownUntilTs;pos=null;break;
    }
   }
   if(pos&&(t>m.observedThrough||!bar(t-M)))unknown=true;
  }
  if(!unknown){equity=cash+(pos?pos.m.review.side*pos.remaining*(bar(t-M)!.close-pos.m.entryPrice!):0);obs(equity);}
  const m=byTime.get(t);
  if(t<END&&m){
   const route=routeForPenguEntryVersion(m.review.route as any),gate=evaluatePenguNewEntryGate(risk,route,t);
   let reason="MODEL_ENTER";
   if(pos)reason="OCCUPIED";else if(unknown)reason="UNRESOLVED_MARK_LATCH";else if(latched)reason="DD30_LATCHED";else if(t-M-H<cooldown)reason="COOLDOWN";else if(!gate.allowed)reason=gate.reason;else if(m.entryPrice===null)reason=m.status;else if(equity<=0)reason="NO_CAPITAL";else{
    const gross=strictGross?PENGU_DUAL_LS_V2.fixedEntryGross:m.review.route==="RECOVERY_V8"?PENGU_RECOVERY_V8.initialGross:m.review.gross,notional=gross*(sizing==="FIXED_INITIAL"?10000:equity),q=notional/m.entryPrice,entryFee=notional*fee;
    if(notional/(equity-entryFee)>3)reason="GROSS_CAP";else{const basis=equity;cash-=entryFee;equity-=entryFee;obs(equity);pos={m,qty:q,remaining:q,entryFee,fund:0,realized:0,exitFees:0,fi:0,ei:0,basis,notional,gross};}
   }
   admission.push({id:m.id,ts:t,reason});
  }
  marks.push({ts:t,equity:unknown?null:equity,cash,positionId:pos?.m.id??null,remaining:pos?.remaining??0,dd:unknown?null:1-equity/peak,latched});
 }
 const summary={bps,sizing,entered:admission.filter(a=>a.reason==="MODEL_ENTER").length,closed:ledger.length,wins:ledger.filter(x=>x.netPnl>0).length,terminalMarkedEquity:unknown?null:equity,maxObservedDdPct:100*dd,ddLatched:latched,unknown,terminalOpen:pos?.m.id??null,admissionCounts:Object.fromEntries([...new Set(admission.map(a=>a.reason))].map(k=>[k,admission.filter(a=>a.reason===k).length]))};
 results.push(summary);gz("T04-"+bps+"-"+sizing+".json.gz",{summary,ledger,marks,admission,fundEvents,partialEvents});
}
const report={schema:"gpt01-p91-annual-model/v1",grossMode:strictGross?"STRICT_FIXED_1X":"RESEARCH_CANDIDATE",marketMode:data.marketMode??"HISTORICAL",scenario:data.scenario??null,sourceCommit:PIN,sourcePins,inputSha256:sha(buf),inputPins:data.inputPins,invalidBars:reject,clocks:decisions.length,statusCounts:Object.fromEntries([...new Set(decisions.map(d=>d.status))].map(k=>[k,decisions.filter(d=>d.status===k).length])),candidateCount:models.length,routeCounts:Object.fromEntries([...new Set(models.map(m=>m.review.route))].map(k=>[k,models.filter(m=>m.review.route===k).length])),modelStatusCounts:Object.fromEntries([...new Set(models.map(m=>m.status))].map(k=>[k,models.filter(m=>m.status===k).length])),results,orderAuthority:false,venueFillCertified:false,fullNativeBt:false,limitations:["Historical M5 next-open model; stop touches with zero volume unresolved; no actual fills or venue mark/lot filters.","Recovery V8 partial model uses next M5 open; actual resident partial timing unverified.",strictGross?"Every positive candidate uses native strict fixedEntryGross 1.0x, including Recovery V8; partial quantity ratio unchanged. Runtime and foreign allocations not attested.":"Base long gross uses source review; Recovery gross uses adopted 0.5 initial gross. Historical effective runtime config not attested.",data.marketMode==="SYNTHETIC"?"Synthetic funding absent by design.":"Funding from ASTER with previous closed M5 price proxy; no fabricated funding.","Standalone wallet only; no foreign ownership or joint account DD."]};
writeFileSync(join(out,"T04-summary.json"),JSON.stringify(report,null,2)+"\n");console.log(JSON.stringify(report,null,2));

