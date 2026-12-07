import {strict as assert} from "node:assert";
import {test} from "node:test";
import {HOUR, parseV4Run, resolveV4Window, type V4Params} from "../lib/bt-verification/v4-workspace";
import {mixedV4Regimes, loadV4Klines, syntheticV4History} from "../lib/bt-verification/v4-native-market";
import {nativeV4SnapshotAt, runNativeV4Backtest, V4_BT_RUNNER_SHA} from "../lib/bt-verification/v4-native-replay";

const params: V4Params = {endDate:"2026-12-06",months:3,seed:123456,scenario:"mixed",initialJpy:10000,feeBps:10,slippageBps:0};
const {startAt,endAt}=resolveV4Window(params.endDate,params.months);

test("mixed market covers the whole selected period with four observable regimes",async()=>{
  const regimes=mixedV4Regimes(startAt,endAt);
  assert.deepEqual(regimes.map(x=>x.scenario),["range","trend","down","volatile"]);
  assert.equal(regimes[0].startAt,startAt);
  assert.equal(regimes.at(-1)?.endAt,endAt);
  assert.ok(regimes.every((row,i)=>i===0||row.startAt===regimes[i-1].endAt));
  const market=syntheticV4History(params,startAt,startAt+2*HOUR);
  const hours=await market.hourly("BTCUSDT",startAt,startAt+2*HOUR);
  const m5=await market.minutes("BTCUSDT",startAt,startAt+HOUR);
  assert.equal(m5.length,12);
  assert.equal(hours[0].open,m5[0].open);
  assert.equal(hours[0].close,m5.at(-1)?.close);
  assert.equal(hours[0].high,Math.max(...m5.map(x=>x.high)));
  assert.equal(hours[0].low,Math.min(...m5.map(x=>x.low)));
});

test("venue reader keeps closed exact bars and refuses gaps or duplicate rows",async()=>{
  const row=(at:number)=>[at,"100","102","99","101","1",at+HOUR-1,"101"];
  const valid=async()=>[row(startAt),row(startAt+HOUR)];
  assert.equal((await loadV4Klines(valid,"BTCUSDT","1h",startAt,startAt+2*HOUR)).length,2);
  await assert.rejects(loadV4Klines(async()=>[row(startAt+HOUR)],"BTCUSDT","1h",startAt,startAt+2*HOUR),/BTCUSDT/);
  const sparse=await loadV4Klines(async()=>[row(startAt+HOUR)],"BTCUSDT","1h",startAt,startAt+2*HOUR,true);
  assert.deepEqual(sparse.map(bar=>bar.openTs),[startAt+HOUR]);
  await assert.rejects(loadV4Klines(async()=>[row(startAt),row(startAt)],"BTCUSDT","1h",startAt,startAt+2*HOUR),/BTCUSDT/);
});

test("production decision snapshot ignores all future completed values",async()=>{
  const market=syntheticV4History(params,startAt,startAt+2*HOUR);
  const early=await market.decisionWindows(startAt);
  const before=nativeV4SnapshotAt(early,startAt);
  const future=await market.decisionWindows(startAt+2*HOUR);
  for(const coin of Object.keys(early)) early[coin].push(...future[coin].filter(x=>x.openTs>=startAt));
  const after=nativeV4SnapshotAt(early,startAt);
  assert.deepEqual(after,before);
  assert.equal(after.decisionTs,startAt);
});

test("native run rejects a Runner SHA other than the confirmed live implementation",async()=>{
  await assert.rejects(runNativeV4Backtest(params,"synthetic","0".repeat(40),()=>{}),/SHA/);
  assert.equal(V4_BT_RUNNER_SHA.length,40);
});

test("three-month native replay produces causal entries, exits, shared-model equity, and versioned results", {timeout:120_000}, async()=>{
  const run=await runNativeV4Backtest(params,"synthetic",V4_BT_RUNNER_SHA,()=>{});
  assert.equal(run.version,V4_BT_RUNNER_SHA);
  assert.equal(run.symbols.length,14);
  assert.equal(run.equity.length,(endAt-startAt)/HOUR+1);
  assert.ok(run.trades.some(row=>row.filledAt!==null&&row.exitAt!==null&&row.exitReason==="TIME"));
  assert.ok(run.trades.some(row=>row.feeJpy!==null&&row.feeJpy>0));
  assert.ok(run.trades.every(row=>row.filledAt===null||row.filledAt>=row.firedAt));
  assert.ok(run.trades.every(row=>row.exitAt===null||row.exitAt>=row.filledAt!));
  assert.equal(parseV4Run(run).engine,"production-v4-rules/1");
});
