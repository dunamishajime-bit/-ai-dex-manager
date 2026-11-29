/** Synthetic exit-helper regression only. Not native entry generation or venue execution. */
import assert from "node:assert/strict";
import {advancePenguShortV20TimedStops} from "../lib/pengu-short-v20-timed-stop";
import type {PenguDualLsV2ShortV20State} from "../lib/pengu-dual-ls-v2";
import {advanceQ102HighVolShortProfitFloor} from "../lib/disdex-quality102-adopted-exit-policy";
import {applyIdleProfitTrailBar} from "../lib/disdex-exit-overlay-contract";
const H=3600000,M=300000,t=Date.UTC(2026,4,1);
const bar=(at:number,open:number,high:number,low:number,close:number)=>({timestampMs:at,open,high,low,close});
const state:PenguDualLsV2ShortV20State={version:"SHORT_V20",preRegistrationSha:"ad7cedb3cafaf9f9680e390112f72375d84b50ac",requestedGross:1,sizingState:"CAP",entryAtr24Ratio:.01,counterwind:true,armed:false,progressed:false,lowWater:100,phase:"TRACKING"};
const p=advancePenguShortV20TimedStops({position:{entryTs:t,entryPrice:100},state,bars:[bar(t+3*H,102.5,102.5,102.5,102.5)]});
assert.equal(p.action?.kind,"TIMED_NEGATIVE_3H_EXIT");assert.equal(p.action?.referenceTs,t+3*H+M);
const q1=advanceQ102HighVolShortProfitFloor({family:"HIGH_VOL",side:"SHORT",entryPrice:100,bar:bar(t+M,100,100,98,98)});
const q2=advanceQ102HighVolShortProfitFloor({family:"HIGH_VOL",side:"SHORT",entryPrice:100,state:q1.state,bar:bar(t+2*M,98,98,97,97)});
const q3=advanceQ102HighVolShortProfitFloor({family:"HIGH_VOL",side:"SHORT",entryPrice:100,state:q2.state,bar:bar(t+3*M,99.2,99.6,98.8,99.4)});
assert.equal(q1.state.stage,1);assert.equal(q2.state.stage,2);assert.equal(q3.stopHit,true);assert.equal(q3.triggerPrice,99.2);
const i1=applyIdleProfitTrailBar({side:"SHORT",entryPrice:100,bar:bar(t+M,100,100,96,96)});
const i2=applyIdleProfitTrailBar({side:"SHORT",entryPrice:100,state:i1.state,bar:bar(t+2*M,98,99,97,98)});
assert.equal(i1.state.armed,true);assert.equal(i2.stopHit,true);assert.equal(i2.triggerPrice,98);
console.log(JSON.stringify({scope:"THREE_EXIT_HELPERS_ONLY",t,exitObservations:[
 {id:"p",runner:"PENGU",symbol:"PENGUUSDT",atMs:p.action!.referenceTs,price:"102.5",reason:p.action!.kind,priceModel:"EXPLICIT_CONFIRMED_CLOSE_PROXY"},
 {id:"q",runner:"Q102",symbol:"SOLUSDT",atMs:t+3*M,price:String(q3.triggerPrice),reason:q3.reason},
 {id:"i",runner:"IDLE",symbol:"DOTUSDT",atMs:t+2*M,price:String(i2.triggerPrice),reason:i2.reason}
],fullNativeBt:false,orderAuthority:false}));
