"""Materialize GPT01 research-only models at exact commit, replace Q102 input generator only.
No production source edits, no external network, no order or account IO.
"""
import argparse,hashlib,json,subprocess
from pathlib import Path
PIN="f49ec41c537eb8b4aec3c1b0f84e840381a290e4"
P91_SHA="8f0a836bdd5b0a73bd5bd07b7ae5b6e1fd521015baa02c289a6c6e71e7850255"
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(p):return subprocess.check_output(["git","show",PIN+":"+p])
def new_or_exact(p,b):
    p.parent.mkdir(parents=True,exist_ok=True)
    if p.exists():
        if p.read_bytes()!=b:raise ValueError("existing different model:"+str(p))
    else:
        with p.open("xb") as f:f.write(b)
def replace_one(s,old,new):
    if s.count(old)!=1:raise ValueError("peer model contract changed: "+old[:80])
    return s.replace(old,new)
def adapt_q102(s):
    # Replace the whole original synthetic generator; keep the native decision/exit loop.
    start=s.index("function rng(")
    end=s.index("type Outcome=",start)
    s=s[:start]+'''function generate(reg:typeof regimes[number],seed:number){
 const common=process.env.GPT03_COMMON_TAPE,addon=process.env.GPT03_COMMON_ADDON;
 assert.ok(common&&addon,"COMMON_MARKET_AND_PREHISTORY_REQUIRED");
 const manifestBytes=readFileSync(join(common,"aligned-manifest.json"));
 const manifest=JSON.parse(manifestBytes.toString("utf8"));
 const pre=JSON.parse(readFileSync(join(addon,"prehistory-manifest.json"),"utf8"));
 const hash=(b:Buffer)=>createHash("sha256").update(b).digest("hex");
 assert.equal(hash(manifestBytes),pre.commonManifestSha256);
 assert.equal(manifest.seed,202611272401);assert.equal(seed,manifest.seed);
 assert.equal(manifest.start,START);assert.equal(manifest.end,END);
 assert.equal(pre.prefixStart,T);assert.equal(pre.start,START);assert.equal(pre.end,END);
 assert.equal(pre.fundingPolicy,"SYNTHETIC_NO_FUNDING_BY_DESIGN");
 const c=pre.cases.find((x:any)=>x.regime===reg[0]);assert.ok(c);
 const quality={} as Record<Sym,Quality102Candle[]>,m5={} as Record<Sym,Float64Array>;
 for(const sym of syms){
  const a=c.q102.find((x:any)=>x.symbol===sym),b=manifest.results.find((x:any)=>x.symbol===sym&&x.case===reg[0]);
  assert.ok(a&&b);assert.equal(a.commonSha256,b.sha256);
  const qb=readFileSync(join(addon,a.path)),mb=readFileSync(join(common,b.path));
  assert.equal(hash(qb),a.sha256);assert.equal(hash(mb),b.sha256);
  const h=gunzipSync(qb).toString("utf8").trim().split("\\n").map(l=>JSON.parse(l) as number[]);
  const m=JSON.parse(gunzipSync(mb).toString("utf8"));assert.equal(m.startM,manifest.dataStart);assert.equal(h.length,N);
  const off=(START-m.startM)/M;assert.equal(m.m.length-off,365*288);
  const mm=new Float64Array(365*288*5);
  for(let i=0;i<365*288;i++){const r=m.m[i+off];assert.ok(r.length===5&&r.every(Number.isFinite));mm.set(r,5*i);}
  for(let i=0;i<h.length;i++){const r=h[i];assert.equal(r[0],T+i*H);assert.equal(r[6],r[0]+H-1);assert.ok(r.every(Number.isFinite));}
  quality[sym]=h.map(r=>({timestampMs:r[0],open:r[1],high:r[2],low:r[3],close:r[4],baseVolume:r[5],quoteVolume:r[7]}));m5[sym]=mm;
 }
 return {quality,m5};
}
'''+s[end:]
    s=replace_one(s,'import {gzipSync} from "node:zlib";','import {gzipSync,gunzipSync} from "node:zlib";\nimport {join} from "node:path";')
    s=replace_one(s,'from "./gpt01-q102-rolling-cache/v4"','from "./gpt03-peer-q102-cache/v4"')
    s=replace_one(s,'const regimes=[["BULL",.005,.035],["BEAR",-.006,.06],["RANGE",0,.04],["REVERSAL",.006,.06]] as const;', 'const regimes=[["BULL"],["BULL_PULLBACK"],["BEAR"],["RANGE"],["SQUEEZE"],["REVERSAL"]] as const;')
    s=replace_one(s,'const x=generate(reg,2026112901+i);','const x=generate(reg,202611272401);')
    s=replace_one(s,'rows.push({regime:reg[0],seed:2026112901+i,counts,decisions,parityChecks});','rows.push({regime:reg[0],seed:202611272401,counts,decisions,parityChecks});')
    # Resume is safe only with matching exact common/addon input identity.
    s=replace_one(s,'const checkpoint=output+"."+reg[0]+".monthly";','const identity=createHash("sha256").update(readFileSync(join(process.env.GPT03_COMMON_TAPE!,"aligned-manifest.json"))).update(readFileSync(join(process.env.GPT03_COMMON_ADDON!,"prehistory-manifest.json"))).digest("hex");\n const checkpoint=output+"."+reg[0]+"."+identity+".monthly";')
    # Keep parity assertions and screening unchanged. Replace only local research paths in output receipts.
    s=s.replace("scripts/research/gpt01-q102-rolling-annual-synthetic.ts","scripts/research/gpt03-q102-common-model.ts").replace("scripts/research/gpt01-q102-rolling-cache/","scripts/research/gpt03-peer-q102-cache/")
    s=replace_one(s,'status:"Q102_FULL_UNIVERSE_ROLLING_225D_ANNUAL_SYNTHETIC_NECESSARY_SCREEN_MODEL"','status:"Q102_COMMON_MARKET_ROLLING_225D_ANNUAL_SYNTHETIC_NECESSARY_SCREEN_MODEL"')
    s=s.replace("Original generator extended to 225-day warmup and 365 days, exact configured 20-symbol universe, original 4 regimes/seeds; added alt volatility factor fixed to 1.4.","GPT03 SHA-pinned common evaluation tape and independent RANGE synthetic prehistory, exact configured 20-symbol universe and six common regimes, seed 202611272401; no evaluated OHLCV generated by this runner.")
    return s
def main():
    files={}
    p="scripts/research/gpt01-p91-annual-model.ts";b=blob(p)
    if sha(b)!=P91_SHA:raise ValueError("P91 model drift")
    new_or_exact(Path("scripts/research/gpt03-p91-peer-model.ts"),b)
    files[p]={"sourceSha256":sha(b),"outputSha256":sha(b),"output":"scripts/research/gpt03-p91-peer-model.ts"}
    for n in ("v1.ts","v4.ts"):
        p="scripts/research/gpt01-q102-rolling-cache/"+n;b=blob(p);out="scripts/research/gpt03-peer-q102-cache/"+n
        new_or_exact(Path(out),b);files[p]={"sourceSha256":sha(b),"outputSha256":sha(b),"output":out}
    p="scripts/research/gpt01-q102-rolling-annual-synthetic.ts";b=blob(p)
    out="scripts/research/gpt03-q102-common-model.ts";adapted=adapt_q102(b.decode("utf8")).encode("utf8")
    new_or_exact(Path(out),adapted)
    files[p]={"sourceSha256":sha(b),"outputSha256":sha(adapted),"output":out}
    doc={"schema":"gpt03-peer-model-materialization/v1","peerCommit":PIN,"baseCommit":BASE,"orderAuthority":False,"files":files,"limits":["P91 exact byte copy. Q102 only external tape input, six regime IDs, seed, receipt paths and input identity changed; original screening, parity and exit routines retained.","Derived cache is GPT01 research code, not native runtime authorization. No source equivalence certified by materialization alone."]}
    new_or_exact(Path("docs/research/gpt03-data-infrastructure/peer-model-materialization.json"),(json.dumps(doc,indent=2,sort_keys=True)+"\n").encode())
    print(json.dumps(doc,indent=2),flush=True)
if __name__=="__main__":main()
