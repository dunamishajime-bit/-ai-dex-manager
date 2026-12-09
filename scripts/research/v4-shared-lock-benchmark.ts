/** Offline only. All venue and peer I/O is stubbed; file lease and journal are real. */
import assert from "node:assert/strict";
import {execFileSync} from "node:child_process";
import {existsSync,mkdtempSync,rmSync,writeFileSync} from "node:fs";
import {createRequire} from "node:module";
import {tmpdir} from "node:os";
import {join,resolve} from "node:path";
import {performance} from "node:perf_hooks";
import {setTimeout as delay} from "node:timers/promises";
import {ModuleKind,ScriptTarget,transpileModule} from "typescript";
import {FileAccountOrderLock} from "../../lib/disdex-account-order-lock";
import {V4ExecutionStore,type V4ExecutionDocument} from "../../lib/v12-v4-execution-store";
import {createProductionState,type Event} from "../../lib/v12-v4-production-lifecycle";
import {V4RunnerEngine,type V4RunnerDependencies} from "../../lib/v12-v4-runner-engine";

const baseline="5cfbf0fbc28879b6d53b8c3b51e5d8b8276bda0f";
const sizes=[5000,10000,15000];
const repetitions=Number(process.argv[2]??5);
assert.ok(Number.isSafeInteger(repetitions)&&repetitions>=3&&repetitions<=25);
const root=resolve(__dirname,"../..");
const initial={equityUsd:1000,foreign:[],holdProtected:false};
const at=1_799_999_999_000;
const families=["V12","PENGU","Q102","V52","FET","HYPE_LONG","IDLE","RESIDUAL"] as const;
const mockApiQueueMs=24;

function exactBaselineModule<T>(path:string):T {
 const source=execFileSync("git",["show",baseline+":"+path],{cwd:root,encoding:"utf8"});
 const {outputText}=transpileModule(source,{compilerOptions:{module:ModuleKind.CommonJS,target:ScriptTarget.ES2022}});
 const output={exports:{} as T};
 new Function("require","module","exports",outputText)(createRequire(join(root,path)),output,output.exports);
 return output.exports;
}
const oldStore=exactBaselineModule<{V4ExecutionStore:typeof V4ExecutionStore}>("lib/v12-v4-execution-store.ts").V4ExecutionStore;
const oldEngine=exactBaselineModule<{V4RunnerEngine:typeof V4RunnerEngine}>("lib/v12-v4-runner-engine.ts").V4RunnerEngine;
const modes=[
 {name:"original",Store:oldStore,Engine:oldEngine},
 {name:"journal_only",Store:V4ExecutionStore,Engine:oldEngine},
 {name:"journal_and_no_entry_lock",Store:V4ExecutionStore,Engine:V4RunnerEngine},
] as const;
const metrics=(data:number[])=>{
 const sorted=[...data].sort((a,b)=>a-b),pick=(p:number)=>Number(sorted[Math.ceil(p*sorted.length)-1].toFixed(3));
 return {median:sorted.length%2?pick(.5):Number(((sorted[sorted.length/2-1]+sorted[sorted.length/2])/2).toFixed(3)),
  p95:pick(.95),max:pick(1)};
};

async function benchmark(size:number,mode:typeof modes[number]){
 const directory=mkdtempSync(join(tmpdir(),"v4-lock-measure-"));
 try{
  const state= createProductionState(initial);
  state.journal=Array.from({length:size},(_,i):Event=>({
   type:"ACCOUNT_MARK",eventId:"seed:"+i,ts:at-size*1000+i*1000,
   equityUsd:initial.equityUsd,prices:{},foreign:[],
  }));
  const path=join(directory,"execution.json"),pending=join(directory,"pending.json");
  const seed:V4ExecutionDocument={schema:2,releaseSha:baseline,revision:size,state,intents:{},protections:{}};
  const seedRaw=JSON.stringify(seed)+"\n";
  writeFileSync(path,seedRaw);
  writeFileSync(pending,JSON.stringify({
   schema:"disdex-pending-exposure/v1",accountScope:"ASTER_FUTURES",updatedAt:at-1000,entries:[],
  }));
  const store=new mode.Store(path,baseline);
  let t=performance.now();
  assert.deepEqual(store.read(),seed);
  const coldReplayMs=performance.now()-t;
  const leasePath=join(directory,"account.lock");
  const v4=new FileAccountOrderLock(leasePath,120000,pending);
  const peer=new FileAccountOrderLock(leasePath,120000,pending);
  const take=v4.acquire.bind(v4);
  let since=0,acquisitions=0,held=0,historyUnderLock=0,depth=0,queueWait=0,queueUnderLock=0;
  let peerWait:Promise<number>|undefined;
  function startPeer(){
   if(peerWait)return;
   const arrived=performance.now();
   peerWait=(async()=>{
    // Arrives when the V4 lease is acquired, or when a lock-free proof starts.
    await delay(0);
    for(;;){
     // Atomically replacing the lease on Windows can fail if a synthetic
     // peer opens it concurrently. Observe presence until real acquisition.
     if(existsSync(leasePath)){await delay(2);continue;}
     const lease=await peer.acquire("BENCHMARK_PEER_ONLY");
     if(lease){
      const waited=performance.now()-arrived;
      await lease.release();
      return waited;
     }
     await delay(2);
    }
   })();
  }
  v4.acquire=async(...args)=>{
   const lease=await take(...args);
   if(!lease)return lease;
   acquisitions++;
   since=performance.now();
   startPeer();
   const release=lease.release.bind(lease);
   lease.release=async()=>{
    await release();
    held+=performance.now()-since;
    since=0;
   };
   return lease;
  };
  const wrap=<T extends unknown[],R>(fn:(...args:T)=>R)=>(...args:T)=>{
   const start=performance.now();
   const outer=depth++===0;
   try{return fn(...args);}
   finally{
    depth--;
    if(outer&&since)historyUnderLock+=performance.now()-start;
   }
  };
  store.read=wrap(store.read.bind(store));
  if(typeof store.readVersioned==="function")store.readVersioned=wrap(store.readVersioned.bind(store));
  store.commit=wrap(store.commit.bind(store));
  const signed=async<T>(value:T,measure=false)=>{
   if(measure)startPeer();
   const start=performance.now(),under=since!==0;
   await delay(mockApiQueueMs);
   if(measure){
    queueWait+=performance.now()-start;
    if(under)queueUnderLock+=performance.now()-start;
   }
   return value;
  };
  const forbidden=async()=>{throw Error("BENCHMARK_VENUE_MUTATION_FORBIDDEN");};
  let now=at;
  const deps:V4RunnerDependencies={
   store,accountLock:v4,adapter:{} as V4RunnerDependencies["adapter"],pendingRegistryPath:pending,
   client:{getBalances:()=>signed([{asset:"USDT",balance:"1000",availableBalance:"1000"}],true),
    getPositions:()=>signed([]),getOpenOrders:()=>signed([]),getUserTrades:async()=>[],getIncomeHistory:async()=>[],getOrder:forbidden},
   fetchDecision:async()=>({schema:"v12-v4-live-decision/v1",policyId:"V2_M150_D05_CORE_NATIVE",
    decisionTs:now-1000,capturedAtMs:now,sourceFingerprint:"1".repeat(64),candidateCount:0,filteredCount:0,
    sourceCount:0,nativeCoreEvents:[],entryAtrByCandidate:{},errors:[],candidates:[],filtered:[],
    orderEnabled:false,realOrderEnabledV4:0,tradingMutation:0}),
   fetchPeers:async()=>families.map(kind=>({kind,programSha:baseline,raw:{updatedAt:now,
    ...(kind==="V12"?{schema:"v12-x1-all-runner-state/v2",strategyId:"V12_X1.00_ALL",mode:"LIVE",activePositions:[]}:
    kind==="V52"?{positions:{}}:kind==="IDLE"||kind==="HYPE_LONG"?{positions:[]}:
    kind==="PENGU"?{version:2,strategyId:"PENGU_DUAL_LS_V2_FINAL",mode:"LIVE",position:null}:{position:null}),
   }})),
   fetchExitFeed:async()=>({closed:[]}),assertAuthority:forbidden,assertEntrySafety:forbidden,assertSourceParity:forbidden,
   requiredResidentStop:forbidden,quantityNormalizer:{} as V4RunnerDependencies["quantityNormalizer"],
   referencePrice:forbidden,minimumVenueOrderNotional:forbidden,now:()=>now,
  };
  const runner=new mode.Engine(deps),read:number[]=[],lease:number[]=[],peerBlocked:number[]=[],replay:number[]=[];
  const queue:number[]=[],lockedQueue:number[]=[],counts:number[]=[];
  for(let i=0;i<repetitions;i++){
   now+=1000;
   t=performance.now();
   const before=store.read();
   read.push(performance.now()-t);
   acquisitions=0;held=0;historyUnderLock=0;queueWait=0;queueUnderLock=0;peerWait=undefined;
   const prepared=await runner.prepareFlatMarketDecision();
   assert.equal(prepared?.kind,"READY");
   const result=await runner.tick(prepared);
   assert.equal(result.reason,"NO_NATIVE_ENTRY_CANDIDATES");
   assert.equal(result.orderEnabled,false);
   lease.push(held);queue.push(queueWait);lockedQueue.push(queueUnderLock);counts.push(acquisitions);
   replay.push(historyUnderLock);
   assert.ok(peerWait);
   peerBlocked.push(await peerWait);
   const after=store.read();
   const {journal,...economics}=after.state;
   const {journal:priorJournal,...priorEconomics}=before.state;
   assert.deepEqual(economics,priorEconomics);
   assert.deepEqual(journal.slice(0,priorJournal.length),priorJournal);
   assert.equal(journal.length-priorJournal.length,mode.name==="journal_and_no_entry_lock"?0:1);
  }
  assert.ok(counts.every(x=>x===(mode.name==="journal_and_no_entry_lock"?0:1)));
  return {journalEventsAtStart:size,mode:mode.name,n:repetitions,coldFullValidationMs:Number(coldReplayMs.toFixed(3)),
   warmReadAndValidationMs:metrics(read),storeReadAndCommitUnderLeaseMs:metrics(replay),mockSignedQueueMs:metrics(queue),
   mockSignedQueueUnderLeaseMs:metrics(lockedQueue),sharedLeaseMs:metrics(lease),syntheticPeerWaitMs:metrics(peerBlocked),
   leaseAcquisitions:counts};
 }finally{rmSync(directory,{recursive:true,force:true});}
}

async function main(){
 console.log(JSON.stringify({baseline,node:process.version,platform:process.platform,repetitions,mockApiQueueMs}));
 for(const size of sizes)for(const mode of modes)console.log(JSON.stringify(await benchmark(size,mode)));
}
void main().catch(error=>{console.error(error);process.exitCode=1;});
