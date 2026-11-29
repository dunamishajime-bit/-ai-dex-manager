"""Independent audit of T15 partial synthetic wallet. No full-runner or live claim."""
import collections,gzip,hashlib,json,math,pathlib,subprocess,sys
PIN="41a7674285f6db85714d7030beac9c7c458655ff"
SOURCES=("lib/stable4-r21-market-observation.ts","lib/v12-v4-adopted-r21.ts","lib/idle-priority-short-signal.ts","lib/stable4-idle-research-policy.ts","config/idlePriorityShortPolicy.ts","lib/disdex-exit-overlay-contract.ts","lib/fet-brk48-signal.ts","lib/stable4-fet-offline-m5-exit.ts","lib/hype-h48-research-sequence.ts","lib/hype-h48-resident-stop8.ts")
def sha(b):return hashlib.sha256(b).hexdigest()
def lines(p):
    with gzip.open(p,"rt",encoding="utf8") as f:
        for l in f:yield json.loads(l)
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def audit(root,tapes):
    raw=(root/"summary.json").read_bytes();r=json.loads(raw)
    assert r["fullSevenRunnerBt"] is False and r["orderAuthority"] is False and len(r["results"])==16
    out={"schema":"stable4-t15-shared-partial-wallet-audit/v1","reportSha256":sha(raw),"sourcePin":PIN,"sourcePins":{},"fullSevenRunnerBt":False,"orderAuthority":False,"arms":{},"candidateCounts":{}}
    for f in SOURCES:
        a=subprocess.check_output(["git","show",PIN+":"+f]);b=pathlib.Path(f).read_bytes()
        assert a.replace(b"\r\n",b"\n")==b.replace(b"\r\n",b"\n"),f
        out["sourcePins"][f]={"canonicalSha256":sha(a),"workingSha256":sha(b),"normalizedEqual":True}
    for regime,x in r["inputs"].items():
        b=(tapes/(regime+".json")).read_bytes();assert sha(b)==x["tapeSha256"]
        y=json.loads(b);c=y["candidates"];assert len(c)==x["candidateCount"]
        assert len({(a["runner"],a["symbol"],a["entryTs"]) for a in c})==len(c)
        out["candidateCounts"][regime]={"all":len(c),"byRunner":dict(collections.Counter(a["runner"] for a in c)),"retained":dict(collections.Counter(a["runner"] for a in c if a["entryFilter"] is None))}
    for a in r["results"]:
        k=f'{a["regime"]}-{a["bps"]}-{a["mode"]}';d=root/k
        for f,h in a["ledgerSha256"].items():assert sha((d/f).read_bytes())==h
        tr=list(lines(d/"trades.jsonl.gz"));de=list(lines(d/"decisions.jsonl.gz"))
        admitted=[x for x in de if x["reason"]=="MODEL_ADMITTED"];assert len(tr)==len(admitted)==a["closed"]
        assert len(de)==r["inputs"][a["regime"]]["candidateCount"] and len({x["id"] for x in de})==len(de)
        assert {x["id"] for x in admitted}=={x["id"] for x in tr}
        assert sum(x["netPnl"]>0 for x in tr)==a["wins"]
        assert near(sum(x["netPnl"] for x in tr)+10000,a["finalEquity"])
        assert near(sum(x["entryFee"]+x["exitFee"] for x in tr),a["fees"])
        assert near(sum(x["funding"] for x in tr),a["funding"])
        peak=10000.;dd=0.;first=None;first_open=None;prev=None;n=0;breaches=0;last=None;max_gross=0.;first_runner={}
        for x in lines(d/"mtm.jsonl.gz"):
            t=x["atMs"];eq=x["equity"];assert eq>0 and math.isfinite(eq)
            if prev is not None:assert t-prev==300000
            prev=t;n+=1;peak=max(peak,eq);dd=max(dd,1-eq/peak)
            # Recorded maxDD also includes intra-tick entry fees, and can be greater than end-of-tick DD.
            assert x["dd"]+1e-10>=dd
            if x["dd"]>.30+1e-12 and first is None:first=t;first_open=len(x["active"])
            for runner,value in x["runnerMaxDd"].items():
                if value>.30+1e-12:first_runner.setdefault(runner,t)
            breaches+=x["gross"]>3+1e-9;max_gross=max(max_gross,x["gross"])
            assert near(10000+sum(x["runnerMtm"].values()),eq);last=x
        assert n==a["mtmRows"] and near(last["equity"],a["finalEquity"]) and near(last["dd"],a["maxDd"])
        assert breaches==a["markGrossBreachRows"] and near(max_gross,a["markGrossMax"])
        late=sum(first is not None and x["atMs"]>first for x in admitted)
        ownlate=sum(x["runner"] in first_runner and x["atMs"]>first_runner[x["runner"]] for x in admitted)
        assert late==ownlate==0
        out["arms"][k]={"closed":len(tr),"mtmRows":n,"firstAccountDd30Crossing":first,"openPositionsAtCrossing":first_open,"admissionsAfterObservedDd30":late,"admissionsAfterOwnObservedDd30":ownlate,"observedGrossBreachRows":breaches,"entryGrossBreaches":a["entryGrossBreaches"],"maxDd":a["maxDd"],"finalEquity":last["equity"]}
        print(k,out["arms"][k],flush=True)
    return out
if __name__=="__main__":
    root,tapes=map(pathlib.Path,sys.argv[1:3]);o=audit(root,tapes);p=root/"audit.json";p.write_bytes((json.dumps(o,indent=2,sort_keys=True,allow_nan=False)+"\n").encode());print("T15_AUDIT_PASS",sha(p.read_bytes()),flush=True)
