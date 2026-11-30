/** Restored QAON7 observation kernel. No execution dependencies or authority.
 * Fixed archive: q102_avax_qaon7_local_jitter_v1_20261113.py, sha256
 * 89168236dabded95929c99d8167561c155ddb53e6753d4feed532511b68bf226.
 * A label becomes eligible only when its H24 exit OPEN is observable.
 */
export const QAON7_H=3600000,QAON7_M5=300000;
export const QAON7_POLICY=Object.freeze({route:"Q102_AVAX_ONLINE_KNN_STOP5_TP3_Q01365",symbol:"AVAXUSDT",neighbors:40,threshold:.013,agreement:.65,gross:.75,holdHours:24,stop:.05,target:.03,spacingHours:24,featureHistoryHours:170,orderAuthority:false as const});
export type QaonBar=Readonly<{ts:number;open:number;high:number;low:number;close:number;volume:number}>;
export type QaonClose=Readonly<{ts:number;close:number}>;
export type QaonOpen=Readonly<{ts:number;open:number}>;
export type QaonFeature=Readonly<{entryTs:number;f:readonly number[]}>;
type Label=QaonFeature&Readonly<{exitTs:number;raw:number}>;
export type QaonPrediction=Readonly<{pred:number;agree:number;side:"LONG"|"SHORT"|null;trainingCount:number}>;
const H=QAON7_H,M=QAON7_M5;
const pos=(x:number)=>Number.isFinite(x)&&x>0;
const valid=(b:QaonBar,width:number)=>Number.isSafeInteger(b.ts)&&b.ts%width===0&&[b.open,b.high,b.low,b.close].every(pos)&&b.low<=Math.min(b.open,b.close)&&b.high>=Math.max(b.open,b.close)&&Number.isFinite(b.volume)&&b.volume>=0;
const sum=(a:readonly number[])=>a.reduce((n,v)=>n+v,0);
function sd(a:readonly number[]){const mean=sum(a)/a.length;return Math.sqrt(sum(a.map(x=>(x-mean)**2))/a.length);}
export function qaon7Features(avax:ReadonlyMap<number,QaonBar>,btc:ReadonlyMap<number,QaonClose>,entryTs:number):QaonFeature|null{
 if(!Number.isSafeInteger(entryTs)||(entryTs-H)%(6*H)!==0)return null;
 const t=entryTs-H, a:QaonBar[]=[],b:QaonClose[]=[];
 // The original contiguity loop starts at i-168 and checks i-169 -> i-168.
 for(let j=169;j>=0;j--){const x=avax.get(t-j*H);if(!x||!valid(x,H)||x.ts!==t-j*H)return null;a.push(x);}
 for(let j=72;j>=0;j--){const x=btc.get(t-j*H);if(!x||!pos(x.close)||x.ts!==t-j*H)return null;b.push(x);}
 const c=a.at(-1)!.close,r=(n:number)=>c/a[a.length-1-n].close-1,br=(n:number)=>b.at(-1)!.close/b[b.length-1-n].close-1;
 const rr:number[]=[],tr:number[]=[];
 for(let i=a.length-24;i<a.length;i++){const x=a[i],p=a[i-1].close;rr.push(x.close/p-1);tr.push(Math.max(x.high-x.low,Math.abs(x.high-p),Math.abs(x.low-p))/x.close);}
 const recent=a.slice(-24),lo=Math.min(...recent.map(x=>x.low)),hi=Math.max(...recent.map(x=>x.high)),path=sum(rr.map(Math.abs)),v6=sum(a.slice(-6).map(x=>x.volume)),v36=sum(a.slice(-42,-6).map(x=>x.volume));
 const f=[r(6),r(12),r(24),r(72),br(24),r(24)-br(24),r(72)-br(72),sd(rr),path?Math.abs(r(24))/path:0,hi>lo?(c-lo)/(hi-lo):.5,sum(tr)/24,v36>0?v6/v36*6:1];
 return f.every(Number.isFinite)?{entryTs,f}:null;
}
export function qaon7Predict(feature:QaonFeature,labels:readonly Label[]):QaonPrediction|null{
 const eligible=labels.filter(l=>l.exitTs<=feature.entryTs&&l.exitTs===l.entryTs+24*H&&l.f.length===12&&l.f.every(Number.isFinite)&&Number.isFinite(l.raw));
 if(feature.f.length!==12||!feature.f.every(Number.isFinite)||eligible.length<40)return null;
 if(new Set(eligible.map(x=>x.entryTs)).size!==eligible.length)throw Error("QAON7_DUPLICATE_TRAINING_LABEL");
 const scale=feature.f.map((_,j)=>{const s=sd(eligible.map(l=>l.f[j]));return s<1e-8?1:s;});
 const distances=eligible.map((l,i)=>({i,d:sum(l.f.map((v,j)=>((v-feature.f[j])/scale[j])**2))/12}));
 distances.sort((a,b)=>a.d-b.d||a.i-b.i);
 // Do not invent a tie-break at the NumPy argpartition boundary.
 if(distances.length>40&&distances[39].d===distances[40].d)return null;
 const near=distances.slice(0,40).map(x=>eligible[x.i].raw),pred=sum(near)/40,sign=pred>=0?1:-1,agree=near.filter(y=>y*sign>0).length/40;
 return {pred,agree,side:Math.abs(pred)>=.013&&agree>=.65?(pred>0?"LONG":"SHORT"):null,trainingCount:eligible.length};
}
/** Point-in-time observer accepts ONLY closed bars followed by the current open.
 * Sequential callers must preserve the original fixed historical anchor, not
 * silently truncate the expanding training set. */
export class Qaon7Observer{
 private readonly avax=new Map<number,QaonBar>();private readonly btc=new Map<number,QaonClose>();
 private readonly features=new Map<number,QaonFeature>();private readonly labels:Label[]=[];
 private last=-1;
 constructor(readonly anchorTs:number){if(!Number.isSafeInteger(anchorTs)||anchorTs%H)throw Error("QAON7_BAD_ANCHOR");}
 observe(input:{now:number;avaxClosed?:QaonBar;btcClosed?:QaonClose;avaxOpen?:QaonOpen}):{feature:QaonFeature|null;prediction:QaonPrediction|null;orderAuthority:false}{
  const t=input.now;
  if(!Number.isSafeInteger(t)||t%H||t<this.anchorTs||(this.last<0?t!==this.anchorTs:t!==this.last+H))throw Error("QAON7_CLOCK_SEQUENCE");
  const a=input.avaxClosed,b=input.btcClosed;
  if(a){if(a.ts!==t-H||!valid(a,H))throw Error("QAON7_INVALID_CLOSED_BAR");this.avax.set(a.ts,Object.freeze({...a}));}
  if(b){if(b.ts!==t-H||!pos(b.close))throw Error("QAON7_INVALID_BTC_CLOSE");this.btc.set(b.ts,Object.freeze({ts:b.ts,close:b.close}));}
  if(input.avaxOpen&&(input.avaxOpen.ts!==t||!pos(input.avaxOpen.open)))throw Error("QAON7_INVALID_CURRENT_OPEN");
  const prior=this.features.get(t-24*H);
  if(prior&&input.avaxOpen){
   let contiguous=true;
   for(let j=t-24*H;j<t;j+=H)if(!this.avax.has(j)){contiguous=false;break;}
   const start=this.avax.get(t-24*H);
   if(contiguous&&start)this.labels.push({...prior,exitTs:t,raw:input.avaxOpen.open/start.open-1});
  }
  const feature=qaon7Features(this.avax,this.btc,t);
  if(feature)this.features.set(t,feature);
  this.last=t;
  return {feature,prediction:feature?qaon7Predict(feature,this.labels):null,orderAuthority:false};
 }
}
export type QaonPosition=Readonly<{entryTs:number;entryPrice:number;side:"LONG"|"SHORT"}>;
export type QaonExit=Readonly<{exitTs:number;exitPrice:number;reason:"STOP5"|"TP3"|"TIME";modelOnly:true}>;
/** Completed M5 price model; missing observation is unresolved, never a retrospective entry filter. */
export function qaon7ClosedM5Exit(p:QaonPosition,bar:QaonBar,expectedTs:number,now:number):QaonExit|null{
 if(!pos(p.entryPrice)||!["LONG","SHORT"].includes(p.side)||!Number.isSafeInteger(p.entryTs)||p.entryTs%H||!valid(bar,M)||bar.ts!==expectedTs||bar.ts<p.entryTs||bar.ts>=p.entryTs+24*H||bar.ts+M>now)throw Error("QAON7_M5_EVIDENCE_INVALID");
 const long=p.side==="LONG",stop=p.entryPrice*(long?.95:1.05),tp=p.entryPrice*(long?1.03:.97);
 if(long?bar.low<=stop:bar.high>=stop)return {exitTs:bar.ts+M,exitPrice:long?Math.min(bar.open,stop):Math.max(bar.open,stop),reason:"STOP5",modelOnly:true};
 if(long?bar.high>=tp:bar.low<=tp)return {exitTs:bar.ts+M,exitPrice:long?Math.max(bar.open,tp):Math.min(bar.open,tp),reason:"TP3",modelOnly:true};
 return null;
}
export function qaon7DeadlineOpen(p:QaonPosition,open:QaonOpen,now:number):QaonExit{
 if(!pos(p.entryPrice)||!pos(open.open)||open.ts!==p.entryTs+24*H||open.ts>now)throw Error("QAON7_DEADLINE_OPEN_UNAVAILABLE");
 return {exitTs:open.ts,exitPrice:open.open,reason:"TIME",modelOnly:true};
}

