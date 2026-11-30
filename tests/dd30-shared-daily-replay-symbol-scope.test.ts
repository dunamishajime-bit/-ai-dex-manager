import {test} from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {gunzipSync} from "node:zlib";
import {SHARED_CRYPTO_SYMBOLS} from "../lib/disdex-shared-crypto-risk-writer";
const root="docs/research/stable4-dd30-integration/p91-source-gross";
test("offline replay symbols all belong to native SharedRisk scope",()=>{
 const files=[root+"/annual/candidate-tape.json.gz",...["BULL","BEAR","BULL_PULLBACK","RANGE","REVERSAL","SQUEEZE"].map(r=>root+"/synthetic/"+r+"/candidate-tape.json.gz")];
 const symbols=new Set<string>();
 for(const f of files){
  const x=JSON.parse(gunzipSync(readFileSync(f)).toString());
  for(const c of x.candidates){assert.notEqual(c.runner,"V52");symbols.add(c.symbol);}
 }
 const absent=[...symbols].filter(s=>!SHARED_CRYPTO_SYMBOLS.has(s));
 console.log(JSON.stringify({symbols:symbols.size,absent}));
 assert.deepEqual(absent,[]);
});
