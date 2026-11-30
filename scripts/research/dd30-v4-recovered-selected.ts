import assert from "node:assert/strict";
import {readFileSync,writeFileSync} from "node:fs";
import {gunzipSync} from "node:zlib";
import {join} from "node:path";
import {createHash} from "node:crypto";
import {pathToFileURL} from "node:url";
import {V12_X1_ALL} from "../../config/v12X1AllRuntime";
import {buildV4LiveDecisionBatch,type V4VenueH1Bar} from "../../lib/v12-v4-live-candidate-builder";
import {attachAdoptedR21CandidateBatch} from "../../lib/v12-v4-adopted-r21";
import {attachV4NativeCoreCandidates} from "../../lib/v12-v4-core-candidate";
async function main(){
const [archive,summary,baseline,out,r21path]=process.argv.slice(2);
assert.ok(archive&&summary&&baseline&&out&&r21path);
const before=(await import(pathToFileURL(baseline).href)).attachV4NativeCoreCandidates;
const H=3600000,sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
const raw=readFileSync(summary),expected=JSON.parse(raw.toString()).blockedClocks.filter((x:any)=>x.status==="BLOCKED_NATIVE_ERROR");
assert.equal(expected.length,34);
const r21raw=readFileSync(r21path);assert.equal(sha(r21raw),"9e66dd13d77ae4ad3be395ca2a916e9dabbd182e96338d78ac1322bf0f7bfe93");const r21doc=JSON.parse(gunzipSync(r21raw).toString());assert.equal(r21doc.orderAuthority,false);
const history:Record<string,Map<number,V4VenueH1Bar>>={},pins:Record<string,string>={};
for(const s of V12_X1_ALL.universe){
 const file=join(archive,s+"USDT","1h.jsonl.gz"),buf=readFileSync(file);pins[s]=sha(buf);
 const m=new Map<number,V4VenueH1Bar>();
 for(const line of gunzipSync(buf).toString().trim().split(/\r?\n/)){
  const a=JSON.parse(line),openTs=Number(a[0]),[open,high,low,close,volume]=a.slice(1,6).map(Number),quoteVolume=Number(a[7]);
  if(!Number.isSafeInteger(openTs)||openTs%H!==0||Number(a[6])!==openTs+H-1||![open,high,low,close,volume,quoteVolume].every(Number.isFinite)||low<=0||low>Math.min(open,close)||high<Math.max(open,close)||volume<0||quoteVolume<0)continue;
  assert.ok(!m.has(openTs),"duplicate "+s+" "+openTs);m.set(openTs,{openTs,open,high,low,close,volume,quoteVolume});
 }
 history[s]=m;
}
const rows:any[]=[];
for(const x of expected){
 const bars:Record<string,V4VenueH1Bar[]>={};
 for(const s of V12_X1_ALL.universe){
  const data=[];for(let i=499;i>0;i--){const b=history[s].get(x.t-i*H);assert.ok(b,s+":"+x.t+":"+i);data.push(b);}bars[s]=data;
 }
 const base=buildV4LiveDecisionBatch(bars,x.t);
 assert.equal(base.errors.length,0);
 const refs=new Map<string,number>();
 for(const e of base.nativeCoreEvents){const b=history[e.symbol.replace(/USDT$/,"")].get(e.entry_ts_ms);assert.ok(b&&e.entry_ts_ms<=x.t);refs.set(e.symbol+"|"+e.entry_ts_ms,b.open);}
 let oldError=null;try{before(base,bars,refs);}catch(e){oldError=String(e);}
 const fixed=attachV4NativeCoreCandidates(base,bars,refs); const selected=attachAdoptedR21CandidateBatch(fixed,{candidates:r21doc.models.map((m:any)=>m.candidate).filter((c:any)=>c.ts===x.t)},bars,x.t); assert.equal(selected.errors.length,0);
 const rejected=fixed.filtered.slice(base.filtered.length);
 const added=fixed.candidates.filter(c=>!base.candidates.some(b=>b.symbol===c.symbol&&b.route===c.route&&b.eligibleEntryTs===c.eligibleEntryTs&&b.effectiveSide===c.effectiveSide));
 rows.push({clock:x.t,expected:x.reason,oldError,matched:oldError===x.reason,rejected,baseCandidateCount:base.candidates.length,addedCandidateCount:added.length,added,baseCandidates:base.candidates,decisionTs:base.decisionTs,sourceFingerprint:base.sourceFingerprint,errors:selected.errors,selectedCandidates:selected.candidates,entryAtrByCandidate:selected.entryAtrByCandidate});
}
const result={schema:"dd30-v4-native-error-replay/v1",scope:"34 previously blocked historical clocks, peer ASTER public-v3 H1 archive; not original raw archive byte identity, not full annual wallet",r21Sha256:sha(r21raw),summarySha256:sha(raw),inputSha256:pins,clockCount:rows.length,originalErrorMatches:rows.filter(r=>r.matched).length,remainingErrors:rows.filter(r=>r.errors.length).length,normalRejectedRows:rows.reduce((n,r)=>n+r.rejected.length,0),baseObservations:rows.reduce((n,r)=>n+r.baseCandidateCount,0),newCoreObservations:rows.reduce((n,r)=>n+r.addedCandidateCount,0),orderAuthority:false,rows};
writeFileSync(out,JSON.stringify(result,null,2)+"\n",{flag:"wx"});
console.log(JSON.stringify({...result,rows:undefined}));assert.equal(result.originalErrorMatches,34);
}
main().catch(e=>{console.error(e);process.exitCode=1;});
