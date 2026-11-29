// Reproduce pre-existing PENGU/Q102 synthetic generator OHLCV exactly.
import {mkdirSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
const [out]=process.argv.slice(2);
if(!out)throw Error('output required');
const H=3600000,M=300000,T=Date.UTC(2025,0,1),N=280*24;
const regimes=[["BULL",.005,.035],["BEAR",-.006,.06],["RANGE",0,.04],["REVERSAL",.006,.06]];
const syms=["BTCUSDT","PENGUUSDT","SOLUSDT","ETHUSDT"];
function rng(seed){let s=seed>>>0;return()=>{s=(s+0x6D2B79F5)>>>0;let t=Math.imul(s^s>>>15,s|1);t^=t+Math.imul(t^t>>>7,t|61);return ((t^t>>>14)>>>0)/4294967296;};}
for(const [i,reg] of regimes.entries()){
 const r=rng(2026112901+i),norm=()=>Math.sqrt(-2*Math.log(Math.max(1e-12,r())))*Math.cos(2*Math.PI*r());
 const shared=Array.from({length:N*12},norm);
 const dest=join(out,reg[0]);mkdirSync(dest,{recursive:true});
 for(const [idx,sym] of syms.entries()){
  const bin=Buffer.alloc(N*12*7*8),aster=Buffer.alloc(N*12*7*8);let bp=100,ap=100;
  for(let h=0;h<N;h++)for(let j=0;j<12;j++){
   const k=h*12+j,t=T+h*H+j*M,drift=reg[0]==="REVERSAL"&&h>=N/2?-.009:reg[1];
   const vol=reg[2]*[.8,1.8,1.4,1.1][idx];
   const ret=drift/288+vol/Math.sqrt(288)*(.65*shared[k]+Math.sqrt(1-.65**2)*norm());
   const o=bp,c=o*Math.exp(ret),w=Math.abs(norm())*vol/Math.sqrt(288)*.4;
   const high=Math.max(o,c)*Math.exp(w),low=Math.min(o,c)*Math.exp(-w),v=Math.exp(7+.65*norm());bp=c;
   const x=ap,y=x*Math.exp(ret+.0006*norm()),z=w*.9,hi=Math.max(x,y)*Math.exp(z),lo=Math.min(x,y)*Math.exp(-z);
   const v2=v*Math.exp(.2*norm());ap=y;
   for(const [buf,row] of [[bin,[t,o,high,low,c,v,t+M-1]],[aster,[t,x,hi,lo,y,v2,t+M-1]]])for(let col=0;col<7;col++)buf.writeDoubleLE(row[col],(k*7+col)*8);
  }
  writeFileSync(join(dest,"BINANCE-"+sym+".f64"),bin,{flag:"wx"});writeFileSync(join(dest,"ASTER-"+sym+".f64"),aster,{flag:"wx"});
 }
}
