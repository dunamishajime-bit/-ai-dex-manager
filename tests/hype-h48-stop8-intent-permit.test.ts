import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import test from "node:test";
import {attestH48Stop8IntentPermit} from "../lib/hype-h48-stop8-root-authority";
import {createHypeH48TimeOnlyContract} from "../lib/hype-stable4-time-only-contract";
import type {H48OrderIntent} from "../lib/hype-h48-execution-journal";
const sha="a".repeat(40),plan="b".repeat(64),certificate="c".repeat(64);
const at=Date.UTC(2026,10,30,0);
const hour=3_600_000;
const contract=createHypeH48TimeOnlyContract({sourceSha:sha,positionId:"H48|HYPEUSDT|"+at,logicalEntryTs:at});
const approvalId="01234567-1234-4234-8234-0123456789ab";
const permit={schema:"disdex-h48-stop8-scoped-order-permit/v1",approvedSha:sha,planSha256:plan,
 certificateSha256:certificate,approvalId,scope:"HYPE_TREND_LONG",operation:"HYPE_STABLE4_H48_STOP8_LIVE",
 policy:"H48_R4_RESIDENT_STOP8",ordersEnabled:true,issuedAt:at-hour,expiresAt:at+23*hour};
const bytes=Buffer.from(JSON.stringify(Object.fromEntries(Object.entries(permit).sort(([a],[b])=>a.localeCompare(b))))+"\n");
const id=(phase:"ENTRY"|"EXIT")=>(phase==="ENTRY"?"h48e-":"h48x-")+
 createHash("sha256").update([sha,contract.positionId,phase].join("|")).digest("hex").slice(0,30);
const position={contract,quantity:2,entryPrice:100,entryClientOrderId:id("ENTRY"),observedAt:at+10_000};
const make=(phase:"ENTRY"|"EXIT",now:number):H48OrderIntent=>({
 phase,stage:"PREPARED",clientOrderId:id(phase),contract,quantity:2,referencePrice:100,certificateSha256:certificate,
 authorizationExpiresAt:now+60_000,preparedAt:now,submittedAt:null,
});
const original={permit,rawBytes:bytes,certificateSha256:certificate,approvedSha:sha,planSha256:plan,approvalId};
const due=contract.logicalExitTs+1_000;
test("48-hour due EXIT uses entry-time approval for the exact owned position",()=>{
 const result=attestH48Stop8IntentPermit({...original,pending:make("EXIT",due),position,now:due,certificateExpiresAt:due+hour});
 assert.equal(result.expiresAt,due+60_000);
});
test("expired admission never authorizes new exposure",()=>{
 assert.throws(()=>attestH48Stop8IntentPermit({...original,pending:make("ENTRY",due),position:null,now:due,
  certificateExpiresAt:due+hour}),/ORDER_PERMIT_INVALID/);
});
test("wrong position, elapsed exit boundary or expired Root certificate block a protective exit",()=>{
 const exit=make("EXIT",due);
 for(const [p,now,expires] of [
  [{...position,entryClientOrderId:"h48e-"+"f".repeat(30)},due,due+hour],
  [{...position,quantity:3},due,due+hour],
  [null,due,due+hour],
  [position,contract.logicalExitTs+120001,due+hour],
  [position,due,due],
 ] as const){
  assert.throws(()=>attestH48Stop8IntentPermit({...original,pending:exit,position:p,now,certificateExpiresAt:expires}));
 }
});
test("fresh ENTRY requires a Root certificate that covers the position's planned exit window",()=>{
 assert.throws(()=>attestH48Stop8IntentPermit({...original,pending:make("ENTRY",at+1000),position:null,
  now:at+1000,certificateExpiresAt:contract.logicalExitTs}),/POSITION_PROTECTION_WINDOW/);
 assert.doesNotThrow(()=>attestH48Stop8IntentPermit({...original,pending:make("ENTRY",at+1000),position:null,
  now:at+1000,certificateExpiresAt:contract.logicalExitTs+hour}));
});
