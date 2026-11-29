/** Compare frozen IDLE candidates against manifest-verified GPT03 public-v4 ASTER H1. No substitution of Binance or alteration of old tape. */
import {readFileSync,writeFileSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {evaluateIdleLatestFromClosedMarket} from "../../lib/stable4-idle-research-policy";
import {computeIdlePriorityFeatures,evaluateIdleGenericCandidate,evaluateIdlePriorityShort,type IdleH1Candle} from "../../lib/idle-priority-short-signal";
import {IDLE_PRIORITY_SHORT_POLICY as I,type IdlePrioritySymbol} from "../../config/idlePriorityShortPolicy";
const [archive,shared,old,out]=process.argv.slice(2);assert(out);mkdirSync(out,{recursive:false});
const H=3600000,START=1759276800000,END=1790812800000;
const sha=(b:Buffer|string)=>createHash("sha256").update(b).digest("hex");
const lines=(b:Buffer)=>gunzipSync(b).toString("utf8").trim().split(/\r?\n/).map(x=>JSON.parse(x));
const mb=readFileSync(join(shared,"data-manifest.json")),manifest=JSON.parse(mb.toString());
const raw=readFileSync(join(old,"candidates.jsonl")),prior=raw.toString().trim().split(/\r?\n/).map(x=>JSON.parse(x));
const sources:any[]=[],maps=new Map<string,Map<number,IdleH1Candle>>();
const symbols=["BTCUSDT",...Object.keys(I.routes)];
for(const sym of symbols){
 const path="ASTER/"+sym+"/1h.jsonl.gz",record=manifest.groups.flatMap((g:any)=>g.outputs).find((x:any)=>x.path===path);
 const b=readFileSync(join(shared,path));assert(record&&sha(b)===record.sha256);
 const a=lines(readFileSync(join(archive,"aster-public-v3-h1",sym+"-1h-20250924-20261001.jsonl.gz")));
 const original=new Map(a.map(r=>[+r[0],r])),combined=new Map(original);
 let missingAdded=0,overlap=0,changed=0,invalid=0;
 for(const r of lines(b)){
  const t=+r[0];if(t<START-84*H||t>=END)continue;
  if(r.slice(0,8).some((v:any)=>v===null||!Number.isFinite(+v))||t%H||+r[6]!==t+H-1){invalid++;continue;}
  const o=original.get(t);if(o){overlap++;if([1,2,3,4,5,7].some(i=>+o[i]!==+r[i]))changed++;continue;}
  combined.set(t,r);missingAdded++;
 }
 sources.push({symbol:sym,sharedSha256:sha(b),overlap,changed,missingAdded,invalid});
 maps.set(sym,new Map([...combined].map(([t,r])=>[t,{ts:t,open:+r[1],high:+r[2],low:+r[3],close:+r[4],quoteVolume:+r[7]}])));
}
const window=(s:string,t:number,n:number)=>Array.from({length:n},(_,i)=>maps.get(s)!.get(t-(n-i)*H)).filter((r):r is IdleH1Candle=>!!r);
const decisions:any[]=[],oldKeys=new Set(prior.map(x=>x.entryTs+"|"+x.symbol+"|"+x.route));let recovered=0,retainedRecovered=0,stillUnknown=0,changedKnown=0;
for(const x of prior){
 let gate:any;try{gate=evaluateIdleLatestFromClosedMarket({decisionTs:x.entryTs,tao:window("TAOUSDT",x.entryTs,84),btc:window("BTCUSDT",x.entryTs,84)},{route:x.route,symbol:x.symbol,features:x.r26.row.features} as any);}catch(e){gate={status:"MISSING_OR_INVALID_INPUT",reason:String(e)};}
 const unknown=x.latestGate.status==="MISSING_OR_INVALID_INPUT",known=typeof gate.retained==="boolean";
 if(unknown&&known){recovered++;if(x.r26.retained&&gate.retained)retainedRecovered++;}
 if(!known)stillUnknown++;if(!unknown&&known&&(gate.retained!==x.latestGate.retained||gate.reason!==x.latestGate.reason))changedKnown++;
 decisions.push({entryTs:x.entryTs,symbol:x.symbol,route:x.route,prior:x.latestGate,combined:gate,archivedR26Retained:x.r26.retained,orderAuthority:false});
}
const extra:any[]=[],missing:any[]=[];let comparable=0,unknown=0;const seen=new Set<string>();
for(let t=START;t<END;t+=H)for(const sym of Object.keys(I.routes) as IdlePrioritySymbol[]){
 try{
  const f=computeIdlePriorityFeatures(t,window(sym,t,73),window("BTCUSDT",t,73)),g=evaluateIdleGenericCandidate(f),sig=evaluateIdlePriorityShort(sym,f,g);comparable++;
  if(sig.accepted){const k=t+"|"+sym+"|"+sig.route;seen.add(k);if(!oldKeys.has(k))extra.push({entryTs:t,symbol:sym,route:sig.route,features:f,orderAuthority:false});}
 }catch(e){unknown++;}
}
for(const x of prior)if(!seen.has(x.entryTs+"|"+x.symbol+"|"+x.route))missing.push({entryTs:x.entryTs,symbol:x.symbol,route:x.route});
const tape=decisions.map(x=>JSON.stringify(x)).join("\n")+"\n";writeFileSync(join(out,"gate-comparison.jsonl"),tape,{flag:"wx"});
writeFileSync(join(out,"new-candidates.json"),JSON.stringify(extra,null,2),{flag:"wx"});
const summary={schema:"gpt02-idle-gpt03-gap-audit/v1",orderAuthority:false,fullNativeSevenRunnerBt:false,sourcePolicy:"Keep frozen existing ASTER bars; append only validated previously missing ASTER H1. Overlap differences audited, not overwritten. New candidates not adopted; exits/funding not replayed.",sharedManifestSha256:sha(mb),oldTapeSha256:sha(raw),sources,oldCandidates:prior.length,recovered,retainedRecovered,stillUnknown,changedKnown,comparable,unknown,extra:extra.length,missing,gateTapeSha256:sha(tape)};
writeFileSync(join(out,"summary.json"),JSON.stringify(summary,null,2),{flag:"wx"});console.log(JSON.stringify(summary));
