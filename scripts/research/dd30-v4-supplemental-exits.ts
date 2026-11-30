/** Offline V4 route exit replay, model fills only, no runtime access. */
import assert from "node:assert/strict";
import {readFileSync,writeFileSync,readdirSync,mkdirSync} from "node:fs";
import {join} from "node:path";
import {gunzipSync,gzipSync} from "node:zlib";
import {createHash} from "node:crypto";
import {execFileSync} from "node:child_process";
import {productionExitSpec,evaluateProductionExit,evaluateNativeProductionExit,nativeEvidenceForProductionRoute,type Leg,type H1Bar} from "../../lib/v12-v4-production-lifecycle";
import {createV4FourRuleState,observeV4FourRuleM5,observeV4FourRuleH1,desiredV4FourRuleStop} from "../../lib/v12-v4-four-rule-policy";
import {isAdoptedR21Route,adoptedR21M5Exit,R21_COOLDOWN_MS} from "../../lib/v12-v4-adopted-r21";
import {protectiveLevels} from "../../lib/v12-x1-all";
import type {V12V4ShadowCandidate} from "../../lib/v12-multilogic-v4-shadow";
const H=3600000,M=300000,START=Date.UTC(2025,9,1),END=Date.UTC(2026,9,1),PIN="41a7674285f6db85714d7030beac9c7c458655ff";
const [root,entry,out,mode]=process.argv.slice(2);const synthetic=mode==="SYNTHETIC_NO_FUNDING"||mode==="SYNTHETIC_STRICT_RANK_ADMISSION";const strictRank=mode==="STRICT_RANK_ADMISSION"||mode==="SYNTHETIC_STRICT_RANK_ADMISSION";assert.ok(root&&entry&&out);mkdirSync(out,{recursive:true});
const sha=(b:Buffer)=>createHash("sha256").update(b).digest("hex"),inputs:Record<string,string>={};
function read(p:string){const b=readFileSync(p);inputs[p]=sha(b);return p.endsWith(".gz")?gunzipSync(b).toString("utf8"):b.toString("utf8");}
const sourcePins=Object.fromEntries(["lib/v12-v4-production-lifecycle.ts","lib/v12-v4-four-rule-policy.ts","lib/v12-v4-adopted-r21.ts","lib/v12-x1-all.ts","lib/v12-v4-time-stop-approval.ts","lib/v12-v4-runner-engine.ts"].map(p=>{const b=execFileSync("git",["show",PIN+":"+p]);assert.equal(readFileSync(p,"utf8").replace(/\r\n/g,"\n"),b.toString().replace(/\r\n/g,"\n"),p);return [p,sha(b)];}));
type Entry={key:string;firstObservedTs:number;entryEligibleTs:number;firstObservedAtEligibleClock:boolean;candidate:V12V4ShadowCandidate;entryAtr:number};
const entries=JSON.parse(read(entry)).candidates as Entry[];if(!synthetic)assert.equal(entries.length,18);else assert.ok(entries.length>0);
type Bar=H1Bar&{volume:number};const h1=new Map<string,Map<number,Bar>>(),m5=new Map<string,Map<number,Bar>>();
const funds=new Map<string,{ts:number;rate:number}[]>();
const rejected:Record<string,number>={};
function loadTape(sym:string,width:number){
 const map=new Map<number,Bar>();let reject=0;
 const paths=synthetic?(width===H?[join(root,"aster-public-v3-h1",sym+"-synthetic.jsonl.gz")]:[join(root,"aster-public-v3-5m-prefix",sym+"-synthetic.jsonl.gz"),join(root,"aster-public-v3-5m-suffix",sym+"-synthetic.jsonl.gz")]):[join(root,sym,width===H?"1h.jsonl.gz":"5m.jsonl.gz")];
 for(const path of paths)for(const l of read(path).trim().split(/\r?\n/)){const a=JSON.parse(l),[t,open,high,low,close,volume,ct]=a.slice(0,7).map(Number);if(t<START||t>=END)continue;
 if(t%width||ct!==t+width-1||![open,high,low,close,volume].every(Number.isFinite)||low<=0||low>Math.min(open,close)||high<Math.max(open,close)||volume<0){reject++;continue;}
 assert.ok(!map.has(t));map.set(t,{openTs:t,open,high,low,close,volume});
 }rejected[sym+":"+width]=reject;return map;
}
for(const sym of [...new Set(entries.map(e=>e.candidate.symbol))]){
 h1.set(sym,loadTape(sym,H));m5.set(sym,loadTape(sym,M));funds.set(sym,[]);
}
type Model={key:string;candidate:V12V4ShadowCandidate;entryAtr:number;entryTs:number;entryPrice:number|null;exitTs:number|null;exitPrice:number|null;reason:string;observedThrough:number;funding:{ts:number;rate:number;mark:number;perUnit:number}[]};
function model(e:Entry):Model{
 const c=e.candidate,t=e.entryEligibleTs,s=c.symbol,sg=c.effectiveSide==="LONG"?1:-1,ht=h1.get(s)!,mt=m5.get(s)!,first=mt.get(t);
 const r:Model={key:e.key,candidate:c,entryAtr:e.entryAtr,entryTs:t,entryPrice:null,exitTs:null,exitPrice:null,reason:"ENTRY_M5_OPEN_MISSING",observedThrough:t,funding:[]};
 if(!e.firstObservedAtEligibleClock){r.reason="LATE_FIRST_OBSERVATION";return r;}
 if(!first)return r;
 if(!(e.entryAtr>0)){r.reason="ENTRY_ATR_UNAVAILABLE";return r;}
 const ep=first.open,spec=productionExitSpec(c.route),deadline=t+spec.hours*H;
 const leg={id:e.key,candidate:c,qty:1,entryNotional:ep,entryTs:t,entryAtr:e.entryAtr,status:"OPEN",nativeExitEvidence:nativeEvidenceForProductionRoute(c.route),fourRuleState:createV4FourRuleState()} as Leg;
 r.entryPrice=ep;r.reason="PERIOD_END_OPEN";
 const initialStop=spec.kind==="TIME"?ep*(1-sg*.08):spec.kind==="ATR"?ep-sg*spec.sl*e.entryAtr:protectiveLevels(ep,e.entryAtr,c.effectiveSide).initialStop;
 const close=(at:number,price:number,reason:string)=>{if(at>=END){r.reason="PERIOD_END_OPEN";return;}r.exitTs=at;r.exitPrice=price;r.reason=reason;};
 for(let k=t;k<Math.min(deadline,END);k+=M){
  const b=mt.get(k);if(!b){r.reason="HOLD_M5_UNAVAILABLE";break;}
  const at=k+M;r.observedThrough=at;
  try{
   if(isAdoptedR21Route(c.route)){
    const z=adoptedR21M5Exit(c.route,t,ep,{...b,observedAt:at},k,at);if(z){close(z.exitTs,z.price,z.reason);break;}leg.r21LastM5OpenTs=k;
   }else{
    const stop=desiredV4FourRuleStop({route:c.route,side:c.effectiveSide,fill:ep,state:leg.fourRuleState!})??initialStop;
    if(sg===1?b.low<=stop:b.high>=stop){close(at,sg===1?Math.min(stop,b.open):Math.max(stop,b.open),"MODEL_RESIDENT_STOP");break;}
    const z=observeV4FourRuleM5({route:c.route,side:c.effectiveSide,entryTs:t,fill:ep,state:leg.fourRuleState!,bar:{...b,observedAt:at}});leg.fourRuleState=z.state;
    if(z.exitCandidate){close(z.exitCandidate.exitTs,z.exitCandidate.modelPrice,z.exitCandidate.reason);break;}
   }
   if(at%H===0){
    if(isAdoptedR21Route(c.route)){if(at===deadline&&at<END){const next=mt.get(at);if(next)close(at,next.open,"R21_TIME"+spec.hours);else r.reason="TIME_EXIT_PRICE_UNAVAILABLE";break;}continue;}
    const bar=ht.get(at-H);if(!bar){r.reason="HOLD_H1_UNAVAILABLE";break;}
    const next=ht.get(at);const nextOpen=next&&at<END?{ts:at,price:next.open}:undefined;
    if(at===END)break;
    let ex=spec.kind==="NATIVE"?null:evaluateProductionExit(leg,bar,at,nextOpen);
    if(spec.kind==="NATIVE"){const z=evaluateNativeProductionExit(leg,bar,at,nextOpen);leg.nativeStop=z.stop;leg.nativePeak=z.peak;leg.previousExitBar=bar;ex=z.decision;}
    if(ex){close(ex.exitTs,ex.price,ex.reason);break;}
    if(!isAdoptedR21Route(c.route)){const z=observeV4FourRuleH1({route:c.route,side:c.effectiveSide,entryTs:t,fill:ep,state:leg.fourRuleState!,bar:{...bar,observedAt:at}});leg.fourRuleState=z.state;if(z.exitCandidate){close(z.exitCandidate.exitTs,z.exitCandidate.modelPrice,z.exitCandidate.reason);break;}}
   }
  }catch(err){r.reason="NATIVE_EXIT_BLOCK:"+String(err);break;}
 }
 const until=r.exitTs??r.observedThrough;
 for(const f of funds.get(s)!){if(f.ts<=t||f.ts>=until)continue;const b=mt.get(Math.floor(f.ts/M)*M-M);if(!b){r.reason="FUNDING_MARK_UNAVAILABLE";r.exitTs=null;r.exitPrice=null;break;}r.funding.push({...f,mark:b.close,perUnit:-sg*f.rate*b.close});}
 return r;
}
const models=entries.map(model),gz=(name:string,o:unknown)=>writeFileSync(join(out,name),gzipSync(Buffer.from(JSON.stringify(o)+"\n"),{level:9}));
gz("T03-independent-model-exits.json.gz",{models,orderAuthority:false,venueFillCertified:false});
const receipt={schema:"dd30-v4-supplemental-exits/v1",sourceCommit:PIN,sourcePins,inputs,rejected,candidates:models.length,exitCounts:Object.fromEntries([...new Set(models.map(m=>m.reason))].map(k=>[k,models.filter(m=>m.reason===k).length])),funding:synthetic?"ABSENT_BY_DESIGN":"DEFERRED_TO_JOINT_PUBLIC_FUNDING",orderAuthority:false,venueFillCertified:false};
writeFileSync(join(out,"summary.json"),JSON.stringify(receipt,null,2)+"\n");
console.log(JSON.stringify(receipt));
