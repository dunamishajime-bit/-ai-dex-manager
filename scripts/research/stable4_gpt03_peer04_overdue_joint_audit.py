"""Independent GPT03 cross-branch lineage and completed-clock audit of GPT04 overdue wallet.
Read-only peers. No candidate regeneration, trading or new strategy.
"""
import argparse,collections,gzip,hashlib,json,math,subprocess
from pathlib import Path
P1="a555e507d5c09441daf35c976a90181775cbf07f"
P4="f0441a6c6ddb3a4a7a8880103d6807c0b3d7e4ff"
D="docs/research/"
J=D+"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT"
S=D+"stable4-dd30-gpt01/q102-aster-first-overdue-exits/T05-independent-exits.json.gz"
START,END,M=1759276800000,1790812800000,300000
def sha(b):return hashlib.sha256(b).hexdigest()
def git(ref,path):return subprocess.check_output(["git","show",ref+":"+path])
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def rows(p):
    with gzip.open(p,"rt",encoding="utf8") as f:yield from map(json.loads,f)
def main():
    p=argparse.ArgumentParser()
    for n in ("root","source-audit","output"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();src=a.source_audit.read_bytes();sa=json.loads(src)
    report=git(P4,J+"_20261130.json");r=json.loads(report)
    ab=git(P4,J+"_AUDIT_20261130.json");au=json.loads(ab)
    tb=git(P4,J+"_TAPE_20261130.json.gz");t=json.loads(gzip.decompress(tb))
    sb=git(P1,S);s=json.loads(gzip.decompress(sb))["rows"]
    assert sha(sb)==sa["overdueTapeSha256"] and sha(tb)==au["candidateTapeSha256"]==r["inputReceipt"]["candidateTapeSha256"]
    assert sha(report)==au["reportSha256"]
    assert (a.root/"summary.json").read_bytes()==report
    base=git(P4,D+"STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_TAPE_20261130.json.gz")
    assert sha(base)==r["inputReceipt"]["cryptoBaseTapeSha256"]
    b=json.loads(gzip.decompress(base))["candidates"];c=t["candidates"]
    assert [x for x in b if x["runner"]!="Q102"]==[x for x in c if x["runner"]!="Q102"]
    old=[x for x in b if x["runner"]=="Q102"];new={x["id"]:x for x in c if x["runner"]=="Q102"}
    assert len(old)==38 and len(new)==len(s)==459 and len(c)==len({x["id"] for x in c})==2886
    for z in s:
        sig=z["signal"];x=z["exit"];ts=z["decisionTs"]+M;sym=sig["symbol"];route=sig["family"]+":"+str(sig.get("variant",""))
        id=f"Q102:{sym}:{route}:{ts}";q=new[id];status=x["status"]
        assert q["entryTs"]==ts and q["side"]==("LONG" if sig["side"]==1 else "SHORT") and q["requestedGross"]==sig["requestedGross"]
        assert q["entryFilter"]==(status if status=="FIRST_CONFIRMED_M5_ZERO_VOLUME" else None)
        assert q["entryPrice"]==x.get("entryPrice") and q["exitPrice"]==x.get("exitPrice") and q["exitTs"]==x.get("exitTs")
        assert q["exitReason"]==x.get("reason",status) and q["fundingEvents"]==z["fundingEvents"]
        assert q["referenceVenue"]==z["entryVenue"] and q["unknownFrom"] is None and q["peerStatus"]==status
    compare={x["decisionTs"]:x for x in au["comparison"]["changed"]}
    assert len(compare)==34
    for x in sa["changes"]:
        y=compare[x["decisionTs"]]
        assert all(x[k]==y[k] for k in ("symbol","deadline","exitTs","exitPrice")) and x["delayMinutes"]*60000==y["delayMs"]
    out=[]
    for v in r["results"]:
        key=f'{v["variant"]}-{v["bps"]}-{v["mode"]}';folder=a.root/key
        for n,h in v["ledgerSha256"].items():assert sha((folder/n).read_bytes())==h
        peak=10000.;dd=0.;peakrow=None;worst=None;first={};last=None;drifts=collections.Counter();longest=run=0
        for i,z in enumerate(rows(folder/"mtm.jsonl.gz")):
            assert z["atMs"]==START+i*M and near(z["equity"],10000+sum(z["runnerMtm"].values()))
            if peakrow is None or z["equity"]>peak:peak=z["equity"];peakrow=z
            d=1-z["equity"]/peak
            if d>dd:
                dd=d;worst={"peakTs":peakrow["atMs"],"troughTs":z["atMs"],"peakEquity":peak,"troughEquity":z["equity"],"runnerDelta":{k:z["runnerMtm"][k]-peakrow["runnerMtm"][k] for k in z["runnerMtm"]}}
            assert near(z["cryptoGross"]+z["stockGross"],z["gross"])
            flags=(z["cryptoGross"]>3+1e-9,z["stockGross"]>4+1e-9,z["gross"]>4.25+1e-9)
            for k,flag in zip(("crypto","stock","total"),flags):drifts[k]+=flag
            drifts["any"]+=any(flags);run=run+1 if any(flags) else 0;longest=max(longest,run)
            for k,val in z["runnerMaxDd"].items():
                if val>.30+1e-12:first.setdefault(k,z["atMs"])
            last=z
        assert i+1==105121==v["mtmRows"] and last["atMs"]==END and near(last["equity"],v["finalEquity"]) and near(last["dd"],v["maxDd"])
        assert dd<=v["maxDd"]+1e-9 and drifts["any"]==v["markGrossBreachRows"]
        tr=list(rows(folder/"trades.jsonl.gz"));de=list(rows(folder/"decisions.jsonl.gz"))
        ad=[z for z in de if z["reason"]=="MODEL_ADMITTED"]
        assert len(tr)==v["closed"] and sum(z["netPnl"]>0 for z in tr)==v["wins"]
        assert not any(z["runner"] in first and z["atMs"]>first[z["runner"]] for z in ad)
        assert len(ad)==len(tr)+v["terminalOpen"] and v["entryGrossBreaches"]==0
        groups={}
        for z in tr:
            g=groups.setdefault(z["runner"],{"closed":0,"wins":0,"netPnl":0.})
            g["closed"]+=1;g["wins"]+=z["netPnl"]>0;g["netPnl"]+=z["netPnl"]
        out.append({"key":key,"finalEquity":v["finalEquity"],"reportedDd":v["maxDd"],"endM5Dd":dd,"worstEndM5":worst,"closed":v["closed"],"wins":v["wins"],"entryGrossBreachesReported":0,"markGrossDriftRows":dict(drifts),"longestMarkGrossDriftMinutes":longest*5,"firstObservedRunnerDd30":first,"byRunner":groups,"decisionReasons":dict(collections.Counter(z["reason"] for z in de))})
        print(key,v["finalEquity"],"dd",dd,"gross",dict(drifts),"latches",first,flush=True)
    z={"schema":"gpt03-peer04-overdue-joint-independent-audit/v1","peer01":P1,"peer04":P4,"sourceAuditSha256":sha(src),"reportSha256":sha(report),"peerAuditSha256":sha(ab),"tapeSha256":sha(tb),"q102MappedCandidates":len(new),"unchangedOtherCandidates":len(c)-len(new),"overdueRowsCrossChecked":34,"arms":out,"orderAuthority":False,"fullNativeSevenRunnerBt":False,"limits":["Independent candidate identity, immutable ledger hashes, end-M5 marks, contribution DD, post-latch admissions, reported entry Gross and observed mark Gross drift. No fresh wallet simulation or official fill proof.","Entry Gross zero breaches is reported by peer; drift counted independently. Gross drift is not proof of unauthorized new entry. Fee comparison is path dependent, not just direct fees.","No strategy adoption."] }
    with a.output.open("x",encoding="utf8",newline="\n") as f:json.dump(z,f,sort_keys=True,indent=2,allow_nan=False);f.write("\n")
if __name__=="__main__":main()
