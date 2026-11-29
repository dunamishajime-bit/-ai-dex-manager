"""Private offline linear USD-M account MTM reconstruction. No venue IO."""
import argparse,json
from decimal import Decimal
from pathlib import Path
from collections import defaultdict
REQUIRED=("initialWalletVerified","initialPositionsVerified","completeFillWindow","completeIncomeWindow","completeExternalFlowWindow","completeMarkWindow","oneWayModeVerified","feeAndPnlIncomeDedupVerified")
ZERO=Decimal(0)
def dec(v):
    if isinstance(v,float) or isinstance(v,bool):raise ValueError("lossless decimal required")
    x=Decimal(str(v))
    if not x.is_finite():raise ValueError("nonfinite")
    return x
def rebuild(data):
    if data.get("sourceClass")!="OFFICIAL_SIGNED_GET_PRIVATE_EXPORT":raise ValueError("official private input required")
    missing=[k for k in REQUIRED if data.get("coverage",{}).get(k) is not True]
    if missing:return {"status":"BLOCKED_INCOMPLETE_COVERAGE","missing":missing,"mtmCertified":False,"orderAuthority":False}
    start,end=data["start"],data["end"]
    if not isinstance(start,int) or not isinstance(end,int) or end<=start:raise ValueError("invalid window")
    wallet={k:dec(v) for k,v in data["startingWalletUSDT"].items()}
    if not wallet:raise ValueError("no account")
    pos={};seen=set();realized=defaultdict(Decimal);commission=defaultdict(Decimal);funding=defaultdict(Decimal);rebate=defaultdict(Decimal);flows=defaultdict(Decimal)
    for r in data["startingPositions"]:
        k=(r["accountScope"],r["symbol"])
        if k in pos or k[0] not in wallet:raise ValueError("duplicate or unknown starting position")
        q,p=dec(r["signedQuantity"]),dec(r["averageEntry"])
        if q==0 or p<=0:raise ValueError("invalid starting position")
        pos[k]=(q,p)
    events=sorted(data["events"],key=lambda x:(x["time"],x["sequence"]))
    points=sorted(data["markSnapshots"],key=lambda x:x["time"])
    if not points or points[0]["time"]!=start or points[-1]["time"]!=end:raise ValueError("boundary marks required")
    if len({x["time"] for x in points})!=len(points):raise ValueError("duplicate mark snapshot")
    if any(not start<=x["time"]<end for x in events):raise ValueError("event outside half-open period")
    if len({(x["time"],x["sequence"]) for x in events})!=len(events):raise ValueError("ambiguous event sequencing")
    i=0;timeline=[];discrepancies=[]
    for snap in points:
        t=snap["time"]
        # Starting snapshot is strictly before period events; subsequent points
        # represent equity immediately before events at their timestamp.
        while i<len(events) and events[i]["time"]<t:
            e=events[i];i+=1;acc=e["accountScope"];kind=e["kind"]
            if acc not in wallet or not isinstance(e["id"],str) or not e["id"]:raise ValueError("invalid event identity")
            k=(acc,kind,e.get("symbol"),e["id"])
            if k in seen:raise ValueError("duplicate economic event")
            seen.add(k)
            if kind=="FILL":
                pk=(acc,e["symbol"]);q,p=pos.get(pk,(ZERO,ZERO));dq=dec(e["signedQuantity"]);px=dec(e["price"]);rp=dec(e["realizedPnl"]);fee=dec(e["commission"])
                if dq==0 or px<=0 or fee<0:raise ValueError("invalid fill")
                q2=q+dq
                expected=ZERO
                if q*dq<0:
                    close=min(abs(q),abs(dq));expected=close*(px-p)*(1 if q>0 else -1)
                if expected!=rp:discrepancies.append({"type":"REALIZED_PNL_DIFFERENCE","event":e["id"],"expected":str(expected),"observed":str(rp)})
                if q2==0:pos.pop(pk,None)
                elif q==0 or q*q2<0:pos[pk]=(q2,px)
                elif q*dq>0:pos[pk]=(q2,(abs(q)*p+abs(dq)*px)/abs(q2))
                else:pos[pk]=(q2,p)
                wallet[acc]+=rp-fee;realized[acc]+=rp;commission[acc]+=fee
            elif kind in ("FUNDING","REBATE","EXTERNAL_FLOW"):
                x=dec(e["amount"]);wallet[acc]+=x
                {"FUNDING":funding,"REBATE":rebate,"EXTERNAL_FLOW":flows}[kind][acc]+=x
            else:raise ValueError("unknown or duplicate fill-income category")
        marks={}
        for m in snap["marks"]:
            pk=(m["accountScope"],m["symbol"])
            if pk in marks or m["time"]!=t:raise ValueError("duplicate or stale mark")
            v=dec(m["markPrice"])
            if v<=0:raise ValueError("invalid mark")
            marks[pk]=v
        missing_marks=set(pos)-set(marks)
        if missing_marks:return {"status":"BLOCKED_MISSING_EXACT_MARKS","missingCount":len(missing_marks),"mtmCertified":False,"orderAuthority":False}
        unrealized=defaultdict(Decimal)
        for pk,(q,p) in pos.items():unrealized[pk[0]]+=q*(marks[pk]-p)
        observed=snap.get("officialEquityUSDT")
        if observed is None:return {"status":"BLOCKED_NO_OFFICIAL_EQUITY_COMPARISON","mtmCertified":False,"orderAuthority":False}
        if set(observed)!=set(wallet):raise ValueError("official account scope mismatch")
        for acc,w in wallet.items():
            equity=w+unrealized[acc]
            if equity!=dec(observed[acc]):discrepancies.append({"type":"ACCOUNT_EQUITY_DIFFERENCE","time":t,"accountScope":acc,"reconstructed":str(equity),"official":str(observed[acc])})
            timeline.append({"time":t,"accountScope":acc,"wallet":str(w),"unrealized":str(unrealized[acc]),"equity":str(equity),"realized":str(realized[acc]),"fees":str(commission[acc]),"funding":str(funding[acc]),"rebate":str(rebate[acc]),"externalFlows":str(flows[acc])})
    return {"status":"RECONSTRUCTED_WITH_DIFFERENCES" if discrepancies else "EXACT_ACCOUNT_COMPARISON_REVIEW_ONLY","timeline":timeline,"discrepancies":discrepancies,"runnerOwnershipCertified":False,"mtmCertified":False,"orderAuthority":False}
def main():
    p=argparse.ArgumentParser();p.add_argument("--private-input",type=Path,required=True);p.add_argument("--private-output",type=Path,required=True);a=p.parse_args()
    root=Path(__file__).resolve().parents[2];out=a.private_output.resolve()
    if out.is_relative_to(root) or out==a.private_input.resolve():raise ValueError("private output must be outside Git and distinct")
    d=json.loads(a.private_input.read_bytes(),parse_float=Decimal)
    with out.open("x",encoding="utf8") as f:json.dump(rebuild(d),f,indent=2)
if __name__=="__main__":main()
