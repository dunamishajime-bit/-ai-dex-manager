"""Explain remaining conditional MTM residual positions without assigning ownership.
The original 1m partition, cash buckets and historical labels remain immutable.
"""
import argparse,json,hashlib,runpy
from collections import Counter,defaultdict
from fractions import Fraction as F
from pathlib import Path
H=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-rational-mark-replay-20261205.py")))
req,git,read,rational,apply=(H[k] for k in ("req","git","read","rational","apply"))
OWNER_PIN="084855ea5aa9a9b6d692ff1ed7c13bbe63aac7c8"
MARK_PIN="3a31080519363f21c2c325068ded7f4857e48135"
BASE_SHA="96af95b2841f9f5aa73ab134bf179a6be057161726515862f8125742610c232e"
SUP_SHA="cf9dd894957edf9c30b10e7ea09ad2ccb61eab511cef988d4a33fd7611be1e28"
CASH_SHA="6bccda6df40690ea6b7905d4ccafb860dd3f95e911fbd19f868b3a7445974cbf"
def audit(root,private):
    root=root.resolve();private=private.resolve()
    req(all(not x.is_relative_to(Path(__file__).resolve().parents[2]) for x in (root,private)),"private roots")
    j=git("aster-reverse-entry-manual-review.json",OWNER_PIN)
    req(j["formalDdAdmissible"] is j["ownerCertified"] is False,"owner authority")
    p=read(root,"aster-orders-recapture-20261204/reverse-entry-manual-review/private-review.json",j["review"]["privateEvidenceSha256"])
    z=read(root,"aster-orders-recapture-20261204/grouped-close-review/private-expanded-review.json","11c51857d2b5c0bf1b4da1ec38231da07f35db5425601077ca0ef98c47ee84c4")
    req(p["formalDdAdmissible"] is z["formalDdAdmissible"] is False,"private authority")
    base=read(private,"conditional-mtm-partition-1m.json",BASE_SHA)
    sup=read(private,"supplemental-diagnostic-structure.json",SUP_SHA)
    cash=read(private,"candidate-income-partition.json",CASH_SHA)
    req(base["markPin"]==MARK_PIN and base["cashSha256"]==CASH_SHA and sup["baseSha256"]==BASE_SHA,"input binding")
    req(all(x["formalDdAdmissible"] is x["orderAuthority"] is False for x in (base,sup,cash)) and sup["formalOwnerVerified"] is sup["officialFeeAllocationVerified"] is False,"no authority")
    raw=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    fills={};income={}
    for page in raw["responses"]:
        for t in read(root,page["path"],page["sha256"]):
            k=(t["symbol"],str(t["id"])) if page["kind"]=="userTrades" else (t["incomeType"],str(t["tranId"]))
            d=fills if page["kind"]=="userTrades" else income;req(k not in d,"duplicate source");d[k]=t
    req(len(fills)==193 and len(income)==560,"source coverage")
    owners={(x["symbol"],str(x["orderId"])):x["candidateOwner"] for x in p["owners"]}
    used={(x["symbol"],str(i)) for x in p["intervals"] for i in x["tradeIds"]}
    req(len(used)==180,"closed interval fills")
    def tk(t):return t["symbol"],str(t["id"])
    def ok(t):return t["symbol"],str(t["orderId"])
    def delta(t):
        req(t["positionSide"]=="BOTH" and t["side"] in ("BUY","SELL"),"fill direction")
        return rational(t["qty"])*(1 if t["side"]=="BUY" else -1)
    trips=[]
    for x in p["unassignedRoundTrips"]:
        ts=[fills[x["symbol"],str(i)] for i in x["entryTradeIds"]+x["exitTradeIds"]]
        req(len(ts)==2 and all(ok(t) not in owners and tk(t) not in used for t in ts),"unknown owner boundary")
        en,ex=ts;req(en["time"]==x["start"]<x["end"]==ex["time"] and delta(en)==-delta(ex),"round trip quantity")
        q,c,pnl=apply(F(0),F(0),delta(en),rational(en["price"]))
        q2,c2,pl=apply(q,c,delta(ex),rational(ex["price"]))
        req(q2==c2==pnl==0 and pl==rational(ex["realizedPnl"]),"round trip PnL")
        trips.append((en["time"],ex["time"],en["symbol"],q,c))
    x=p["mixedReversalCloses"][0];m=z["mixedReversalCandidates"][0];s=x["symbol"]
    mix=fills[s,str(x["mixedTradeId"])];cl=fills[s,str(x["closeTradeId"])]
    seq=sorted((t for t in fills.values() if t["symbol"]==s),key=lambda t:(t["time"],int(t["id"])))
    i=seq.index(mix);req(i>0 and i+1<len(seq) and seq[i+1]==cl,"mixed adjacency")
    en=seq[i-1]
    req(ok(en) in owners and ok(mix) not in owners and ok(cl) not in owners,"mixed ownership")
    q,c,_=apply(F(0),F(0),delta(en),rational(en["price"]))
    q,c,pl=apply(q,c,delta(mix),rational(mix["price"]))
    nq,nc,pl2=apply(q,c,delta(cl),rational(cl["price"]))
    req(q!=0 and q*delta(en)<0 and nq==nc==0 and abs(q)==rational(m["newOpeningQuantity"]) and pl==rational(mix["realizedPnl"]) and pl2==rational(cl["realizedPnl"]),"mixed quantity/PnL")
    req(m["feeAllocationVerified"] is m["openingOwnerVerified"] is x["manualOriginVerified"] is False,"mixed authority")
    residual_ep=(mix["time"],cl["time"],s,q,c)
    # Mark rows needed only for the unknown episodes; original baseline not altered.
    mark=git("aster-one-minute-mark-review.json",MARK_PIN)
    req(mark["formalDdAdmissible"] is mark["ownerCertified"] is False,"mark authority")
    d=root/"mtm-1m-review-20261205/public-mark-1m"
    man=read(d,"manifest.json",mark["reconstruction"]["publicManifestSha256"])
    prices={};symbols={x[2] for x in trips+[residual_ep]}
    for page in man["pages"]:
        sym=page["params"]["symbol"]
        if sym not in symbols:continue
        req(page["status"]==200 and (d/page["file"]).stat().st_size==page["bytes"],"mark response")
        for b in read(d,page["file"],page["sha256"]):
            k=(b[6]+1,sym);req(k not in prices and b[6]+1==b[0]+60000,"closed bar");prices[k]=rational(b[4])
    overlays={}
    for x in sup["positionOverlays"]:
        req(x["time"] not in overlays,"duplicate overlay");overlays[x["time"]]={k:rational(v) for k,v in x["diagnosticPositionComponents"].items()}
    req(sum(len(x) for x in overlays.values())==255,"existing overlays")
    counts=Counter();out=[];last=None
    for point in base["points"]:
        at=point["time"];req(last is None or at-last==60000,"point continuity");last=at
        net=point["candidateAndResidualNetMtmUSDT"]
        expected=rational(net.get("UNASSIGNED:UNASSIGNED_POSITION_MTM","0"))
        components=dict(overlays.get(at,{}));counts["prior_overlay_pairs"]+=len(components)
        vals=defaultdict(F)
        for label,eps in (("UNASSIGNED:UNKNOWN_ROUNDTRIP_POSITION",trips),("UNASSIGNED:MIXED_POST_REVERSAL_POSITION",[residual_ep])):
            for start,end,s,q,c in eps:
                if start<at<=end:
                    vals[label]+=q*prices[at,s]-c
                    counts[label]+=1
        components.update(vals)
        req(sum(components.values(),F(0))==expected,"remaining position MTM mismatch")
        if components:counts["open_residual_points"]+=1
        if vals:
            out.append({"time":at,"unassignedPositionComponents":{k:str(v) for k,v in sorted(vals.items())}})
    req(len(base["points"])==109895 and counts["prior_overlay_pairs"]+counts["UNASSIGNED:UNKNOWN_ROUNDTRIP_POSITION"]+counts["UNASSIGNED:MIXED_POST_REVERSAL_POSITION"]==2361 and counts["open_residual_points"]==2123,"position pair conservation")
    # Funding and rebates remain in the original residual cash partition.
    unknown_funding={str(x["transactionId"]) for x in p["unassignedFunding"]}
    cs={(x["incomeType"],str(x["transactionId"])):x for x in cash["rows"]}
    req(len(cs)==len(income)==560 and set(cs)==set(income),"cash identity")
    req(len(unknown_funding)==4 and all(cs["FUNDING_FEE",i]["classification"]=="UNASSIGNED" for i in unknown_funding),"unknown funding")
    req(sum(x["incomeType"]=="APOLLOX_DEX_REBATE_RECOMMENDED" and x["classification"]=="UNASSIGNED" for x in cs.values())==132,"rebate residual")
    summary={"gridPointsReconciled":len(base["points"]),"residualPositionPairsExplained":2361,"remainingPreviouslyUnexplainedPairs":2106,"openResidualPoints":2123,"positionPairBreakdown":dict(counts),"unknownRoundTripEpisodes":3,"mixedPostReversalEpisodes":1,"unknownFundingPreserved":4,"rebatesPreserved":132,"cashPartitionUnchanged":True,"formalOwnerVerified":False,"formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False}
    return summary,{"schema":"gpt02-residual-position-diagnostic/v1","baseSha256":BASE_SHA,"supplementSha256":SUP_SHA,"formalDdAdmissible":False,"formalOwnerVerified":False,"orderAuthority":False,"cashPartitionUnchanged":True,"unassignedPositionOverlays":out}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True);a.add_argument("--private-root",type=Path,required=True);a.add_argument("--write",action="store_true");args=a.parse_args()
    summary,out=audit(args.root,args.private_root)
    if args.write:
        payload=(json.dumps(out,sort_keys=True,separators=(",",":"))+"\n").encode()
        with (args.private_root/"residual-position-diagnostic.json").open("xb") as f:f.write(payload)
        summary["privateEvidenceSha256"]=hashlib.sha256(payload).hexdigest()
    print(json.dumps(summary,sort_keys=True))
