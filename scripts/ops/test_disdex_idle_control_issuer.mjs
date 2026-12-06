import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {resolve} from "node:path";
import {test} from "node:test";
import {verifyIdleSourceManifest} from "./deploy/disdex_idle_r26_operational_control_issuer.mjs";

const candidate="2609d22c25e20ea048eb6eca5be477c88597ff9c";
const manifestPath="docs/production/STABLE4_DD30_INTEGRATED_SOURCE_MANIFEST_20261123.json";
const snapshot=process.argv[2];
const read=(path)=>snapshot
  ?Buffer.from(readFileSync(resolve(snapshot,path),"utf8").replace(/\r\n/g,"\n"))
  :execFileSync("git",["show",candidate+":"+path]);
const supplement=[
  "config/idlePriorityShortPolicy.ts",
  "lib/idle-priority-short-signal.ts",
  "lib/stable4-idle-research-policy.ts",
];

test("the immutable IDLE release matches every required digest, including the three unlisted source files",async()=>{
 const bytes=read(manifestPath);
 const manifest=JSON.parse(bytes).sourceSha256;
 for(const path of supplement)assert.equal(manifest[path],undefined);
 const proofs=await verifyIdleSourceManifest(bytes,read);
 assert.equal(Object.keys(proofs).length,12);
 for(const path of supplement)assert.match(proofs[path],/^[a-f0-9]{64}$/);
});

test("a changed omitted source or a changed manifest fails before the issuer can sign",async()=>{
 const bytes=read(manifestPath);
 for(const path of supplement)
  await assert.rejects(verifyIdleSourceManifest(bytes,(relative)=>relative===path?Buffer.from("different source"):read(relative)),
   /ROOT_ISSUER_SOURCE_MANIFEST_MISMATCH/);
 await assert.rejects(verifyIdleSourceManifest(Buffer.concat([bytes,Buffer.from(" ")]),read),
  /ROOT_ISSUER_SOURCE_MANIFEST_UNTRUSTED/);
});

test("only audited CRLF variants pass, and the runtime certificate retains their exact raw digest",async()=>{
 const path="lib/disdex-runner-cumulative-dd.ts";
 const crlf=Buffer.from(read(path).toString("latin1").replace(/\r?\n/g,"\r\n"),"latin1");
 const proofs=await verifyIdleSourceManifest(read(manifestPath),(relative)=>relative===path?crlf:read(relative));
 assert.equal(proofs[path],createHash("sha256").update(crlf).digest("hex"));
});
