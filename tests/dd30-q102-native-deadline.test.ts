import test from "node:test";
import assert from "node:assert/strict";
import {quality102ExitReasonForState} from "../lib/disdex-quality102-causal-v1-runner";
const H=3600000,E=Date.UTC(2025,9,8,0);
function position(overrides: Record<string,unknown>={}){
 return {symbol:"UNIUSDT",side:1 as const,quantity:1,entryPrice:100,
  entryTs:E,hardStop:.1,bestPrice:100,trailActive:false,
  profitFloorArmed:false,profitFloorBestGainPct:0,
  exitPolicy:"FIXED_HOLD_STOP" as const,maxHoldHours:72,...overrides};
}
test("Q102 fixed deadline uses fresh observed quote and time, not M5 trade volume",()=>{
 const p=position();
 assert.equal(quality102ExitReasonForState(p,100,E+72*H-1),undefined);
 assert.equal(quality102ExitReasonForState(p,100,E+72*H),"time");
 assert.equal(quality102ExitReasonForState(p,100,E+72*H+300000),"time");
 assert.equal(quality102ExitReasonForState(p,NaN,E+72*H),undefined);
});
test("Q102 hard stop remains ahead of the time exit",()=>{
 assert.equal(quality102ExitReasonForState(position(),89,E+72*H),"hard_stop");
});
test("Q102 high-vol deadline remains 72h and does not wait for a traded candle",()=>{
 const p=position({exitPolicy:"HIGH_VOL_TRAIL72"});
 assert.equal(quality102ExitReasonForState(p,100,E+72*H-1),undefined);
 assert.equal(quality102ExitReasonForState(p,100,E+72*H),"72h_time");
});

