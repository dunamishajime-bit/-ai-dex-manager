"""Independent residual PnL/mark diagnostics; never selects a production rounding rule."""
import argparse,json,runpy
from collections import defaultdict,Counter
from fractions import Fraction as F
from pathlib import Path
H=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-rational-mark-replay-20261205.py")))
req,git,read,rational,apply=(H[k] for k in ("req","git","read","rational","apply"))
PIN="c40fe5a16fe7b31d17a2e93322c7296305c1eb6a"
def quant(x,n,mode):
    s=10**n
    return F(round(x*s) if mode=="nearest_even" else int(x*s),s)
def audit(root):
    root=root.resolve();req(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private root inside repo")
    j=git("aster-final-delta-diagnostic-review.json",PIN)
    req(all(j[k] is False for k in ("formalDdAdmissible","ownerCertified","orderAuthority")),"authority")
    a=root/"mtm-final-delta-review-20261205"
    d=read(a,"aggregate-final-delta-review.json",j["deltaReviewSha256"])
    h=read(a,"aggregate-full-pnl-hypothesis-review.json",j["fullPnlReviewSha256"])
    req(d==j["remainingDeltaReview"] and h==j["fullPnlHypothesisReview"] and d["formalDdAdmissible"] is h["formalDdAdmissible"] is False,"aggregate binding")
    raw=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    fills={};income={}
    for pg in raw["responses"]:
        for t in read(root,pg["path"],pg["sha256"]):
            if pg["kind"]=="userTrades":
                k=t["symbol"],str(t["id"]);req(k not in fills,"duplicate fill");fills[k]=t
            else:
                k=t["incomeType"],str(t["tranId"]);req(k not in income,"duplicate income");income[k]=t
    req(len(fills)==193 and len(income)==560 and all(t["asset"]=="USDT" for t in income.values()),"raw scope")
    fs=sorted(fills.values(),key=lambda t:(t["time"],t["symbol"],int(t["id"])))
    pos=defaultdict(lambda:(F(0),F(0)));counts=defaultdict(Counter);target=[]
    for t in fs:
        s=t["symbol"];req(t["positionSide"]=="BOTH" and t["side"] in ("BUY","SELL"),"fill direction")
        q,c=pos[s];delta=rational(t["qty"])*(1 if t["side"]=="BUY" else -1);price=rational(t["price"]);official=rational(t["realizedPnl"])
        nq,nc,pnl=apply(q,c,delta,price);pos[s]=nq,nc
        close=min(abs(q),abs(delta)) if q*delta<0 else F(0)
        def calc(n,mode):
            return close*(price-quant(c/q,n,mode))*(1 if q>0 else -1) if close else F(0)
        values={"exact_rational":pnl,"pnl8_toward_zero":quant(pnl,8,"toward_zero")}
        for n in range(13,17):
            values[f"basis_nearest_even_{n}_pnl8_toward_zero"]=quant(calc(n,"nearest_even"),8,"toward_zero")
        previous=pnl==official
        for k,v in values.items():
            same=v==official;ct=counts[k];ct["exact" if same else "different"]+=1
            ct["previous_difference_resolved"]+=int(not previous and same);ct["previous_exact_broken"]+=int(previous and not same)
            ct["target_exact"]+=int(not previous and same)
        if not previous:
            req(s=="PENGUUSDT" and abs(pnl-official)==F(1,10**8),"target")
            rows=[]
            for n in range(8,17):
                for mode in ("nearest_even","toward_zero"):
                    v=calc(n,mode);rows.append({"digits":n,"mode":mode,"exact":v==official,"afterPnl8dpNearestEvenExact":quant(v,8,"nearest_even")==official,"afterPnl8dpTowardZeroExact":quant(v,8,"toward_zero")==official})
            target.append({"symbol":s,"rawPnlExact":False,"rawPnl8dpNearestEvenExact":quant(pnl,8,"nearest_even")==official,"rawPnl8dpTowardZeroExact":quant(pnl,8,"toward_zero")==official,"entryBasisQuantizationDiagnostics":rows})
    req(len(target)==1 and target[0]==d["penguPrecisionReview"],"PENGU diagnostics")
    req(set(counts)==set(h["hypotheses"]) and all(counts[k]==Counter(v) for k,v in h["hypotheses"].items()),"all PnL hypotheses")
    # Independently reconstruct the one remaining mark using official wallet events.
    m=git("aster-mtm-mark-source-review.json",H["PIN"])["hypothesisReview"]
    large=read(root,"mtm-mark-source-review-20261205/private-mark-difference-groups.json",m["privateEvidenceSha256"])
    remaining=[x for x in large if not x["resolvedBy"]]
    req(len(remaining)==1 and remaining[0]["symbols"]==["XRPUSDT"],"remaining mark binding")
    time=remaining[0]["time"]
    hist=read(root,"historical-account-anchor-review-20261204/private-direct-marks.json","bd9f4f83d8bd30a07f9cb3c10054d956ef0a6a53e41e445073c1a7bdcd37ac86")
    marks=[x for x in hist["marks"] if x["time"]==time];req(bool(marks),"missing observation")
    eq=rational(marks[0]["equityUsd"]);prices={}
    for x in marks:
        req(rational(x["equityUsd"])==eq,"equity conflict")
        for s,y in x["prices"].items():
            y=rational(y);req(s not in prices or prices[s]==y,"price conflict");prices[s]=y
    pos=defaultdict(lambda:(F(0),F(0)))
    for t in fs:
        if t["time"]>time:break
        s=t["symbol"];q,c,_=apply(*pos[s],rational(t["qty"])*(1 if t["side"]=="BUY" else -1),rational(t["price"]));pos[s]=q,c
    openpos={s:(q,c) for s,(q,c) in pos.items() if q};req(set(openpos)=={"XRPUSDT"},"open positions")
    anchor=read(root,"anchor-bridge-review-20261204/private-conditional-backward-review.json","540a37096aa40f6c7818fb7b67c697a070eae4762f9013239878e68cc04f0cb0")
    wallet=rational(anchor["conditionalOpeningUSDT"])+sum(rational(t["income"]) for t in income.values() if t["time"]<=time)
    unrealized=sum(float(quant(q*prices[s]-c,8,"toward_zero")) for s,(q,c) in sorted(openpos.items()))
    base=rational(float(wallet)+unrealized)
    req(abs(base-eq)==F("0.0004591"),"baseline mark difference")
    events=read(root,"historical-account-anchor-review-20261204/private-relative-account-events.json","e2f61d3d78f417bfe1f0dfc82aa30f9852f41aa49389402f2d0c20d9b5ae3deb")["events"]
    near=[x for x in events if abs(x["time"]-time)<=30000]
    req(len(near)==1 and near[0]["kind"]=="REBATE" and time-near[0]["time"]==6581,"near event")
    rebate=near[0];rawRebate=[x for x in income.values() if x["incomeType"]=="COMMISSION_REBATE" and str(x["tranId"])==rebate["id"]]
    # Some evidence IDs include a type prefix; bind by unique time, amount and rebate type instead.
    rawRebate=[x for x in income.values() if x["time"]==rebate["time"] and rational(x["income"])==rational(rebate["walletDelta"]) and "REBATE" in x["incomeType"]]
    req(len(rawRebate)==1,"raw rebate binding")
    amount=rational(rawRebate[0]["income"]);req(abs(amount)==abs(base-eq),"rebate magnitude")
    counterfactual=rational(float(wallet-amount)+unrealized)
    req(counterfactual==eq,"timing counterfactual")
    req(d["xrpTimingReview"]["rawBalanceReadTimestampAvailable"] is False and d["xrpTimingReview"]["rawRebatePostingTimestampAvailable"] is False,"missing timing evidence")
    return {"pnlHypothesisExact":{k:v["exact"] for k,v in counts.items()},"basisRuleUnique":False,"remainingMarkCounterfactualExact":True,"rebateTimeDistanceMs":6581,"historicalTimingProven":False,"formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False}
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--root",type=Path,required=True);print(json.dumps(audit(ap.parse_args().root),sort_keys=True))
