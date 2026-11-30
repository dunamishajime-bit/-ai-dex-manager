"""Independently reconcile IDLE gap candidate delta and eight annual ledgers."""
import pathlib,gzip,json,inspect,sys,math
import stable4_t14_annual_yahoo_joint_audit as audit
from stable4_t14_annual_yahoo_idle_gap import prepare,D
def read(p):return json.loads(gzip.decompress(p.read_bytes()))["candidates"]
def main(root):
    s=json.loads((root/"summary.json").read_bytes());rec=s["idleGapReceipt"]
    orig=D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz"
    alt=root/"candidate-tape.json.gz"
    assert audit.sha(orig)==rec["sourceTapeSha256"] and audit.sha(alt)==rec["candidateTapeSha256"]
    before=read(orig);after=read(alt);assert len(before)==len(after)==2465
    changed=[];events=0
    for x,y in zip(before,after):
        assert x["id"]==y["id"]
        if x==y:continue
        assert x["runner"]=="IDLE" and x["entryFilter"]=="R26_HISTORY_UNVERIFIED" and y["entryFilter"] is None and not x["fundingEvents"]
        assert {k:v for k,v in x.items() if k not in ("entryFilter","fundingEvents")}=={k:v for k,v in y.items() if k not in ("entryFilter","fundingEvents")}
        changed.append(x["id"]);events+=len(y["fundingEvents"])
    assert sorted(changed)==rec["changedIds"] and len(changed)==28 and events==76
    assert not rec["adopted"] and not rec["orderAuthority"]
    # Regenerate from immutable peer and source public data, compare exact bytes.
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        check=pathlib.Path(td)/"replay";reproduced=prepare(check)
        assert reproduced==rec and (check/"candidate-tape.json.gz").read_bytes()==alt.read_bytes()
    src=inspect.getsource(audit.main)
    old='tp=D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz"'
    assert src.count(old)==1;src=src.replace(old,'tp=root/"candidate-tape.json.gz"')
    ns=dict(vars(audit));exec(compile(src,"<gap_audit>","exec"),ns);ns["main"](root)
    a=json.loads((root/"audit.json").read_bytes());baseline=json.loads((D/"STABLE4_T14_ANNUAL_YAHOO_JOINT_20261130.json").read_bytes())
    a["schema"]="stable4-t14-annual-yahoo-idle-gap-audit/v1";a["gapReceipt"]=rec
    a["baselineReportSha256"]=audit.sha(D/"STABLE4_T14_ANNUAL_YAHOO_JOINT_20261130.json")
    a["comparison"]=[]
    for z in s["results"]:
        key=f'{z["variant"]}-{z["bps"]}-{z["mode"]}'
        b=next(x for x in baseline["results"] if (x["variant"],x["bps"],x["mode"])==(z["variant"],z["bps"],z["mode"]))
        dec=list(audit.rows(root/key/"decisions.jsonl.gz"));tr=list(audit.rows(root/key/"trades.jsonl.gz"));ids=set(changed)
        a["comparison"].append(dict(key=key,baselineEquity=b["finalEquity"],gapEquity=z["finalEquity"],equityDelta=z["finalEquity"]-b["finalEquity"],baselineDd=b["maxDd"],gapDd=z["maxDd"],baselineClosed=b["closed"],gapClosed=z["closed"],recoveredAdmitted=sum(x["id"] in ids and x["reason"]=="MODEL_ADMITTED" for x in dec),recoveredClosedPnl=sum(x["netPnl"] for x in tr if x["id"] in ids)))
    (root/"audit.json").write_bytes((json.dumps(a,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("GAP_DELTA_VERIFIED",json.dumps(a["comparison"],separators=(",",":")),flush=True)
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
