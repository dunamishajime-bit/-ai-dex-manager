/** Q102 synthetic wallet replay from already sealed full or contiguous-prefix decision checkpoints. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,readdirSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {createHash} from "node:crypto";
import {gzipSync,gunzipSync} from "node:zlib";
import type {Quality102Candle} from "../../lib/disdex-quality102-causal-pipeline";
const H=3600000,M=300000,START=Date.UTC(2025,9,1),T=START-225*24*H,N=(225+365)*24;
const regimes=[["BULL"],["BULL_PULLBACK"],["BEAR"],["RANGE"],["SQUEEZE"],["REVERSAL"]] as const;
const scope=JSON.parse(readFileSync("docs/research/STABLE4_Q102_FULL_UNIVERSE_ALL_READY_CLOCK_SCREEN_20261128.json","utf8"));
const syms=["BTCUSDT","SOLUSDT",...scope.symbols.filter((s:string)=>s!=="BTCUSDT"&&s!=="SOLUSDT")] as string[];
assert.equal(syms.length,20);
type Sym=typeof syms[number];
function generate(reg:typeof regimes[number],seed:number){
 const common=process.env.GPT03_COMMON_TAPE,addon=process.env.GPT03_COMMON_ADDON;
 assert.ok(common&&addon,"COMMON_MARKET_AND_PREHISTORY_REQUIRED");
 const manifestBytes=readFileSync(join(common,"aligned-manifest.json"));
 const manifest=JSON.parse(manifestBytes.toString("utf8"));
 const pre=JSON.parse(readFileSync(join(addon,"prehistory-manifest.json"),"utf8"));
 const hash=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
 assert.equal(hash(manifestBytes),pre.commonManifestSha256);
 assert.equal(manifest.seed,202611272401);assert.equal(seed,manifest.seed);
 assert.equal(manifest.start,START);assert.equal(manifest.end,END);
 assert.equal(pre.prefixStart,T);assert.equal(pre.start,START);assert.equal(pre.end,END);
 assert.equal(pre.fundingPolicy,"SYNTHETIC_NO_FUNDING_BY_DESIGN");
 const c=pre.cases.find((x:any)=>x.regime===reg[0]);assert.ok(c);
 const quality={} as Record<Sym,Quality102Candle[]>,m5={} as Record<Sym,Float64Array>;
 for(const sym of syms){
  const a=c.q102.find((x:any)=>x.symbol===sym),b=manifest.results.find((x:any)=>x.symbol===sym&&x.case===reg[0]);
  assert.ok(a&&b);assert.equal(a.commonSha256,b.sha256);
  const qb=readFileSync(join(addon,a.path)),mb=readFileSync(join(common,b.path));
  assert.equal(hash(qb),a.sha256);assert.equal(hash(mb),b.sha256);
  const h=gunzipSync(qb).toString("utf8").trim().split("\n").map(l=>JSON.parse(l) as number[]);
  const m=JSON.parse(gunzipSync(mb).toString("utf8"));assert.equal(m.startM,manifest.dataStart);assert.equal(h.length,N);
  const off=(START-m.startM)/M;assert.equal(m.m.length-off,365*288);
  const mm=new Float64Array(365*288*5);
  for(let i=0;i<365*288;i++){const r=m.m[i+off];assert.ok(r.length===5&&r.every(Number.isFinite));mm.set(r,5*i);}
  for(let i=0;i<h.length;i++){const r=h[i];assert.equal(r[0],T+i*H);assert.equal(r[6],r[0]+H-1);assert.ok(r.every(Number.isFinite));}
  quality[sym]=h.map(r=>({timestampMs:r[0],open:r[1],high:r[2],low:r[3],close:r[4],baseVolume:r[5],quoteVolume:r[7]}));m5[sym]=mm;
 }
 return {quality,m5};
}
const [checkpoints,out,regime,historyMode]=process.argv.slice(2);const rolling=historyMode==="ROLLING_225D";assert.ok(checkpoints&&out&&regime&&rolling,"ROLLING_225D_REQUIRED");
const i=regimes.findIndex(x=>x[0]===regime);assert.ok(i>=0);
const END=T+N*H;const x=generate(regimes[i],202611272401);
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
const commonManifest=readFileSync(join(process.env.GPT03_COMMON_TAPE!,"aligned-manifest.json"));
const addonManifest=readFileSync(join(process.env.GPT03_COMMON_ADDON!,"prehistory-manifest.json"));
const identity=createHash("sha256").update(commonManifest).update(addonManifest).digest("hex");
assert.ok(checkpoints.endsWith("."+regime+"."+identity+".monthly"),"CHECKPOINT_TAPE_IDENTITY_MISMATCH");
const files=readdirSync(checkpoints).filter(f=>/^\d{4}-\d\d\.json$/.test(f)).sort();
assert.equal(files.length,12,"FULL_12_MONTHS_REQUIRED");
let cursor=START;const rows:any[]=[],inputPins:Record<string,string>={};
for(const f of files){const b=readFileSync(join(checkpoints,f)),d=JSON.parse(b.toString("utf8"));assert.equal(d.begin,cursor);assert.equal(d.records.length,(d.finish-d.begin)/H);assert.equal(d.orderAuthority,false);for(const r of d.records){assert.equal(r.decisionTs,cursor);cursor+=H;}assert.equal(cursor,d.finish);inputPins[f]=sha(b);rows.push(...d.records);}
const markEnd=cursor;assert.equal(markEnd,END,"FULL_ANNUAL_CLOCKS_REQUIRED");
const bar=(sym:string,t:number)=>{const a=x.m5[sym],j=(t-START)/M*5;if(!a||!Number.isInteger(j)||j<0||j>=a.length)return;return {open:a[j],close:a[j+3]};};
const by=new Map(rows.filter(r=>r.signal?.side!==0&&r.signal&&r.exit).map(r=>[r.decisionTs+M,r]));
for(const [t,r] of by){assert.equal(r.signal.dataCutoffTs,r.decisionTs-H);assert.equal(r.signal.referenceTs,r.decisionTs);if(r.exit.entryPrice!==undefined){assert.equal(r.exit.modelEntryTs,t);assert.equal(bar(r.signal.symbol,t)?.open,r.exit.entryPrice,"SYNTHETIC_TAPE_REGENERATION_MISMATCH");}if(r.exit.exitTs!==undefined)assert.ok(r.exit.exitTs>t&&r.exit.exitTs<=END);}
mkdirSync(out,{recursive:true});
const gz=(n:string,v:unknown)=>writeFileSync(join(out,n),gzipSync(Buffer.from(JSON.stringify(v)+"\n"),{level:9}));
const results=[];
for(const bps of [10,30])for(const sizing of ["FIXED_INITIAL","CURRENT_EQUITY"] as const){
 let cash=10000,equity=10000,peak=10000,dd=0,latched=false,unknown=false,pos:any=null,maxGross=0;
 const fee=bps/20000,ledger:any[]=[],admission:any[]=[],marks:any[]=[];
 function obs(e:number){peak=Math.max(peak,e);dd=Math.max(dd,1-e/peak);if(dd>.3+1e-12)latched=true;}
 for(let t=START;t<=markEnd;t+=M){
  if(pos){const {r,q,entryFee}=pos,e=r.exit,s=r.signal;
   if(e.exitTs===t&&e.exitPrice!==undefined){const pnl=s.side*q*(e.exitPrice-e.entryPrice),xf=q*e.exitPrice*fee;cash+=pnl-xf;ledger.push({decisionTs:r.decisionTs,symbol:s.symbol,family:s.family,side:s.side,entryTs:e.modelEntryTs,entryPrice:e.entryPrice,exitTs:t,exitPrice:e.exitPrice,reason:e.reason,quantity:q,entryFee,exitFee:xf,funding:0,netPnl:pnl-entryFee-xf,capitalLockMs:t-e.modelEntryTs,modelOnly:true});pos=null;}
   else if(t>(e.observedThrough??END)||!bar(s.symbol,t-M))unknown=true;
  }
  if(!unknown){equity=cash+(pos?pos.r.signal.side*pos.q*(bar(pos.r.signal.symbol,t-M)!.close-pos.r.exit.entryPrice):0);obs(equity);}
  const r=by.get(t);
  if(r&&t<markEnd){let reason="MODEL_ENTER";const e=r.exit,s=r.signal;
   if(pos)reason="ONE_SLOT_OCCUPIED";else if(unknown)reason="UNRESOLVED_MARK_LATCH";else if(latched)reason="DD30_LATCHED";else if(e.entryPrice===undefined)reason=e.status;else if(equity<=0)reason="NO_CAPITAL";
   else{const notional=s.requestedGross*(sizing==="FIXED_INITIAL"?10000:equity),entryFee=notional*fee;
    if(notional/(equity-entryFee)>3)reason="CRYPTO_GROSS_CAP";
    else{cash-=entryFee;equity-=entryFee;obs(equity);pos={r,q:notional/e.entryPrice,entryFee};}}
   admission.push({decisionTs:r.decisionTs,ts:t,symbol:s.symbol,reason,requestedGross:s.requestedGross});
  }
  const gross=unknown?null:pos?pos.q*(pos.r.exit.modelEntryTs===t?pos.r.exit.entryPrice:bar(pos.r.signal.symbol,t-M)!.close)/equity:0;if(gross!==null)maxGross=Math.max(maxGross,gross);
  marks.push({ts:t,equity:unknown?null:equity,cash,dd:unknown?null:1-equity/peak,gross,position:pos?.r.decisionTs??null,latched});
 }
 const summary={bps,sizing,entered:admission.filter(a=>a.reason==="MODEL_ENTER").length,closed:ledger.length,wins:ledger.filter(a=>a.netPnl>0).length,terminalMarkedEquity:unknown?null:equity,maxObservedDdPct:100*dd,maxGross,unknown,ddLatched:latched,terminalOpen:pos?.r.decisionTs??null,admissionCounts:Object.fromEntries([...new Set(admission.map(a=>a.reason))].map(k=>[k,admission.filter(a=>a.reason===k).length]))};
 results.push(summary);gz("T05-"+bps+"-"+sizing+".json.gz",{summary,ledger,admission,marks,fundEvents:[]});
}
const report={schema:"gpt01-q102-synthetic-wallet/v1",sourceCommit:"41a7674285f6db85714d7030beac9c7c458655ff",generatorSourceSha256:sha(readFileSync("scripts/research/gpt03-q102-common-model.ts")),commonManifestSha256:sha(commonManifest),prehistoryManifestSha256:sha(addonManifest),regime,seed:202611272401,periodUtc:[START,markEnd],completeAnnual:markEnd===END,clocks:rows.length,candidateCount:by.size,inputPins,results,fullNativeBt:false,orderAuthority:false,venueFillCertified:false,limitations:[rolling?"SHA-pinned common tape replay, exact 5400-bar rolling selector input and native necessary-condition screen, no market substitution. Independent synthetic prehistory and modeled quote volume.":"Synthetic generator replay, growing-prefix history and native necessary-condition screen, no market substitution.","One slot and DD30 modeled on M5 closes; no venue execution or other sleeve occupancy. Synthetic funding absent by design. Model fills are not actual fills."]};
writeFileSync(join(out,"T05-wallet-summary.json"),JSON.stringify(report,null,2)+"\n");console.log(JSON.stringify(report,null,2));
