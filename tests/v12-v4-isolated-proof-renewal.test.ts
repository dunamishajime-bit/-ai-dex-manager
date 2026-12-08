import {strict as assert} from "node:assert";
import {PassThrough} from "node:stream";
import {test} from "node:test";
import {spawn} from "node:child_process";
import {resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {readIsolatedRenewalToken} from "../scripts/ops/root/disdex-v4-isolated-proof-renewal";

test("renewal accepts one complete token without logging or changing token content",async()=>{
  const input=new PassThrough(),result=readIsolatedRenewalToken(input);
  input.write("abc");input.write("DEF==\n");
  assert.equal(await result,"abcDEF==");
});
test("renewal fails closed on disconnect, malformed or extra data and timeout",async()=>{
  for(const value of ["private text\n","abc\nextra", "a".repeat(16_386)]){
    const input=new PassThrough(),result=readIsolatedRenewalToken(input);
    input.end(value);await assert.rejects(result,/RENEWAL_ENCODING/);
  }
  const input=new PassThrough(),result=readIsolatedRenewalToken(input);input.end();
  await assert.rejects(result,/RENEWAL_CLOSED/);
  await assert.rejects(readIsolatedRenewalToken(new PassThrough(),5),/RENEWAL_TIMEOUT/);
});

test("the real issuer exits after token handoff even when the SSH input remains open",async()=>{
  const url=pathToFileURL(resolve("scripts/ops/root/disdex-v4-isolated-proof-renewal.ts")).href;
  const code=`const m=await import(${JSON.stringify(url)});const read=m.readIsolatedRenewalToken??m.default.readIsolatedRenewalToken; await read(process.stdin);console.log('DONE');`;
  const child=spawn(process.execPath,[...process.execArgv,"--input-type=module","-e",code],{stdio:["pipe","pipe","pipe"]});
  let output="",errors="";child.stdout.on("data",x=>{output+=x;});child.stderr.on("data",x=>{errors+=x;});
  const exit=new Promise<boolean>(done=>child.once("exit",status=>done(status===0)));
  child.stdin.write("abcDEF==\n");
  let timer:ReturnType<typeof setTimeout>|undefined;
  try{
    const exited=await Promise.race([exit,new Promise<boolean>(done=>{timer=setTimeout(()=>done(false),1500);})]);
    assert.equal(exited,true,errors);assert.match(output,/DONE/);
  }finally{if(timer)clearTimeout(timer);child.stdin.destroy();if(child.exitCode===null)child.kill();}
});
