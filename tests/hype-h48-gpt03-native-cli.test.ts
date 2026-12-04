import {strict as assert} from "node:assert";
import {test} from "node:test";
import {spawnSync} from "node:child_process";
import {resolve} from "node:path";
import {existsSync} from "node:fs";

const sha="a5ed9d6be6a25a44ebc1bbc7c590e5dc47b4a87d";
const entry=resolve("scripts/disdex-hype-h48-native-shadow.ts");
// No inherited account keys, secrets, NODE_OPTIONS, or dotenv file. All
// non-self-test cases must stop before constructing an authenticated client.
function cli(overrides:Record<string,string>,args:string[]=[]){
  const absent=resolve("tests/fixtures/h48-gpt03-intentionally-absent.env");
  assert.equal(existsSync(absent),false);
  const env:NodeJS.ProcessEnv={NODE_ENV:"test"};
  for(const key of ["PATH","SystemRoot","WINDIR","TEMP","TMP","HOME","USERPROFILE"]){
    if(process.env[key])env[key]=process.env[key];
  }
  Object.assign(env,{DOTENV_CONFIG_PATH:absent,DISDEX_H48_RUNTIME_SHA:sha,
    DISDEX_H48_MODE:"SHADOW",DISDEX_H48_JOURNAL_PATH:"",...overrides});
  const result=spawnSync(process.execPath,["--import","tsx",entry,...args],
    {env,encoding:"utf8",timeout:15000,maxBuffer:1024*1024});
  assert.ifError(result.error);
  const rows=(result.stdout+"\n"+result.stderr).split(/\r?\n/).filter(x=>x.startsWith("{")).map(x=>JSON.parse(x));
  assert.equal(rows.length,1,JSON.stringify({status:result.status,stdout:result.stdout,stderr:result.stderr}));
  const row=rows[0];
  assert.equal(row.ordersSent,0);assert.equal(row.cancelsSent,0);assert.equal(row.positionChangesSent,0);
  return {status:result.status,row};
}
test("actual Native CLI self-test is SHADOW only and requires no credentials",()=>{
  const r=cli({},["--self-test"]);
  assert.equal(r.status,0);assert.equal(r.row.event,"h48-native-shadow-self-test");
  assert.equal(r.row.sourceSha,sha);assert.equal(r.row.mode,"SHADOW");
});
for(const [name,env,args,reason] of [
  ["LIVE mode even with self-test",{DISDEX_H48_MODE:"LIVE"},["--self-test"],"LIVE_NOT_IMPLEMENTED_OR_AUTHORIZED"],
  ["missing SHA",{DISDEX_H48_RUNTIME_SHA:""},["--self-test"],"IMMUTABLE_SHA_NOT_PINNED"],
  ["invalid journal path",{},[],"ABSOLUTE_SHADOW_JOURNAL_REQUIRED"],
  ["unprotected initialization",{DISDEX_H48_JOURNAL_PATH:resolve("tests/fixtures/nonexistent-h48-journal.json")},["--initialize-shadow-if-flat"],"INITIALIZATION_REQUIRES_PROTECTED_SHADOW"],
  ["protected wrong journal path",{DISDEX_H48_JOURNAL_PATH:resolve("tests/fixtures/nonexistent-h48-journal.json")},["--protected-stop8-shadow"],"DEDICATED_SHA_SHADOW_JOURNAL_REQUIRED"],
] as const)test("actual Native CLI rejects "+name,()=>{
  const r=cli(env,[...args]);
  assert.equal(r.status,1);assert.equal(r.row.event,"h48-native-shadow-fatal");
  assert.equal(r.row.status,"FAIL_CLOSED");assert.equal(r.row.message,"H48_NATIVE_SHADOW_"+reason);
});