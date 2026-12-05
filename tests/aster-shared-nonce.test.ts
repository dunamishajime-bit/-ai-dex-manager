import test from "node:test";
import assert from "node:assert/strict";
import {mkdtemp,readdir,writeFile,readFile,rm} from "node:fs/promises";
import {tmpdir} from "node:os";
import {join} from "node:path";
import {fileURLToPath} from "node:url";
import {execFile,spawn} from "node:child_process";
import {once} from "node:events";
import {promisify} from "node:util";
import {nextAsterSignerNonce,asterNonceStateDirectory} from "../lib/aster-shared-nonce";
const run=promisify(execFile);
const worker=fileURLToPath(new URL("./fixtures/aster-signer-nonce-worker.ts",import.meta.url));
const cli=fileURLToPath(new URL("../node_modules/tsx/dist/cli.mjs",import.meta.url));
const linuxTest=process.platform==="linux"?test:test.skip;
const signer="0x"+"99".repeat(20);
linuxTest("independent processes share persistent nonces and a restart cannot reset them",async()=>{
 const dir=await mkdtemp(join(tmpdir(),"disdex-nonce-"));
 try{
  const now=Date.now();
  const batches=await Promise.all(Array.from({length:4},async()=>{
   const r=await run(process.execPath,[cli,worker,dir,String(now),"24"]);return JSON.parse(r.stdout) as string[];
  }));
  const values=batches.flat();assert.equal(values.length,96);assert.equal(new Set(values).size,96);
  const high=values.map(BigInt).reduce((a,b)=>a>b?a:b);
  const restarted=JSON.parse((await run(process.execPath,[cli,worker,dir,String(now),"2"])).stdout) as string[];
  assert.ok(BigInt(restarted[0])>high);assert.ok(BigInt(restarted[1])>BigInt(restarted[0]));
  assert.equal((await readdir(dir)).filter(x=>x.endsWith(".tmp")).length,0);
 }finally{await rm(dir,{recursive:true,force:true});}
});
linuxTest("malformed persisted state is never reset to a new counter",async()=>{
 const dir=await mkdtemp(join(tmpdir(),"disdex-nonce-"));
 try{
  await nextAsterSignerNonce({signer,chainId:1666,stateDir:dir});
  const path=join(dir,(await readdir(dir)).find(x=>x.endsWith(".json"))!);
  await writeFile(path,"malformed");
  await assert.rejects(nextAsterSignerNonce({signer,chainId:1666,stateDir:dir}),/STATE_INVALID/);
  assert.equal(await readFile(path,"utf8"),"malformed");
 }finally{await rm(dir,{recursive:true,force:true});}
});
linuxTest("kernel lock survives contention and SIGKILL releases it without resetting nonce",async()=>{
 const dir=await mkdtemp(join(tmpdir(),"disdex-nonce-"));
 let child:ReturnType<typeof spawn>|undefined;
 try{
  const first=await nextAsterSignerNonce({signer,chainId:1666,stateDir:dir});
  const path=join(dir,(await readdir(dir)).find(x=>x.endsWith(".json"))!);
  const before=await readFile(path,"utf8");
  child=spawn("/usr/bin/python3",["-I","-c",
   'import fcntl,sys,time; f=open(sys.argv[1],"a+"); fcntl.flock(f,fcntl.LOCK_EX); print("LOCKED",flush=True); time.sleep(30)',path+".lock"]);
  await new Promise<void>((ok,fail)=>{child!.stdout!.once("data",()=>ok());child!.once("error",fail);});
  await assert.rejects(nextAsterSignerNonce({signer,chainId:1666,stateDir:dir,lockTimeoutMs:20}),/LOCK_BUSY/);
  assert.equal(await readFile(path,"utf8"),before);
  const exited=once(child,"exit");child.kill("SIGKILL");await exited;child=undefined;
  const next=await nextAsterSignerNonce({signer,chainId:1666,stateDir:dir});
  assert.ok(BigInt(next)>BigInt(first));
 }finally{child?.kill("SIGKILL");await rm(dir,{recursive:true,force:true});}
});
test("shared nonce storage stays outside immutable releases",()=>{
 const shared=join(tmpdir(),"account-order.lock");
 assert.equal(asterNonceStateDirectory({DISDEX_ACCOUNT_LOCK_PATH:shared}),join(tmpdir(),"aster-signer-nonces"));
 assert.throws(()=>asterNonceStateDirectory({DISDEX_ASTER_NONCE_STATE_DIR:"relative"}),/NOT_ABSOLUTE/);
});
linuxTest("nonce beyond venue time window fails instead of resetting persistent state",async()=>{
 const dir=await mkdtemp(join(tmpdir(),"disdex-nonce-"));
 try{
  const now=Date.now();await nextAsterSignerNonce({signer,chainId:1666,stateDir:dir,nowMs:now});
  await assert.rejects(nextAsterSignerNonce({signer,chainId:1666,stateDir:dir,nowMs:now-60000}),/CLOCK_SKEW/);
 }finally{await rm(dir,{recursive:true,force:true});}
});
