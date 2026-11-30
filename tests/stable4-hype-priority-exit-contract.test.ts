import assert from "node:assert/strict";
import test from "node:test";
import {HYPE_PRIORITY_EXIT_ROWS,validateHypePriorityExitContract} from "../lib/stable4-hype-priority-exit-contract";
test("four adopted priority rows remain blocked under current H48 STOP8",()=>{
 assert.equal(HYPE_PRIORITY_EXIT_ROWS.length,4);
 const gate=validateHypePriorityExitContract();assert.equal(gate.status,"BLOCKED");assert.equal(gate.orderAuthority,false);assert.match(gate.reason,/NOT_SIGNED/);
});
test("even a complete proof only yields a separate approval gate",()=>{
 const gate=validateHypePriorityExitContract({signedExecutionVerified:true,ownerProofId:"owner-proof",idempotencyKey:"idem",reduceOnly:true,stop8Protected:true,accountLockVerified:true,remainingQuantityReadback:true,fillReadback:true});
 assert.equal(gate.status,"ELIGIBLE_FOR_SEPARATE_APPROVAL");assert.equal(gate.orderAuthority,false);
});

