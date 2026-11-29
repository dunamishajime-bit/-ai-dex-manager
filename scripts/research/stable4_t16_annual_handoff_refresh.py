"""Refresh the immutable T16 annual union and verify aligned synthetic receipts.
No trades selected; source coverage and uncertain sizing remain explicit."""
import collections,gzip,hashlib,json,math,pathlib,subprocess,sys
from stable4_t16_annual_handoff_audit import BASE,BRANCHES,START,END,H,M,P1,P2,P3,git,sha
DOC=pathlib.Path("docs/research")
def main(out):
    out.mkdir(exist_ok=False)
    refs={k:git("rev-parse","origin/"+b).decode().strip() for k,b in BRANCHES.items()}
    old=json.loads((DOC/"STABLE4_T16_ANNUAL_HANDOFF_20261129.json").read_bytes())
    raw=(DOC/"STABLE4_T16_ANNUAL_CANDIDATE_UNION_20261129.jsonl.gz").read_bytes()
    assert sha(raw)==old["candidateTape"]["sha256"]
    union=[json.loads(l) for l in gzip.decompress(raw).splitlines()]
    pins={};paths={}
    for k,c in refs.items():
        subprocess.check_call(["git","merge-base","--is-ancestor",old["peerCommits"][k],c])
        diff=git("diff","--name-status",BASE,c).decode().splitlines()
        assert all(l.startswith("A\t") for l in diff)
        paths[k]={l.split("\t",1)[1] for l in diff}
    for i,k in enumerate(refs):
        for q in list(refs)[i+1:]:assert not paths[k]&paths[q]
    def blob(k,p):
        b=git("show",refs[k]+":"+p);pins[k+"/"+p]={"sha256":sha(b),"bytes":len(b)};return b
    def obj(k,p):return json.loads(blob(k,p))
    def gz(k,p):return json.loads(gzip.decompress(blob(k,p)))
    for k,p in old["inputPins"].items():
        peer,f=k.split("/",1);assert sha(blob(peer,f))==p["sha256"],k
    v4=gz("gpt01",P1+"v4-exit/T03-independent-model-exits.json.gz")
    assert v4["orderAuthority"] is False and v4["venueFillCertified"] is False
    m={x["key"]:x for x in v4["models"]};assert len(m)==1464
    parity=collections.Counter()
    for c in union:
        if c["runner"]!="V4":continue
        k=c["source"]["entry"]["key"];x=m[k];assert x["candidate"]==c["source"]["entry"]["candidate"] and x["entryTs"]==c["entryTs"]
        prior=c["source"].get("independentModel")
        if prior:
            if all(prior.get(k)==x.get(k) for k in ("entryPrice","exitTs","exitPrice")):parity["exactPriceClock"]+=1
            else:
                parity["differentPriceOrClock"]+=1;c["source"]["r21ParityConflict"]=True
        c["source"]["v4IndependentModel"]=x
        if c["status"]=="LATE_OBSERVATION_BLOCK":assert x["entryPrice"] is None
        elif c["source"].get("r21ParityConflict"):c["status"]="R21_EXIT_MODEL_CONFLICT"
        elif x["exitTs"] is None:c["status"]="MODEL_TERMINAL_OR_UNRESOLVED"
        else:
            assert x["entryTs"]<x["exitTs"]<END and x["entryPrice"]>0 and x["exitPrice"]>0
            c["status"]="MODEL_EXIT_AVAILABLE"
    p91=gz("gpt01",P1+"p91/T04-candidates-and-exits.json.gz")
    q=gz("gpt01",P1+"q102/T05-annual-clock-candidates.json.gz")
    assert p91["orderAuthority"] is False and q["orderAuthority"] is False
    assert [d["decisionTs"] for d in p91["decisions"]]==[t+M for t in range(START,END,H)]
    assert [d["t"] for d in q["decisions"]]==list(range(START,END,H))
    for x in p91["models"]:
        r=x["review"];t=x["entryTs"];assert r["modelEntryEarliestTs"]==t and x["entryPrice"]>0
        assert math.isclose(sum(z["fraction"] for z in x["exits"]),1,abs_tol=1e-9)
        assert all(t<z["ts"]<END and z["price"]>0 for z in x["exits"])
        union.append({"runner":"PENGU","symbol":r["symbol"],"route":r["route"],"side":"LONG" if r["side"]==1 else "SHORT","entryTs":t,"requestedGross":.5 if r["route"]=="RECOVERY_V8" else r["gross"],"status":"MODEL_EXIT_AVAILABLE","source":{"independentModel":x,"sizingNote":"Recovery V8 initial .5 per GPT01 summary; partial quantity lifecycle required."},"orderAuthority":False})
    for x in q["candidateModels"]:
        r=x["signal"];t=x["entryTs"];assert r["referenceTs"]==t
        union.append({"runner":"Q102","symbol":r["symbol"],"route":r.get("variant") or r["family"],"side":"LONG" if r["side"]==1 else "SHORT","entryTs":t,"requestedGross":r["requestedGross"],"status":"Q102_"+x["status"],"source":{"independentModel":x,"entryTsMeaning":"H1 decision; actual modelEntryTs kept separately; funding not joined"},"orderAuthority":False})
    assert len(union)==2465
    keys=[(c["runner"],c["symbol"],c["route"],c["side"],c["entryTs"]) for c in union];assert len(set(keys))==len(keys)
    assert all(START<=c["entryTs"]<END and c["orderAuthority"] is False for c in union)
    union.sort(key=lambda c:(c["entryTs"],c["runner"],c["symbol"],c["route"],c["side"]))
    data="".join(json.dumps(c,separators=(",",":"),allow_nan=False)+"\n" for c in union).encode()
    dest=out/"union.jsonl.gz";dest.write_bytes(gzip.compress(data,mtime=0,compresslevel=9))
    a=obj("gpt03",P3+"synthetic-gpt01-gpt02-aligned-manifest.json")
    three=obj("gpt03",P3+"three-way-synthetic-market-audit.json")
    b=obj("gpt02","docs/research/gpt02-secondary-20261129/gpt01-aligned-market-manifest.json")
    bt=obj("gpt02","docs/research/gpt02-secondary-20261129/gpt01-aligned-tapes-manifest.json")
    assert three["commonManifestSha256"]==pins["gpt03/"+P3+"synthetic-gpt01-gpt02-aligned-manifest.json"]["sha256"]
    assert three["gpt02Commit"]==refs["gpt02"]
    for z in (a,b,bt,three):assert (z["start"],z["end"],z["seed"])==(START,END,202611272401)
    assert a["fundingPolicy"]==b["fundingPolicy"]==bt["fundingPolicy"]=="SYNTHETIC_NO_FUNDING_BY_DESIGN"
    assert a["warmupDays"]==b["warmupDays"]==bt["warmupDays"]==10
    assert a["generatorSha256"]==b["generatorSha256"]
    bm={x["regime"]:x for x in b["files"]};tm={x["file"].removesuffix(".json"):x for x in bt["manifest"]}
    for r in three["regimes"]:
        k=r["regime"];assert r["gpt02FileSha256"]==bm[k]["sha256"]==tm[k]["marketSha256"]
        assert r["gpt01ExactSymbols"]==14 and r["gpt02ExactSymbols"]==8
    local=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129"/"gpt03"/"synthetic-gpt01-gpt02-aligned-v2"
    assert sha((local/"aligned-manifest.json").read_bytes())==three["commonManifestSha256"]
    # Independently check the local shared BTC M5 and H1 and all 38 per-case JSON sources.
    checks=0
    for r in a["results"]:
        f=local/r["path"];assert sha(f.read_bytes())==r.get("sha256",r.get("peerSha256")),(r["path"],r.keys());checks+=1
    clocks=collections.Counter(c["entryTs"] for c in union)
    report={"schema":"stable4-t16-annual-handoff-v2","status":"SIX_RUNNER_CANDIDATE_UNION_NOT_PORTFOLIO_BT","base":BASE,"peerCommits":refs,"annualWindow":[START,END],"annualPeriodAligned":True,"syntheticDataAligned":True,"syntheticReplayComplete":False,"alignedSynthetic":{"regimes":a["regimes"],"seed":a["seed"],"warmupDays":10,"symbols":len(a["symbols"]),"manifestSha256":three["commonManifestSha256"],"peerAuditVerifiedFiles":three["verifiedFiles"],"localJsonHashesChecked":checks},"candidateRows":len(union),"statusCounts":dict(collections.Counter(c["runner"]+"/"+c["status"] for c in union)),"r21ExitParity":dict(parity),"multiCandidateClocks":sum(n>1 for n in clocks.values()),"candidateTape":{"sha256":sha(dest.read_bytes()),"decodedSha256":sha(data)},"inputPins":pins,"q102ClockStatus":dict(collections.Counter(d["status"] for d in q["decisions"])),"penguClockStatus":dict(collections.Counter(d["status"] for d in p91["decisions"])),"v52CoverageRows":old["v52CoverageRows"],"orderAuthority":False,"currentNativeBtComplete":False,"officialFillsCertified":False,"limitations":["Synthetic market alignment is not synchronized candidate replay. Q102 requires 225-day history, only 10-day warmup supplied. V52 L2 unavailable.","Annual public inputs are old archives, not all rerun on final public-v4. PENGU partial exits require stateful allocation; Q102 funding and delayed M5 alignment must be connected. HYPE sizing and IDLE history unresolved. No shared wallet results."]}
    (out/"summary.json").write_bytes((json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print(json.dumps({k:report[k] for k in ("candidateRows","statusCounts","r21ExitParity","multiCandidateClocks","alignedSynthetic","q102ClockStatus")},indent=2),flush=True)
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
