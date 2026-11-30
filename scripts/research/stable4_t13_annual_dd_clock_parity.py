"""Independent completed-clock DD reconciliation for the annual joint models.
Research marks only: no signed observation claim, no strategy change."""
import pathlib,gzip,json,hashlib,math,collections,subprocess,sys
D=pathlib.Path("docs/research");H=pathlib.Path.home()
START,END,M=1759276800000,1790812800000,300000
RUNNERS=("V4","Q102","PENGU","FET","IDLE","HYPE","V52")
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def rows(p):
    with gzip.open(p,"rt",encoding="utf8") as f:yield from map(json.loads,f)
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def main():
    src=subprocess.check_output(["git","show",BASE+":lib/disdex-runner-cumulative-dd.ts"])
    assert b"1+delta/prior.accountEquityUsd" in src
    r=dict(schema="stable4-t13-annual-dd-clock-parity/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,officialMtmCertified=False,sourceCommit=BASE,ddSourceSha256=hashlib.sha256(src).hexdigest(),period=[START,END],results=[],limits=["Independent 5m end-of-clock contribution-index calculation, not signed account or native polling evidence. Intra-clock modeled entries/exits may make the original event-step DD differ. Do not replace production guard or change adopted logic.","Zero initial external flows and no deposits in these model ledgers. Index denominator is previous account equity; not standalone runner allocation. Neither sampled nor intra-clock results certify actual execution."])
    for scope,folder,report in [("BASE",H/"disdex-t14-annual-yahoo-joint-20261130",D/"STABLE4_T14_ANNUAL_YAHOO_JOINT_20261130.json"),("IDLE_GAP",H/"disdex-t14-annual-yahoo-idle-gap-20261130",D/"STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_20261130.json")]:
        s=json.loads(report.read_bytes());assert not s["orderAuthority"] and len(s["results"])==8
        for z in s["results"]:
            k=f'{z["variant"]}-{z["bps"]}-{z["mode"]}';p=folder/k
            for f,h in z["ledgerSha256"].items():assert sha(p/f)==h
            previous=10000.;priorp={q:0. for q in RUNNERS};idx={q:1. for q in RUNNERS};peak=idx.copy();maxdd=priorp.copy();first={};eventFirst={};last=None;accountPeak=10000.;accountDD=0.;n=0;maxResidual=0.
            for m in rows(p/"mtm.jsonl.gz"):
                t=m["atMs"];assert t==START+n*M;n+=1
                equity=m["equity"];pnl=m["runnerMtm"];assert set(pnl)==set(RUNNERS)
                residual=abs((equity-previous)-sum(pnl[q]-priorp[q] for q in RUNNERS))
                assert residual<=max(1e-5,1e-8*max(abs(equity),abs(previous)))
                maxResidual=max(maxResidual,residual)
                for q in RUNNERS:
                    factor=1+(pnl[q]-priorp[q])/previous;assert math.isfinite(factor) and factor>0
                    idx[q]*=factor;peak[q]=max(peak[q],idx[q]);maxdd[q]=max(maxdd[q],1-idx[q]/peak[q])
                    if maxdd[q]>.30+1e-12:first.setdefault(q,t)
                    if m["runnerMaxDd"][q]>.30+1e-12:eventFirst.setdefault(q,t)
                accountPeak=max(accountPeak,equity);accountDD=max(accountDD,1-equity/accountPeak)
                previous=equity;priorp=pnl;last=m
            assert n==105121 and last["atMs"]==END and near(previous,z["finalEquity"])
            assert all(near(last["runnerMaxDd"][q],z["runnerMaxDd"][q]) for q in RUNNERS)
            decisions=[m for m in rows(p/"decisions.jsonl.gz") if m["reason"]=="MODEL_ADMITTED"]
            lateEvent=sum(m["runner"] in eventFirst and m["atMs"]>eventFirst[m["runner"]] for m in decisions)
            lateSample=sum(m["runner"] in first and m["atMs"]>first[m["runner"]] for m in decisions)
            assert lateEvent==0
            rec=dict(scope=scope,key=k,sourceReportSha256=sha(report),mtmSha256=sha(p/"mtm.jsonl.gz"),mtmRows=n,accountDdSampled=accountDD,accountDdEvent=z["maxDd"],sampledRunnerDd=maxdd,eventRunnerDd=z["runnerMaxDd"],maxAbsRunnerDdDelta=max(abs(maxdd[q]-z["runnerMaxDd"][q]) for q in RUNNERS),sampledFirstCrossing=first,eventFirstCrossing=eventFirst,thresholdClassificationDifferences=[q for q in RUNNERS if (maxdd[q]>.30+1e-12)!=(z["runnerMaxDd"][q]>.30+1e-12)],admissionsAfterEventCrossing=lateEvent,admissionsAfterSampledCrossing=lateSample,maxAccountDeltaResidual=maxResidual)
            r["results"].append(rec)
            print(scope,k,"sampleVsEvent",round(rec["maxAbsRunnerDdDelta"]*100,6),"thresholdDiff",rec["thresholdClassificationDifferences"],"sampleLate",lateSample,flush=True)
    assert len(r["results"])==16
    r["mtmRows"]=sum(x["mtmRows"] for x in r["results"]);r["admissionsAfterEventCrossing"]=sum(x["admissionsAfterEventCrossing"] for x in r["results"]);r["admissionsAfterSampledCrossing"]=sum(x["admissionsAfterSampledCrossing"] for x in r["results"]);r["thresholdClassificationDifferences"]=sum(len(x["thresholdClassificationDifferences"]) for x in r["results"]);r["maxAbsRunnerDdDelta"]=max(x["maxAbsRunnerDdDelta"] for x in r["results"])
    (D/"STABLE4_T13_ANNUAL_DD_CLOCK_PARITY_20261130.json").write_bytes((json.dumps(r,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("SUMMARY",json.dumps({k:v for k,v in r.items() if k!="results"}),flush=True)
if __name__=="__main__":main()
