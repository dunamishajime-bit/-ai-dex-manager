/** Cross-language synthetic accounting fixture only.
 * Selected existing research exit models, not source-generated entries.
 * No venue or runtime I/O, no signed proof.
 */
import assert from "node:assert/strict";
import {evaluateR21ResearchExit} from "../lib/stable4-seven-runner-dryrun-gate";
import {replayFetBrk48ModeledM5} from "../lib/stable4-fet-offline-m5-exit";
import {replayHypeModeledM5Exit} from "../lib/stable4-hype-offline-m5-exit";
const t=Date.UTC(2026,4,1),m=300000;
const r=evaluateR21ResearchExit({route:"R21_NEW48",entryTs:t,entryPrice:100,asof:t+m,bars:[{ts:t,open:100,high:109,low:91,close:108}]});
const fbars=[{ts:t,open:100,high:108,low:99,close:106},{ts:t+m,open:106,high:106,low:102,close:103}];
const f=replayFetBrk48ModeledM5({entryTs:t,entryPrice:100,barAt:q=>fbars.find(z=>z.ts===q)});
const h=replayHypeModeledM5Exit({entryTs:t,entryPrice:100,stopPrice:95,takeProfitPrice:110,maxHoldHours:1,barAt:q=>q===t?{ts:t,open:100,high:111,low:90,close:99}:undefined});
assert.equal(r.kind,"STOP8");assert.equal(r.ts,t+m);assert.equal(r.price,108);
assert.equal(f.reason,"FET_PROTECTED_STOP");assert.equal(f.ts,t+2*m);assert.equal(f.price,103);
assert.equal(h.reason,"PINNED_HYPE_HARD_STOP");assert.equal(h.price,95);assert.equal(h.stopAndTargetBothTouched,true);
assert.equal(r.orderAuthority,false);assert.equal(f.orderAuthority,false);assert.equal(h.orderAuthority,false);
const frame=(atMs:number,opens:unknown[],exits:unknown[],marks:Record<string,string>,funding:Record<string,string>)=>({atMs,kind:"SYNTHETIC_MODELED_FRAME",opens,exits,marks,funding});
const o=(id:string,runner:string,symbol:string,side:string,gross:string)=>({id,runner,symbol,side,gross,price:"100"});
const e=(id:string,runner:string,symbol:string,price:number)=>({id,runner,symbol,price:String(price),funding:"0"});
const frames=[
 frame(t,[o("r","V4","ETHUSDT","SHORT",".3"),o("f","FET","FETUSDT","LONG",".7"),o("h","HYPE","HYPEUSDT","LONG",".5")],[],{r:"100",f:"100",h:"100"},{r:"0",f:"0",h:"0"}),
 frame(t+m,[],[e("r","V4","ETHUSDT",r.price!),e("h","HYPE","HYPEUSDT",h.price)],{f:"106"},{f:"0"}),
 frame(t+2*m,[],[e("f","FET","FETUSDT",f.price)],{},{}),
];
console.log(JSON.stringify({scope:"THREE_RESEARCH_EXIT_MODELS_SYNTHETIC_ACCOUNTING_FIXTURE",frames,exitModels:{r,f,h},fullNativeBt:false,orderAuthority:false}));
