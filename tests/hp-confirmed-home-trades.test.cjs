// Offline regression of both real route modules and the home React view.
// Only the I/O boundaries (auth decision, snapshot, observations, monetary formatter) use fixtures.
const test=require('node:test'), assert=require('node:assert/strict'), fs=require('node:fs'), path=require('node:path'),Module=require('node:module');
const ts=require('typescript'), React=require('react'), { renderToStaticMarkup }=require('react-dom/server');
const root=path.resolve(__dirname,'..');
function loader(stubs, baseline=false) {
  const cache=new Map();
  function load(id) {
    if (Object.hasOwn(stubs,id)) return stubs[id];
    if (id.startsWith('@/')) id=id.slice(2);
    const file=['','.ts','.tsx'].map(x=>path.join(root,id+x)).find(x=>fs.existsSync(x)&&fs.statSync(x).isFile());
    if (!file) return require(id);
    if (cache.has(file)) return cache.get(file).exports;
    const old=path.join(root,'before',path.relative(root,file));const src=baseline && fs.existsSync(old)?old:file;const mod=new Module(file,module);cache.set(file,mod);mod.filename=file;
    mod.require=(key)=>load(key);const body=ts.transpileModule(fs.readFileSync(src,'utf8'),{ compilerOptions:{jsx:ts.JsxEmit.ReactJSX,module:ts.ModuleKind.CommonJS,esModuleInterop:true,target:ts.ScriptTarget.ES2022}}).outputText;
    mod._compile(body,file);return mod.exports;
  } return load;
}
const runTime=Date.parse('2026-01-03T01:00Z');
const t0=runTime-50_000;
const makeFill=(id,side,orderId,offset,qty=1)=>({id,symbol:'EXAMPLEUSDT',orderId,side,positionSide:'BOTH',price:5,quantity:qty,quoteQuantity:5*qty,realizedPnl:0,commission:0,commissionAsset:'USDT',time:t0+offset,executedAt:new Date(t0+offset).toISOString()});
const entry=makeFill('701','SELL','501',0,2),close1=makeFill('702','BUY','502',1000),close2=makeFill('703','BUY','502',2000);
function setup(extra=[],mismatch=false,testFills=[entry,close1,close2],baseline=false,realAuth=false,lineage={}) {
  const snapshot={entries:testFills,symbols:['EXAMPLEUSDT'],schemaVersion:2,source:'aster-official-userTrades',venue:'AsterDEX',readOnly:true,tradingMutation:0,generatedAt:new Date(runTime).toISOString()};
  const observation={snapshot,checkedAt:snapshot.generatedAt,historyFresh:true,historyComplete:false};
  const stubs={'next/server':{NextResponse:{json:(data,init={})=>({data,status:init.status??200,headers:init.headers})}},
    '@/lib/server/session-auth':{requestHasSignedOwnerSession:req=>req.auth===true},
    '@/lib/server/current-production-runtime':{loadCurrentProductionRuntime:async()=>null},
    '@/lib/server/hp-runner-order-observation':{loadHpRunnerOrderObservation:async()=>undefined},
    '@/lib/hp-runner-decision-coverage':{},'@/lib/server/hp-runner-decision-coverage':{loadRunnerDecisionCoverage:async()=>[]},
    '@/lib/server/trade-history-db':{loadTradeHistoryEntries:async()=>[]},
    '@/lib/disterminal-live-config':{DIST_TERMINAL_LIVE_CONFIG:{penguSymbol:'PENGUUSDT'}},
    '@/lib/server/historical-fill-lineage':{HISTORICAL_FILL_LINEAGE_BY_ORDER_ID:lineage},
    '@/hooks/useLivePortfolio':{useLivePortfolio:()=>({snapshot:null,loading:false,error:null})},
    '@/context/CurrencyContext':{useCurrency:()=>({formatPrice:x=>String(x)})},
    '@/lib/hp-order-availability':{orderAvailabilityLabel:()=>''},
    '@/components/features/NavyOperationFlow':{NavyOperationFlow:()=>null},
    'next/link':{__esModule:true,default:({children,href})=>React.createElement('a',{href},children)},
  }; if(realAuth)delete stubs['@/lib/server/session-auth']; const load=loader(stubs,baseline);
  const manualModule=load('lib/server/manual-close-history.ts');
  const ownerProof={schema:'stable4-dd-owner-manual-close/v1',runner:'V4',symbol:entry.symbol,orderId:mismatch?'999':'502',side:'BUY',fills:[close1,close2].map(f=>({fillId:f.id,atMs:f.time,quantity:f.quantity,price:f.price}))};
  const manual=manualModule.verifiedManualCloses(snapshot.entries,{ownerProof});
  stubs['@/lib/server/manual-close-history']={...manualModule,loadVerifiedManualCloses:async()=>manual};
  const officialModule=load('lib/aster-official-history-snapshot.ts');
  stubs['@/lib/aster-official-history-snapshot']={...officialModule,loadOfficialHistorySnapshot:async()=>observation};
  const lineageModule=load('lib/server/fill-lineage-evidence.ts');
  stubs['@/lib/server/fill-lineage-evidence']={...lineageModule,loadFillLineageEvidence:async()=>new Map(Object.entries(lineage))};
  const analytics=load('lib/server/live-performance-analytics.ts');
  stubs['@/lib/server/live-performance-analytics']={...analytics,loadLivePerformanceAnalytics:p=>analytics.loadLivePerformanceAnalytics({...p,now:runTime,fillSpoolPath:'/dev/null',marginGuardPath:'/dev/null',equityHistoryPath:'/dev/null',manualCloses:manual})};
  stubs['@/lib/server/hp-operation-owners']={loadOperationOwners:async()=>({owners:[],slots:[],events:extra})};
  const home=load('app/api/system/operation-summary/route.ts'), hist=load('app/api/system/trade-history/route.ts');
  async function view(){const summary=(await home.GET({auth:true})).data;stubs['@/hooks/useOperationSummary']={useOperationSummary:()=>summary};
    const html=renderToStaticMarkup(React.createElement(load('app/page.tsx').default));
    return {summary,html,history:(await hist.GET({auth:true})).data};
  } return {view,home,hist,load,ordinaryAnalytics:()=>stubs['@/lib/server/live-performance-analytics'].loadLivePerformanceAnalytics({historyObservation:observation})};
}
const event=(i,kind='SIGNAL')=>({id:'note:'+i,logic:'V4',symbol:'DEMOUSDT',at:new Date(t0+3000+i).toISOString(),kind,side:'LONG',signalAt:null,reason:null,pnl:null});
test('same two official partial close fills in owner history and home; same order must not collapse them',async()=>{
 const duplicate={...event(0,'ENTRY_FILL'),id:'EXAMPLEUSDT:702',symbol:'EXAMPLEUSDT',at:close1.executedAt};
 const {summary,html,history}=await setup([duplicate]).view();
 const official=history.entries.filter(x=>x.exitCause==='MANUAL');
 assert.deepEqual(official.map(x=>[x.tradeId,x.executedAt]),[[close2.id,close2.executedAt],[close1.id,close1.executedAt]]);
 assert.deepEqual(summary.events.map(x=>[x.id,x.at,x.kind,x.logic]),official.map(x=>[entry.symbol+':'+x.tradeId,x.executedAt,'EXIT_FILL','手動決済']));
 assert.equal((html.match(/手動決済 · EXAMPLEUSDT/g)||[]).length,2);
});
test('rejected identity is not manual on either page; flatness and absent signal are not evidence',async()=>{
 const {summary,history,html}=await setup([],true).view();
 assert.ok(history.entries.every(x=>x.exitCause!=='MANUAL'));assert.ok(summary.events.every(x=>x.logic!=='手動決済'));assert.ok(!html.includes('手動決済 · EXAMPLEUSDT'));
});
test('home retains the latest ten mixed events by execution time only; history is not truncated',async()=>{
 const {summary,history,html}=await setup(Array.from({length:10},(_,i)=>event(i,i%2?'SIGNAL':'SKIPPED'))).view();
 assert.equal(history.entries.filter(x=>x.exitCause==='MANUAL').length,2);
 assert.equal(summary.events.length,12);assert.equal((html.match(/V4 · DEMOUSDT/g)||[]).length,10);assert.ok(!html.includes('手動決済 · EXAMPLEUSDT'));
});
test('anonymous calls to both original route handlers remain denied',async()=>{
 const {home,hist}=setup();assert.equal((await home.GET({})).status,401);assert.equal((await hist.GET({})).status,401);
});
test('home distinguishes a manual buy-to-close SHORT from a buy-to-open LONG',async()=>{
 const {html}=await setup().view();assert.match(html,/手動決済 · EXAMPLEUSDT[\s\S]*SHORT/);
});
test('two real FIFO-matched close fills with unknown exit cause are visible as confirmed fills, not V4 or manual',async()=>{
 const {history,summary,html}=await setup([],true).view();
 const exits=history.entries.filter(x=>x.tradeStatus==='closed');
 assert.equal(exits.length,2);assert.ok(exits.every(x=>x.exitCause==='UNKNOWN'));
 const display=(summary.homeEvents??summary.events).filter(x=>x.symbol===entry.symbol);
 assert.deepEqual(display.map(x=>[x.id,x.at,x.kind,x.logic]),exits.map(x=>[entry.symbol+':'+x.tradeId,x.executedAt,'EXIT_FILL','UNATTRIBUTED']));
 assert.equal((html.match(/帰属未特定 · EXAMPLEUSDT/g)||[]).length,2);
 assert.ok(!html.includes('V12 · EXAMPLEUSDT'));assert.ok(!html.includes('手動決済 · EXAMPLEUSDT'));
});
test('an unknown-owner official close displaces only the oldest of ten mixed events',async()=>{
 const between=Array.from({length:10},(_,i)=>({...event(i),at:new Date(t0+1005+i).toISOString()}));
 const {html}=await setup(between,true).view();
 assert.equal((html.match(/V4 · DEMOUSDT/g)||[]).length,9);assert.equal((html.match(/帰属未特定 · EXAMPLEUSDT/g)||[]).length,1);
});

test('an official fill marked unmatched_exit in history is not promoted to a confirmed home close',async()=>{
 const orphan={...close1,positionSide:'SHORT',realizedPnl:-1};
 const {history,summary,html}=await setup([],true,[orphan]).view();
 assert.equal(history.entries[0].tradeStatus,'unmatched_exit');assert.equal((summary.homeEvents??summary.events).length,0);
 assert.ok(!html.includes('帰属未特定 · EXAMPLEUSDT'));
});
test('manual confirmation upgrades attribution on the same two fills; does not produce four',async()=>{
 const before=(await setup([],true).view()).summary;
 const after=(await setup([],false).view()).summary;
 assert.deepEqual(before.homeEvents.map(e=>e.id),after.homeEvents.map(e=>e.id));
 assert.deepEqual(before.homeEvents.map(e=>e.logic),['UNATTRIBUTED','UNATTRIBUTED']);
 assert.deepEqual(after.homeEvents.map(e=>e.logic),['手動決済','手動決済']);
});
test('an earlier fill received later ranks by execution time, not input or sync order',async()=>{
 const {summary,history}=await setup([],true,[close2,close1,entry]).view();
 assert.deepEqual(summary.homeEvents.map(e=>e.at),history.entries.filter(h=>h.tradeStatus==='closed').map(h=>h.executedAt));
});
test('existing summary fields and original history response stay identical for the same snapshot',async(t)=>{
 if(!fs.existsSync(path.join(root,'before','app','page.tsx')))return t.skip('optional baseline mount absent');
 const m=await setup([event(2)],true).view(), orig=await setup([event(2)],true,[entry,close1,close2],true).view();
 const normalize=({checkedAt,...rest})=>rest;const {homeEvents,...oldSchema}=m.summary;
 assert.deepEqual(normalize(oldSchema),normalize(orig.summary));
 const ah={...m.history},bh={...orig.history};delete ah.checkedAt;delete bh.checkedAt;
 assert.deepEqual(ah,bh);
});
test('real owner guard rejects anonymous, invalid, expired and wrong-audience after a valid warm-cache hit',async()=>{
 const {randomBytes}=require('node:crypto');const env='DISDEX_OWNER_SESSION_HMAC_KEY';const had=process.env[env]!==undefined,old=process.env[env];
 try {const key=randomBytes(32).toString('base64url');process.env[env]=key;
 const {home,hist,load}=setup([],true,[entry,close1,close2],false,true);const {issueOwnerSession}=load('lib/server/owner-session.ts');
 const audience='isolated.invalid';const issue=(host,now)=>issueOwnerSession({purpose:'USER',subject:'synthetic',key,audience:host,ttlMs:5000,now});
 const req=token=>({cookies:{get:()=>token?{value:token}:undefined},headers:{get:n=>n==='host'?audience:null},nextUrl:{host:audience}});
 for(const r of [home,hist]){const allowed=await r.GET(req(issue(audience,Date.now())));assert.equal(allowed.status,200);assert.match(allowed.headers['Cache-Control'],/no-store/);
 for(const token of [null,'invalid',issue(audience,Date.now()-10000),issue('other.invalid',Date.now())]){const denied=await r.GET(req(token));assert.equal(denied.status,401);if(r===home)assert.match(denied.headers['Cache-Control'],/no-store/);assert.ok(!('entries' in denied.data)&&!('homeEvents' in denied.data)&&!('events' in denied.data));}}
 } finally {if(had)process.env[env]=old;else delete process.env[env];}
});

test('unrelated performance callers do not gain an evidence field',async()=>{
 const rows=(await setup([],true).ordinaryAnalytics()).trades;assert.equal(rows.length,3);
 assert.ok(rows.every(row=>!Object.hasOwn(row,'historyMatchedCloseNetPnlUsd')));
});

test('formal manual proof changes only the two labels, not execution times or actual net P&L',async()=>{
 const fills=[entry,{...close1,commission:0.125,realizedPnl:-1.5},{...close2,commission:0.25,realizedPnl:2.5}];
 const beforeProof=await setup([],true,fills).view(), afterProof=await setup([],false,fills).view();
 const payload=(e)=>[e.id,e.at,e.pnl,e.kind,e.side];
 for(const result of [beforeProof,afterProof]) assert.equal(new Set(result.summary.homeEvents.map(e=>e.id)).size,2);
 assert.deepEqual(beforeProof.summary.homeEvents.map(payload),[
  [`${entry.symbol}:${close2.id}`,close2.executedAt,2.25,'EXIT_FILL','BUY'],
  [`${entry.symbol}:${close1.id}`,close1.executedAt,-1.625,'EXIT_FILL','BUY'],
 ]);
 assert.deepEqual(afterProof.summary.homeEvents.map(payload),beforeProof.summary.homeEvents.map(payload));
 for(const [v,logic] of [[beforeProof,'UNATTRIBUTED'],[afterProof,'手動決済']]){
  assert.deepEqual(v.summary.homeEvents.map(x=>x.logic),[logic,logic]);
 }
 assert.equal((beforeProof.html.match(/帰属未特定 · EXAMPLEUSDT/g)||[]).length,2);
 assert.equal((afterProof.html.match(/手動決済 · EXAMPLEUSDT/g)||[]).length,2);
});

for(const [reason,exitCause] of [['STOP_LOSS_PROTECTION','PROTECTION'],['SHARED_RISK_FLATTEN','KILL_SWITCH'],['DAILY_RISK_MARGIN_GUARD','RISK_FORCED_EXIT']]){
 test(`exact-order proven ${exitCause} is not overridden by a conflicting older manual candidate`,async()=>{
  const lineage={502:{orderId:'502',symbol:entry.symbol,side:'BUY',strategyId:'V12_V4',eventType:'EXIT_FILL',reduceOnly:true,reason}};
  const {summary,history,html}=await setup([],false,[entry,close1,close2],false,false,lineage).view();
  assert.deepEqual(history.entries.filter(x=>x.tradeStatus==='closed').map(e=>e.exitCause),[exitCause,exitCause]);
  assert.equal(summary.homeEvents.length,2);
  assert.ok(summary.homeEvents.every(e=>e.logic==='V4'));
  assert.ok(!html.includes('手動決済 · EXAMPLEUSDT'));
 });
}
test('unrelated lineage of another symbol or side cannot suppress a verified manual fill',async()=>{
 for(const fixture of [{symbol:'OTHERUSDT',side:'BUY'},{symbol:entry.symbol,side:'SELL'}]){
  const lineage={502:{orderId:'502',...fixture,strategyId:'V12_V4',eventType:'EXIT_FILL',reduceOnly:true,reason:'STOP_LOSS_PROTECTION'}};
  const {summary,history}=await setup([],false,[entry,close1,close2],false,false,lineage).view();
  assert.deepEqual(history.entries.filter(x=>x.tradeStatus==='closed').map(e=>e.exitCause),['MANUAL','MANUAL']);
  assert.deepEqual(summary.homeEvents.map(x=>x.logic),['手動決済','手動決済']);
 }
});
test('manual confirmation keeps an official signed fee rebate in the home amount',async()=>{
 const fills=[entry,{...close1,commission:-0.125,realizedPnl:1.5},close2];
 const before=(await setup([],true,fills).view()).summary.homeEvents.find(e=>e.id.endsWith(':702'));
 const after=(await setup([],false,fills).view()).summary.homeEvents.find(e=>e.id.endsWith(':702'));
 assert.equal(before.pnl,1.625);assert.equal(after.pnl,before.pnl);
});
test('partially linked forced lineage conflicts with manual proof but is not asserted as a definite cause',async()=>{
 const lineage={502:{orderId:'502',symbol:entry.symbol,strategyId:'V12_V4',eventType:'EXIT_FILL',reduceOnly:true,reason:'SHARED_RISK_FLATTEN'}};
 const {summary,history,html}=await setup([],false,[entry,close1,close2],false,false,lineage).view();
 assert.deepEqual(history.entries.filter(x=>x.tradeStatus==='closed').map(e=>e.exitCause),['UNKNOWN','UNKNOWN']);
 assert.equal(summary.homeEvents.length,2);
 assert.ok(!html.includes('手動決済 · EXAMPLEUSDT'));
});
