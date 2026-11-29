/** Offline STOP8 rounding sensitivity using post-period archived exchangeInfo.
 * Historical MARK_PRICE and signed fills unavailable; never infer live authority. */
import {readFileSync,writeFileSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {stop8Price} from "../../lib/hype-h48-resident-stop8";
const [root,out]=process.argv.slice(2);assert(root&&out);
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
const infoPath=join(root,"CURRENT_VENUE_FILTER_AND_FX_20261111","aster-exchangeInfo-20261111.json");
const info=readFileSync(infoPath),obj=JSON.parse(info.toString("utf8").replace(/^\uFEFF/,""));
const sym=obj.symbols.find((s:any)=>s.symbol==="HYPEUSDT");assert(sym);
const pf=sym.filters.find((f:any)=>f.filterType==="PRICE_FILTER"),lot=sym.filters.find((f:any)=>f.filterType==="LOT_SIZE"),market=sym.filters.find((f:any)=>f.filterType==="MARKET_LOT_SIZE"),mn=sym.filters.find((f:any)=>["MIN_NOTIONAL","NOTIONAL"].includes(f.filterType));
const tick=Number(pf.tickSize);assert(tick>0&&Number(lot.stepSize)>0);
const base=join("docs","research","gpt02-secondary-20261129","integration-tapes");
const lines=(b:Buffer)=>b.toString("utf8").trim().split(/\r?\n/).map(l=>JSON.parse(l));
const c=readFileSync(join(base,"HYPE-candidates.jsonl.gz")),e=readFileSync(join(base,"M5-exits-v2-HYPE-m5-exits.jsonl.gz"));
const cs=lines(gunzipSync(c)),es=lines(gunzipSync(e));assert(cs.length===27&&es.length===27);
const M=300000,END=1790812800000, bars=new Map<number,number[]>(),inputs:Record<string,string>={};
for(const [part,date] of [["prefix","20250924-20260803"],["suffix","20260803-20261001"]]){
 const p=join(root,"aster-public-v3-5m-"+part,"HYPEUSDT-5m-"+date+".jsonl.gz");const b=readFileSync(p);inputs[part]=sha(b);
 for(const a of lines(gunzipSync(b))){const x=a.map(Number);assert(x[6]===x[0]+M-1&&x[0]%M===0);if(bars.has(x[0]))assert.deepEqual(bars.get(x[0]),x);bars.set(x[0],x);}
}
function replay(t:number,end:number,stop:number){
 for(let u=t;u<=end&&u<END;u+=M){const b=bars.get(u);assert(b,"M5_GAP:"+u);if(u===end)return {exitTs:u,exitPrice:b[1],exitReason:"H48_TIME48_NEXTOPEN"};if(b[3]<=stop)return {exitTs:u+M,exitPrice:Math.min(b[1],stop),exitReason:"H48_STOP8_M5_PROXY"};}throw Error("terminal");
}
const rows=cs.map((x:any)=>{
 const prior=es.find((y:any)=>y.entryTs===x.entryTs);assert(prior);
 const t=x.entryTs,ep=bars.get(t)![1],end=x.signal.logicalExitTs;
 const a=replay(t,end,ep*.92),b=replay(t,end,stop8Price(ep,tick));
 assert.equal(a.exitTs,prior.model.exitTs);assert.equal(a.exitPrice,prior.model.exitPrice);assert.equal(a.exitReason,prior.model.exitReason);
 return {id:x.id??t,entryTs:t,entryPrice:ep,logicalExitTs:end,unroundedTrigger:ep*.92,postPeriodRoundedTrigger:stop8Price(ep,tick),baseline:a,rounded:b,changedTime:a.exitTs!==b.exitTs,changedReason:a.exitReason!==b.exitReason,changedPrice:a.exitPrice!==b.exitPrice,returnDifference:(b.exitPrice-a.exitPrice)/ep};
});
const result={schema:"gpt02-hype-postperiod-filter-audit/v1",orderAuthority:false,officialFillsProven:false,historicalFilterVerified:false,markPriceTriggerVerified:false,quantityVerified:false,sourceSha:"41a7674285f6db85714d7030beac9c7c458655ff",snapshotDate:"2026-11-11",snapshotSha256:sha(info),filters:{price:pf,lot,marketLot:market??null,minimumNotional:mn??null},inputs:{...inputs,candidates:sha(c),baselineExits:sha(e)},candidates:rows.length,baselineMatches:rows.length,changedTime:rows.filter(x=>x.changedTime).length,changedReason:rows.filter(x=>x.changedReason).length,changedPrice:rows.filter(x=>x.changedPrice).length,limitations:["Archived exchangeInfo postdates annual evaluation end; cannot certify historical tick/lot rules.","M5 trade OHLC is not MARK_PRICE trigger stream or signed execution.","Gross 1.5 is a cap, not a verified sizing rule; actual quantity requires peer state and release-bound sizing/venue normalization."],rows};
writeFileSync(out,JSON.stringify(result,null,2)+"\n",{flag:"wx"});console.log(JSON.stringify({...result,rows:undefined}));
