"""Diagnostic supplemental position and mixed-close cash evidence; no owner certification or DD."""
import argparse,json,hashlib,runpy,subprocess
from collections import Counter,defaultdict
from fractions import Fraction as F
from datetime import datetime
from pathlib import Path
H=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-rational-mark-replay-20261205.py")))
req,git,read,rational,apply=(H[k] for k in ("req","git","read","rational","apply"))
OWNER_PIN="084855ea5aa9a9b6d692ff1ed7c13bbe63aac7c8"
MARK_PIN="3a31080519363f21c2c325068ded7f4857e48135"
MAIL_PIN="1c837e38ab855c91814dc0376770517a70c9b0ac"
BASE_SHA="96af95b2841f9f5aa73ab134bf179a6be057161726515862f8125742610c232e"
CASH_SHA="6bccda6df40690ea6b7905d4ccafb860dd3f95e911fbd19f868b3a7445974cbf"
def audit(root,private,mail):
    root=root.resolve();private=private.resolve();mail=mail.resolve()
    req(all(not p.is_relative_to(Path(__file__).resolve().parents[2]) for p in (root,private,mail)),"private inputs")
    j=git("aster-reverse-entry-manual-review.json",OWNER_PIN)
    req(j["formalDdAdmissible"] is j["ownerCertified"] is False,"owner authority")
    p=read(root,"aster-orders-recapture-20261204/reverse-entry-manual-review/private-review.json",j["review"]["privateEvidenceSha256"])
    old=read(root,"aster-orders-recapture-20261204/grouped-close-review/private-expanded-review.json","11c51857d2b5c0bf1b4da1ec38231da07f35db5425601077ca0ef98c47ee84c4")
    req(p["formalDdAdmissible"] is old["formalDdAdmissible"] is False,"private authority")
    owners={(x["symbol"],str(x["orderId"])):x["candidateOwner"] for x in p["owners"]}
    used={(x["symbol"],str(i)) for x in p["intervals"] for i in x["tradeIds"]}
    raw=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    fills={};income={}
    for pg in raw["responses"]:
        for t in read(root,pg["path"],pg["sha256"]):
            k=(t["symbol"],str(t["id"])) if pg["kind"]=="userTrades" else (t["incomeType"],str(t["tranId"]))
            d=fills if pg["kind"]=="userTrades" else income
            req(k not in d,"duplicate source");d[k]=t
    req(len(fills)==193 and len(income)==560,"source counts")
    o_dir=root/"aster-orders-recapture-20261204"
    om=read(o_dir,"recapture-manifest.json","765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732")
    orders={}
    for pg in om["pages"]:
        for t in read(o_dir,pg["file"],pg["sha256"]):
            k=t["symbol"],str(t["orderId"]);req(k not in orders,"order duplicate");orders[k]=t
    req(len(orders)==306,"order count")
    def ok(t):return t["symbol"],str(t["orderId"])
    def tk(t):return t["symbol"],str(t["id"])
    def delta(t):
        req(t["positionSide"]=="BOTH" and t["side"] in ("BUY","SELL"),"direction")
        return rational(t["qty"])*(1 if t["side"]=="BUY" else -1)
    def episode(sym):
        seq=sorted((t for t in fills.values() if t["symbol"]==sym),key=lambda t:(t["time"],int(t["id"])))
        q=F(0);ep=[];found=[]
        for t in seq:
            ep.append(t);q+=delta(t)
            if q==0:
                if any(tk(t) not in used and ok(t) in owners for t in ep):found.append(ep)
                ep=[]
        req(not ep and len(found)==1,"episode completeness")
        return found[0]
    pe=episode("PENGUUSDT");et=episode("ETHUSDT")
    req(len(pe)==4 and len(et)==3,"episode shape")
    req([owners.get(ok(t)) for t in pe]==["PENGU_DUAL_LS_V2_FINAL"]+["PENGU_RECOVERY_V8"]*3,"PENGU historical labels")
    req([owners.get(ok(t)) for t in et]==["V12_X1.00_ALL",None,None],"ETH historical labels")
    req(all(tk(t) not in used for t in pe+et),"overlap candidate intervals")
    leftovers={k for k,t in fills.items() if ok(t) in owners and k not in used}
    req(leftovers=={tk(t) for t in pe+[et[0]]},"five excluded candidate fills")
    req(not any(t["incomeType"]=="FUNDING_FEE" and any(t["symbol"]==ep[0]["symbol"] and ep[0]["time"]<t["time"]<ep[-1]["time"] for ep in (pe,et)) for t in income.values()),"funding within episodes")
    q=c=F(0);pengu_pnl_exact=0
    for i,t in enumerate(pe):
        d=delta(t);req((i==0 and q==0 and d>0 and orders[ok(t)]["reduceOnly"] is False) or (i>0 and q>0 and d<0 and abs(d)<=q and orders[ok(t)]["reduceOnly"] is True),"PENGU reduction")
        q,c,pnl=apply(q,c,d,rational(t["price"]))
        pengu_pnl_exact+=int(pnl==rational(t["realizedPnl"]))
        req((q==0)==(i==len(pe)-1),"PENGU flat boundary")
    req(q==c==0,"PENGU closed")
    en,mix,close=et;z=old["mixedReversalCandidates"][0];x=p["mixedReversalCloses"][0]
    req(tk(mix)==(z["symbol"],str(z["tradeId"]))==(x["symbol"],str(x["mixedTradeId"])) and tk(close)==(x["symbol"],str(x["closeTradeId"])),"mixed binding")
    req(delta(en)<0<delta(mix) and delta(close)<0 and abs(delta(en))==rational(z["closingQuantity"]) and abs(delta(close))==rational(z["newOpeningQuantity"]) and delta(en)+delta(mix)+delta(close)==0,"mixed quantity")
    q,c,_=apply(F(0),F(0),delta(en),rational(en["price"]))
    q,c,close_pnl=apply(q,c,delta(mix),rational(mix["price"]))
    q,c,residual_pnl=apply(q,c,delta(close),rational(close["price"]))
    req(q==c==0 and close_pnl==rational(mix["realizedPnl"]) and residual_pnl==rational(close["realizedPnl"]),"mixed exact PnL")
    req(z["candidateClosingOwner"]=="V12_X1.00_ALL" and z["feeAllocationVerified"] is z["openingOwnerVerified"] is x["feeAllocationVerified"] is False,"mixed authority")
    mail_agg=json.loads(subprocess.check_output(["git","show",MAIL_PIN+":docs/research/H48_GPT04_DELIVERED_MAIL_ORIGIN_AUDIT_20261205.json"]))
    req(mail_agg["formalDdAdmissible"] is mail_agg["ownerCertified"] is False and mail_agg["mixedPreviousEntryMatchesEmail"] is True,"mail authority")
    ms=read(mail.parent,mail.name,mail_agg["privateExtractSha256"])
    n=[n for n in ms if (n["symbol"],str(n["orderId"]))==ok(en)]
    req(len(n)==1,"mixed entry notification");n=n[0];o=orders[ok(en)]
    at=int(datetime.fromisoformat(n["displayedAtJst"]+"+09:00").timestamp()*1000)
    req(n["logic"]==owners[ok(en)] and n["clientOrderId"]==o["clientOrderId"] and n["side"]==o["side"]==en["side"] and n["reduceOnly"] is o["reduceOnly"] is False and at<=en["time"]<at+1000 and rational(n["quantity"])==rational(en["qty"]) and rational(n["averagePrice"])==rational(en["price"]),"exact entry mail binding")
    cash=read(private,"candidate-income-partition.json",CASH_SHA)
    req(cash["formalDdAdmissible"] is cash["formalOwnerVerified"] is False,"cash authority")
    bycash={(t["incomeType"],str(t["transactionId"])):t for t in cash["rows"]}
    rows=[(k,t) for k,t in income.items() if k[0] in ("COMMISSION","REALIZED_PNL") and t["symbol"]==mix["symbol"] and str(t["tradeId"])==str(mix["id"])]
    pnlrows=[(k,t) for k,t in rows if k[0]=="REALIZED_PNL"];fees=[(k,t) for k,t in rows if k[0]=="COMMISSION"]
    req(len(pnlrows)==len(fees)==1 and rational(pnlrows[0][1]["income"])==close_pnl and rational(fees[0][1]["income"])==-rational(mix["commission"]),"mixed direct income")
    req(all(bycash[k]["classification"]=="UNASSIGNED" and bycash[k]["candidateOrResidual"]=="MIXED_REVERSAL" for k,t in rows),"original cash residual")
    mark=git("aster-one-minute-mark-review.json",MARK_PIN);m=mark["reconstruction"];d=root/"mtm-1m-review-20261205/public-mark-1m"
    req(mark["formalDdAdmissible"] is False and mark["ownerCertified"] is False,"mark authority")
    manifest=read(d,"manifest.json",m["publicManifestSha256"])
    prices={}
    for pg in manifest["pages"]:
        sym=pg["params"]["symbol"]
        if sym not in ("PENGUUSDT","ETHUSDT"):continue
        req(pg["status"]==200 and (d/pg["file"]).stat().st_size==pg["bytes"],"mark page")
        for b in read(d,pg["file"],pg["sha256"]):
            key=b[6]+1,sym;req(key not in prices and b[6]+1==b[0]+60000,"mark boundary");prices[key]=rational(b[4])
    base=read(private,"conditional-mtm-partition-1m.json",BASE_SHA)
    req(base["markPin"]==MARK_PIN and base["cashSha256"]==CASH_SHA and base["formalDdAdmissible"] is base["orderAuthority"] is False and len(base["points"])==109895,"base binding")
    anchor=read(root,"anchor-bridge-review-20261204/private-conditional-backward-review.json","540a37096aa40f6c7818fb7b67c697a070eae4762f9013239878e68cc04f0cb0")
    opening=rational(anchor["conditionalOpeningUSDT"])
    # Supplement is an alternate diagnostic overlay only. Preserve original classification and all cash IDs.
    overlays=[];counts=Counter()
    def position(ep,time):
        q=c=F(0)
        for t in ep:
            if t["time"]>=time:break
            q,c,_=apply(q,c,delta(t),rational(t["price"]))
        return q,c
    for point in base["points"]:
        time=point["time"];net={k:rational(v) for k,v in point["candidateAndResidualNetMtmUSDT"].items()}
        eq=rational(point["accountConditionalEquityUSDT"]);req(sum(net.values(),F(0))==eq-opening,"base conservation")
        moved=defaultdict(F)
        for ep,label in ((pe,"DIAGNOSTIC:PENGU_FAMILY_POSITION"),([en],"DIAGNOSTIC:LEGACY_V12_PRE_REVERSAL_POSITION")):
            start=ep[0]["time"];end=pe[-1]["time"] if ep is pe else mix["time"]
            if not start<time<=end:continue
            q,c=position(ep,time);req(q!=0,"episode open at mark")
            value=q*prices[time,ep[0]["symbol"]]-c
            moved[label]+=value;counts[label]+=1
        candidate_pnl=close_pnl if mix["time"]<time else F(0)
        adjusted=dict(net)
        poskey="UNASSIGNED:UNASSIGNED_POSITION_MTM";cashkey="UNASSIGNED:MIXED_REVERSAL"
        if moved:
            req(poskey in net,"original position residual absent")
            adjusted[poskey]-=sum(moved.values(),F(0));adjusted.update(moved)
        if mix["time"]<time:
            req(cashkey in net,"original mixed cash residual absent")
            adjusted[cashkey]-=candidate_pnl;adjusted["DIAGNOSTIC:LEGACY_V12_MIXED_CLOSING_PNL"]=candidate_pnl
            counts["mixed_close_cash_overlay_points"]+=1
        req(sum(adjusted.values(),F(0))==eq-opening,"overlay conservation")
        if moved:
            overlays.append({"time":time,"diagnosticPositionComponents":{k:str(v) for k,v in sorted(moved.items())}})
    req(sum(counts[k] for k in ("DIAGNOSTIC:PENGU_FAMILY_POSITION","DIAGNOSTIC:LEGACY_V12_PRE_REVERSAL_POSITION"))>0,"empty diagnostic")
    out={"schema":"gpt02-supplemental-diagnostic-structure/v1","baseSha256":BASE_SHA,"formalDdAdmissible":False,"formalOwnerVerified":False,"orderAuthority":False,"officialFeeAllocationVerified":False,"positionOverlays":overlays,"mixedClosingCashDiagnostic":{"effectiveAfterMs":mix["time"],"incomeIdentity":[pnlrows[0][0][0],pnlrows[0][0][1]],"amountUSDT":str(close_pnl),"originalBucket":"UNASSIGNED:MIXED_REVERSAL","diagnosticBucket":"DIAGNOSTIC:LEGACY_V12_MIXED_CLOSING_PNL","mixedFeeRemainsUnassigned":True}}
    return {"outsideClosedCandidateFillsExplained":5,"penguFamilyEpisodeFills":4,"penguRationalPnlExactFills":pengu_pnl_exact,"mixedPreviousEntryMailExact":True,"mixedClosingPnlExact":True,"mixedResidualPnlExact":True,"mixedFeeStillUnassigned":True,"conditionalOverlayPointsConserved":len(base["points"]),"diagnosticPositionCounts":dict(counts),"formalOwnerVerified":False,"formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False},out
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--root",type=Path,required=True);ap.add_argument("--private-root",type=Path,required=True);ap.add_argument("--mail",type=Path,required=True);ap.add_argument("--write",action="store_true");args=ap.parse_args()
    summary,out=audit(args.root,args.private_root,args.mail)
    if args.write:
        payload=(json.dumps(out,sort_keys=True,separators=(",",":"))+"\n").encode()
        with (args.private_root/"supplemental-diagnostic-structure.json").open("xb") as f:f.write(payload)
        summary["privateEvidenceSha256"]=hashlib.sha256(payload).hexdigest()
    print(json.dumps(summary,sort_keys=True))
