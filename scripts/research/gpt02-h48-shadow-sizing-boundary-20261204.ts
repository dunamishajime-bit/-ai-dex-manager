import assert from "node:assert/strict";
import test from "node:test";
import {execFileSync} from "node:child_process";
import {mkdtempSync, writeFileSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {pathToFileURL} from "node:url";
import {evaluateH48SizingDdCandidate, type H48SizingDdReceipt} from "../../lib/hype-h48-entry-sizing-dd-candidate";

// Explicit offline audit only. Dependency is read from an immutable local Git
// object, not another GPT's worktree. No network, account, ledger or order calls.
const pin = "47965fd7aedf88b10ddc13930b70c4eada25db8c";
const blob = "8e6e2de53f3fbcd00dea0ad623fc46246b336a36";
const path = "lib/hype-h48-shadow-display.ts";
const now = 1800000000000;
const policy = {expectedSha:pin, now, maxAgeMs:1000};
const context = {sourceSha:pin, planSha256:"a".repeat(64), now,
 entry:{openTs:now,open:10,observedAt:now}};
const tick = {event:"h48-native-shadow-tick",mode:"SHADOW",sourceSha:pin,asOf:now,
 orderAuthority:false,ordersSent:0,cancelsSent:0,positionChangesSent:0,
 formalObservationStatus:"OBSERVE",stop8Verified:true,formalCycle:"fixture",
 status:"EXIT_NOT_DUE"};
type Display = {status:string;reason:string;protection:string;orderAuthority:boolean;
 formalSizingVerified:boolean;formalDdVerified:boolean};
type Decoder = (raw:unknown,p:typeof policy)=>Display;
async function withDecoder(run:(decode:Decoder)=>void|Promise<void>){
 const resolved=execFileSync("git",["rev-parse",pin+":"+path],{encoding:"utf8"}).trim();
 assert.equal(resolved,blob);
 const source=execFileSync("git",["show",pin+":"+path]);
 const dir=mkdtempSync(join(tmpdir(),"gpt02-shadow-fixture-"));
 try{
  const file=join(dir,"decoder.ts");
  writeFileSync(file,source);
  const mod=await import(pathToFileURL(file).href);
  await run(mod.decodeH48ShadowDisplay);
 }finally{rmSync(dir,{recursive:true,force:true});}
}
const noAuthority=(d:Display)=>{
 assert.equal(d.orderAuthority,false);
 assert.equal(d.formalSizingVerified,false);
 assert.equal(d.formalDdVerified,false);
};
test("GPT02 new GPT03 decoder preserves observation-only authority",()=>withDecoder(decode=>{
 const d=decode(tick,policy);assert.equal(d.status,"OBSERVE");
 assert.equal(d.protection,"REPORTED_VERIFIED");noAuthority(d);
}));
test("GPT02 injected sizing and DD claims cannot upgrade display",()=>withDecoder(decode=>{
 const d=decode({...tick,formalSizingVerified:true,formalDdVerified:true,
 targetGross:1.5,dd:{proofId:"untrusted"}},policy);
 assert.equal(d.status,"OBSERVE");noAuthority(d);
}));
test("GPT02 stale, future, SHA mismatch and authority conflict are HOLD",()=>withDecoder(decode=>{
 for(const raw of [{...tick,asOf:now-1001},{...tick,asOf:now+1},
  {...tick,sourceSha:"b".repeat(40)},{...tick,orderAuthority:true}]){
  const d=decode(raw,policy);assert.equal(d.status,"HOLD");noAuthority(d);
 }
}));
test("GPT02 display object is not a valid quantity/DD receipt in either mode",()=>withDecoder(async decode=>{
 const d=decode(tick,policy);
 for(const mode of ["LIVE","OFFLINE_REPLAY"] as const){
  for(const input of [undefined,tick,d]){
   const result=await evaluateH48SizingDdCandidate(context,input as unknown as H48SizingDdReceipt|undefined,undefined,mode);
   assert.equal(result.status,"BLOCKED");assert.equal(result.orderAuthority,false);
  }
 }
}));
test("GPT02 reported STOP8 cannot replace a missing independent receipt",()=>withDecoder(async decode=>{
 const d=decode(tick,policy);assert.equal(d.protection,"REPORTED_VERIFIED");
 const result=await evaluateH48SizingDdCandidate(context,undefined);
 assert.deepEqual(result,{status:"BLOCKED",reason:"VERIFIED_SIZING_DD_RECEIPT_REQUIRED",orderAuthority:false});
}));
