import assert from "node:assert/strict";
import {readFileSync,writeFileSync,readdirSync,mkdirSync} from "node:fs";
import {gunzipSync,gzipSync} from "node:zlib";
import {join} from "node:path";
import {createHash} from "node:crypto";
import {pathToFileURL} from "node:url";
import {V12_X1_ALL} from "../../config/v12X1AllRuntime";
import {buildV4LiveDecisionBatch,type V4VenueH1Bar} from "../../lib/v12-v4-live-candidate-builder";
import {attachAdoptedR21CandidateBatch} from "../../lib/v12-v4-adopted-r21";
import {attachV4NativeCoreCandidates} from "../../lib/v12-v4-core-candidate";
async function main(){
 const [archive,oldEntry,baseline,r21path,out]=process.argv.slice(2);assert.ok(out);
 const H=3600000,sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
 const load=(p:string)=>JSON.parse(gunzipSync(readFileSync(p)).toString());
 const man=JSON.parse(readFileSync(join(oldEntry,"T03-entry-manifest.json"),"utf8"));
 const before=(await import(pathToFileURL(baseline).href)).attachV4NativeCoreCandidates;
 const r21raw=readFileSync(r21path);assert.equal(sha(r21raw),man.r21InputSha256);
 const r21=JSON.parse(gunzipSync(r21raw).toString());assert.equal(r21.orderAuthority,false);
 const files=readdirSync(oldEntry).filter(f=>/^T03-entry-20.*\.json\.gz$/.test(f)).sort();
 assert.equal(files.length,12);
 const expected=files.flatMap(f=>load(join(oldEntry,f)).records).filter(r=>r.status==="BLOCKED_NATIVE_ERROR");
 const history:Record<string,Map<number,V4VenueH1Bar>>={};
 for(const s of V12_X1_ALL.universe){
  const m=new Map<number,V4VenueH1Bar>();
  for(const dir of ["aster-public-v3-h1-early","aster-public-v3-h1"]){
   const name=s+"USDT-synthetic.jsonl.gz",b=readFileSync(join(archive,dir,name));assert.equal(sha(b),man.inputPins[dir+"/"+name]);
   for(const line of gunzipSync(b).toString().trim().split(/\r?\n/)){
    const a=JSON.parse(line),[openTs,open,high,low,close,volume,ct,quoteVolume]=a.slice(0,8).map(Number);
    assert.ok(Number.isSafeInteger(openTs)&&openTs%H===0&&ct===openTs+H-1&&[open,high,low,close,volume,quoteVolume].every(Number.isFinite)&&low>0&&low<=Math.min(open,close)&&high>=Math.max(open,close)&&volume>=0&&quoteVolume>=0);
    assert.ok(!m.has(openTs));m.set(openTs,{openTs,open,high,low,close,volume,quoteVolume});
   }
  }history[s]=m;
 }
 const old=load(join(oldEntry,"T03-unique-candidates.json.gz")).candidates;
 const union=new Map<string,any>(old.map((x:any)=>[x.key,x])),changed=new Map<string,any>();
 const rows:any[]=[];
 for(const x of expected){
  const bars:Record<string,V4VenueH1Bar[]>={};
  for(const s of V12_X1_ALL.universe){const a=[];for(let i=499;i>0;i--){const b=history[s].get(x.t-i*H);assert.ok(b);a.push(b);}bars[s]=a;}
  const base=buildV4LiveDecisionBatch(bars,x.t);assert.equal(base.errors.length,0);
  const refs=new Map<string,number>();for(const e of base.nativeCoreEvents){const b=history[e.symbol.replace(/USDT$/,"")].get(e.entry_ts_ms);assert.ok(b&&e.entry_ts_ms<=x.t);refs.set(e.symbol+"|"+e.entry_ts_ms,b.open);}
  let oldError=null;try{before(base,bars,refs);}catch(e){oldError=String(e);}
  assert.equal(oldError,x.reason);
  const fixed=attachV4NativeCoreCandidates(base,bars,refs);
  const selected=attachAdoptedR21CandidateBatch(fixed,{candidates:r21.models.map((m:any)=>m.candidate).filter((c:any)=>c.ts===x.t)},bars,x.t);assert.equal(selected.errors.length,0);
  for(const c of selected.candidates){
   const k=[c.symbol,c.route,c.effectiveSide,c.eligibleEntryTs].join("|");const atr=selected.entryAtrByCandidate[k];assert.ok(atr>0);
   const prev=union.get(k);if(prev&&prev.firstObservedTs<=x.t)continue;
   const z={key:k,firstObservedTs:x.t,entryEligibleTs:c.eligibleEntryTs,firstObservedAtEligibleClock:x.t===c.eligibleEntryTs,candidate:c,entryAtr:atr,status:"OBSERVED"};
   union.set(k,z);changed.set(k,z);
  }
  rows.push({clock:x.t,oldError,rejected:fixed.filtered.slice(base.filtered.length),selectedCount:selected.candidates.length,errors:selected.errors});
 }
 mkdirSync(out,{recursive:true});
 const receipt={schema:"dd30-synthetic-v4-repair/v1",clockCount:expected.length,remainingErrors:0,priorCount:old.length,unionCount:union.size,deltaCount:changed.size,newCount:union.size-old.length,orderAuthority:false,rows};
 writeFileSync(join(out,"receipt.json"),JSON.stringify(receipt,null,2)+"\n");
 writeFileSync(join(out,"delta.json.gz"),gzipSync(Buffer.from(JSON.stringify({candidates:[...changed.values()]}))));
 console.log(JSON.stringify({...receipt,rows:undefined}));
}
main().catch(e=>{console.error(e);process.exitCode=1;});
