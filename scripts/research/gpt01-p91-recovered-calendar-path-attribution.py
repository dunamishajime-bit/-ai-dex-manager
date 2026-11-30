"""P91 recovered-calendar path attribution, based only on existing saved wallets."""
import gzip,hashlib,json,math,subprocess
from pathlib import Path
CORE="61315b8addcf7e228edf9338ceb9ffcce593c198"
P="docs/research/stable4-dd30-gpt01/p91-single-gap/"
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    pins={}
    def get(n):
        b=subprocess.check_output(["git","show",CORE+":"+P+n]);pins[n]=sha(b);return json.loads(gzip.decompress(b) if n.endswith(".gz") else b)
    parity=get("T04-single-gap-parity.json");ids=set(parity["addedCandidateIds"]);assert len(ids)==4
    out=[]
    for a in parity["arms"]:
        s=a["after"];n=f'T04-{s["bps"]}-{s["sizing"]}.json.gz';w=get(n);assert w["summary"]==s
        marks=w["marks"];i=max(range(len(marks)),key=lambda i:marks[i]["dd"]);j=max(range(i+1),key=lambda i:marks[i]["equity"])
        x,y=marks[j],marks[i];assert math.isclose(100*(1-y["equity"]/x["equity"]),s["maxObservedDdPct"],abs_tol=1e-8)
        add=[r for r in w["ledger"] if r["id"] in ids];old=[r for r in w["ledger"] if r["id"] not in ids]
        adm=[r for r in w["admission"] if r["id"] in ids]
        assert len(add)==3 and len(adm)==4 and sum(r["reason"]=="OCCUPIED" for r in adm)==1
        delta=sum(r["netPnl"] for r in add);rest=sum(r["netPnl"] for r in old)
        assert delta>0 and rest<0 and math.isclose(10000+delta+rest,s["terminalMarkedEquity"],abs_tol=1e-7)
        out.append({"bps":s["bps"],"sizing":s["sizing"],"recoveredAdmitted":3,"recoveredOccupied":1,"recoveredClosedNetPnl":delta,"preexistingCandidateClosedNetPnl":rest,"recoveredClosedTrades":add,"firstDdLatchTs":a["firstDdLatchTs"],"peak":x,"trough":y,"finalEquity":s["terminalMarkedEquity"],"ddLatchedBlocked":s["admissionCounts"]["DD30_LATCHED"]})
    report={"schema":"gpt01-p91-recovered-calendar-path-attribution/v1","sourceCommit":CORE,"inputPins":pins,"results":out,"orderAuthority":False,"releaseRecommended":False,"limits":["Descriptive accounting of actual model path, not a counterfactual change to DD policy. Recovered admissions are positive in aggregate in all four arms, but early equity high-water and subsequent losses change the DD latch. Do not infer that additional candidates themselves caused net trading losses.","No live execution, threshold search, or adopted strategy modification."]}
    Path("docs/research/stable4-dd30-gpt01/handoff/p91-recovered-calendar-path-attribution.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
    print("P91_RECOVERED_PATH",[(a["bps"],a["sizing"],a["recoveredClosedNetPnl"],a["preexistingCandidateClosedNetPnl"],a["ddLatchedBlocked"]) for a in out])
if __name__=="__main__":main()
