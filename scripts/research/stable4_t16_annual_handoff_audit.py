"""T16 immutable peer handoff audit and annual candidate union.
No allocation, no inferred missing entries, no official fills or execution authority.
"""
import collections,datetime as dt,gzip,hashlib,json,math,pathlib,subprocess,sys
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
BRANCHES={"gpt01":"research/stable4-dd30-gpt01-core-runners","gpt02":"research/stable4-dd30-gpt02-secondary-runners","gpt03":"research/stable4-dd30-gpt03-data-infrastructure"}
START,END=1759276800000,1790812800000
H=3600000;M=300000
P1="docs/research/stable4-dd30-gpt01/"
P2="docs/research/gpt02-secondary-20261129/integration-tapes/"
P3="docs/research/gpt03-data-infrastructure/"
def git(*args):return subprocess.check_output(["git",*args])
def sha(b):return hashlib.sha256(b).hexdigest()
def ts(s):return int(dt.datetime.fromisoformat(s.replace("Z","+00:00")).timestamp()*1000)
def main(out,refs):
    out.mkdir(exist_ok=False)
    pins={};deltas={};paths={}
    for r,commit in refs.items():
        assert len(commit)==40
        subprocess.check_call(["git","merge-base","--is-ancestor",BASE,commit])
        diff=git("diff","--name-status",BASE,commit).decode().splitlines()
        assert all(line.startswith("A\t") for line in diff),(r,"BASELINE_MUTATION",diff)
        paths[r]={line.split("\t",1)[1] for line in diff};deltas[r]=len(diff)
    for i,r in enumerate(refs):
        for q in list(refs)[i+1:]:assert not paths[r]&paths[q],(r,q,paths[r]&paths[q])
    def blob(r,p):
        b=git("show",refs[r]+":"+p);pins[r+"/"+p]={"sha256":sha(b),"bytes":len(b)};return b
    def obj(r,p):return json.loads(blob(r,p))
    def gzobj(r,p):return json.loads(gzip.decompress(blob(r,p)))
    r21=gzobj("gpt01",P1+"T02-candidates-and-independent-model-exits.json.gz")
    assert r21["orderAuthority"] is False and r21["venueFillCertified"] is False
    assert [d["ts"] for d in r21["decisions"]]==list(range(START,END,H))
    v4=gzobj("gpt01",P1+"v4-entry/T03-unique-candidates.json.gz")
    assert v4["orderAuthority"] is False
    v4summary=obj("gpt01",P1+"v4-entry/T03-entry-summary.json")
    assert v4summary["clocks"]==8760
    assert len(v4["candidates"])==v4summary["uniqueCandidates"]
    # Verify monthly observation artifacts, not merely unique candidate output.
    for m in v4summary["months"]:
        raw=blob("gpt01",P1+"v4-entry/"+m["file"]);assert sha(raw)==m["sha256"]
    def key(sym,route,side,t):return (sym,route,side,t)
    rmap={key(c["candidate"]["symbol"],c["candidate"]["route"],c["candidate"]["side"],c["candidate"]["ts"]):c for c in r21["models"]}
    assert len(rmap)==len(r21["models"])
    vmap={key(c["candidate"]["symbol"],c["candidate"]["route"],c["candidate"]["effectiveSide"],c["entryEligibleTs"]):c for c in v4["candidates"]}
    assert len(vmap)==len(v4["candidates"])
    v4r={k for k in vmap if k[1].startswith("R21_")}
    assert v4r==set(rmap),"R21_HANDOFF_DISAGREES_WITH_V4"
    union=[];counts=collections.Counter()
    def add(r,sym,route,side,at,gross,status,detail):
        assert START<=at<END and isinstance(at,int) and at%M==0
        assert side in ("LONG","SHORT")
        if gross is not None:assert math.isfinite(gross) and gross>0
        union.append({"runner":r,"symbol":sym,"route":route,"side":side,"entryTs":at,"requestedGross":gross,"status":status,"source":detail,"orderAuthority":False})
        counts[r+"/"+status]+=1
    for k,c in vmap.items():
        sym,route,side,t=k
        if route.startswith("R21_"):
            m=rmap[k]
            status="MODEL_EXIT_AVAILABLE" if m["exitTs"] is not None and m["entryPrice"] is not None and m["exitTs"]<END else "MODEL_TERMINAL_OR_UNRESOLVED"
            for f in m["funding"]:assert t<f["ts"]<(m["exitTs"] or m["observedThrough"])
            add("V4",sym,route,side,t,c["candidate"]["requestedGross"],status,{"entry":c,"independentModel":m})
        else:
            status="LATE_OBSERVATION_BLOCK" if not c["firstObservedAtEligibleClock"] else "EXIT_REPLAY_PENDING"
            add("V4",sym,route,side,t,c["candidate"]["requestedGross"],status,{"entry":c})
    manifest=obj("gpt02",P2+"manifest.json");assert manifest["sourceSha"]==BASE and manifest["orderAuthority"] is False
    tapes={};file_counts={}
    for f in manifest["files"]:
        b=blob("gpt02",P2+f["file"]);assert len(b)==f["bytes"] and sha(b)==f["gzipSha256"]
        d=gzip.decompress(b);assert sha(d)==f["decodedSha256"]
        if not f["transformed"]:assert sha(d)==f["originalSha256"]
        rows=[json.loads(z) for z in d.splitlines() if z.strip()]
        assert len(rows)==f["sourceRows"];file_counts[f["file"]]=len(rows)
        if f["file"].startswith("V52-"):
            assert len(rows)==105120
            assert all(x["nativeDecision"] is None and x["modelFill"] is None and x["officialFill"] is None for x in rows)
            assert all(ts(x["utc"])==START+i*M for i,x in enumerate(rows))
        elif "observations" not in f["file"]:tapes[f["file"]]=rows
    for r in ("IDLE","FET","HYPE"):
        c=tapes[r+"-candidates.jsonl.gz"];f=tapes["funding-v1-"+r+"-funding.jsonl.gz"]
        fm={(x["symbol"],x["entryTs"]):x for x in f};assert len(c)==len(fm)
        for x in c:
            y=fm[(x["symbol"],x["entryTs"])];assert y["officialFill"] is None and y["status"]=="PUBLIC_RATE_MODEL"
            assert x["side"]==y["side"] and y["entryTs"]<y["exitTs"]
            assert all(y["entryTs"]<z["atMs"]<y["exitTs"] for z in y["fundingEvents"])
            status="MODEL_EXIT_AVAILABLE"
            if r=="IDLE":
                if not x["r26"]["retained"]:status="R26_FILTERED"
                elif x["latestGate"].get("retained") is not True:status="R26_HISTORY_UNVERIFIED"
            elif r=="HYPE":status="HYPE_SIZING_UNVERIFIED"
            if y["exitTs"]>=END and status=="MODEL_EXIT_AVAILABLE":status="MODEL_TERMINAL_OR_UNRESOLVED"
            add(r,x["symbol"],x["route"],x["side"],x["entryTs"],x.get("requestedGross"),status,{"entry":x,"modelFundingAndExit":y})
    assert len({(x["runner"],x["symbol"],x["route"],x["side"],x["entryTs"]) for x in union})==len(union)
    union.sort(key=lambda x:(x["entryTs"],x["runner"],x["symbol"],x["route"],x["side"]))
    byclock=collections.Counter(x["entryTs"] for x in union)
    p=out/"annual-candidate-union.jsonl.gz"
    raw="".join(json.dumps(x,separators=(",",":"),allow_nan=False)+"\n" for x in union).encode()
    p.write_bytes(gzip.compress(raw,compresslevel=9,mtime=0))
    public=obj("gpt03",P3+"data-manifest-final.json");synthetic=obj("gpt03",P3+"synthetic-manifest.json")
    assert public["window"]==[START,END] and public["orderAuthority"] is False
    assert synthetic["orderAuthority"] is False
    syn1=obj("gpt01",P1+"synthetic/BULL-202611272401/T02-summary.json")
    syn2=obj("gpt02","docs/research/gpt02-secondary-20261129/synthetic-wallet-summary.json")
    report={"schema":"stable4-t16-annual-handoff-audit/v1","status":"PARTIAL_CANDIDATE_UNION_NOT_PORTFOLIO_BT","base":BASE,"peerCommits":refs,"annualWindow":[START,END],"annualPeriodAligned":True,"syntheticAligned":False,"syntheticScopes":{"gpt01":syn1["scenario"],"gpt02":syn2["scope"],"gpt03":{"period":synthetic["period"],"seed":synthetic["seed"]}},"baselineChanges":0,"crossPeerFileConflicts":0,"addedFiles":deltas,"inputPins":pins,"gpt02VerifiedFiles":file_counts,"candidateRows":len(union),"candidateStatusCounts":dict(counts),"r21Deduplicated":len(rmap),"distinctCandidateClocks":len(byclock),"multiCandidateClocks":sum(n>1 for n in byclock.values()),"maxCandidatesAtClock":max(byclock.values()),"candidateTape":{"sha256":sha(p.read_bytes()),"decodedSha256":sha(raw),"bytes":p.stat().st_size},"v52CoverageRows":sum(v for k,v in file_counts.items() if k.startswith("V52-")),"missingRunners":["PENGU","Q102"],"currentNativeBtComplete":False,"officialFillsCertified":False,"orderAuthority":False,"limitations":["V4 non-R21 exits not available; one late observation cannot enter retroactively.","HYPE requested gross unavailable in source tape; no assumed value. IDLE latest TAO history unknown remains blocked.","V52 coverage rows are unknown native decisions, not zero opportunities. PENGU/Q102 latest full annual tapes missing.","Same annual window is not proof of identical raw market sources. GPT03 latest public archive is not signed fills; new coverage needs replays.","Synthetic periods/seeds differ; no cross-tape synthetic union permitted. No annual capital allocation performed."]}
    (out/"summary.json").write_bytes((json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print(json.dumps({k:report[k] for k in ("peerCommits","candidateRows","candidateStatusCounts","r21Deduplicated","multiCandidateClocks","v52CoverageRows","addedFiles","candidateTape","syntheticAligned")},indent=2),flush=True)
if __name__=="__main__":
    root=pathlib.Path(sys.argv[1]);refs={k:git("rev-parse","origin/"+b).decode().strip() for k,b in BRANCHES.items()} if len(sys.argv)==2 else dict(zip(BRANCHES,sys.argv[2:5]))
    main(root,refs)
