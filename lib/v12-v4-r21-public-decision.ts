import {loadR21PublicObservationBundle} from "./stable4-r21-public-observation-feed";
import type {GetBars} from "./stable4-p91-public-observation-feed";
import {attachAdoptedR21CandidateBatch} from "./v12-v4-adopted-r21";
import type {V4LiveDecisionSnapshot,V4VenueH1Bar} from "./v12-v4-live-candidate-builder";
const H=3600000;
/** Read-only native source adapter. It never grants authority or manufactures signals. */
export function createV4R21PublicDecisionSource(get?:GetBars,now:()=>number=Date.now){
 let cache:{hour:number;value:ReturnType<typeof loadR21PublicObservationBundle>}|undefined;
 const load=(asof:number)=>{
  const hour=Math.floor(asof/H)*H;
  if(!Number.isSafeInteger(asof)||asof<hour+60000||asof>hour+15*60000)return Promise.resolve(undefined);
  if(cache?.hour===hour)return cache.value;
  const value=(async()=>{
   get??=(await import("./stable4-public-get-resilience")).createResilientPublicGet();
   return loadR21PublicObservationBundle(asof,undefined,get,now);
  })();
  cache={hour,value};
  // A transient public read failure may retry through the bounded public GET
  // policy on a later cycle. Never cache it as an empty/no-signal observation.
  value.catch(()=>{if(cache?.value===value)cache=undefined;});
  return value;
 };
 return {
  observe:async(asof:number)=>(await load(asof))?.observation,
  attach:async(base:V4LiveDecisionSnapshot,bars:Record<string,V4VenueH1Bar[]>,asof:number)=>{
   try{
    const bundle=await load(asof);
    const merged={...bars};
    if(bundle)for(const [symbol,raw]of Object.entries(bundle.rawHourly)){
     merged[symbol]=raw.map(row=>({openTs:Number(row[0]),open:Number(row[1]),high:Number(row[2]),low:Number(row[3]),close:Number(row[4]),volume:Number(row[5]),quoteVolume:Number(row[7])}));
    }
    return attachAdoptedR21CandidateBatch(base,bundle?.observation,merged,asof);
   }catch{
    // Existing positions keep their independent exit path; the current entry
    // batch fails closed and cannot fall back to the replaced legacy route.
    return attachAdoptedR21CandidateBatch(base,undefined,bars,asof);
   }
  },
 };
}
