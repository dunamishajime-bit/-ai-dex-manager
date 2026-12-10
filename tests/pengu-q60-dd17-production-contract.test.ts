import assert from "node:assert/strict";
import test from "node:test";

import { INTEGRATED_PRODUCTION_RISK_POLICY } from "../config/integratedProductionRiskPolicy";
import { PENGU_DUAL_LS_V2 } from "../config/penguDualLsV2Runtime";

test("new PENGU production profile is COMBINED_FILTERED with fixed gross 1.0 and Q60/DD17/H72", () => {
    assert.equal(INTEGRATED_PRODUCTION_RISK_POLICY.penguMaximumGross, 1.0);
    assert.equal(PENGU_DUAL_LS_V2.maximumGross, 1.0);
    assert.equal(PENGU_DUAL_LS_V2.longGross, 1.0);
    assert.equal(PENGU_DUAL_LS_V2.shortGross, 1.0);
    assert.equal(PENGU_DUAL_LS_V2.logicProfile, "COMBINED_FILTERED_Q60_DD17_H72");
    assert.equal(PENGU_DUAL_LS_V2.routeHardStopQuarantineHours, 60);
    assert.equal(PENGU_DUAL_LS_V2.realizedDrawdownThresholdPct, 17);
    assert.equal(PENGU_DUAL_LS_V2.realizedDrawdownHoldHours, 72);
});

test("P91 sizing preserves the adopted tiers while the native PENGU fixed-1 setting stays intact", async()=>{
 const { buildPenguV8StrictGrossContract, buildPenguP91StrictGrossContract, isPenguP91EntryAllocation } = await import('../lib/pengu-dual-ls-v2-portfolio-runner');
 for (const g of [.50,.75]) {
  assert.deepEqual(buildPenguP91StrictGrossContract(g,100),{requestedGross:g,intentGross:g,intentNotionalUsd:g*100});
  assert.equal(isPenguP91EntryAllocation(g,g,1),true);
  assert.equal(isPenguP91EntryAllocation(g/2,g,1),false);
 }
 assert.equal(isPenguP91EntryAllocation(.75,.75,.5),false);
 assert.equal(isPenguP91EntryAllocation(1,1,1),false);
 assert.throws(()=>buildPenguP91StrictGrossContract(1,100),/P91_GROSS_INVALID/);
 assert.equal(buildPenguV8StrictGrossContract(.75,100,100).intentGross,1);
});
