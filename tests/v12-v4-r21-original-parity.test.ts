import test from 'node:test';import assert from 'node:assert/strict';
import {r21New48Score,type R21Series} from '../lib/stable4-r21-market-observation';
import {readFileSync} from 'node:fs';import {createHash} from 'node:crypto';import ts from 'typescript';
const original=readFileSync(new URL('./fixtures/r21-2f18e00-original.source.txt',import.meta.url),'utf8').replace(/\r\n/g,'\n').trimEnd()+'\n';
const js=ts.transpileModule(original,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const legacyModule={exports:{} as any};
new Function('module','exports',js)(legacyModule,legacyModule.exports);
const legacy=legacyModule.exports;
const H=3600000,M=300000,t=Math.floor(1800000000000/(3*H))*3*H;
function series():R21Series{
 const startH=t-192*H,startM=t-51*H;
 const price=(time:number)=>200-(time-startH)/H*.1;
 const bars=(start:number,width:number,count:number)=>Array.from({length:count},(_,i)=>{
  const at=start+i*width,o=price(at),c=price(at+width),volume=width===H&&at>=t-3*H?150:100;
  return [o,o+.06,c-.06,c,volume,volume*.6];
 });
 return {startH,startM,h:bars(startH,H,192),bin:bars(startH,H,192),m:bars(startM,M,612)};
}
test('NEW48 uses the adopted prior21 denominator at the exact 1.5 threshold',()=>{
 const s=series(),expected=legacy.new48Score(s,t);
 assert.ok(expected!==undefined,'the archived adopted kernel must fire');
 assert.equal(r21New48Score(s,t),expected);
});
test('all24 flow bars require valid taker volume just as the adopted original',()=>{
 const s=series();for(const rows of [s.h,s.bin])for(let i=189;i<192;i++){rows[i]![4]*=3;rows[i]![5]*=3;}s.h[192-10]![5]=NaN;
 assert.equal(legacy.new48Score(s,t),undefined);
 assert.equal(r21New48Score(s,t),undefined);
});
test('original source fixture remains pinned and representative native scores match',()=>{
 assert.equal(createHash('sha256').update(original).digest('hex'),'53934c7fb07b90408ea1b8d8104518dd0ca25243c77ddb17b7d4e95363edb02d');
 for(const multiplier of [.1,.5,1,1.5,2,4,10]){
  const s=series();for(const rows of [s.h,s.bin])for(let i=189;i<192;i++){rows[i]![4]*=multiplier;rows[i]![5]*=multiplier;}
  assert.equal(r21New48Score(s,t),legacy.new48Score(s,t));
 }
});
