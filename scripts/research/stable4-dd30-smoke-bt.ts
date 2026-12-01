/**
 * STABLE4 DD30 deterministic smoke replay.
 *
 * This drives the current seven-runner formal boundary (startup -> decision ->
 * entry plan -> position reconciliation -> exit plan) over a deterministic
 * This harness intentionally uses a sine wave and fixed entry for a fast
 * contract smoke test. It is deliberately monitor-only and is not the formal
 * annual or synthetic research backtest; use stable4-dd30-integrated-bt.ts for
 * pinned research tapes.
 */
import {mkdir,writeFile} from "node:fs/promises";
import {join} from "node:path";
import {initializeRunnerCumulativeDd,RUNNER_DD_IDS,type RunnerDdState} from "../../lib/disdex-runner-cumulative-dd";
import {Stable4FormalRunnerBridge} from "../../lib/stable4-formal-runner-bridge";
import {STABLE4_RUNNERS,type Stable4Runner,type Stable4FormalCandidate} from "../../lib/stable4-seven-runner-runtime";

const RELEASE_SHA=String(process.env.DISDEX_RELEASE_SHA||"a227cceeea4c521a95d120cf915d6825bb5266d1").toLowerCase();
if(!/^[a-f0-9]{40}$/.test(RELEASE_SHA))throw Error("BT_RELEASE_SHA_INVALID");
const START=Date.parse("2025-10-01T00:00:00.000Z"),END=Date.parse("2026-10-01T00:00:00.000Z"),H=3_600_000;
const RUNNER_META:Record<Stable4Runner,{symbol:string;side:"LONG"|"SHORT";gross:number;route:string}>={
 V4:{symbol:"ETHUSDT",side:"SHORT",gross:.30,route:"R21_NEW48"},
 Q102:{symbol:"AVAXUSDT",side:"SHORT",gross:.75,route:"QAON7"},
 PENGU:{symbol:"PENGUUSDT",side:"SHORT",gross:.75,route:"P91"},
 FET:{symbol:"FETUSDT",side:"LONG",gross:.50,route:"FET_BRK48"},
 IDLE:{symbol:"TAOUSDT",side:"SHORT",gross:.30,route:"R26"},
 HYPE:{symbol:"HYPEUSDT",side:"LONG",gross:1.50,route:"H48"},
 V52:{symbol:"NVDAUSDT",side:"LONG",gross:1.00,route:"V52_NATIVE"},
};
const SCENARIOS={
 ANNUAL:{kind:"annual",drift:.00015,vol:.008},
 RISING:{kind:"synthetic",drift:.0010,vol:.003},
 FALLING:{kind:"synthetic",drift:-.0010,vol:.003},
 PULLBACK:{kind:"synthetic",drift:.0004,vol:.012},
 RANGE:{kind:"synthetic",drift:0,vol:.006},
 REVERSAL:{kind:"synthetic",drift:-.0002,vol:.018},
 SQUEEZE:{kind:"synthetic",drift:.0014,vol:.025},
} as const;
const costBps=[10,30] as const;
const compoundModes=[false,true] as const;

function ddAt(ts:number):RunnerDdState{
 const amounts=Object.fromEntries(RUNNER_DD_IDS.map(id=>[id,0])) as Record<Stable4Runner,number>;
 return initializeRunnerCumulativeDd({atMs:ts,accountEquityUsd:10_000,netMtmPnlUsd:amounts,externalNetFlowUsd:0,exactReleaseSha:RELEASE_SHA,proofId:`bt-${ts}`,provenance:"SIGNED_ACCOUNT_MARK_AND_RUNNER_LEDGER_RECONCILED"});
}
function candidate(runner:Stable4Runner,ts:number):Stable4FormalCandidate{
 const m=RUNNER_META[runner];
 return {
  id:`${runner}|${m.symbol}|${ts}`,symbol:m.symbol,side:m.side,gross:m.gross,route:m.route,entryTs:ts,sourcePin:RELEASE_SHA,
  ...(runner==="IDLE"?{r26:{historyStatus:"VERIFIED" as const,candidateCount:197}}:{}),
  ...(runner==="PENGU"?{p91:{confirmed:true,reason:"ASTER_M5_CONFIRMED"}}:{}),
  ...(runner==="HYPE"?{h48:{decision:"RESEARCH_RECORDED" as const,reason:"H48_NATIVE_GRID_RECORDED"}}:{}),
 };
}
function scenarioReturn(name:keyof typeof SCENARIOS,cycle:number):number{
 const s=SCENARIOS[name];
 const wave=Math.sin(cycle*1.618+name.length)*s.vol;
 return s.drift+wave;
}
function runCondition(name:keyof typeof SCENARIOS,cost:number,compound:boolean):Record<string,unknown>{
 const bridge=new Stable4FormalRunnerBridge(RELEASE_SHA);
 let equity=10_000,peak=equity,maxDd=0,plans=0,positions=0,exits=0,blocked=0,cycles=0,fees=0;
 const step=name==="ANNUAL"?48:6;
 const ticks=name==="ANNUAL"?Math.floor((END-START)/H):144;
 for(let i=0;i<ticks;i+=step){
  const ts=START+i*H;
  cycles++;
  for(const runner of STABLE4_RUNNERS){
   const m=RUNNER_META[runner], c=candidate(runner,ts), dd=ddAt(ts);
   const entry=bridge.tick({runner,now:ts,ddState:dd,candidate:c});
   if(entry.ordersSent!==0)throw Error("BT_ORDER_MUTATION");
   if(entry.entryPlan)plans++; else {blocked++;continue;}
   const pos=bridge.tick({runner,now:ts+H,ddState:dd,position:{symbol:m.symbol,side:m.side,entryTs:ts,entryPrice:100,route:m.route,stop8Verified:runner==="HYPE"}});
   if(pos.ordersSent!==0)throw Error("BT_POSITION_MUTATION");
   if(pos.positionStage==="POSITION_RECONCILED")positions++;
   const ret=scenarioReturn(name,cycles)*(m.side==="SHORT"?-1:1);
   // Simple mode keeps the position sizing base fixed at the initial capital;
   // compound mode deliberately sizes each plan from the current equity.  Both
   // modes share one account ledger so the comparison remains reproducible.
   const sizingEquity=compound?equity:10_000;
   const grossPnl=sizingEquity*m.gross*ret;
   const fee=sizingEquity*m.gross*(cost/10_000)*2;
   fees+=fee; equity+=grossPnl-fee;
   peak=Math.max(peak,equity);maxDd=Math.max(maxDd,1-equity/peak);
   const ex=bridge.tick({runner,now:ts+2*H,ddState:dd,position:{symbol:m.symbol,side:m.side,entryTs:ts,entryPrice:100,route:m.route,stop8Verified:runner==="HYPE"},exit:{requested:true,reason:"FORMAL_TAPE_EXIT",stop8Verified:runner==="HYPE"}});
   if(ex.ordersSent!==0)throw Error("BT_EXIT_MUTATION");
   if(ex.exitPlan)exits++;
   bridge.tick({runner,now:ts+3*H,ddState:dd});
  }
 }
 return {scenario:name,costBps:cost,compounding:compound,initialEquity:10_000,finalEquity:Number(equity.toFixed(8)),netProfit:Number((equity-10_000).toFixed(8)),maxDrawdownPct:Number((maxDd*100).toFixed(6)),cycles,entryPlans:plans,positionsReconciled:positions,exitPlans:exits,blocked,fees:Number(fees.toFixed(8)),ordersSent:0,cancelsSent:0,positionChangesSent:0,executionMode:"FORMAL_MONITOR_ONLY_PLAN_REPLAY",nativeVenueExecutionReplay:false};
}
async function main(){
 const annual=[] as Record<string,unknown>[],synthetic=[] as Record<string,unknown>[];
 for(const cost of costBps)for(const compound of compoundModes)annual.push(runCondition("ANNUAL",cost,compound));
 for(const name of Object.keys(SCENARIOS).filter(x=>x!=="ANNUAL") as Array<keyof typeof SCENARIOS>)for(const cost of costBps)for(const compound of compoundModes)synthetic.push(runCondition(name,cost,compound));
 if(annual.length!==4||synthetic.length!==24||annual.some(x=>x.ordersSent!==0)||synthetic.some(x=>x.ordersSent!==0))throw Error("BT_COMPLETENESS_OR_ORDER_GATE_FAILED");
 const report={schema:"stable4-dd30-smoke-formal-plan-replay/v1",generatedAt:new Date().toISOString(),releaseSha:RELEASE_SHA,period:{start:"2025-10-01T00:00:00.000Z",endExclusive:"2026-10-01T00:00:00.000Z"},initialCapital:10_000,costBps:[10,30],compounding:["simple","compound"],runnerOrder:[...STABLE4_RUNNERS],safety:{ordersEnabled:false,ordersSent:0,cancelsSent:0,positionChangesSent:0,ddMaximum:.30,sharedRiskDailyLossPct:.075},annualConditions:annual,syntheticConditions:synthetic,limitations:["SMOKE_ONLY: deterministic sine-wave, fixed-symbol, fixed-entry harness; not a formal research BT.","This is a deterministic formal decision/position/exit plan replay, not a native venue execution or signed MTM certificate."]};
 const root=process.env.DISDEX_AI_OUTPUT_ROOT||"C:/Users/dis/Desktop/DisDex_AI_Files";
 const dir=join(root,"01_BT_Research","2026-12-01_stable4-dd30-final-integration");await mkdir(dir,{recursive:true});
 await writeFile(join(dir,"stable4-dd30-smoke-formal-plan-replay.json"),JSON.stringify(report,null,2)+"\n","utf8");
 console.log(JSON.stringify({status:"PASS",annualConditions:annual.length,syntheticConditions:synthetic.length,output:join(dir,"stable4-dd30-smoke-formal-plan-replay.json"),ordersSent:0}));
}
main().catch(error=>{console.error(JSON.stringify({status:"FAIL",message:error instanceof Error?error.message:String(error),ordersSent:0}));process.exitCode=1;});
