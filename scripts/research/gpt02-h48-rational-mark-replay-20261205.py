"""Independent conditional rational replay and mark rounding diagnostics; no DD authority."""
import argparse,json,hashlib,subprocess
from collections import defaultdict,Counter
from fractions import Fraction as F
from pathlib import Path
PIN="b56c9f1a76e5e30d020121f33fe7467f5581f993"
PRECISION="a89f744871a30dae4db1276d87ff6c48225153c3"
BASE="docs/research/h48-gpt01-official-mtm-20261202/"
def req(ok,msg):
    if not ok:raise ValueError(msg)
def git(name,pin):return json.loads(subprocess.check_output(["git","show",pin+":"+BASE+name]))
def read(root,name,sha):
    p=(root/name).resolve();req(p.is_relative_to(root.resolve()),"path")
    b=p.read_bytes();req(hashlib.sha256(b).hexdigest()==sha,"hash "+name)
    return json.loads(b)
def rational(x):return F(str(x))
def apply(q,cost,delta,price):
    if q==0 or q*delta>0:return q+delta,cost+delta*price,F(0)
    close=min(abs(q),abs(delta))
    pnl=close*(price-cost/q)*(1 if q>0 else -1)
    nq=q+delta
    nc=F(0) if nq==0 else nq*price if q*nq<0 else cost*nq/q
    return nq,nc,pnl
def audit(root):
    root=root.resolve();req(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private root inside repo")
    j=git("aster-mtm-mark-source-review.json",PIN);p=git("aster-mtm-precision-review.json",PRECISION)
    req(all(x["formalDdAdmissible"] is False and x["ownerCertified"] is False and x["orderAuthority"] is False for x in (j,p)),"authority")
    a=root/"mtm-mark-source-review-20261205"
    h=read(a,"aggregate-mark-source-review.json",j["hypothesisReviewSha256"]);req(h==j["hypothesisReview"],"hypothesis aggregate")
    z=read(a,"aggregate-remaining-mark-review.json",j["remainingReviewSha256"]);req(z==j["remainingReview"],"remaining aggregate")
    large=read(a,"private-mark-difference-groups.json",h["privateEvidenceSha256"])
    v=root/"mtm-precision-review-20261205"
    pn=read(v,"private-rational-pnl-review.json",p["sourceEvidenceSha256"]["private-rational-pnl-review.json"])
    mr=read(v,"private-rational-mark-review.json",p["markReview"]["privateEvidenceSha256"])
    raw=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    fills={};income={}
    for pg in raw["responses"]:
        for t in read(root,pg["path"],pg["sha256"]):
            if pg["kind"]=="userTrades":
                k=t["symbol"],str(t["id"]);req(k not in fills,"duplicate fill");fills[k]=t
            else:
                k=t["incomeType"],str(t["tranId"]);req(k not in income,"duplicate income");income[k]=t
    req(len(fills)==193 and len(income)==560 and all(t["asset"]=="USDT" for t in income.values()),"raw coverage")
    fs=sorted(fills.values(),key=lambda t:(t["time"],t["symbol"],int(t["id"])))
    pos=defaultdict(lambda:(F(0),F(0)));diff=[]
    for t in fs:
        s=t["symbol"];req(t["positionSide"]=="BOTH" and t["side"] in ("BUY","SELL"),"fill direction")
        q,cost,pnl=apply(*pos[s],rational(t["qty"])*(1 if t["side"]=="BUY" else -1),rational(t["price"]))
        pos[s]=q,cost
        d=pnl-rational(t["realizedPnl"])
        if d:diff.append((s,str(t["id"]),abs(d)))
    req(not any(q for q,c in pos.values()) and len(diff)==1,"conditional PnL discrepancies")
    req(diff==[(x["symbol"],str(x["id"]),abs(F(int(x["deltaNumerator"]),int(x["deltaDenominator"])))) for x in pn["differences"]],"PnL independent comparison")
    req(diff[0][0]=="PENGUUSDT" and diff[0][2]==F(1,10**8),"remaining PnL")
    hist=root/"historical-account-anchor-review-20261204"
    data=read(hist,"private-direct-marks.json","bd9f4f83d8bd30a07f9cb3c10054d956ef0a6a53e41e445073c1a7bdcd37ac86")
    ev=read(hist,"private-relative-account-events.json","e2f61d3d78f417bfe1f0dfc82aa30f9852f41aa49389402f2d0c20d9b5ae3deb")
    anchor=read(root,"anchor-bridge-review-20261204/private-conditional-backward-review.json","540a37096aa40f6c7818fb7b67c697a070eae4762f9013239878e68cc04f0cb0")
    wallet=rational(anchor["conditionalOpeningUSDT"])
    marks={}
    for x in data["marks"]:
        t=x["time"];eq=rational(x["equityUsd"]);prices={s:rational(y) for s,y in x["prices"].items()}
        if t not in marks:marks[t]=(eq,{})
        e,ps=marks[t];req(e==eq and all(s not in ps or ps[s]==y for s,y in prices.items()),"mark conflict")
        ps.update(prices)
    req(len(marks)==len(mr)==8677,"mark count")
    # Wallet is the official USDT income total by time; no inferred realized PnL is used.
    cash=defaultdict(F)
    for t in income.values():cash[t["time"]]+=rational(t["income"])
    cash=sorted(cash.items());ci=fi=0;pos=defaultdict(lambda:(F(0),F(0)))
    counts=Counter();hyp=Counter();remaining=[];prev={x["time"]:x for x in mr}
    last_prices={}
    for time,(eq,prices) in sorted(marks.items()):
        last_prices.update(prices)
        while ci<len(cash) and cash[ci][0]<=time:
            wallet+=cash[ci][1];ci+=1
        while fi<len(fs) and fs[fi]["time"]<=time:
            t=fs[fi];s=t["symbol"];q,cost,_=apply(*pos[s],rational(t["qty"])*(1 if t["side"]=="BUY" else -1),rational(t["price"]));pos[s]=q,cost;fi+=1
        openpos={s:(q,c) for s,(q,c) in pos.items() if q}
        req(all(s in prices for s in openpos),"missing contemporaneous open position mark")
        up=[q*prices[s]-c for s,(q,c) in sorted(openpos.items())]
        value=wallet+sum(up);d=value-eq
        old=prev[time];expected=F(int(old["numerator"]),int(old["denominator"]))
        req(abs(d)==abs(expected) and len(openpos)==old["positionCount"],"rational mark mismatch")
        bucket="exact" if not d else "le_1e-8" if abs(d)<=F(1,10**8) else "le_0.01" if abs(d)<=F(1,100) else "larger"
        counts[("open" if openpos else "flat",bucket)]+=1
        trunc=[F(int(u*10**8),10**8) for u in up];nearest=[F(round(u*10**8),10**8) for u in up]
        def binary(values):
            # Match a binary64 sum of unrealized PnL, then wallet addition.
            return rational(float(wallet)+sum(float(x) for x in values))
        vals={"exact_rational":value,"per_position_nearest_even_8dp":wallet+sum(nearest),"per_position_toward_zero_8dp":wallet+sum(trunc),"binary64_wallet_plus_pnl":binary(up),"binary64_rounded_pnl_nearest_even":binary(nearest),"binary64_rounded_pnl_toward_zero":binary(trunc)}
        for k,x in vals.items():
            hyp[k]+=int(x==eq)
        if vals["binary64_rounded_pnl_toward_zero"]!=eq:remaining.append((time,tuple(sorted(openpos)),abs(vals["binary64_rounded_pnl_toward_zero"]-eq)))
    req(counts==Counter({(x["state"],x["bucket"]):x["count"] for x in p["markReview"]["positionCounts"]}),"mark state partition")
    req(dict(hyp)=={k:x["exact"] for k,x in h["hypothesisResults"].items()},"hypothesis counts")
    req(len(remaining)==1 and remaining[0][1]==("XRPUSDT",) and remaining[0][2]==F("0.0004591"),"remaining mark")
    t=remaining[0][0];req(any(x["time"]==t and x["symbols"]==["XRPUSDT"] for x in large),"remaining source binding")
    nearest=min(abs(x["time"]-t) for x in ev["events"]);req(nearest==z["nearestEconomicEventMilliseconds"],"event proximity")
    return {"pnlExact":192,"pnlDifferences":1,"markStates":[{"state":k[0],"bucket":k[1],"count":n} for k,n in sorted(counts.items())],"hypothesisExact":dict(hyp),"remainingMarkRows":1,"historicalOpeningVerified":False,"formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False}
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--root",type=Path,required=True);print(json.dumps(audit(ap.parse_args().root),sort_keys=True))
