import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { evaluateFet, fetObservationExpiry, FET_POLICY, type Gate } from '@/lib/realtime-ranking';
import { loadCurrentProductionRuntime } from './current-production-runtime';
import { loadFetRuntimeObservability } from './fet-runtime-observability';
import { hasCurrentScopedPermit, runnerDecisionLabel, type RunnerOrderObservation } from '@/lib/hp-order-availability';
import { loadHpRunnerOrderObservation } from './hp-runner-order-observation';

export function buildFetRunnerGate(row?: RunnerOrderObservation): Gate {
 const completed = row?.process === 'RUNNING' && row.tickAt !== null;
 const noEntry = row?.decision === 'NO_SIGNAL' || row?.decision === 'BLOCKED';
 return {
  key:'runner-decision',label:'実Runnerの直近判定',kind:'signal',
  state:completed && noEntry ? 'NO' : 'UNKNOWN',
  actual:completed ? row.decisionReason : undefined,
  detail:row?.process==='STOPPED' ? '実Runnerの停止を確認' :
    row ? runnerDecisionLabel(row) : '実Runnerの判定記録を取得できません',
 };
}

export async function loadFetLiveDetail() {
 const observed=await loadHpRunnerOrderObservation();
 const row=observed.runners.find(r=>r.name==='FET');
 const now=Date.now();
 const decision=buildFetRunnerGate(row);
 const permitted=row && hasCurrentScopedPermit(row,now);
 const gates:Gate[]=[decision,
  {key:'runtime',label:'Runtime SHA・稼働状態',state:row?.process==='RUNNING'?'OK':row?.process==='STOPPED'?'NO':'UNKNOWN',
    actual:row?.sourceSha?.slice(0,12),detail:row?.process==='RUNNING'?'systemd・実プロセス・実行SHAを照合':'実Runnerの稼働証跡を確認',kind:'execution'},
  {key:'scope',label:'FET 個別注文許可',state:permitted?'OK':'UNKNOWN',
    detail:permitted?'現行SHAの個別許可を確認':'現行SHAの個別許可証跡を未取得',kind:'execution'},
  {key:'shared-hold',label:'共有保護',state:observed.sharedHold===null?'UNKNOWN':'OK',
    actual:observed.sharedHold===null?undefined:observed.sharedHold?'有効':'無効',
    detail:'共有保護と個別注文許可を照合',kind:'execution'},
 ];
 return {ok:true,readOnly:true,tradingMutation:0,checkedAt:now,
  fresh:row?.process==='RUNNING'&&row.tickAt!==null,tickAt:row?.tickAt??null,
  reason:decision.detail,gates};
}

const CONFIG_SHA='59a3b754b7041387a4e3c783877fd9aa948cbe285554fb87e6e2955c27b07d51';
const SIGNAL_SHA='73a1aa519b7db69ac8f4771f422530a6d40d2ec712116be806fdebc58911f30f';
async function json(path:string):Promise<Record<string,unknown>|null>{try{const s=await readFile(path,'utf8');if(s.length>512*1024)return null;return JSON.parse(s);}catch{return null;}}
let cached:{expires:number;value:Awaited<ReturnType<typeof observe>>}|undefined;
let inflight:Promise<Awaited<ReturnType<typeof observe>>>|undefined;
async function observe(){
 const now=Date.now(),runtime=await loadCurrentProductionRuntime();
 const fetExpectedSha=runtime.productionReleaseShas.fet;
 const fetReleaseRoot='/home/deploy/disdex-trading/releases/'+fetExpectedSha;
 const fet=await loadFetRuntimeObservability({now,expectedReleaseSha:fetExpectedSha});
 const [config,source,state,kill,risk]=await Promise.all([
  readFile(fetReleaseRoot+'/config/fetBrk48Runtime.ts','utf8').catch(()=>''),readFile(fetReleaseRoot+'/lib/fet-brk48-signal.ts','utf8').catch(()=>''),
  json(process.env.FET_BRK48_RESIDUAL_STATE_PATH||'/var/lib/disdex/fet-brk48-residual/state.json'),
  json(process.env.DISDEX_SHARED_KILL_SWITCH_PATH||'/var/lib/disdex/shared/kill-switch.json'),
  json(process.env.DISDEX_SHARED_CRYPTO_DAILY_RISK_PATH||'/var/lib/disdex/shared/crypto-daily-risk.json')]);
 const hash=(s:string)=>createHash('sha256').update(s).digest('hex');
 const policyVerified=hash(config)===CONFIG_SHA&&hash(source)===SIGNAL_SHA;
 let observed:ReturnType<typeof evaluateFet>={valid:false,gates:[{key:'source',label:'Production判定ソース照合',state:'UNKNOWN',detail:'監査済みFET判定ソースと一致しないため市場条件を推測しません'}]};
 let candleError='';
 if(policyVerified){try{
  const res=await fetch('https://fapi.asterdex.com/fapi/v3/klines?symbol=FETUSDT&interval=1h&limit=120',{cache:'no-store',signal:AbortSignal.timeout(8000)});
  if(!res.ok)throw new Error('HTTP '+res.status);
  observed=evaluateFet(await res.json(),now,FET_POLICY);
 }catch(e){candleError=e instanceof Error?e.message:'CANDLE_FETCH_FAILED';observed=evaluateFet([],now,FET_POLICY);observed.gates=observed.gates.map(g=>g.state==='UNKNOWN'?{...g,detail:'確定足取得失敗：'+candleError}:g);}}
 const execution:Gate[]=[
  {key:'runtime',label:'Runtime SHA・稼働状態',state:fet.status==='LIVE'?'OK':fet.status==='MONITOR_ONLY'?'NO':fet.status==='STALE'||!fet.configured?'UNKNOWN':'NO',actual:fet.runtimeSha?.slice(0,12),required:fetExpectedSha.slice(0,12),detail:fet.reason,kind:'execution'},
  {key:'position',label:'FET保有・保留注文',state:fet.status==='LIVE'&&state?state.position||state.pending||state.manualReview?'NO':'OK':'UNKNOWN',detail:state?.position?'既存FETポジションを管理中':state?.pending?'未解決の注文あり':state?.manualReview?'手動確認が必要':'新規に対する保有・保留状態',kind:'execution'},
  {key:'kill',label:'共有Kill Switch',state:typeof kill?.active==='boolean'?kill.active?'NO':'OK':'UNKNOWN',detail:kill?.active?'共有停止中':typeof kill?.active==='boolean'?'共有停止なし':'状態未取得',kind:'execution'},
  {key:'risk',label:'共有日次損失ガード',state:risk&&risk.sourceComplete===true&&risk.utcDay===new Date(now).toISOString().slice(0,10)&&typeof risk.tripped==='boolean'&&Number(risk.updatedAt)<=now+60000&&now-Number(risk.updatedAt)<10*60000?risk.tripped?'NO':'OK':'UNKNOWN',detail:risk?.tripped?'損失制限で停止':'当日・10分以内・完全な共有状態を照合。Runnerでも再確認',kind:'execution'},
  {key:'capacity',label:'残余Gross・証拠金・数量',state:'UNKNOWN',required:'現行pinの残余Gross上限・Cross 5x',detail:'他ロジックの保有・保留注文・解放可能枠を含め、実Runnerがエントリー時に最終確認',kind:'execution'}
 ];
 if(observed.referenceTs)execution.push({key:'idempotency',label:'同じ確定足の重複発注防止',state:state&&fet.status==='LIVE'?Number(state.lastReferenceTs||0)>=observed.referenceTs?'NO':'OK':'UNKNOWN',detail:Number(state?.lastReferenceTs||0)>=observed.referenceTs?'この足のシグナルは処理済み':'未処理の足かを照合',kind:'execution'});
 const gates=[...observed.gates,...execution];
 const blockers=gates.filter(g=>g.state==='NO').map(g=>g.label+'：'+g.detail);
 return {ok:true,readOnly:true,tradingMutation:0,symbol:'FETUSDT',side:'LONG',checkedAt:now,runtimeSha:fetExpectedSha,policyVerified,fresh:observed.valid&&(fet.status==='LIVE'||fet.status==='MONITOR_ONLY'),referenceTs:observed.referenceTs,gates,reason:blockers.join(' / ')||(gates.some(g=>g.state==='UNKNOWN'&&g.kind!=='execution')?'市場条件の観測未確認':'実測済み条件は通過。未確認の発注条件はRunner確認待ち'),candleError};
}
export async function loadFetGates(){
 const now=Date.now();if(cached&&cached.expires>now)return cached.value;
 if(!inflight)inflight=observe().then(value=>{const expires=fetObservationExpiry(value.checkedAt,60000);cached=expires>Date.now()?{value,expires}:undefined;return value;}).finally(()=>{inflight=undefined;});
 return inflight;
}
