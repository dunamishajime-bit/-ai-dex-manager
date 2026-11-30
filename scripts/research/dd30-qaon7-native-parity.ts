import assert from "node:assert/strict";
import {readFileSync,writeFileSync} from "node:fs";
import {gunzipSync,gzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {Qaon7Observer,qaon7ClosedM5Exit,qaon7DeadlineOpen,QAON7_POLICY,QAON7_H as H,QAON7_M5 as M,type QaonBar,type QaonPosition} from "../../lib/disdex-q102-qaon7-observation";
const [path,out,scope]=process.argv.slice(2);
const strict=scope==="STRICT_OHLC"||scope==="ASTER_FIRST_BINANCE";
const fallback=scope==="ASTER_FIRST_BINANCE";
assert(path&&out);
const raw=readFileSync(path),x=JSON.parse(gunzipSync(raw).toString());
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
const pack=(r:number[]):QaonBar=>({ts:r[0],open:r[1],high:r[2],low:r[3],close:r[4],volume:r[5]??0});
const a=new Map<number,QaonBar>(x.avax.map((r:number[])=>[r[0],pack(r)])),b=new Map<number,QaonBar>(x.btc.map((r:number[])=>[r[0],pack(r)]));
const recovered=new Map<number,QaonBar>(); let fallbackPin:string|null=null;
if(fallback){
 const fallbackFile=process.argv[5];assert(fallbackFile);const bytes=readFileSync(fallbackFile);fallbackPin=sha(bytes);assert.equal(fallbackPin,"9e165c9464485ad75b4db225263ab0a3b01e2ba6b060fabb79e550cf894c404b");
 for(const line of gunzipSync(bytes).toString().trim().split(/\r?\n/)){const v=JSON.parse(line).map(Number);if(v[0]===1757768400000)recovered.set(v[0],pack(v));}
 assert.equal(recovered.size,1);
}
const oracle=new Map<number,any>(x.oracle.map((r:any)=>[r.entryTs,r]));
const anchor=Math.min(...a.keys()),last=Math.max(...a.keys()),obs=new Qaon7Observer(anchor);
const predictions:any[]=[],errors:any[]=[],extra:any[]=[],rawSignals:any[]=[];
let maxF=0,maxPred=0,features=0,matched=0,matchedPrediction=0,invalidBars=0;
function closed(m:Map<number,QaonBar>,t:number){
 const r=m.get(t);if(!r)return undefined;
 if(![r.open,r.high,r.low,r.close].every(v=>Number.isFinite(v)&&v>0)||r.low>Math.min(r.open,r.close)||r.high<Math.max(r.open,r.close)||!Number.isFinite(r.volume)||r.volume<0){invalidBars++;return undefined;}
 return r;
}
for(let t=anchor;t<=last+H;t+=H){
 const nowOpen=a.get(t);
 const verifiedBtc=closed(b,t-H),rawBtc=b.get(t-H);
 const result=obs.observe({now:t,avaxClosed:closed(a,t-H),btcClosed:strict?(verifiedBtc??(fallback?closed(recovered,t-H):undefined)):rawBtc&&rawBtc.close>0?{ts:rawBtc.ts,close:rawBtc.close}:undefined,avaxOpen:nowOpen&&nowOpen.open>0?{ts:t,open:nowOpen.open}:undefined});
 const o=oracle.get(t);
 if(result.feature){
  features++;predictions.push({entryTs:t,features:result.feature.f,prediction:result.prediction});
  if(!o)extra.push(t);
 }
 if(o){
  if(!result.feature){errors.push({t,kind:"FEATURE_MISSING"});continue;}
  matched++;
  const delta=Math.max(...result.feature.f.map((v,i)=>Math.abs(v-o.features[i])));maxF=Math.max(maxF,delta);
  if(delta>1e-10)errors.push({t,kind:"FEATURE",delta});
  const p=result.prediction,q=o.prediction;
  if(!p&&!q)matchedPrediction++;
  else if(!p||!q)errors.push({t,kind:"PRED_MISSING",p,q});
  else{
   const delta=Math.abs(p.pred-q.pred);maxPred=Math.max(maxPred,delta);
   if(delta>1e-10||p.agree!==q.agree)errors.push({t,kind:"PRED",p,q});
   else matchedPrediction++;
  }
 }
 if(result.prediction?.side&&t>=x.period[0]&&t<x.period[1])rawSignals.push({entryTs:t,side:result.prediction.side,pred:result.prediction.pred,agree:result.prediction.agree});
}
const m=new Map<number,QaonBar>(x.m5.map((r:number[])=>[r[0],pack(r)]));
let free=-1,unresolved=false;const selected:any[]=[],allSignals:any[]=[];
for(const r of rawSignals){
 const t=r.entryTs,entry=m.get(t);
 // Entry is determined by the decision + current open; no future exit test.
 // The first M5 open is a price proxy, not a tradability or signed fill claim.
 if(!entry||!(entry.open>0)){allSignals.push({...r,status:"ENTRY_OPEN_UNAVAILABLE"});continue;}
 const p:QaonPosition={entryTs:t,entryPrice:entry.open,side:r.side};
 let e=null;let unknownAt=null;
 for(let tm=t;tm<t+24*H;tm+=M){
  const bar=m.get(tm);if(!bar){unknownAt=tm+M;break;}
  try{e=qaon7ClosedM5Exit(p,bar,tm,tm+M);}catch{unknownAt=tm+M;break;}
  if(e)break;
 }
 if(!e&&unknownAt===null){const d=m.get(t+24*H);if(d)e=qaon7DeadlineOpen(p,{ts:d.ts,open:d.open},d.ts);else unknownAt=t+24*H;}
 const z={...r,entryPrice:p.entryPrice,exitTs:e?.exitTs??null,exitPrice:e?.exitPrice??null,exitReason:e?.reason??null,unknownAt,status:e?"MODELED_EXIT_NOT_FILL":"UNKNOWN_EXIT"};
 allSignals.push(z);
 if(t<free||unresolved)continue;
 free=t+24*H;
 if(!e){unresolved=true;selected.push(z);continue;}
 selected.push(z);
}
const old=new Map<number,any>(x.selected.map((r:any)=>[r.entryTs,r]));
const differences=selected.filter(r=>{const o=old.get(r.entryTs);return !o||o.side!==r.side||o.entryPrice!==r.entryPrice||o.exitTs!==r.exitTs||o.exitPrice!==r.exitPrice||o.exitReason!==r.exitReason;});
const result={schema:"qaon7-native-observation-parity/v1",orderAuthority:false,venueFillCertified:false,btcInputScope:fallback?"ASTER_FIRST_BINANCE":strict?"STRICT_OHLC":"ARCHIVED_CLOSE_ONLY_DIAGNOSTIC",fallbackPin,sourceSha256:x.sourceSha256,oracleSha256:sha(raw),sourceModuleSha256:sha(readFileSync("lib/disdex-q102-qaon7-observation.ts")),policy:QAON7_POLICY,features,originalFeatureRows:oracle.size,matchedFeatures:matched,matchedPrediction,maxF,maxPred,invalidBars,extraFeatureClocks:extra,errors,rawSignals:rawSignals.length,selected: selected.length,unresolved,differences,originalSelected:x.selected.length,allSignals,selectedRows:selected,limits:["Expanding history anchored to verified archive, not a deployed live history feed. Closed H1 only; current OPEN only for labels reaching deadline. Missing M5 after entry censors future admissions instead of retrospectively deleting entry. Price model not execution proof. Separate Q102 route; no native runner switch."]};
writeFileSync(out,JSON.stringify(result,null,2)+"\n");
console.log(JSON.stringify({...result,allSignals:undefined,selectedRows:undefined,errors:errors.slice(0,10),differences:differences.slice(0,10)}));
if(!strict){assert.equal(errors.length,0);assert.equal(matched,oracle.size);assert.equal(rawSignals.length,68);assert.equal(selected.length,54);assert.equal(differences.length,0);}
