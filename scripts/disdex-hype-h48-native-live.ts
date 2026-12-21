import "dotenv/config";
import {execFile} from "node:child_process";
import {createHash} from "node:crypto";
import {readdir,realpath} from "node:fs/promises";
import {promisify} from "node:util";
import {AsterV3Client} from "../lib/aster-v3-client";
import {AsterDirectTradeExecutor} from "../lib/direct-trade-executor";
import {FileAccountOrderLock,type AccountLockHandle} from "../lib/disdex-account-order-lock";
import {h48FuturesUsdtReadOnlyExecutor,readAuthenticatedH48Inventory} from "../lib/hype-h48-authenticated-readback";
import {inspectH48LiveAllRunnerGrossAndRisk} from "../lib/hype-h48-allrunner-risk-precheck";
import {FileH48ExecutionJournalStore} from "../lib/hype-h48-journal-store";
import {H48LiveSizingEvidence,h48FuturesUsdtEquity,readH48LiveRiskObservation} from "../lib/hype-h48-live-sizing-evidence";
import {H48NativeOrderExecutor} from "../lib/hype-h48-native-order-executor";
import {H48NativeStop8Coordinator} from "../lib/hype-h48-native-stop8-coordinator";
import {checkpointH48ResearchGrid} from "../lib/hype-h48-execution-journal";
import {assessH48ProtectedRestart} from "../lib/hype-h48-protected-restart";
import {needsH48CurrentOpen,observeH48ShadowMarket,readH48NativeMarket,replayMissedH48ResearchGrids} from "../lib/hype-h48-shadow-market";
import {FileH48Stop8Store} from "../lib/hype-h48-stop8-journal-store";
import {H48Stop8NativeHandoff} from "../lib/hype-h48-stop8-native-handoff";
import {H48Stop8NativeRetirementHandoff} from "../lib/hype-h48-stop8-native-retirement-handoff";
import {FileH48Stop8RetirementStore} from "../lib/hype-h48-stop8-retirement-store";
import {checkH48Stop8RootAuthorizationEvidence,checkH48Stop8ScopedCertificateEvidence,
  FileH48Stop8RootAuthority} from "../lib/hype-h48-stop8-root-authority";
import {createInterruptibleDelay} from "../lib/interruptible-delay";
import {readCurrentStable4DdAdmission} from "../lib/stable4-live-preorder-dd";
import {writeRunnerTickHeartbeat} from "../lib/disdex-runner-tick-heartbeat";

const ASTER_PRODUCTION="https://fapi.asterdex.com";
const SHARED_LOCK="/var/lib/disdex/shared/account-order.lock";
const fail=(reason:string):never=>{throw Error("H48_NATIVE_LIVE_"+reason)};
async function readIfPresent<T>(read:()=>Promise<T>):Promise<T|null>{
  try{return await read();}
  catch(error){
    if((error as NodeJS.ErrnoException).code==="ENOENT")return null;
    throw error;
  }
}

function bindNativeCycle(identity:{sourceSha:string;planSha256:string},client:AsterV3Client,
  store:FileH48ExecutionJournalStore,lease:AccountLockHandle){
  const {sourceSha,planSha256}=identity;
  const readOnly=h48FuturesUsdtReadOnlyExecutor(client);
  const readVenue=()=>readAuthenticatedH48Inventory({executor:readOnly,lease});
  const executor=new AsterDirectTradeExecutor(client,{quoteAsset:"USDT"});
  const root=new FileH48Stop8RootAuthority(sourceSha,planSha256);
  const sizing=new H48LiveSizingEvidence({...identity,lease,normalizer:executor});
  const positionJournalName=async()=>{
    const positionId=(await store.load()).position?.contract.positionId;
    return positionId===undefined?null:
      createHash("sha256").update(encodeURIComponent(positionId)).digest("hex").slice(0,40)+".json";
  };
  const readStop=async()=>{
    const filename=await positionJournalName();
    if(!filename)return null;
    const stopStore=new FileH48Stop8Store("/var/lib/disdex/hype-h48/stop8/"+sourceSha+"/"+filename,sourceSha,planSha256);
    return readIfPresent(()=>stopStore.load());
  };
  const order=new H48NativeOrderExecutor({
    sourceSha,store,lease,executor,rootGrant:root,signedVenue:{read:readVenue},
    residentStop8:new H48Stop8NativeHandoff({client,readSignedVenue:readVenue,stop8RootAuthority:root}),
    stop8ExitRetirement:new H48Stop8NativeRetirementHandoff({client,readSignedVenue:readVenue,root}),
    assertGlobalOrderRelease:async()=>{
      const permit=await checkH48Stop8RootAuthorizationEvidence(sourceSha,planSha256);
      if(!permit.killSwitchSha256)fail("EXACT_SCOPED_HOLD_PERMIT_REQUIRED");
    },
    assertFreshSharedRiskAndStops:async()=>{
      const state=await store.load();
      const pending=state.pending;
      if(state.mode!=="ENTRY_PENDING"||pending?.stage!=="PREPARED")return fail("ENTRY_INTENT_NOT_PREPARED");
      await readCurrentStable4DdAdmission({runner:"HYPE",runtimeSha:sourceSha});
      const venue=await readVenue();
      const quote=await executor.getMarketQuote("HYPEUSDT");
      const risk=await readH48LiveRiskObservation(venue,pending.quantity*Math.max(quote.askPrice,pending.referencePrice));
      if(venue.positions.some(p=>p.symbol==="HYPEUSDT"&&p.quantity!==0))return fail("ENTRY_VENUE_NOT_FLAT");
      const result=await inspectH48LiveAllRunnerGrossAndRisk(risk,identity);
      if(result.status!=="SOURCE_EVIDENCE_READY_NOT_AUTHORIZED")fail("ENTRY_RISK_"+result.blockers.join(","));
    },
    assertProtectedReduceOnlyExitAllowed:async()=>{
      const state=await store.load();
      if(state.mode!=="EXIT_PENDING"||state.pending?.stage!=="PREPARED"||!state.position)
        return fail("EXIT_INTENT_NOT_PREPARED");
      const [venue,stop8]=await Promise.all([readVenue(),readStop()]);
      const protection=assessH48ProtectedRestart({
        journal:{...state,mode:"OPEN",pending:null},stop8,venue,
        runtimeSha:sourceSha,planSha256,now:Date.now(),
      });
      if(protection.decision!=="OPEN_STOP8_VERIFIED_READ_ONLY")fail("EXIT_STOP8_OWNERSHIP_UNVERIFIED");
    },
  });
  return new H48NativeStop8Coordinator({
    ...identity,lease,store,root,order,signedVenue:readVenue,stop8:readStop,
    reconcileResidentStopFill:async(state,stop)=>{
      const order=await client.getOrder("HYPEUSDT",stop.stopClientOrderId);
      const venue=await readVenue();
      await store.saveAfterResidentStop(state,{planSha256,stop,order,venue,now:Date.now()},lease);
    },
    stopRetirement:async()=>{
      const filename=await positionJournalName();
      if(!filename)return null;
      const retirementStore=new FileH48Stop8RetirementStore(
        "/var/lib/disdex/hype-h48/stop8-retirement/"+sourceSha+"/"+filename,sourceSha,planSha256);
      return readIfPresent(()=>retirementStore.load());
    },
    readEntryEvidence:input=>sizing.readEntryEvidence(input),sizingVerifier:sizing,
  });
}

async function main(){
  const args=process.argv.slice(2);
  const initialize=args.length===1&&args[0]==="--initialize-journal";
  if(args.length&&!initialize)fail("INVALID_ARGUMENTS");
  const sourceSha=process.env.DISDEX_H48_RUNTIME_SHA??"";
  const planSha256=process.env.DISDEX_H48_PLAN_SHA256??"";
  const release="/home/deploy/disdex-trading/releases/"+sourceSha;
  const serviceUnit=`disdex-hype-long@${sourceSha}.service`;
  if(process.platform!=="linux"||!/^[a-f0-9]{40}$/.test(sourceSha)||!/^[a-f0-9]{64}$/.test(planSha256)||
     process.env.DISDEX_H48_MODE!=="LIVE"||process.env.DISDEX_STABLE4_DD_PREORDER_REQUIRED!=="true"||
     process.env.DISDEX_STABLE4_DD_RUNNER!=="HYPE"||process.env.DISDEX_RELEASE_SHA!==sourceSha||
     process.env.DISDEX_H48_SERVICE_UNIT!==serviceUnit||
     (process.env.DISDEX_ACCOUNT_LOCK_PATH||SHARED_LOCK)!==SHARED_LOCK||
     await realpath(process.cwd())!==release||await realpath(process.argv[1])!==release+"/scripts/disdex-hype-h48-native-live.ts")
    fail("IMMUTABLE_SYSTEMD_CONTRACT_REQUIRED");
  const client=new AsterV3Client({
    baseUrl:ASTER_PRODUCTION,userAddress:process.env.ASTER_USER_ADDRESS,
    privateKey:process.env.ASTER_API_PRIVATE_KEY as `0x${string}`|undefined,
    userAgent:"DisDex-H48-NATIVE/"+sourceSha.slice(0,12),
    ...(initialize?{fetchImpl:async(url,init)=>{
      if((init?.method??"GET").toUpperCase()!=="GET")fail("JOURNAL_BOOTSTRAP_GET_ONLY");
      return fetch(url,init);
    }}:{}),
  });
  if(!client.hasTradingCredentials())fail("FUTURES_CREDENTIALS_REQUIRED");
  const store=new FileH48ExecutionJournalStore("/var/lib/disdex/hype-h48/live/"+sourceSha+"/journal.json",sourceSha);
  const orderLock=new FileAccountOrderLock(SHARED_LOCK,120_000);
  if(initialize){
    const proof=await checkH48Stop8ScopedCertificateEvidence(sourceSha,planSha256);
    const unitStatus=await promisify(execFile)("/usr/bin/systemctl",
      ["show",serviceUnit,"-p","MainPID","--value"],{timeout:5000});
    if(unitStatus.stdout.trim()!=="0")fail("JOURNAL_BOOTSTRAP_RUNTIME_ALREADY_ACTIVE");
    const lease=await orderLock.acquire("HYPE_H48_JOURNAL_INIT:"+sourceSha,"ASTER_FUTURES");
    if(!lease)return fail("JOURNAL_BOOTSTRAP_SINGLE_WRITER_LOCK_BUSY");
    try{
      for(const root of ["stop8","stop8-retirement"]){
        const entries=await readIfPresent(()=>readdir("/var/lib/disdex/hype-h48/"+root+"/"+sourceSha));
        if(entries?.length)fail("JOURNAL_BOOTSTRAP_EXISTING_PROTECTION_HISTORY");
      }
      const venue=await readAuthenticatedH48Inventory({executor:h48FuturesUsdtReadOnlyExecutor(client),lease});
      h48FuturesUsdtEquity(venue);
      await store.initialize({lease,venue,now:Date.now()});
      console.log(JSON.stringify({event:"h48-native-live-journal-initialized",sourceSha,planSha256,
        certificateSha256:proof.certificateSha256,ordersEnabled:false,ordersSent:0,cancelsSent:0,positionChangesSent:0}));
      return;
    }finally{await lease.release();}
  }
  const initial=await store.load();
  if(initial.mode==="FLAT"){
    if(process.env.DISDEX_H48_SCOPED_PREACTIVATION==="true"){
      // The Root transaction may collect actual decision cycles before the
      // permit is committed. Every entry still requires the separate permit
      // in H48LiveSizingEvidence and the native order executor.
      await checkH48Stop8ScopedCertificateEvidence(sourceSha,planSha256);
    }else{
      const authorization=await checkH48Stop8RootAuthorizationEvidence(sourceSha,planSha256);
      if(!authorization.killSwitchSha256)fail("EXACT_SCOPED_HOLD_PERMIT_REQUIRED");
    }
  }
  const delay=createInterruptibleDelay();
  let stopping=false;
  const stop=()=>{stopping=true;delay.interrupt()};
  process.on("SIGINT",stop);
  process.on("SIGTERM",stop);
  while(!stopping){
    try{
      const beforeMarket=await store.load();
      const marketAt=Date.now();
      const includeCurrentOpen=needsH48CurrentOpen(marketAt,beforeMarket.mode);
      let {hype,btc}=await readH48NativeMarket(client,marketAt,undefined,includeCurrentOpen);
      const lease=await orderLock.acquire("HYPE_H48_STOP8:"+sourceSha,"ASTER_FUTURES");
      if(lease){
        try{
          let state=await store.load();
          const lockedAt=Date.now();
          if(!includeCurrentOpen&&needsH48CurrentOpen(lockedAt,state.mode)){
            // An intervening grid boundary or lifecycle change needs its
            // actual open. Never send using the narrower prefetch.
            ({hype,btc}=await readH48NativeMarket(client,lockedAt));
          }
          const now=Date.now();
          let btcBars=btc.status==="fulfilled"?btc.value:undefined;
          if(hype.status==="fulfilled"&&btcBars&&(state.mode==="FLAT"||state.mode==="OPEN")){
            try{
              for(const step of replayMissedH48ResearchGrids({state:state.research,hype:hype.value,btc:btcBars,now}))
                state=await store.save(state,checkpointH48ResearchGrid(state,step),lease);
            }catch{
              btcBars=undefined;
              console.error(JSON.stringify({event:"h48-native-live-entry-hold",sourceSha,reason:"H48_GRID_HISTORY_UNVERIFIED"}));
            }
          }
          const market=hype.status==="fulfilled"?observeH48ShadowMarket({hype:hype.value,btc:btcBars,now,
            lastEvaluatedEntryTs:state.research.lastEvaluatedEntryTs,
            dueTs:state.position?.contract.logicalExitTs}):{};
          const result=await bindNativeCycle({sourceSha,planSha256},client,store,lease).tick(market);
          const current=await store.load();
          const admission=current.mode==="FLAT"&&result.status==="RESEARCH_RECORDED"&&
            await checkH48Stop8RootAuthorizationEvidence(sourceSha,planSha256).catch(()=>null);
          const tick=await writeRunnerTickHeartbeat({
            runnerId:"HYPE_TREND_LONG",runtimeSha:sourceSha,serviceUnit,workingDirectory:release,
            tickStartedAt:now,tickCompletedAt:Date.now(),status:result.status,reason:result.reason,
            newOrdersAllowed:Boolean(admission&&admission.killSwitchSha256&&btcBars&&hype.status==="fulfilled"),
          });
          console.log(JSON.stringify({event:"h48-native-live-tick",sourceSha,planSha256,at:tick.tickCompletedAt,result}));
        }finally{await lease.release();}
      }else console.log(JSON.stringify({event:"h48-native-live-wait",sourceSha,reason:"ASTER_SINGLE_WRITER_LOCK_BUSY"}));
    }catch(error){
      const message=error instanceof Error?error.message:"";
      const reason=/^H48_[A-Z0-9_:,.]{1,230}$/.test(message)?message:"H48_NATIVE_CYCLE_FAILED";
      console.error(JSON.stringify({event:"h48-native-live-hold",sourceSha,reason}));
    }
    if(!stopping)await delay.wait(15_000);
  }
}
main().catch(()=>{
  console.error(JSON.stringify({event:"h48-native-live-fatal",reason:"H48_NATIVE_BOOT_CONTRACT_FAILED"}));
  process.exitCode=1;
});
