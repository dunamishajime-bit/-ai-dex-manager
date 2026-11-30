"""Counterfactual replay using exact pinned GPT04 annual joint model.
Only 28 original IDLE history filters differ. Never changes accepted source.
"""
import copy,gzip,hashlib,importlib.util,json,math,pathlib,subprocess,sys,tempfile
import numpy as np
ROOT=pathlib.Path(__file__).resolve().parents[2]
D=ROOT/"docs/research/gpt02-secondary-20261129"
P="12678a822972591cbaa4d20364dc9da82de5e7ae"
START,END,M=1759276800000,1790812800000,300000
out=pathlib.Path(sys.argv[1]);out.mkdir(exist_ok=False)
def blob(rel):return subprocess.check_output(["git","show",P+":"+rel],cwd=ROOT)
def sha(b):return hashlib.sha256(b).hexdigest()
def obj(rel):return json.loads(blob(rel))
def lines(p):return [json.loads(x) for x in gzip.decompress(p.read_bytes()).splitlines()]
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-7)
tape_raw=blob("docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz")
old=obj("docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json")
baseline=obj("docs/research/STABLE4_T14_ANNUAL_YAHOO_JOINT_20261130.json")
assert sha(tape_raw)==old["candidateTapeSha256"]==baseline["cryptoTapeSha256"]
tape=json.loads(gzip.decompress(tape_raw));assert len(tape["candidates"])==2465
alt_raw=(D/"IDLE-binance-tao-sensitivity.json").read_bytes();alt=json.loads(alt_raw)
assert not alt["adopted"] and not alt["orderAuthority"]
lookup={(r["symbol"],r["entryTs"]):r for r in alt["rows"]};assert len(lookup)==849
changed=copy.deepcopy(tape);ids=set();mapping=[]
for c in changed["candidates"]:
    if c["runner"]!="IDLE":continue
    r=lookup[(c["symbol"],c["entryTs"])]
    if c["entryFilter"]=="R26_HISTORY_UNVERIFIED" and r["archivedRetained"] and r["missingOnly"].get("retained") is True:
        c["entryFilter"]=None;ids.add(c["id"]);mapping.append({"id":c["id"],"symbol":c["symbol"],"entryTs":c["entryTs"],"originalFilter":"R26_HISTORY_UNVERIFIED","counterfactualFilter":None})
assert len(ids)==28
assert sum(a!=b for a,b in zip(tape["candidates"],changed["candidates"]))==28
assert sum(c["runner"]=="IDLE" and c["entryFilter"]=="R26_HISTORY_UNVERIFIED" for c in tape["candidates"])==51
shared=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03"
rawroot=shared/"annual-seven-yahoo-proxy-v1"
base_shared=json.loads((rawroot/"summary.json").read_bytes())
assert base_shared["cryptoTapeSha256"]==sha(tape_raw)
mods=["stable4_t13_offline_admission","stable4_t15_shared_partial_wallet","stable4_t15_aligned_bull_wallet","stable4_t15_common_six_wallet","stable4_t15_seven_basis_stress","stable4_t16_annual_handoff_audit","stable4_t14_annual_yahoo_joint"]
pins={}
def stats(folder,r):
    for f,h in r["ledgerSha256"].items():assert sha((folder/f).read_bytes())==h,(folder,f)
    dec=lines(folder/"decisions.jsonl.gz");tr=lines(folder/"trades.jsonl.gz");mt=lines(folder/"mtm.jsonl.gz")
    assert len(tr)==r["closed"] and len(mt)==r["mtmRows"]==105121
    assert mt[0]["atMs"]==START and mt[-1]["atMs"]==END and near(mt[-1]["equity"],r["finalEquity"])
    assert sum(x["netPnl"]>0 for x in tr)==r["wins"]
    assert all(x["atMs"]==START+i*M for i,x in enumerate(mt))
    assert all(START<=x["entryTs"]<x["exitTs"]<END for x in tr)
    admitted={d["id"] for d in dec if d["reason"]=="MODEL_ADMITTED"}
    assert len(admitted)==r["closed"]+r["terminalOpen"]
    return {"admitted":admitted,"recoveredAdmitted":len(admitted&ids),"recoveredNetPnl":sum(t["netPnl"] for t in tr if t["id"] in ids),"averageGross":sum(x["gross"] for x in mt[:-1])/(len(mt)-1),"activeFraction":sum(bool(x["active"]) for x in mt[:-1])/(len(mt)-1)}
report={"schema":"gpt02-joint-yahoo-idle-fallback-ab/v1","orderAuthority":False,"adopted":False,"fullNativeSevenRunnerBt":False,"peerCommit":P,"tapeSha256":sha(tape_raw),"baselineSummarySha256":sha(blob("docs/research/STABLE4_T14_ANNUAL_YAHOO_JOINT_20261130.json")),"fallbackSha256":sha(alt_raw),"changedCandidates":mapping,"sourcePins":pins,"cases":[],"limitations":baseline["limitations"]+["Only 28 IDLE candidate filters toggled; original entries, exits, funding and other candidate rows identical. Non-adopted alternative-source sensitivity. No new source discovery or signed actual fills. Shared and committed compressed ledgers are different artifacts: shared hashes verified against their own summary, common summary fields exact, one baseline replay decoded bytes exact across all four ledgers."]}
with tempfile.TemporaryDirectory() as td:
    scratch=pathlib.Path(td)
    for name in mods:
        raw=blob("scripts/research/"+name+".py");pins[name+".py"]=sha(raw);(scratch/(name+".py")).write_bytes(raw)
    sys.path.insert(0,td)
    import stable4_t14_annual_yahoo_joint as j
    import stable4_t15_seven_basis_stress as seven
    j.ROOT=ROOT;seven.ROOT=ROOT
    sh,p,a,r,vol,ages,overlay,stockpins=j.inputs();assert sh==shared
    assert stockpins==baseline["stockPins"]
    bars={}
    for sym in sorted({c["symbol"] for c in changed["candidates"] if c["entryFilter"] is None}):
        rel=f"public-v4/ASTER/{sym}/5m.jsonl.gz";raw=(shared/rel).read_bytes();assert sha(raw)==old["marketPins"][rel]
        arr=np.full(((END-START)//M+1,6),np.nan)
        for z in map(json.loads,gzip.decompress(raw).splitlines()):
            t=int(z[0])
            if START-M<=t<END:arr[(t-(START-M))//M]=z[:6]
        bars[sym]=arr
    ns=dict(vars(j.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])}
    exec(compile(j.source(),"<pinned_joint_replay>","exec"),ns)
    Stock=j.stock_type()
    def run(tp,variant,bps,mode,folder):
        methods,risk,yahoo=p.load_methods()
        stock=Stock(p,a,r,overlay,methods,risk,yahoo)
        stock.priorVolume=(lambda sym,t:(t-START)//M>0 and vol[sym][(t-START)//M-1]>0) if variant=="PRIOR_VOLUME" else None
        return ns["replay"](tp,bars,bps,mode,folder,stock)
    # Reproduce pinned baseline before accepting any counterfactual results.
    br=next(x for x in baseline["results"] if x["variant"]=="PROXY" and x["bps"]==30 and x["mode"]=="CURRENT_EQUITY")
    check=run(tape,"PROXY",30,"CURRENT_EQUITY",out/"baseline-reproduction")
    for k in ("finalEquity","maxDd","fees","funding"):assert near(check[k],br[k]),(k,check[k],br[k])
    for k in ("closed","wins","counts","terminalOpenIds"):assert check[k]==br[k],k
    bs=next(x for x in base_shared["results"] if not x["priorVolumeDiagnostic"] and x["bps"]==30 and x["mode"]=="CURRENT_EQUITY")
    basefolder=rawroot/"BASE-30-CURRENT_EQUITY"
    decoded={f:sha(gzip.decompress((out/"baseline-reproduction"/f).read_bytes())) for f in check["ledgerSha256"]}
    assert all(sha((basefolder/f).read_bytes())==h and sha(gzip.decompress((basefolder/f).read_bytes()))==decoded[f] for f,h in bs["ledgerSha256"].items())
    report["baselineReproduction"]={"case":"PROXY-30-CURRENT_EQUITY","verified":True,"numericAndDecisionCountsMatch":True,"committedCompressedLedgerExact":check["ledgerSha256"]==br["ledgerSha256"],"sharedDecodedLedgerExact":True,"decodedDigests":decoded}
    report["sharedBaselineSummarySha256"]=sha((rawroot/"summary.json").read_bytes())
    print("BASELINE REPRODUCED",check["finalEquity"],check["maxDd"],flush=True)
    for b in sorted(baseline["results"],key=lambda x:(x["bps"]!=30,x["mode"]!="CURRENT_EQUITY",x["variant"])):
        variant,bps,mode=b["variant"],b["bps"],b["mode"]
        folder=rawroot/f"{'BASE' if variant=='PROXY' else variant}-{bps}-{mode}"
        shared_b=next(x for x in base_shared["results"] if (x["priorVolumeDiagnostic"],x["bps"],x["mode"])==(variant=="PRIOR_VOLUME",bps,mode))
        keys=set(b)&set(shared_b)-{"ledgerSha256","audit"}
        assert all(b[k]==shared_b[k] for k in keys),(variant,bps,mode,[(k,b[k],shared_b[k]) for k in keys if b[k]!=shared_b[k]])
        before=stats(folder,shared_b)
        before["sharedLedgerSha256"]=shared_b["ledgerSha256"]
        before["committedCompressedLedgerExact"]=shared_b["ledgerSha256"]==b["ledgerSha256"]
        d=out/f"{variant}-{bps}-{mode}"
        z=run(changed,variant,bps,mode,d)
        after=stats(d,z)
        oldids=before.pop("admitted");newids=after.pop("admitted")
        c={"variant":variant,"bps":bps,"mode":mode,"before":b,"after":z,"beforeStats":before,"afterStats":after,"newAdmittedIds":sorted(newids-oldids),"removedAdmittedIds":sorted(oldids-newids)}
        report["cases"].append(c)
        (out/"summary.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf8")
        print(json.dumps({"variant":variant,"bps":bps,"mode":mode,"before":b["finalEquity"],"after":z["finalEquity"],"ddBefore":b["maxDd"],"ddAfter":z["maxDd"],"beforeClosed":b["closed"],"afterClosed":z["closed"],"beforeWins":b["wins"],"afterWins":z["wins"],"afterStats":after,"new":len(c["newAdmittedIds"]),"removed":len(c["removedAdmittedIds"])}),flush=True)
assert len(report["cases"])==8
