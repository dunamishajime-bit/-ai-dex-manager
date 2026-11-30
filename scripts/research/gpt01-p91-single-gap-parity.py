"""Immutable original versus single-gap P91 historical reference comparison."""
import gzip,hashlib,json,subprocess,math,sys
from pathlib import Path
CORE="60af123f162e3f10382092f65e4b6528eadf28fe"
P=Path("docs/research/stable4-dd30-gpt01")
def sha(b):return hashlib.sha256(b).hexdigest()
def read(b,gz=False):return json.loads(gzip.decompress(b) if gz else b)
def main(intake):
    olddir=P/"p91-strict";newdir=P/"p91-single-gap"
    pins={};rawpins={}
    def old(n):
        b=subprocess.check_output(["git","show",CORE+":"+str((olddir/n).as_posix())]);pins[n]=sha(b);return read(b,n.endswith(".gz"))
    def new(n):
        b=(newdir/n).read_bytes();rawpins[n]=sha(b);return read(b,n.endswith(".gz"))
    i=read(intake.read_bytes());assert i["replacedRows"]==1 and i["validAsterRowsChanged"]==0
    a=old("T04-candidates-and-exits.json.gz");b=new("T04-candidates-and-exits.json.gz");s=old("T04-summary.json");t=new("T04-summary.json")
    assert s["inputSha256"]==i["originalInputSha256"] and t["inputSha256"]==i["outputSha256"]
    assert s["sourcePins"]==t["sourcePins"]
    assert len(a["decisions"])==len(b["decisions"])==8760
    blocked=[];valid=0
    for x,y in zip(a["decisions"],b["decisions"]):
        assert x["decisionTs"]==y["decisionTs"]
        if x["status"]=="BLOCKED_SOURCE":
            assert y["status"]!="BLOCKED_SOURCE";blocked.append(y)
        else:assert x==y;valid+=1
    assert len(blocked)==926 and valid==7834
    ma={x["id"]:x for x in a["models"]};mb={x["id"]:x for x in b["models"]}
    assert len(ma)==76 and len(mb)==80 and all(mb[k]==v for k,v in ma.items())
    added=[mb[k] for k in sorted(set(mb)-set(ma))]
    assert len(added)==4 and all(x["entryTs"] in {r["decisionTs"] for r in blocked} for x in added)
    arms=[]
    for q in t["results"]:
        key=f'T04-{q["bps"]}-{q["sizing"]}.json.gz'
        u=old(key);v=new(key);assert v["summary"]==q
        assert len(v["marks"])==105121 and len(v["admission"])==80
        assert len(v["ledger"])==q["closed"] and q["ddLatched"] and q["maxObservedDdPct"]>30
        assert math.isclose(q["terminalMarkedEquity"],10000+sum(r["netPnl"] for r in v["ledger"]),abs_tol=1e-7)
        for r in v["ledger"]:
            assert r["id"] in mb and r["modelOnly"]
        crossed=next(m["ts"] for m in v["marks"] if m["latched"])
        assert all(x["reason"]!="MODEL_ENTER" or x["ts"]<=crossed for x in v["admission"])
        arms.append({"before":u["summary"],"after":q,"firstDdLatchTs":crossed,"equityDelta":q["terminalMarkedEquity"]-u["summary"]["terminalMarkedEquity"]})
    (newdir/"intake.json").write_bytes(intake.read_bytes());rawpins["intake.json"]=sha(intake.read_bytes())
    d={"schema":"gpt01-p91-single-gap-historical-parity/v1","sourceCommit":CORE,"originalPins":pins,"newPins":rawpins,"recoveredClocks":926,"unchangedReadyClocks":7834,"unchangedModels":76,"newModels":4,"addedCandidateIds":[r["id"] for r in added],"arms":arms,"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"releaseRecommended":False,"limits":["One invalid ASTER BTC H1 replaced with verified Binance observation; all PENGU execution model bars remain ASTER.","No new gates or parameter changes. The original native-only partial model is preserved; replace rather than append its 76 P91 rows if a separate annual joint sensitivity is run.","All four standalone mixed-reference arms cross DD30. No live certification or adoption."]}
    (newdir/"T04-single-gap-parity.json").write_text(json.dumps(d,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("P91_PARITY",valid,len(blocked),len(ma),len(added))
if __name__=="__main__":main(Path(sys.argv[1]))
