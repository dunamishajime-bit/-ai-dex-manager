/** Alternative-source diagnostic only: no adopted source substitution, no orders.
 * Retains ASTER BTC and the original candidate features in both arms.
 */
import {readFileSync,writeFileSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {evaluateIdleLatestFromClosedMarket} from "../../lib/stable4-idle-research-policy";
import type {IdleH1Candle} from "../../lib/idle-priority-short-signal";
const [archive,shared,out]=process.argv.slice(2);assert(out);
const H=3600000,sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
const lines=(b:Buffer)=>gunzipSync(b).toString("utf8").trim().split(/\r?\n/).map(x=>JSON.parse(x));
const mb=readFileSync(join(shared,"data-manifest.json")),manifest=JSON.parse(mb.toString());
const pins:Record<string,string>={};
function readShared(path:string){const b=readFileSync(join(shared,path));assert.equal(sha(b),manifest.groups.flatMap((g:any)=>g.outputs).find((x:any)=>x.path===path).sha256);pins[path]=sha(b);return lines(b);}
function convert(a:any[]):IdleH1Candle{assert(a.slice(0,8).every(x=>x!==null&&Number.isFinite(+x))&&+a[0]%H===0&&+a[6]===+a[0]+H-1&&+a[4]>0&&+a[7]>=0);return {ts:+a[0],open:+a[1],high:+a[2],low:+a[3],close:+a[4],quoteVolume:+a[7]};}
function mapRows(a:any[]){const m=new Map<number,IdleH1Candle>();for(const x of a){const c=convert(x);assert(!m.has(c.ts));m.set(c.ts,c);}return m;}
function native(sym:string){const path="aster-public-v3-h1/"+sym+"-1h-20250924-20261001.jsonl.gz";const b=readFileSync(join(archive,path));pins[path]=sha(b);const m=mapRows(lines(b));for(const [t,c] of mapRows(readShared("ASTER/"+sym+"/1h.jsonl.gz")))if(!m.has(t))m.set(t,c);return m;}
const tao=native("TAOUSDT"),btc=native("BTCUSDT"),bin=mapRows(readShared("BINANCE/TAOUSDT/1h.jsonl.gz"));
const cp=readFileSync(join("docs","research","gpt02-secondary-20261129","integration-tapes","IDLE-candidates.jsonl.gz"));
const cs=lines(cp);assert.equal(cs.length,849);
const window=(m:Map<number,IdleH1Candle>,t:number)=>Array.from({length:84},(_,i)=>m.get(t-(84-i)*H)).filter((x):x is IdleH1Candle=>!!x);
const mixed=new Map(bin);for(const [k,v] of tao)mixed.set(k,v);
function gate(t:number,m:Map<number,IdleH1Candle>,x:any){try{return evaluateIdleLatestFromClosedMarket({decisionTs:t,tao:window(m,t),btc:window(btc,t)}, {route:x.route,symbol:x.symbol,features:x.r26.row.features} as any);}catch(e){return {status:"MISSING_OR_INVALID_INPUT",reason:(e as Error).message};}}
const rows=cs.map(x=>{const t=x.entryTs,a=gate(t,tao,x),m=gate(t,mixed,x),v=gate(t,bin,x);assert.deepEqual(a,x.latestGate);return {id:x.id,symbol:x.symbol,entryTs:t,archivedRetained:x.r26.retained,native:a,missingOnly:m,binanceWholeWindow:v,missingNativeTaoHours:84-window(tao,t).length,orderAuthority:false};});
const unknown=rows.filter(x=>!("retained" in x.native)),known=rows.filter(x=>"retained" in x.native);
assert.equal(unknown.length,60);assert.equal(unknown.filter(x=>x.archivedRetained).length,51);
const counts=(rs:typeof rows,k:"missingOnly"|"binanceWholeWindow")=>({resolved:rs.filter(r=>"retained" in r[k]).length,retained:rs.filter(r=>"retained" in r[k]&&r[k].retained===true).length,archivedRetainedRecovered:rs.filter(r=>r.archivedRetained&&"retained" in r[k]&&r[k].retained===true).length,reasonCounts:Object.fromEntries([...new Set(rs.map(r=>r[k].reason))].map(reason=>[reason,rs.filter(r=>r[k].reason===reason).length]))});
const comparison=(k:"missingOnly"|"binanceWholeWindow")=>({known:known.length,knownReasonMatches:known.filter(r=>r.native.reason===r[k].reason).length,knownAdmissionMatches:known.filter(r=>"retained" in r.native&&"retained" in r[k]&&r.native.retained===r[k].retained).length});
const missingClocks=new Set<number>();for(const r of unknown)for(let u=r.entryTs-84*H;u<r.entryTs;u+=H)if(!tao.has(u))missingClocks.add(u);
assert.equal(missingClocks.size,1338);
const result={schema:"gpt02-idle-binance-tao-sensitivity/v1",orderAuthority:false,adopted:false,fullNativeSevenRunnerBt:false,nativeUnknownStillUnresolved:60,originalRetainedUnknown:51,manifestSha256:sha(mb),candidateSha256:sha(cp),pins,missingNativeHours:missingClocks.size,binanceAvailableMissingHours:[...missingClocks].filter(t=>bin.has(t)).length,unknownMissingOnly:counts(unknown,"missingOnly"),unknownBinanceWholeWindow:counts(unknown,"binanceWholeWindow"),knownMissingOnly:comparison("missingOnly"),knownBinanceWholeWindow:comparison("binanceWholeWindow"),limitations:["Separate source sensitivity, not ASTER history or proof of exact adopted gate. No candidates added, no wallet rerun.","Mixed windows can introduce cross-venue price and volume discontinuities; whole-window Binance avoids stitching TAO but remains different market and uses ASTER BTC.","All original native unknowns remain fail closed for exact source reproduction."],rows};
writeFileSync(out,JSON.stringify(result,null,2)+"\n",{flag:"wx"});console.log(JSON.stringify({...result,rows:undefined}));
