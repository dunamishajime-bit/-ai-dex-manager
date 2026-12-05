"""Partition official cash by evidence-only candidate attribution; never issue runner DD."""
import argparse,json,runpy,hashlib
from collections import defaultdict,Counter
from fractions import Fraction as F
from pathlib import Path
H=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-rational-mark-replay-20261205.py")))
req,git,read,rational=(H[k] for k in ("req","git","read","rational"))
PIN="084855ea5aa9a9b6d692ff1ed7c13bbe63aac7c8"
REBATE="APOLLOX_DEX_REBATE_RECOMMENDED"
def audit(root):
    root=root.resolve();req(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private input inside repo")
    j=git("aster-reverse-entry-manual-review.json",PIN)
    req(j["formalDdAdmissible"] is False and j["ownerCertified"] is False,"owner authority")
    b=root/"aster-orders-recapture-20261204/reverse-entry-manual-review"
    a=read(b,"aggregate-review.json",j["reviewSha256"])
    p=read(b,"private-review.json",a["privateEvidenceSha256"])
    req(a==j["review"] and p["formalDdAdmissible"] is False,"owner candidate binding")
    owners={(x["symbol"],str(x["orderId"])):x["candidateOwner"] for x in p["owners"]}
    funding={str(x["transactionId"]):x["candidateOwner"] for x in p["fundingCandidates"]}
    unknownfund={str(x["transactionId"]) for x in p["unassignedFunding"]}
    req(len(owners)==157 and len(funding)==141 and len(unknownfund)==4 and not set(funding)&unknownfund,"candidate sets")
    unknown={(x["symbol"],str(i)) for x in p["unassignedRoundTrips"] for i in x["entryTradeIds"]+x["exitTradeIds"]}
    mixed={(x["symbol"],str(x[k])) for x in p["mixedReversalCloses"] for k in ("mixedTradeId","closeTradeId")}
    req(len(unknown)==6 and len(mixed)==2 and not unknown&mixed,"unassigned fill partition")
    raw=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    fills={};inc={}
    def iid(t):return t["incomeType"],str(t["tranId"])
    for pg in raw["responses"]:
        for t in read(root,pg["path"],pg["sha256"]):
            if pg["kind"]=="userTrades":
                k=t["symbol"],str(t["id"]);req(k not in fills,"duplicate fill");fills[k]=t
            else:
                k=iid(t);req(k not in inc,"duplicate income");inc[k]=t
    req(len(fills)==193 and len(inc)==560,"source rows")
    fillbucket={}
    for k,t in fills.items():
        o=owners.get((t["symbol"],str(t["orderId"])))
        req(sum((o is not None,k in unknown,k in mixed))==1,"fill partition")
        fillbucket[k]=("CANDIDATE",o) if o else ("UNASSIGNED","MIXED_REVERSAL" if k in mixed else "UNKNOWN_ROUND_TRIP")
    req(sum(x[0]=="CANDIDATE" for x in fillbucket.values())==185,"candidate fills")
    rows=[];linked=defaultdict(list);expected=defaultdict(F);actual=defaultdict(F);counts=Counter()
    for k,t in sorted(inc.items()):
        typ=k[0];amount=rational(t["income"]);asset=t["asset"];req(asset=="USDT","target asset")
        expected[asset,typ]+=amount
        if typ in ("COMMISSION","REALIZED_PNL"):
            f=t["symbol"],str(t["tradeId"]);req(f in fills,"orphan direct income")
            linked[f,typ].append(t);kind,label=fillbucket[f]
        elif typ=="FUNDING_FEE":
            fid=k[1];req((fid in funding)!=(fid in unknownfund),"funding partition")
            kind,label=("CANDIDATE",funding[fid]) if fid in funding else ("UNASSIGNED","UNKNOWN_FUNDING")
        elif typ==REBATE:
            req(t["symbol"]==t["tradeId"]=="" and t["info"]==typ,"unexpected rebate linkage")
            kind,label="UNASSIGNED","ACCOUNT_REBATE_NO_LINK"
        else:raise ValueError("unhandled income type")
        rows.append({"incomeType":typ,"transactionId":k[1],"asset":asset,"time":t["time"],"amount":str(amount),"classification":kind,"candidateOrResidual":label,"formalOwnerVerified":False})
        actual[asset,typ]+=amount;counts[kind,label,typ]+=1
    req(expected==actual and len(rows)==len(inc),"official cash conservation")
    for f,t in fills.items():
        for typ,amount,asset in (("COMMISSION",-rational(t["commission"]),t["commissionAsset"]),("REALIZED_PNL",rational(t["realizedPnl"]),t["marginAsset"])):
            xs=linked.get((f,typ),[])
            req(all(x["asset"]==asset for x in xs) and sum(rational(x["income"]) for x in xs)==amount,"fee/pnl source match")
    prior=read(root,"official-window-coverage-review-20261205/income-before.json","d63f6413b5995371c700b3e25ea559e3f972a675fbd7807f04a225c751de5044")["rows"]
    rb=[x for x in prior if x["incomeType"]==REBATE]
    req(len(rb)==76 and all(x["symbol"]==x["tradeId"]=="" and x["info"]==REBATE for x in rb),"prewindow rebate linkage")
    # Each fill is counted once as cash commission plus realized PnL, not a second income posting.
    totals=defaultdict(F);counts2=Counter()
    for x in rows:
        key=x["classification"],x["candidateOrResidual"],x["asset"],x["incomeType"]
        totals[key]+=rational(x["amount"])
        counts2[x["classification"],x["incomeType"]]+=1
    recombined=defaultdict(F)
    for (_,_,asset,typ),amount in totals.items():recombined[asset,typ]+=amount
    req(recombined==expected and sum(totals.values())==sum(expected.values()),"bucket conservation by asset/type")
    req(sum(n for (k,t),n in counts2.items() if k=="CANDIDATE")==411,"candidate income count")
    # Reconstruct independent economic-event cash and reconcile, without doubling direct income.
    ev=read(root,"historical-account-anchor-review-20261204/private-relative-account-events.json","e2f61d3d78f417bfe1f0dfc82aa30f9852f41aa49389402f2d0c20d9b5ae3deb")
    expected_events={}
    for (sym,tid),t in fills.items():expected_events["FILL",sym,tid]=rational(t["realizedPnl"])-rational(t["commission"])
    for (typ,tid),t in inc.items():
        if typ in ("FUNDING_FEE",REBATE):expected_events["FUNDING" if typ=="FUNDING_FEE" else "REBATE",t["symbol"],tid]=rational(t["income"])
    actual_events={(x["kind"],x["symbol"],str(x["id"])):rational(x["walletDelta"]) for x in ev["events"]}
    req(len(actual_events)==len(ev["events"])==470 and actual_events==expected_events and sum(actual_events.values())==sum(expected.values()),"economic event reconciliation")
    output={"schema":"gpt02-candidate-income-partition/v1","sourcePin":PIN,"formalOwnerVerified":False,"formalDdAdmissible":False,"orderAuthority":False,"rows":rows,"totals":[{"class":k[0],"candidateOrResidual":k[1],"asset":k[2],"incomeType":k[3],"amount":str(v)} for k,v in sorted(totals.items())]}
    summary={"incomeRows":560,"economicEvents":470,"candidateFillRows":185,"candidateIncomeRows":sum(n for (k,t),n in counts2.items() if k=="CANDIDATE"),"unassignedIncomeRows":sum(n for (k,t),n in counts2.items() if k=="UNASSIGNED"),"targetRebateWithoutDirectLink":132,"priorRebateWithoutDirectLink":76,"candidateOwnerLabels":len(set(owners.values())),"classificationCounts":[{"class":k[0],"incomeType":k[1],"rows":n} for k,n in sorted(counts2.items())],"cashConservationExact":True,"formalOwnerVerified":False,"formalDdAdmissible":False,"ddCalculated":False}
    return summary,output
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--root",type=Path,required=True);ap.add_argument("--private-output",type=Path);args=ap.parse_args()
    summary,output=audit(args.root)
    if args.private_output:
        dest=args.private_output.resolve();req(not dest.is_relative_to(Path(__file__).resolve().parents[2]) and not dest.is_relative_to(args.root.resolve()),"private output must be outside both worktrees")
        payload=(json.dumps(output,sort_keys=True,separators=(",",":"))+"\n").encode()
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open("xb") as f:f.write(payload)
        summary["privateEvidenceSha256"]=hashlib.sha256(payload).hexdigest()
    print(json.dumps(summary,sort_keys=True))
