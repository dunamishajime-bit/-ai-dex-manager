/** Offline only. Uses frozen adopted R21 kernels; no venue, credentials or runtime writes. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync,gzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";
import {observationAt,quality,R21_SYMBOLS,type R21Series} from "../../lib/stable4-r21-market-observation";
import {adoptedR21M5Exit,adoptedR21HoldHours,R21_GROSS,R21_COOLDOWN_MS} from "../../lib/v12-v4-adopted-r21";
import type {Candidate} from "../../lib/stable4-research-decision-observation";
const H=3600000,M=300000,START=Date.UTC(2025,9,1),END=Date.UTC(2026,9,1),PIN="41a7674285f6db85714d7030beac9c7c458655ff";
const [rawDir,fundDir,out]=process.argv.slice(2); assert.ok(rawDir&&fundDir&&out);
mkdirSync(out,{recursive:true});
const sha=(x:Buffer)=>createHash("sha256").update(x).digest("hex");
const inputs:Record<string,{sha256:string;bytes:number}>={};
function load(p:string,key:string){const b=readFileSync(p);inputs[key]={sha256:sha(b),bytes:b.length};return JSON.parse((p.endsWith(".gz")?gunzipSync(b):b).toString("utf8"));}
const sources=Object.fromEntries(["lib/stable4-r21-market-observation.ts","lib/v12-v4-adopted-r21.ts","lib/stable4-research-decision-observation.ts"].map(p=>{
 const b=execFileSync("git",["show",PIN+":"+p]),w=readFileSync(p);
 assert.equal(w.toString().replace(/\r\n/g,"\n"),b.toString().replace(/\r\n/g,"\n"),p);return [p,{gitSha256:sha(b),workingSha256:sha(w)}];
}));
const synthetic=fundDir==="SYNTHETIC_NO_FUNDING";
const scenario=synthetic?load(join(rawDir,"scenario.json"),"SYNTHETIC/scenario.json"):null;
if(synthetic){assert.equal(scenario.schema,"gpt01-r21-synthetic-scenario/v1");assert.equal(scenario.fundingPolicy,"SYNTHETIC_NO_FUNDING_BY_DESIGN");assert.equal(scenario.start,START);assert.equal(scenario.end,END);assert.equal(scenario.generatorSha256,"f39d036c612921a8e4e3b3358ea49c75cca0e53f8bb45f9fbb5789cfe3a94dbe");}
const data:Record<string,R21Series>={},funding:Record<string,{ts:number;rate:number}[]>={};
const valid=(b:number[]|null|undefined)=>Array.isArray(b)&&b.length>=5&&b.slice(0,5).every(Number.isFinite)&&b[2]>0&&b[2]<=Math.min(b[0],b[3])&&b[1]>=Math.max(b[0],b[3])&&b[4]>=0;
function bar(s:string,t:number){const d=data[s];return d.m[(t-d.startM)/M];}
for(const s of ["BTC",...R21_SYMBOLS]){
 const d=load(join(rawDir,s+".json.gz"),"R21/"+s+".json.gz") as R21Series;
 assert.ok(d.startH<=START-192*H&&d.startM<=START-51*H&&d.startH+d.h.length*H>=END&&d.startM+d.m.length*M>=END,s);
 for(const [k,a] of [["h",d.h],["m",d.m],["bin",d.bin]] as const){
  // A null/invalid source is not silently repaired. Kernel sees only the existing missing-value representation.
  assert.ok(a.every(b=>b===null||valid(b)),s+":"+k);
 }
 data[s]=d;
 if(s==="BTC")continue;
 if(synthetic){funding[s]=[];continue;}
 const f=load(join(fundDir,s+"USDT-20251001-20261001.json"),"ASTER_FUNDING/"+s) as {symbol:string;fundingTime:number;fundingRate:string}[];
 assert.equal(f.length,1095,s);funding[s]=f.map(x=>{assert.equal(x.symbol,s+"USDT");assert.ok(Number.isFinite(Number(x.fundingRate)));return {ts:x.fundingTime,rate:Number(x.fundingRate)};}).sort((a,b)=>a.ts-b.ts);
 funding[s].forEach((x,i)=>assert.ok(Math.abs(x.ts-(START+i*8*H))<60000,s+":funding clock"));
}
type Model={candidate:Candidate;entryPrice:number|null;exitTs:number|null;exitPrice:number|null;reason:string;funding:{ts:number;rate:number;mark:number;perUnit:number}[];observedThrough:number};
function model(c:Candidate):Model{
 const s=c.symbol.replace(/USDT$/,""),first=bar(s,c.ts),deadline=c.ts+adoptedR21HoldHours(c.route)*H;
 const r:Model={candidate:c,entryPrice:null,exitTs:null,exitPrice:null,reason:"ENTRY_M5_UNAVAILABLE",funding:[],observedThrough:c.ts};
 if(!valid(first))return r;
 // Model price only. Current M5 open is used, never the later volume as admission evidence.
 const ep=first![0];r.entryPrice=ep;r.reason="PERIOD_END_OPEN";
 for(let t=c.ts;t<Math.min(deadline,END);t+=M){
  const b=bar(s,t);if(!valid(b)){r.reason="HOLD_M5_UNAVAILABLE";break;}
  const [open,high,low,close]=b!;const e=adoptedR21M5Exit(c.route,c.ts,ep,{openTs:t,open,high,low,close,observedAt:t+M},t,t+M);
  r.observedThrough=t+M;
  if(e){if(e.exitTs>=END){r.reason="PERIOD_END_OPEN_STOP_OR_TARGET_OBSERVED_AT_BOUNDARY";break;}r.exitTs=e.exitTs;r.exitPrice=e.price;r.reason=e.reason;break;}
 }
 if(r.exitTs===null&&r.observedThrough===deadline&&deadline<END){
  const b=bar(s,deadline);if(valid(b)){r.exitTs=deadline;r.exitPrice=b![0];r.reason="R21_TIME"+adoptedR21HoldHours(c.route);}else r.reason="TIME_EXIT_PRICE_UNAVAILABLE";
 }
 const last=r.exitTs??r.observedThrough;
 for(const f of funding[s]){
  if(f.ts<=c.ts||f.ts>=last)continue; // exact entry/exit funding boundary excluded by explicit model convention
  const b=bar(s,Math.floor(f.ts/M)*M-M);
  if(!valid(b)){r.reason="FUNDING_MARK_UNAVAILABLE";r.exitTs=null;r.exitPrice=null;break;}
  r.funding.push({...f,mark:b![3],perUnit:f.rate*b![3]}); // short receives positive rate
 }
 return r;
}
const decisions:{ts:number;candidateIds:string[];qualityBlocked:string[];status:string}[]=[],models:Model[]=[];
const seen=new Set<string>();let duplicateCount=0;
for(let t=START;t<END;t+=H){
 const blocked=R21_SYMBOLS.filter(s=>!quality(data[s],t));
 const ids:string[]=[];
 for(const c of observationAt(data,t)){
  if(seen.has(c.id)){duplicateCount++;continue;}seen.add(c.id);ids.push(c.id);models.push(model(c));
 }
 decisions.push({ts:t,candidateIds:ids,qualityBlocked:blocked,status:ids.length?"CANDIDATE":blocked.length?"NO_CANDIDATE_WITH_SOURCE_QUALITY_BLOCK":"NO_CANDIDATE"});
}
assert.equal(decisions.length,8760);
const expected=synthetic?[]:load(join(rawDir,"expected.json"),"R21/expected.json") as {symbol:string;route:string;ts:number}[];
const expectedIds=new Set(expected.map(x=>[x.route,x.symbol.replace(/USDT$/,""),x.ts].join("|")));
const parity=synthetic?null:{expected:expectedIds.size,actual:seen.size,missing:[...expectedIds].filter(x=>!seen.has(x)),extra:[...seen].filter(x=>!expectedIds.has(x))};
const byTime=new Map<number,Model[]>();
for(const m of models){const t=m.candidate.ts;byTime.set(t,[...(byTime.get(t)??[]),m]);}
const gz=(name:string,obj:unknown)=>writeFileSync(join(out,name),gzipSync(Buffer.from(JSON.stringify(obj)+"\n"),{level:9}));
gz("T02-candidates-and-independent-model-exits.json.gz",{orderAuthority:false,venueFillCertified:false,decisions,models});
type Position={m:Model;qty:number;notional:number;entryFee:number;funding:number;fi:number};
const results=[];
for(const bps of [10,30])for(const sizing of ["FIXED_INITIAL","CURRENT_EQUITY"] as const){
 const fee=bps/20000,initial=10000;
 let cash=initial,peak=initial,dd=0,latched=false,pos:Position|null=null,unresolved=false,lastEquity=initial;
 const cooldown:Record<string,number>={},ledger:unknown[]=[],marks:unknown[]=[],admission:unknown[]=[],fundEvents:unknown[]=[];
 let wins=0,netTotal=0,maxGross=0;
 const observe=(equity:number)=>{assert.ok(Number.isFinite(equity));peak=Math.max(peak,equity);dd=Math.max(dd,1-equity/peak);if(dd>.30+1e-12)latched=true;lastEquity=equity;};
 for(let t=START;t<=END;t+=M){
  let equity=cash;
  if(pos){
   const p:Position=pos,s=p.m.candidate.symbol.replace(/USDT$/,""),b=bar(s,t-M);
   while(p.fi<p.m.funding.length&&p.m.funding[p.fi].ts<=t){const f=p.m.funding[p.fi++],amount=p.qty*f.perUnit;cash+=amount;p.funding+=amount;fundEvents.push({id:p.m.candidate.id,...f,amount});}
   if(p.m.exitTs===t&&p.m.exitPrice!==null){
    const xp=p.m.exitPrice,ep=p.m.entryPrice!,pnl=p.qty*(ep-xp),exitFee=p.qty*xp*fee,net=pnl-p.entryFee-exitFee+p.funding;
    cash+=pnl-exitFee;netTotal+=net;if(net>0)wins++;
    ledger.push({id:p.m.candidate.id,symbol:p.m.candidate.symbol,route:p.m.candidate.route,side:"SHORT",entryTs:p.m.candidate.ts,exitTs:t,entryPrice:ep,exitPrice:xp,reason:p.m.reason,quantityModel:p.qty,notional:p.notional,grossRequest:R21_GROSS,entryFee:p.entryFee,exitFee,funding:p.funding,netPnl:net,walletAfter:cash,capitalLockMs:t-p.m.candidate.ts,modelOnly:true});
    cooldown[p.m.candidate.symbol]=t+R21_COOLDOWN_MS;pos=null;equity=cash;
   }else if(!valid(b)||t>p.m.observedThrough){unresolved=true;equity=lastEquity;}
   else equity=cash+p.qty*(p.m.entryPrice!-b![3]);
  }
  if(!unresolved)observe(equity);
  if(t<END)for(const m of (byTime.get(t)??[]).sort((a,b)=>a.candidate.symbol.localeCompare(b.candidate.symbol))){
   const c=m.candidate;let reason="MODEL_ENTER";
   if(pos||unresolved)reason="SLOT_OCCUPIED";
   else if(latched)reason="DD30_LATCHED";
   else if(t<(cooldown[c.symbol]??0))reason="COOLDOWN";
   else if(m.entryPrice===null)reason="ENTRY_M5_UNAVAILABLE";
   else if(equity<=0)reason="NO_CAPITAL";
   else {
    const notional=R21_GROSS*(sizing==="FIXED_INITIAL"?initial:equity),qty=notional/m.entryPrice,entryFee=notional*fee;
    if(notional/(equity-entryFee)>3||notional/(equity-entryFee)>4.25)reason="GROSS_CAP";
    else {cash-=entryFee;pos={m,qty,notional,entryFee,funding:0,fi:0};equity=cash;observe(equity);}
   }
   admission.push({id:c.id,ts:t,reason,requestedGross:c.gross});
  }
  let markedGross=0;
  if(pos){const p:Position=pos,b=bar(p.m.candidate.symbol.replace(/USDT$/,""),t-M);const price=p.m.candidate.ts===t?p.m.entryPrice!:valid(b)?b![3]:null; if(price===null||unresolved)markedGross=NaN;else markedGross=p.qty*price/equity;}
  if(Number.isFinite(markedGross))maxGross=Math.max(maxGross,markedGross);
  marks.push({ts:t,equity:unresolved?null:equity,cash,positionId:pos?.m.candidate.id??null,markedGross:Number.isFinite(markedGross)?markedGross:null,dd:unresolved?null:1-equity/peak,latched});
 }
 const summary={bps,sizing,closed:ledger.length,entered:admission.filter((x:any)=>x.reason==="MODEL_ENTER").length,wins,netRealizedPnl:netTotal,terminalMarkedEquity:unresolved?null:lastEquity,maxObservedDdPct:100*dd,maxGross,terminalOpen:pos?.m.candidate.id??null,unresolved,ddLatched:latched,admissionCounts:Object.fromEntries([...new Set(admission.map((x:any)=>x.reason))].map(k=>[k,admission.filter((x:any)=>x.reason===k).length]))};
 results.push(summary);gz("T02-"+bps+"-"+sizing+".json.gz",{summary,ledger,marks,admission,fundEvents});
}
const report={schema:"gpt01-r21-annual-model/v1",marketMode:synthetic?"SYNTHETIC":"ARCHIVED_MARKET",scenario,sourceCommit:PIN,sourcePins:sources,inputs,periodUtc:["2025-10-01","2026-10-01"],clocks:decisions.length,symbols:R21_SYMBOLS,candidates:models.length,duplicateCount,parity,results,modelOnly:true,venueFillCertified:false,orderAuthority:false,fullNativeBt:false,limitations:["Standalone R21 only; V4 other-route and shared wallet priority excluded.",synthetic?"Synthetic scenario, zero funding by original design, no venue data; fees split across executed notional.":"Archived processed market arrays, not signed venue fills. Funding uses last closed M5 price proxy; boundary funding excluded; fees split across executed notional.","M5 close MTM, stop-before-target and adverse open stop model. Terminal open remains open; no post-period prices.","At equal timestamps candidate ordering is stable symbol order, preserving OLD24 before NEW48 for identical symbol as frozen source emits it; other V4 priority remains unverified.","No exchange lot rounding or slippage; no claims of exact actual fills."]};
writeFileSync(join(out,"T02-summary.json"),JSON.stringify(report,null,2)+"\n");
console.log(JSON.stringify({clocks:report.clocks,candidates:report.candidates,parity,results},null,2));

