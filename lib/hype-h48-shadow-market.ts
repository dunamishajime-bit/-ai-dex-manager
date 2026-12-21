/** Read-only ASTER H1 adapter. Never use the current hour's close as a signal. */
import type {AsterKline,AsterV3Client} from "./aster-v3-client";
import {recentAsterClosedRange} from "./disdex-aster-shared-reads";
import {H48_RESEARCH_HOUR_MS as H,H48_RESEARCH_GRID_MS as GRID,H48_RESEARCH_OBSERVATION_WINDOW_MS as WINDOW} from "./hype-h48-research-entry";
import {advanceH48ResearchSequence,type H48ResearchSequence} from "./hype-h48-research-sequence";
const fail=(reason:string):never=>{throw Error("H48_NATIVE_SHADOW_"+reason)};

export function needsH48CurrentOpen(now:number,mode:string):boolean{
  // A grid-hour open is also used to catch up research after the entry
  // window. Non-flat lifecycles retain every existing protected exit read.
  return mode!=="FLAT"||!Number.isSafeInteger(now)||now<=0||Math.floor(now/H)*H%GRID===0;
}

export async function readH48NativeMarket(
  client:Pick<AsterV3Client,"getKlines">,now:number,range=recentAsterClosedRange("1h",120,now),
  includeCurrentOpen=true,
):Promise<{hype:PromiseSettledResult<AsterKline[]>;btc:PromiseSettledResult<AsterKline[]>}>{
  if(range.startTime===undefined||range.endTime===undefined){
    const [hype,btc]=await Promise.allSettled([
      client.getKlines("HYPEUSDT","1h",120),client.getKlines("BTCUSDT","1h",120),
    ]);
    return {hype,btc};
  }
  const currentHour=Math.floor(now/H)*H;
  const [hypeHistory,btc,current]=await Promise.allSettled([
    client.getKlines("HYPEUSDT","1h",120,range),
    client.getKlines("BTCUSDT","1h",120,range),
    // No end time. Never join or cache the open candle request.
    includeCurrentOpen?client.getKlines("HYPEUSDT","1h",1,{startTime:currentHour}):Promise.resolve([]),
  ]);
  const exactOpen=current.status==="fulfilled"?current.value.filter(row=>row[0]===currentHour):[];
  if(hypeHistory.status==="rejected"){
    // History failure cannot authorize entry. An independently retrieved due-hour
    // open still reaches the existing exit path for an owned position.
    return {hype:exactOpen.length?{status:"fulfilled",value:exactOpen}:hypeHistory,btc:hypeHistory};
  }
  if(current.status==="rejected")return {hype:hypeHistory,btc:current};
  return {hype:{status:"fulfilled",value:[...hypeHistory.value,...exactOpen]},btc};
}

export function parseH48ShadowH1(symbol:string,rows:readonly AsterKline[],now:number){
  if(!Number.isSafeInteger(now)||now<=0)fail("H1_CLOCK_INVALID");
  const decimal=(v:unknown):v is string=>typeof v==="string"&&/^[0-9]+(?:\.[0-9]+)?$/.test(v);
  const result=rows.map(row=>{
    if(!Array.isArray(row)||typeof row[0]!=="number"||typeof row[6]!=="number"||
       !decimal(row[1])||!decimal(row[4]))fail("H1_BAR_INVALID:"+symbol);
    const openTs=row[0],open=Number(row[1]),close=Number(row[4]),closeTs=row[6];
    if(!Number.isSafeInteger(openTs)||openTs<=0||openTs%H!==0||closeTs!==openTs+H-1
      ||!Number.isFinite(open)||open<=0||!Number.isFinite(close)||close<=0
      ||openTs>now||now-openTs>250*H)fail("H1_BAR_INVALID:"+symbol);
    return {openTs,open,close};
  }).sort((a,b)=>a.openTs-b.openTs);
  for(let i=1;i<result.length;i++)if(result[i].openTs!==result[i-1].openTs+H)fail("H1_DATA_GAP_OR_DUPLICATE:"+symbol);
  return result;
}
export function observeH48ShadowMarket(input:{hype:readonly AsterKline[];btc?:readonly AsterKline[];now:number;lastEvaluatedEntryTs:number|null;dueTs?:number}){
  const {now}=input;
  const hype=parseH48ShadowH1("HYPEUSDT",input.hype,now);
  const btc=input.btc===undefined?undefined:parseH48ShadowH1("BTCUSDT",input.btc,now);
  const gridTs=Math.floor(now/GRID)*GRID;
  const current=hype.find(row=>row.openTs===gridTs);
  const entry=btc&&now-gridTs<WINDOW&&current&&input.lastEvaluatedEntryTs!==gridTs
    ?{openTs:gridTs,open:current.open,observedAt:now}:undefined;
  const closed=(rows:ReturnType<typeof parseH48ShadowH1>)=>rows.filter(row=>row.openTs+H<=gridTs).slice(-25).map(row=>({openTs:row.openTs,close:row.close}));
  const dueH1=input.dueTs===undefined?undefined:hype.find(row=>row.openTs===input.dueTs);
  const exitBoundary=dueH1&&now-dueH1.openTs>=0&&now-dueH1.openTs<WINDOW
    ?{openTs:dueH1.openTs,open:dueH1.open,observedAt:now}:undefined;
  return {entry,...(entry&&btc?{hypeClosed:closed(hype),btcClosed:closed(btc)}:{}),exitBoundary};
}

/** Replay observed final bars solely to restore the research grid. A
 * catch-up boundary cannot reach the entry or exit order coordinator. */
export function replayMissedH48ResearchGrids(input:{
  state:H48ResearchSequence;hype:readonly AsterKline[];btc:readonly AsterKline[];now:number;
}){
  const last=input.state.lastEvaluatedEntryTs;
  if(last===null||input.now-last<GRID+WINDOW)return [];
  const hype=parseH48ShadowH1("HYPEUSDT",input.hype,input.now);
  const btc=parseH48ShadowH1("BTCUSDT",input.btc,input.now);
  const before=(rows:ReturnType<typeof parseH48ShadowH1>,grid:number)=>
    rows.filter(row=>row.openTs+H<=grid).slice(-25).map(({openTs,close})=>({openTs,close}));
  const checkpoints:ReturnType<typeof advanceH48ResearchSequence>[]=[];
  let state=input.state;
  for(let grid=last+GRID;grid+WINDOW<=input.now;grid+=GRID){
    const open=hype.find(row=>row.openTs===grid)?.open;
    if(open===undefined)fail("MISSED_GRID_MARKET_OPEN_MISSING");
    const checkpoint=advanceH48ResearchSequence({
      state,runtimeSha:state.sourceSha,now:grid,
      entry:{openTs:grid,open:open!,observedAt:grid},
      hypeClosed:before(hype,grid),btcClosed:before(btc,grid),existingHypePosition:true,
    });
    checkpoints.push(checkpoint);
    state=checkpoint.state;
  }
  return checkpoints;
}
