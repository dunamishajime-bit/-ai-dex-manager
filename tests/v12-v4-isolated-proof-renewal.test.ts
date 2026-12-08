import {strict as assert} from "node:assert";
import {PassThrough} from "node:stream";
import {test} from "node:test";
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
