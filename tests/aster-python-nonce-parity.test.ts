import test from "node:test";import assert from "node:assert/strict";
import {mkdtemp,rm} from "node:fs/promises";import {join} from "node:path";import {tmpdir} from "node:os";
import {execFile} from "node:child_process";import {promisify} from "node:util";
import {nextAsterSignerNonce} from "../lib/aster-shared-nonce";
const run=promisify(execFile);
test("Python V52 and TS runners reserve distinct nonces under one kernel lock",{skip:process.platform!=="linux"},async()=>{
 const directory=await mkdtemp(join(tmpdir(),"mixed-signer-"));
 const signer="0x"+"44".repeat(20),now=1800000000000;
 try{
  const values=await Promise.all(Array.from({length:12},async(_,i)=>{
   if(i%2===0)return nextAsterSignerNonce({signer,chainId:1666,stateDir:directory,nowMs:now});
   const {stdout}=await run("/usr/bin/python3",["-c","import sys;sys.path.insert(0,'scripts');from disdex_aster_shared_nonce import next_signer_nonce;print(next_signer_nonce(sys.argv[1],now_ms=int(sys.argv[2])))",signer,String(now)],{env:{...process.env,DISDEX_ASTER_NONCE_STATE_DIR:directory},timeout:15000});
   return stdout.trim();
  }));
  assert.equal(new Set(values).size,12);for(const n of values)assert.ok(BigInt(n)>=BigInt(now)*1000n);
 }finally{await rm(directory,{recursive:true,force:true});}
});
