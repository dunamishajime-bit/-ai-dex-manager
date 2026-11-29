"""Publish immutable synthetic-only P91/Q102 handoff; re-audit original bytes and preserve every decision."""
import argparse,collections,gzip,hashlib,json,shutil
from pathlib import Path
if __package__:
    from .stable4_gpt03_audit_p91_common import audit as p91_audit
    from .stable4_gpt03_audit_q102_common import audit as q102_audit
else:
    from stable4_gpt03_audit_p91_common import audit as p91_audit
    from stable4_gpt03_audit_q102_common import audit as q102_audit
START=1759276800000;END=1790812800000;H=3600000;M=300000
REGIMES=("BULL","BULL_PULLBACK","BEAR","RANGE","SQUEEZE","REVERSAL")
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
EVIDENCE="343da169502bd19337e1bf8e4ca272c1c1c59f35"
GPT01="f01f3c6aed3fa35b7541178f74dfc4d7c4b884b0"
GPT02="6b3f0dc6129f57f5fde73862b1297eda7170951c"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def require(c,msg):
    if not c:raise ValueError(msg)
def read(p):return json.loads(p.read_bytes())
def readgz(p):
    with gzip.open(p,"rt",encoding="utf8") as f:return json.load(f)
def gz(p,v):
    b=(json.dumps(v,separators=(",",":"),ensure_ascii=False,allow_nan=False)+"\n").encode()
    with p.open("xb") as f:
        with gzip.GzipFile(filename="",fileobj=f,mode="wb",mtime=0,compresslevel=9) as g:g.write(b)
    require(readgz(p)==v,"gzip roundtrip")
def entry_index(p,q,reg):
    rows=[]
    for x in p["models"]:
        r=x["review"];t=r["decisionTs"]
        require(r["sourceCutoffTs"]==t-M-H and r["modelEntryEarliestTs"]==x["entryTs"]==t,"P91 decision clock")
        rows.append({"runner":"PENGU","regime":reg,"id":x["id"],"symbol":r["symbol"],"side":r["side"],"route":r["route"],"decisionTs":t,"sourceCutoffTs":r["sourceCutoffTs"],"earliestEntryTs":x["entryTs"],"requestedGrossResearch":r["gross"],"modeledStrictGross":1.0,"status":x["status"],"entryPrice":x["entryPrice"],"exits":x["exits"],"cooldownUntilTs":x["cooldownUntilTs"],"observedThrough":x["observedThrough"]})
    for x in q:
        s=x.get("signal")
        if not s or not s["side"]:continue
        t=x["decisionTs"];e=x["exit"]
        require(s["dataCutoffTs"]==t-H and s["referenceTs"]==t,"Q102 decision clock")
        if e.get("modelEntryTs") is not None:require(e["modelEntryTs"]==t+M,"Q102 entry clock")
        rows.append({"runner":"Q102","regime":reg,"id":str(t),"symbol":s["symbol"],"side":s["side"],"route":s["family"],"variant":s.get("variant"),"decisionTs":t,"sourceCutoffTs":s["dataCutoffTs"],"earliestEntryTs":t+M,"requestedGrossResearch":s["requestedGross"],"status":e["status"],"entryPrice":e.get("entryPrice"),"exits":[{"ts":e["exitTs"],"price":e["exitPrice"],"fraction":1,"reason":e["reason"]}] if e.get("exitTs") is not None else [],"observedThrough":e.get("observedThrough"),"hardStop":s.get("hardStop"),"maxHoldHours":s.get("maxHoldHours"),"exitPolicy":s.get("exitPolicy")})
    require(len({(r["runner"],r["id"]) for r in rows})==len(rows),"duplicate candidate")
    require(all(START<=r["earliestEntryTs"]<END for r in rows),"entry outside evaluation")
    return sorted(rows,key=lambda r:(r["earliestEntryTs"],r["runner"],r["id"]))
def main():
    p=argparse.ArgumentParser();p.add_argument("--root",type=Path,required=True);p.add_argument("--docs",type=Path,required=True);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    root,docs,out=a.root,a.docs,a.output
    common=root/"synthetic-gpt01-gpt02-aligned-v2";addon=root/"synthetic-common-prehistory-v1"
    cm=common/"aligned-manifest.json";am=addon/"prehistory-manifest.json"
    csha,asha=sha(cm),sha(am)
    require(csha=="b72fc1d54d524f94656b7ea7181f4703d1787b34d056e7445b4c06cb7d21dcd0","common manifest drift")
    require(asha=="a184d0b574444d4a4066297f2da4e0f1c4835e088226fbfe67c884ad49aa120e","prehistory drift")
    identity=hashlib.sha256(cm.read_bytes()+am.read_bytes()).hexdigest()
    out.mkdir(parents=True,exist_ok=False);cases=[];allrows=[];checked=0
    for reg in REGIMES:
        pd=root/"p91-common-replay-v1"/reg;cp=root/"q102-common-replay-v1"/f"{reg}.json.{reg}.{identity}.monthly";qw=root/"q102-common-wallet-v1"/reg
        pa=docs/f"p91-common-{reg}-audit.json";qa=docs/f"q102-common-{reg}-audit.json"
        pr=p91_audit(pd,addon,reg);qr=q102_audit(cp,qw,addon,common,reg)
        require(pr==read(pa) and qr==read(qa),"previous audit disagreement "+reg)
        checked+=len(pr["files"])+len(qr["files"])
        pp=pd/"T04-candidates-and-exits.json.gz";pv=readgz(pp)
        require(all(r["decisionTs"]==START+i*H+M for i,r in enumerate(pv["decisions"])),"P91 annual clocks")
        months=[read(f) for f in sorted(cp.glob("????-??.json"))];rows=[r for v in months for r in v["records"]]
        require(len(months)==12 and len(rows)==8760,"Q102 annual clocks")
        dest=out/reg;dest.mkdir()
        pcopy=dest/"PENGU-candidates-and-decisions.json.gz";shutil.copyfile(pp,pcopy);require(sha(pp)==sha(pcopy),"P91 copy")
        qcopy=dest/"Q102-monthly-decisions-and-exits.json.gz";gz(qcopy,{"schema":"gpt03-q102-common-months/v1","regime":reg,"sourceMonthlyFiles":[f for f in qr["files"] if f["role"]=="decision"],"months":months,"orderAuthority":False})
        idx=entry_index(pv,rows,reg)
        pc=[r for r in idx if r["runner"]=="PENGU"];qc=[r for r in idx if r["runner"]=="Q102"]
        require(len(pc)==pr["candidateCount"] and len(qc)==qr["candidateCount"],"candidate totals")
        common_clocks=sorted({r["earliestEntryTs"] for r in pc}&{r["earliestEntryTs"] for r in qc})
        allrows.extend(idx)
        cases.append({"regime":reg,"candidateCounts":{"PENGU":len(pc),"Q102":len(qc)},"decisionClocks":{"PENGU":8760,"Q102":8760},"nativeQ102ParityClocks":qr["nativeParityClocks"],"sameEarliestEntryClocks":len(common_clocks),"sameEarliestEntryTs":common_clocks,"auditReceipts":{"PENGU":{"path":pa.name,"sha256":sha(pa)},"Q102":{"path":qa.name,"sha256":sha(qa)}},"files":[{"path":x.relative_to(out).as_posix(),"sha256":sha(x),"bytes":x.stat().st_size} for x in (pcopy,qcopy)],"standaloneChecks":{"PENGU":pr["checks"],"Q102":qr["checks"]}})
        print(reg,len(pc),len(qc),"same-clock",len(common_clocks),flush=True)
    ix=out/"common-candidate-reference-index.json.gz";gz(ix,{"schema":"gpt03-common-candidate-reference-index/v1","orderAuthority":False,"rows":allrows})
    d={"schema":"gpt03-common-synthetic-integration-handoff/v1","baseSourceCommit":BASE,"immutableEvidenceCommit":EVIDENCE,"peerHandoffs":{"GPT01":{"commit":GPT01,"path":"docs/research/stable4-dd30-gpt01/handoff/handoff-manifest.json"},"GPT02":{"commit":GPT02,"path":"docs/research/gpt02-secondary-20261129/GPT04-HANDOFF.md"}},"periodUtc":[START,END],"seed":202611272401,"prehistorySeed":202611272404,"commonManifestSha256":csha,"prehistoryManifestSha256":asha,"initialCapitalJPY":10000,"feeBps":[10,30],"sizing":["FIXED_INITIAL","CURRENT_EQUITY"],"riskContract":{"cryptoGrossCap":3.0,"stockGrossCap":4.0,"totalGrossCap":4.25,"runnerDrawdownNewEntryStop":0.3},"verifiedOriginalEvidenceFiles":checked,"candidateCount":len(allrows),"candidateIndex":{"path":ix.name,"sha256":sha(ix),"bytes":ix.stat().st_size},"cases":cases,"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"sharedWalletComplete":False,"rules":["Replace GPT01 older non-common PENGU/Q102 artificial evidence only, not historical or adopted code. Same evaluation data as GPT01 V4/R21 and GPT02 secondary tapes; prehistory extension is separate synthetic design.","Use all decisions and independent candidates/exits, not standalone admission. Recompute sizing, occupancy, priority, pending, cumulative per-runner DD and total Gross in shared wallet. Do not add standalone R21 to V4 or sum standalone balances.","Same earliest entry clock is only a collision candidate, not proof of an allocation conflict. No synthetic funding by design.","PENGU strict gross 1.0x, Q102 candidate gross source values retained, no silent forced 1x or source changes. Preserve every partial/unknown/open lifecycle.","Q102 native necessary-condition screening and sampled cache parity, not all-clock original selector equivalence. P91 independent venue OHLC stress is not the same common baseline.","V52 stress overlay separate from zero-basis control; annual real L2 remains unavailable. Official fill/MTM and historical Q102 coverage remain incomplete."]}
    (out/"handoff-manifest.json").write_text(json.dumps(d,indent=2,sort_keys=True)+"\n",encoding="utf8",newline="\n")
    print("VERIFIED",checked,"candidate",len(allrows),"regimes",len(cases),flush=True)
if __name__=="__main__":main()
