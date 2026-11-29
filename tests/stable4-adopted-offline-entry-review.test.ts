import test from "node:test";
import assert from "node:assert/strict";
import {reviewAdoptedP91Offline,reviewAdoptedQ102Offline} from "../lib/stable4-adopted-offline-entry-review";
import {buildQuality102CausalV4Signal} from "../lib/disdex-quality102-causal-v4-signal";
const H=3600000,M=300000,t=Date.UTC(2026,8,5,13),pin="c".repeat(40);
const raw=Array.from({length:1344},(_,i)=>{const x=t-(1344-i)*H;return [x,100,101,99,100,1000,x+H-1];});
const p={sourceReleaseSha:pin,asof:t+M,raw:{asterPengu:raw,asterBtc:raw,binancePengu:raw,binanceBtc:raw,binanceEth:raw,asterM5:[[t,100,101,99,100,1000,t+M-1]]},funding:[],options:{recoveryV8Enabled:false,v64DynamicLongEnabled:false},hasPosition:false,cooldownUntilTs:0};
test("P91 exact M5 clock, closed history, no authority",()=>{
 const out=reviewAdoptedP91Offline(p);
 assert.equal(out.status,"NO_ENTRY");assert.equal(out.orderAuthority,false);assert.equal(out.venueFillCertified,false);
 assert.equal(reviewAdoptedP91Offline({...p,asof:t+M-1}).status,"BLOCKED_SOURCE");
 assert.equal(reviewAdoptedP91Offline({...p,raw:{...p.raw,asterM5:[]}}).status,"BLOCKED_SOURCE");
 assert.equal(reviewAdoptedP91Offline({...p,raw:{...p.raw,binanceEth:raw.slice(1)}}).status,"BLOCKED_SOURCE");
 assert.equal(reviewAdoptedP91Offline({...p,hasPosition:true}).status,"BLOCKED_SOURCE");
});
const rows=Array.from({length:181*24},(_,i)=>({timestampMs:t-(181*24-i)*H,open:100,high:101,low:99,close:100,quoteVolume:1000,baseVolume:100}));
const fet=rows.map(r=>({...r}));fet[fet.length-1]={...fet.at(-1)!,close:94,low:94};
const q={sourceReleaseSha:pin,decisionTs:t,requiredSymbols:["BTCUSDT","FETUSDT"],highVolSymbols:["FETUSDT"],history:{candlesBySymbol:{BTCUSDT:rows,FETUSDT:fet},entryOpenBySymbol:{BTCUSDT:{timestampMs:t,open:100},FETUSDT:{timestampMs:t,open:125}}},sleeveOccupancy:{activePosition:false,unresolvedPendingEntry:false,basePositionActive:false}};
test("Q102 adapter calls actual adopted V4 selector, exact source clock",()=>{
 const native=buildQuality102CausalV4Signal(q,{highVolSymbols:q.highVolSymbols});
 assert.equal(native.family,"REV");assert.equal(native.side,1);
 const out=reviewAdoptedQ102Offline(q);
 assert.equal(out.status,"MODEL_ENTRY_CANDIDATE");assert.equal(out.route,"REV|FETUSDT");assert.equal(out.side,native.side);assert.equal(out.gross,native.requestedGross);assert.equal(out.modelEntryEarliestTs,t);assert.equal(out.orderAuthority,false);assert.equal(out.venueFillCertified,false);
});
test("Q102 rejects missing universe, incomplete candles, future open; one slot",()=>{
 assert.equal(reviewAdoptedQ102Offline({...q,requiredSymbols:[...q.requiredSymbols,"ETHUSDT"]}).status,"BLOCKED_SOURCE");
 assert.equal(reviewAdoptedQ102Offline({...q,history:{...q.history,candlesBySymbol:{BTCUSDT:rows,FETUSDT:fet.slice(1)}}}).status,"BLOCKED_SOURCE");
 assert.equal(reviewAdoptedQ102Offline({...q,history:{...q.history,entryOpenBySymbol:{...q.history.entryOpenBySymbol,FETUSDT:{timestampMs:t+H,open:125}}}}).status,"BLOCKED_SOURCE");
 assert.equal(reviewAdoptedQ102Offline({...q,sleeveOccupancy:{...q.sleeveOccupancy,activePosition:true}}).status,"NO_ENTRY");
});
