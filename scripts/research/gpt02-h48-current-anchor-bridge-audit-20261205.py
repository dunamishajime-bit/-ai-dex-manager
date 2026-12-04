"""Audit pinned GPT01 current anchor and conditional cash bridge, never certify historical DD."""
import argparse, hashlib, json, subprocess
from collections import Counter, defaultdict
from decimal import Decimal as D, localcontext
from pathlib import Path
PIN="fda2d0b34c76a6197ba93aa57d2ddc5787a1f80e"
REVIEW="docs/research/h48-gpt01-official-mtm-20261202/aster-current-anchor-bridge-review.json"
def require(ok, label):
    if not ok: raise ValueError(label)
def read(root, name, digest, size=None):
    p=(root/name).resolve()
    require(p.is_relative_to(root.resolve()),"source path escape")
    b=p.read_bytes()
    require(hashlib.sha256(b).hexdigest()==digest and (size is None or len(b)==size),"source hash/size")
    return json.loads(b,parse_float=D)
def dec(x): return D(str(x))
def audit(root):
    root=root.resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private evidence inside repo")
    j=json.loads(subprocess.check_output(["git","show",PIN+":"+REVIEW]))
    c=j["currentObservation"]; v=j["conditionalReview"]
    for obj in (j,c,v):
        require(obj["formalDdAdmissible"] is False and obj["orderAuthority"] is False,"authority")
    require(j["ownerCertified"] is False and v["ownerCertified"] is False and j["privateRawRowsCommitted"] is False,"owner")
    a=root/"current-account-anchor-review-20261204"; b=root/"anchor-bridge-review-20261204"
    cm=read(a,"recapture-manifest.json",c["manifestSha256"])
    bm=read(b,"recapture-manifest.json",v["bridgeManifestSha256"])
    require(read(a,"aggregate-current-anchor.json",j["currentObservationSha256"])==c,"current aggregate")
    require(read(b,"aggregate-conditional-backward-review.json",j["conditionalReviewSha256"])==v,"bridge aggregate")
    def pages(m, folder, expected):
        require(m["exit"]==m["invalidFrames"]==0 and m["expectedQueries"]==len(m["pages"])==len(expected),"capture count")
        require(m["formalDdAdmissible"] is False and m["historicalOpeningStateVerified"] is False,"historical authority")
        require(m["safeStatus"]==['GPT01_DONE {"captures":'+str(len(expected))+',"errors":0,"mutationCalls":0}'],"capture status")
        result={}
        for p in m["pages"]:
            k=p["kind"]
            require(k not in result and k in expected and p["endpoint"]==expected[k] and p["status"]==200,"endpoint identity")
            rows=read(folder,p["file"],p["sha256"],p["bytes"])
            require((len(rows) if isinstance(rows,list) else 1)==p["rows"],"row count")
            result[k]=rows
        return result
    cp=pages(cm,a,{"balances-before":"/fapi/v3/balance","balances-after":"/fapi/v3/balance","positions-before":"/fapi/v3/positionRisk","positions-after":"/fapi/v3/positionRisk","mode":"/fapi/v3/positionSide/dual"})
    bp=pages(bm,b,{"bridge-income":"/fapi/v3/income","bridge-orders":"/fapi/v3/allOrders"})
    ts=[p["observedAt"] for p in cm["pages"]]
    require(all(x<y for x,y in zip(ts,ts[1:])) and ts[-1]-ts[0]==c["elapsedMs"],"observation interval")
    require(all(p["params"]=={} for p in cm["pages"]),"current query parameters")
    require(bm["start"]==v["bridgeStart"] and bm["endExclusive"]==v["bridgeEndExclusive"]==ts[0],"bridge bounds")
    require(all(p["params"]=={"startTime":bm["start"],"endTime":bm["endExclusive"]-1,"limit":1000} for p in bm["pages"]),"bridge query bounds")
    require(all(not rows for rows in bp.values()) and cp["mode"]["dualSidePosition"] is False,"bounded bridge / observed mode")
    def mapping(rows,key,value):
        out={key(r):dec(r[value]) for r in rows}
        require(len(out)==len(rows),"duplicate account key")
        return out
    wallets=[mapping(cp["balances-"+s],lambda r:r["asset"],"balance") for s in ("before","after")]
    positions=[mapping(cp["positions-"+s],lambda r:(r["symbol"],r["positionSide"]),"positionAmt") for s in ("before","after")]
    require(wallets[0]==wallets[1] and len(wallets[0])==35 and sum(x!=0 for x in wallets[0].values())==2,"wallet stability")
    require(positions[0]==positions[1] and len(positions[0])==651 and all(q==0 for q in positions[0].values()),"current flatness")
    p=read(b,"private-conditional-backward-review.json",v["privateEvidenceSha256"])
    require(p["formalDdAdmissible"] is False and p["notOfficialOpeningState"] is True,"private conditional status")
    m=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    trades={}; income={}
    for pg in m["responses"]:
        for t in read(root,pg["path"],pg["sha256"]):
            if pg["kind"]=="userTrades":
                k=(t["symbol"],str(t["id"]));require(k not in trades,"duplicate trade");trades[k]=t
            else:
                k=(t["incomeType"],str(t["tranId"]));require(k not in income,"duplicate income");income[k]=t
    require(len(trades)==193 and len(income)==560 and all(t["asset"]=="USDT" for t in income.values()),"raw scope")
    with localcontext() as ctx:
        ctx.prec=80
        delta=sum(dec(t["income"]) for t in income.values())
        require(wallets[0]["USDT"]-delta==dec(p["conditionalOpeningUSDT"])>0,"conditional opening cash")
        net=defaultdict(D)
        for t in trades.values():
            require(t["side"] in ("BUY","SELL") and t["positionSide"]=="BOTH","trade direction")
            net[t["symbol"]]+=dec(t["qty"])*(1 if t["side"]=="BUY" else -1)
        require(len(net)==20 and not any(net.values()) and p["conditionalStartingPositions"]=={},"conditional opening position")
        rows=p["conditionalMarkComparisons"]
        require(len(rows)==len({r["time"] for r in rows})==8677,"mark uniqueness")
        buckets=Counter()
        for r in rows:
            d=abs(dec(r["conditionalReconstructedEquity"])-dec(r["recordedEquity"]))
            require(r["exact"]==(d==0),"mark exact flag")
            buckets["exact" if not d else "nonzero_le_1e-8" if d<=D("1e-8") else "nonzero_le_0.01" if d<=D("0.01") else "above_0.01"]+=1
        require(dict(buckets)==j["differenceMagnitudeCounts"],"mark discrepancy buckets")
    require(all(v[k] is False for k in ("historicalOpeningStateVerified","historicalOneWayModeVerified","completeExternalFlowWindow")),"historical coverage")
    return {"verifiedCurrentAndBridgePages":7,"currentFlat":True,"conditionalOpeningCashMatches":True,"conditionalNetZeroSymbols":len(net),"incomeRows":len(income),"markRows":len(rows),"markDifferenceBuckets":dict(buckets),"historicalOpeningStateVerified":False,"formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False}
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--root",type=Path,required=True)
    print(json.dumps(audit(ap.parse_args().root),sort_keys=True))
