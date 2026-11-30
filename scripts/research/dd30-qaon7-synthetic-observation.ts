/** Sequential synthetic QAON7 observations; no execution authority. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync} from "node:fs";
import {gunzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {Qaon7Observer,qaon7ClosedM5Exit,qaon7DeadlineOpen,QAON7_POLICY,QAON7_H as H,QAON7_M5 as M,type QaonBar,type QaonPosition,type QaonExit} from "../../lib/disdex-q102-qaon7-observation";
const [path,out]=process.argv.slice(2);assert(path&&out);
const raw=readFileSync(path),x=JSON.parse(gunzipSync(raw).toString());
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
const pack=(r:number[]):QaonBar=>({ts:r[0],open:r[1],high:r[2],low:r[3],close:r[4],volume:r[5]});
const a=new Map<number,QaonBar>(x.avax.map((r:number[])=>[r[0],pack(r)])),b=new Map<number,QaonBar>(x.btc.map((r:number[])=>[r[0],pack(r)])),m=new Map<number,QaonBar>(x.m5.map((r:number[])=>[r[0],pack(r)]));
const obs=new Qaon7Observer(x.dataStart);
let rawSignals=0,features=0,ready=0,firstReady:number|null=null,free=-1;
const rows:any[]=[],signals:any[]=[];
let p:QaonPosition|null=null,settleTs:number|null=null,settlePrice:number|null=null,settleReason:string|null=null;
function finish(e:QaonExit){
 assert(p);rows.push({...p,exitTs:e.exitTs,exitPrice:e.exitPrice,exitReason:e.reason,status:"MODELED_EXIT_NOT_FILL"});p=null;
}
// Process each M5 clock in order. H1 observations only at closed-hour boundary;
// entry and spacing never depend on a future exit.
for(let t=x.dataStart;t<=x.end;t+=M){
 if(p){
  const prior=m.get(t-M);
  if(t>p.entryTs&&t<=p.entryTs+24*H){
   assert(prior,"missing synthetic M5: cannot infer exit");
   const e=qaon7ClosedM5Exit(p,prior,t-M,t);if(e)finish(e);
  }
  if(p&&t===p.entryTs+24*H&&t<x.end){const d=m.get(t);assert(d);finish(qaon7DeadlineOpen(p,{ts:t,open:d.open},t));}
 }
 if(t%H===0){
  const now=a.get(t),av=a.get(t-H),bt=b.get(t-H);
  const r=obs.observe({now:t,avaxClosed:av,btcClosed:bt?{ts:bt.ts,close:bt.close}:undefined,avaxOpen:now?{ts:t,open:now.open}:undefined});
  if(t<x.start||t>=x.end)continue;
  if(r.feature)features++;
  if(r.prediction){ready++;firstReady??=t;}
  if(!r.prediction?.side)continue;
  rawSignals++;
  const z={entryTs:t,side:r.prediction.side,pred:r.prediction.pred,agree:r.prediction.agree,trainingCount:r.prediction.trainingCount};
  if(p||t<free){signals.push({...z,status:"SPACING_OR_POSITION"});continue;}
  const entry=m.get(t);assert(entry&&entry.open>0);p={entryTs:t,entryPrice:entry.open,side:z.side};free=t+24*H;
  signals.push({...z,status:"MODEL_ENTRY"});
 }
}
if(p)rows.push({...p,exitTs:null,exitPrice:null,exitReason:"PERIOD_END_OPEN",status:"PERIOD_END_OPEN"});
const result={schema:"qaon7-synthetic-observation/v1",regime:x.regime,orderAuthority:false,policy:QAON7_POLICY,sourceModuleSha256:sha(readFileSync("lib/disdex-q102-qaon7-observation.ts")),inputSha256:sha(raw),inputPins:x.inputPins,manifestSha256:x.manifestSha256,period:[x.start,x.end],dataStart:x.dataStart,features,ready,firstReady,rawSignals,selected:rows.length,closed:rows.filter(z=>z.exitTs!==null).length,terminalOpen:rows.filter(z=>z.exitTs===null).length,rows,signals};
writeFileSync(out,JSON.stringify(result,null,2)+"\n");console.log(x.regime,rawSignals,rows.length,result.closed,result.terminalOpen,firstReady);
