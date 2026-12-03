/** Read-only ASTER H1 adapter. Never use the current hour's close as a signal. */
import type {AsterKline} from "./aster-v3-client";
import {H48_RESEARCH_HOUR_MS as H,H48_RESEARCH_GRID_MS as GRID,H48_RESEARCH_OBSERVATION_WINDOW_MS as WINDOW} from "./hype-h48-research-entry";
const fail=(reason:string):never=>{throw Error("H48_NATIVE_SHADOW_"+reason)};
export function parseH48ShadowH1(symbol:string,rows:readonly AsterKline[],now:number){
  const result=rows.map(row=>{
    const openTs=Number(row[0]),open=Number(row[1]),close=Number(row[4]),closeTs=Number(row[6]);
    if(!Number.isSafeInteger(openTs)||openTs<=0||openTs%H!==0||closeTs!==openTs+H-1
      ||!Number.isFinite(open)||open<=0||!Number.isFinite(close)||close<=0
      ||openTs>now||now-openTs>250*H)fail("H1_BAR_INVALID:"+symbol);
    return {openTs,open,close};
  }).sort((a,b)=>a.openTs-b.openTs);
  for(let i=1;i<result.length;i++)if(result[i].openTs!==result[i-1].openTs+H)fail("H1_DATA_GAP_OR_DUPLICATE:"+symbol);
  return result;
}
export function observeH48ShadowMarket(input:{hype:readonly AsterKline[];btc:readonly AsterKline[];now:number;lastEvaluatedEntryTs:number|null;dueTs?:number}){
  const {now}=input;
  const hype=parseH48ShadowH1("HYPEUSDT",input.hype,now),btc=parseH48ShadowH1("BTCUSDT",input.btc,now);
  const gridTs=Math.floor(now/GRID)*GRID;
  const current=hype.find(row=>row.openTs===gridTs);
  const entry=now-gridTs<WINDOW&&current&&input.lastEvaluatedEntryTs!==gridTs
    ?{openTs:gridTs,open:current.open,observedAt:now}:undefined;
  const closed=(rows:ReturnType<typeof parseH48ShadowH1>)=>rows.filter(row=>row.openTs+H<=gridTs).slice(-25).map(row=>({openTs:row.openTs,close:row.close}));
  const dueH1=input.dueTs===undefined?undefined:hype.find(row=>row.openTs===input.dueTs);
  const exitBoundary=dueH1&&now-dueH1.openTs>=0&&now-dueH1.openTs<WINDOW
    ?{openTs:dueH1.openTs,open:dueH1.open,observedAt:now}:undefined;
  return {entry,...(entry?{hypeClosed:closed(hype),btcClosed:closed(btc)}:{}),exitBoundary};
}
