/** Offline V4 route exit replay, model fills only, no runtime access. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,readdirSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync,gzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";
import {productionExitSpec,evaluateProductionExit,evaluateNativeProductionExit,nativeEvidenceForProductionRoute,type Leg,type H1Bar} from "../../lib/v12-v4-production-lifecycle";
import {createV4FourRuleState,observeV4FourRuleM5,observeV4FourRuleH1,desiredV4FourRuleStop} from "../../lib/v12-v4-four-rule-policy";
import {isAdoptedR21Route,adoptedR21M5Exit,R21_COOLDOWN_MS} from "../../lib/v12-v4-adopted-r21";
import {protectiveLevels} from "../../lib/v12-x1-all";
import type {V12V4ShadowCandidate} from "../../lib/v12-multilogic-v4-shadow";
const H=3600000,M=300000,START=Date.UTC(2025,9,1),END=Date.UTC(2026,9,1),PIN="41a7674285f6db85714d7030beac9c7c458655ff";
const [root,entry,out,mode]=process.argv.slice(2);const synthetic=mode==="SYNTHETIC_NO_FUNDING"||mode==="SYNTHETIC_STRICT_RANK_ADMISSION";const strictRank=mode==="STRICT_RANK_ADMISSION"||mode==="SYNTHETIC_STRICT_RANK_ADMISSION";assert.ok(root&&entry&&out);mkdirSync(out,{recursive:true});
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex"),inputs:Record<string,string>={};
function read(p:string){const b=readFileSync(p);inputs[p]=sha(b);return p.endsWith(".gz")?gunzipSync(b).toString("utf8"):b.toString("utf8");}
const sourcePins=Object.fromEntries(["lib/v12-v4-production-lifecycle.ts","lib/v12-v4-four-rule-policy.ts","lib/v12-v4-adopted-r21.ts","lib/v12-x1-all.ts","lib/v12-v4-time-stop-approval.ts","lib/v12-v4-runner-engine.ts"].map(p=>{const b=execFileSync("git",["show",PIN+":"+p]);assert.equal(readFileSync(p,"utf8").replace(/\r\n/g,"\n"),b.toString().replace(/\r\n/g,"\n"),p);return [p,sha(b)];}));
type Entry={key:string;firstObservedTs:number;entryEligibleTs:number;firstObservedAtEligibleClock:boolean;candidate:V12V4ShadowCandidate;entryAtr:number};
const entries=JSON.parse(read(entry)).candidates as Entry[];if(!synthetic)assert.equal(entries.length,1464);
type Bar=H1Bar&{volume:number};const h1=new Map<string,Map<number,Bar>>(),m5=new Map<string,Map<number,Bar>>();
const funds=new Map<string,{ts:number;rate:number}[]>();
const rejected:Record<string,number>={};
function loadTape(sym:string,width:number,folders:string[]){
 const map=new Map<number,Bar>(),bad=new Set<number>();let reject=0;
 for(const dir of folders){const f=join(root,dir),files=readdirSync(f).filter(x=>x.startsWith(sym+"-")&&x.endsWith(".jsonl.gz"));for(const n of files){
 for(const l of read(join(f,n)).trim().split(/\r?\n/)){const a=JSON.parse(l),[t,open,high,low,close,volume,ct]=a.slice(0,7).map(Number);if(t<START||t>=END)continue;
 if(t%width||ct!==t+width-1||![open,high,low,close,volume].every(Number.isFinite)||low<=0||low>Math.min(open,close)||high<Math.max(open,close)||volume<0){bad.add(t);map.delete(t);reject++;continue;}
 if(bad.has(t))continue;const b={openTs:t,open,high,low,close,volume};if(map.has(t)&&JSON.stringify(map.get(t))!==JSON.stringify(b)){bad.add(t);map.delete(t);reject++;continue;}map.set(t,b);
 }}}rejected[sym+":"+width]=reject;return map;
}
for(const sym of [...new Set(entries.map(e=>e.candidate.symbol))]){
 h1.set(sym,loadTape(sym,H,["aster-public-v3-h1"]));m5.set(sym,loadTape(sym,M,["aster-public-v3-5m-prefix","aster-public-v3-5m-suffix"]));
 if(synthetic){funds.set(sym,[]);continue;}
 const a=JSON.parse(read(join(root,"aster-public-funding",sym+"-20251001-20261001.json"))) as {fundingTime:number;fundingRate:string;symbol:string}[];
 const f=a.map(x=>{assert.equal(x.symbol,sym);assert.ok(Number.isFinite(Number(x.fundingRate)));return {ts:x.fundingTime,rate:Number(x.fundingRate)};}).sort((a,b)=>a.ts-b.ts);
 assert.equal(f.length,1095);f.forEach((x,i)=>assert.ok(Math.abs(x.ts-(START+i*8*H))<60000));funds.set(sym,f);
}
type Model={key:string;candidate:V12V4ShadowCandidate;entryAtr:number;entryTs:number;entryPrice:number|null;exitTs:number|null;exitPrice:number|null;reason:string;observedThrough:number;funding:{ts:number;rate:number;mark:number;perUnit:number}[]};
function model(e:Entry):Model{
 const c=e.candidate,t=e.entryEligibleTs,s=c.symbol,sg=c.effectiveSide==="LONG"?1:-1,ht=h1.get(s)!,mt=m5.get(s)!,first=mt.get(t);
 const r:Model={key:e.key,candidate:c,entryAtr:e.entryAtr,entryTs:t,entryPrice:null,exitTs:null,exitPrice:null,reason:"ENTRY_M5_OPEN_MISSING",observedThrough:t,funding:[]};
 if(!e.firstObservedAtEligibleClock){r.reason="LATE_FIRST_OBSERVATION";return r;}
 if(!first)return r;
 if(!(e.entryAtr>0)){r.reason="ENTRY_ATR_UNAVAILABLE";return r;}
 const ep=first.open,spec=productionExitSpec(c.route),deadline=t+spec.hours*H;
 const leg={id:e.key,candidate:c,qty:1,entryNotional:ep,entryTs:t,entryAtr:e.entryAtr,status:"OPEN",nativeExitEvidence:nativeEvidenceForProductionRoute(c.route),fourRuleState:createV4FourRuleState()} as Leg;
 r.entryPrice=ep;r.reason="PERIOD_END_OPEN";
 const initialStop=spec.kind==="TIME"?ep*(1-sg*.08):spec.kind==="ATR"?ep-sg*spec.sl*e.entryAtr:protectiveLevels(ep,e.entryAtr,c.effectiveSide).initialStop;
 const close=(at:number,price:number,reason:string)=>{if(at>=END){r.reason="PERIOD_END_OPEN";return;}r.exitTs=at;r.exitPrice=price;r.reason=reason;};
 for(let k=t;k<Math.min(deadline,END);k+=M){
  const b=mt.get(k);if(!b){r.reason="HOLD_M5_UNAVAILABLE";break;}
  const at=k+M;r.observedThrough=at;
  try{
   if(isAdoptedR21Route(c.route)){
    const z=adoptedR21M5Exit(c.route,t,ep,{...b,observedAt:at},k,at);if(z){close(z.exitTs,z.price,z.reason);break;}leg.r21LastM5OpenTs=k;
   }else{
    const stop=desiredV4FourRuleStop({route:c.route,side:c.effectiveSide,fill:ep,state:leg.fourRuleState!})??initialStop;
    if(sg===1?b.low<=stop:b.high>=stop){close(at,sg===1?Math.min(stop,b.open):Math.max(stop,b.open),"MODEL_RESIDENT_STOP");break;}
    const z=observeV4FourRuleM5({route:c.route,side:c.effectiveSide,entryTs:t,fill:ep,state:leg.fourRuleState!,bar:{...b,observedAt:at}});leg.fourRuleState=z.state;
    if(z.exitCandidate){close(z.exitCandidate.exitTs,z.exitCandidate.modelPrice,z.exitCandidate.reason);break;}
   }
   if(at%H===0){
    if(isAdoptedR21Route(c.route)){if(at===deadline&&at<END){const next=mt.get(at);if(next)close(at,next.open,"R21_TIME"+spec.hours);else r.reason="TIME_EXIT_PRICE_UNAVAILABLE";break;}continue;}
    const bar=ht.get(at-H);if(!bar){r.reason="HOLD_H1_UNAVAILABLE";break;}
    const next=ht.get(at);const nextOpen=next&&at<END?{ts:at,price:next.open}:undefined;
    if(at===END)break;
    let ex=spec.kind==="NATIVE"?null:evaluateProductionExit(leg,bar,at,nextOpen);
    if(spec.kind==="NATIVE"){const z=evaluateNativeProductionExit(leg,bar,at,nextOpen);leg.nativeStop=z.stop;leg.nativePeak=z.peak;leg.previousExitBar=bar;ex=z.decision;}
    if(ex){close(ex.exitTs,ex.price,ex.reason);break;}
    if(!isAdoptedR21Route(c.route)){const z=observeV4FourRuleH1({route:c.route,side:c.effectiveSide,entryTs:t,fill:ep,state:leg.fourRuleState!,bar:{...bar,observedAt:at}});leg.fourRuleState=z.state;if(z.exitCandidate){close(z.exitCandidate.exitTs,z.exitCandidate.modelPrice,z.exitCandidate.reason);break;}}
   }
  }catch(err){r.reason="NATIVE_EXIT_BLOCK:"+String(err);break;}
 }
 const until=r.exitTs??r.observedThrough;
 for(const f of funds.get(s)!){if(f.ts<=t||f.ts>=until)continue;const b=mt.get(Math.floor(f.ts/M)*M-M);if(!b){r.reason="FUNDING_MARK_UNAVAILABLE";r.exitTs=null;r.exitPrice=null;break;}r.funding.push({...f,mark:b.close,perUnit:-sg*f.rate*b.close});}
 return r;
}
const models=entries.map(model),gz=(name:string,o:unknown)=>writeFileSync(join(out,name),gzipSync(Buffer.from(JSON.stringify(o)+"\n"),{level:9}));
gz("T03-independent-model-exits.json.gz",{models,orderAuthority:false,venueFillCertified:false});
const byTime=new Map<number,Model[]>();for(const m of models)byTime.set(m.entryTs,[...(byTime.get(m.entryTs)??[]),m]);
type Pos={m:Model;qty:number;notional:number;fee:number;fund:number;fi:number};
const results=[];
for(const bps of [10,30])for(const sizing of ["FIXED_INITIAL","CURRENT_EQUITY"] as const){
 let cash=10000,equity=10000,peak=10000,dd=0,latched=false,unknown=false,maxGross=0;const fee=bps/20000,active:Pos[]=[],ledger:any[]=[],marks:any[]=[],admission:any[]=[],cooldown:Record<string,number>={},fundEvents:any[]=[];
 const obs=(e:number)=>{peak=Math.max(peak,e);dd=Math.max(dd,1-e/peak);if(dd>.3+1e-12)latched=true;};
 for(let t=START;t<=END;t+=M){
  for(let i=active.length-1;i>=0;i--){
   const p=active[i],m=p.m,c=m.candidate;
   while(p.fi<m.funding.length&&m.funding[p.fi].ts<=t){const f=m.funding[p.fi++],amount=p.qty*f.perUnit;cash+=amount;p.fund+=amount;fundEvents.push({key:m.key,...f,amount});}
   if(m.exitTs===t&&m.exitPrice!==null){const xp=m.exitPrice,sg=c.effectiveSide==="LONG"?1:-1,pnl=sg*p.qty*(xp-m.entryPrice!),exitFee=p.qty*xp*fee;cash+=pnl-exitFee;ledger.push({key:m.key,symbol:c.symbol,route:c.route,side:c.effectiveSide,entryTs:m.entryTs,exitTs:t,entryPrice:m.entryPrice,exitPrice:xp,reason:m.reason,qty:p.qty,notional:p.notional,entryFee:p.fee,exitFee,funding:p.fund,netPnl:pnl-p.fee-exitFee+p.fund,capitalLockMs:t-m.entryTs,modelOnly:true});if(isAdoptedR21Route(c.route))cooldown[c.symbol+":R21"]=t+R21_COOLDOWN_MS;if(m.reason==="V4_SHORT_INITIAL_ADVERSE_CANDIDATE")cooldown[c.symbol+":SHORT"]=t+12*H;active.splice(i,1);}
  }
  const price=(p:Pos)=>p.m.entryTs===t?p.m.entryPrice!:m5.get(p.m.candidate.symbol)!.get(t-M)?.close;
  if(active.some(p=>t>p.m.observedThrough||price(p)===undefined))unknown=true;
  if(!unknown){equity=cash+active.reduce((s,p)=>s+(p.m.candidate.effectiveSide==="LONG"?1:-1)*p.qty*(price(p)!-p.m.entryPrice!),0);obs(equity);}
  let rankedHold=false;
  for(const m of (t<END?byTime.get(t)??[]:[]).sort((a,b)=>a.candidate.rank-b.candidate.rank||a.candidate.symbol.localeCompare(b.candidate.symbol))){
   const c=m.candidate;let reason="MODEL_ENTER";const r21=isAdoptedR21Route(c.route);
   if(strictRank&&rankedHold)reason="HIGHER_RANK_ADMISSION_HOLD";else if(m.entryPrice===null)reason=m.reason;else if(unknown)reason="UNRESOLVED_MARK_LATCH";else if(latched)reason="DD30_LATCHED";else if(equity<=0)reason="NO_CAPITAL";
   else if((cooldown[c.symbol+":SHORT"]??0)>t&&c.effectiveSide==="SHORT"||(cooldown[c.symbol+":R21"]??0)>t&&r21)reason="COOLDOWN";
   else if(active.some(p=>p.m.candidate.symbol===c.symbol&&p.m.candidate.effectiveSide!==c.effectiveSide)){
    const opposing=active.filter(p=>p.m.candidate.symbol===c.symbol&&p.m.candidate.effectiveSide!==c.effectiveSide);
    reason=strictRank?(c.family==="RECOVERY_Y_REVERSAL"&&opposing.every(p=>["RECOVERY_X","RECOVERY_G"].includes(p.m.candidate.family))?"PREEMPT_CLOSE_FILL_REQUIRED":"OPPOSITE_SYMBOL_ACTIVE"):"OPPOSITE_SYMBOL_OR_PREEMPT_CLOSE_REQUIRED";
   }
   else if(r21&&active.some(p=>isAdoptedR21Route(p.m.candidate.route)))reason="R21_SINGLE_SLOT";
   else if(c.family.startsWith("RECOVERY_")&&active.filter(p=>p.m.candidate.route===c.route).length>=16)reason="RECOVERY_ROUTE_SLOT";
   else{
    const notional=c.requestedGross*(sizing==="FIXED_INITIAL"?10000:equity),recovery=active.filter(p=>p.m.candidate.family.startsWith("RECOVERY_")).reduce((s,p)=>s+p.qty*price(p)!,0),gross=active.reduce((s,p)=>s+p.qty*price(p)!,0),post=equity-notional*fee;
    if(c.family.startsWith("RECOVERY_")&&(recovery+notional)/post>2.5+1e-12)reason="RECOVERY_GROSS_CAP";
    else if((gross+notional)/post>2+1e-12)reason="V4_GROSS_CAP";
    else if((gross+notional)/post>3+1e-12||(gross+notional)/post>4.25+1e-12)reason="SHARED_GROSS_CAP";
    else{const qty=notional/m.entryPrice;cash-=notional*fee;equity=post;obs(equity);active.push({m,qty,notional,fee:notional*fee,fund:0,fi:0});}
   }
   if(strictRank&&reason!=="MODEL_ENTER"&&reason!=="LATE_FIRST_OBSERVATION"&&reason!=="HIGHER_RANK_ADMISSION_HOLD")rankedHold=true;
   admission.push({key:m.key,ts:t,rank:c.rank,reason});
  }
  const gross=unknown?null:active.reduce((s,p)=>s+p.qty*price(p)!,0)/equity;if(gross!==null)maxGross=Math.max(maxGross,gross);
  marks.push({ts:t,equity:unknown?null:equity,cash,gross,dd:unknown?null:1-equity/peak,active:active.map(p=>p.m.key),latched});
 }
 const summary={bps,sizing,closed:ledger.length,entered:admission.filter(x=>x.reason==="MODEL_ENTER").length,wins:ledger.filter(x=>x.netPnl>0).length,terminalMarkedEquity:unknown?null:equity,maxObservedDdPct:100*dd,maxGross,ddLatched:latched,unresolved:unknown,openAtEnd:active.map(p=>p.m.key),admissionCounts:Object.fromEntries([...new Set(admission.map(x=>x.reason))].map(k=>[k,admission.filter(x=>x.reason===k).length]))};
 results.push(summary);gz("T03-"+bps+"-"+sizing+".json.gz",{summary,ledger,marks,admission,fundEvents});
}
const report={schema:"gpt01-v4-annual-exit-model/v1",r21TimeExitModel:"DEADLINE_M5_OPEN_COMPARISON",marketMode:synthetic?"SYNTHETIC_NO_FUNDING":"HISTORICAL",admissionMode:strictRank?"NATIVE_RANK_HOLD_SENSITIVITY":"INDEPENDENT_SAME_CLOCK_ADMISSION",sourceCommit:PIN,sourcePins,inputs,rejected,candidates:models.length,modelExitCounts:Object.fromEntries([...new Set(models.map(x=>x.reason))].map(k=>[k,models.filter(x=>x.reason===k).length])),results,orderAuthority:false,venueFillCertified:false,fullNativeBt:false,limitations:["Model resident stop (TIME fixed8 or adopted LONG TIME stage5, ATR and G3 native initial level), M5 STOP priority; H1 native model exits; no proof of resident execution or historical mark/lot filters.",strictRank?"Native runner returns after first blocked ranked candidate. Sensitivity blocks lower-ranked same-clock candidates, distinguishing opposing ownership from reversal awaiting reconciled close. Accepted candidates modeled at same clock; actual 15-minute runner polling, venue fills, historical minimum notional and certificate not attested.":"Portfolio research admission uses native rank, R21 single slot, route slots, opposite ownership blocks and published caps; no historical venue precision, minimum notional, foreign wallet, live certificate or actual preemption. Preemption opportunity remains blocked.","R21 time exits use same M5-open convention as T02 for model parity only, not actual venue fills. Funding uses previous closed M5 price proxy; boundary payments excluded. Unknown mark latches and remains unknown, not imputed.",synthetic?"Synthetic funding absent by design; quote volume proxy, 10-day warmup; no exchange evidence.":"No artificial V4 portfolio replay in this artifact."]};
writeFileSync(join(out,"T03-exit-summary.json"),JSON.stringify(report,null,2)+"\n");
console.log(JSON.stringify({candidateCount:report.candidates,exitCounts:report.modelExitCounts,results},null,2));

