import assert from "node:assert/strict";
import test from "node:test";
import {toQaon7ObservationDecision} from "../lib/disdex-q102-qaon7-adapter";
const now=1_800_000_000_000;
test("QAON7 candidate stays observation-only and respects one-slot occupancy",()=>{
 const x=toQaon7ObservationDecision({now,activePosition:false,unresolvedPendingEntry:false,prediction:{pred:.02,agree:.75,side:"LONG",trainingCount:40}});
 assert.equal(x.route,"Q102_AVAX_ONLINE_KNN_STOP5_TP3_Q01365");assert.equal(x.side,"LONG");assert.equal(x.requestedGross,.75);assert.equal(x.entryEligible,false);assert.equal(x.orderAuthority,false);
 const held=toQaon7ObservationDecision({now,activePosition:true,unresolvedPendingEntry:false,prediction:{pred:.02,agree:.75,side:"LONG",trainingCount:40}});assert.equal(held.reason,"Q102_ONE_SLOT_OCCUPIED");assert.equal(held.side,null);
});
test("QAON7 adapter blocks spacing and missing matured labels",()=>{
 const spacing=toQaon7ObservationDecision({now,activePosition:false,unresolvedPendingEntry:false,lastEntryTs:now-23*3_600_000,prediction:{pred:.02,agree:.75,side:"LONG",trainingCount:40}});assert.equal(spacing.reason,"Q102_24H_SPACING_HOLD");
 const missing=toQaon7ObservationDecision({now,activePosition:false,unresolvedPendingEntry:false,prediction:null});assert.equal(missing.reason,"QAON7_MATURED_LABELS_UNAVAILABLE");assert.equal(missing.orderAuthority,false);
});

