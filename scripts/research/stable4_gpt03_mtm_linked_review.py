"""Bind recovered private raw ASTER responses directly to offline owner/MTM review.
Never access venue, issue orders, invent ownership or publish private records.
"""
import argparse,collections,json,hashlib
from decimal import Decimal
from pathlib import Path
try:
    from .stable4_gpt03_mtm_raw_intake import audit,parse,exact_id,int_ms
    from .stable4_gpt03_mtm import reconcile
    from .stable4_gpt03_mtm_timeline import rebuild
except ImportError:
    from stable4_gpt03_mtm_raw_intake import audit,parse,exact_id,int_ms
    from stable4_gpt03_mtm import reconcile
    from stable4_gpt03_mtm_timeline import rebuild
def sha(b):return hashlib.sha256(b).hexdigest()
def dec(v):
    if isinstance(v,(float,bool)) or v is None:raise ValueError("lossless monetary field required")
    n=Decimal(str(v))
    if not n.is_finite():raise ValueError("nonfinite money")
    return n
def money(v):return str(dec(v))
def projection(manifest,root):
    trades={};orders={};income={}
    for f in manifest["responses"]:
        p=(root/f["path"]).resolve()
        if not p.is_relative_to(root.resolve()):raise ValueError("private path escape")
        raw=p.read_bytes()
        if sha(raw)!=f["sha256"]:raise ValueError("raw changed since intake")
        body=parse(raw);kind=f["kind"];acc=f["accountScope"]
        rows=[body] if kind=="order" and isinstance(body,dict) else body
        for r in rows:
            if kind=="userTrades":
                side=r["side"];sym=r["symbol"]
                if side not in ("BUY","SELL"):raise ValueError("invalid official side")
                if r.get("positionSide") not in ("BOTH","LONG","SHORT"):raise ValueError("positionSide missing")
                z={"accountScope":acc,"symbol":sym,"tradeId":exact_id(r["id"]),"orderId":exact_id(r["orderId"]),"time":int_ms(r["time"]),"side":side,"positionSide":r["positionSide"],"quantity":money(r["qty"]),"price":money(r["price"]),"realizedPnl":money(r["realizedPnl"]),"commission":money(r["commission"]),"commissionAsset":r["commissionAsset"]}
                key=(acc,sym,z["tradeId"])
                if key in trades:raise ValueError("duplicate official trade")
                trades[key]=z
            elif kind=="order":
                z={"accountScope":acc,"symbol":r["symbol"],"orderId":exact_id(r["orderId"]),"clientOrderId":r["clientOrderId"]}
                if f.get("symbol") is not None and r["symbol"]!=f["symbol"]:raise ValueError("order symbol mismatch")
                key=(acc,z["symbol"],z["orderId"])
                if key in orders and orders[key]!=z:raise ValueError("conflicting exact order readbacks")
                orders[key]=z
            elif kind=="income":
                z={"accountScope":acc,"symbol":r["symbol"],"transactionId":exact_id(r["tranId"]),"incomeType":r["incomeType"],"time":int_ms(r["time"]),"asset":r["asset"],"income":money(r["income"])}
                key=(acc,z["incomeType"],z["transactionId"])
                if key in income:raise ValueError("duplicate official income")
                income[key]=z
    return {"sourceClass":"OFFICIAL_SIGNED_GET_PRIVATE_EXPORT","trades":list(trades.values()),"orders":list(orders.values()),"income":list(income.values()),"ownerEvidence":[]}
def bind_timeline(data,timeline):
    # No claim about supplied opening balance, official marks, or external flows:
    # those require separate attested evidence. Require exact raw fills and
    # economic income events within requested timeline, reject omitted rows.
    start,end=timeline["start"],timeline["end"]
    required={}
    for r in data["trades"]:
        if not start<=r["time"]<end:continue
        if r["positionSide"]!="BOTH" or r["commissionAsset"]!="USDT":raise ValueError("unsupported hedge mode or fee currency")
        q=dec(r["quantity"])*(1 if r["side"]=="BUY" else -1)
        required[(r["accountScope"],"FILL",r["symbol"],r["tradeId"])]=(r["time"],q,dec(r["price"]),dec(r["realizedPnl"]),dec(r["commission"]))
    types={"FUNDING_FEE":"FUNDING","APOLLOX_DEX_REBATE_RECOMMENDED":"REBATE"}
    for r in data["income"]:
        if not start<=r["time"]<end:continue
        if r["asset"]!="USDT":raise ValueError("unsupported income currency")
        if r["incomeType"] in types:
            required[(r["accountScope"],types[r["incomeType"]],r["symbol"],r["transactionId"])]=(r["time"],dec(r["income"]))
        elif r["incomeType"] not in ("COMMISSION","REALIZED_PNL"):raise ValueError("unclassified income type")
    actual={};external=0
    for e in timeline["events"]:
        if e["kind"]=="EXTERNAL_FLOW":
            external+=1;continue
        k=(e["accountScope"],e["kind"],e.get("symbol"),exact_id(e["id"]))
        if k in actual:raise ValueError("duplicate timeline event")
        actual[k]=(e["time"],dec(e["signedQuantity"]),dec(e["price"]),dec(e["realizedPnl"]),dec(e["commission"])) if e["kind"]=="FILL" else (e["time"],dec(e["amount"]))
    if actual!=required:raise ValueError("timeline fill/income identity or economics mismatch")
    return {"matchedFillAndFundingRebateEvents":len(required),"externalFlowsRequireSeparateEvidence":external}
def main():
    p=argparse.ArgumentParser()
    for n in ("manifest","root","private-output","aggregate-output"):p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--owner-evidence",type=Path);p.add_argument("--timeline",type=Path)
    a=p.parse_args();repo=Path(__file__).resolve().parents[2]
    paths=[a.manifest,a.root,a.private_output]+[v for v in (a.owner_evidence,a.timeline) if v is not None]
    if any(x.resolve().is_relative_to(repo) for x in paths):raise ValueError("private input/output must remain outside repo")
    if a.private_output.resolve()==a.aggregate_output.resolve():raise ValueError("separate private and aggregate reports")
    if a.private_output.exists() or a.aggregate_output.exists():raise ValueError("never overwrite evidence")
    b=a.manifest.read_bytes();m=parse(b);raw=audit(m,a.root);data=projection(m,a.root)
    if a.owner_evidence:
        ob=a.owner_evidence.read_bytes();o=parse(ob)
        if o["rawManifestSha256"]!=sha(b) or not isinstance(o["ownerEvidence"],list):raise ValueError("owner evidence not bound to capture")
        data["ownerEvidence"]=o["ownerEvidence"]
    else:ob=None
    result=reconcile(data);private={"normalized":data,"ownershipReview":result};timeline=None;link=None
    if a.timeline:
        tb=a.timeline.read_bytes();t=parse(tb)
        if t.get("rawManifestSha256")!=sha(b):raise ValueError("timeline not bound to capture")
        link=bind_timeline(data,t);timeline=rebuild(t);private["timelineReview"]=timeline
    else:tb=None
    out={"schema":"gpt03-private-mtm-linked-review/v1","rawManifestSha256":sha(b),"ownerEvidenceSha256":sha(ob) if ob else None,"timelineInputSha256":sha(tb) if tb else None,"rawIntake":raw,"normalizedCounts":{k:len(data[k]) for k in ("trades","orders","income")},"ownerReviewCounts":result["ownerCounts"],"conflictingOrderKeys":result["conflictingOrderKeys"],"timelineBinding":link,"timelineStatus":timeline["status"] if timeline else "BLOCKED_NO_TIMELINE_EXPORT","timelineDiscrepancies":len(timeline.get("discrepancies",[])) if timeline else None,"ownerCertified":False,"mtmCertified":False,"orderAuthority":False,"limits":["Supplied signed-export provenance, owner attestations, initial positions, balances, exact marks and external flows still need independent authority verification. Raw projection is not a certificate. Aggregate report excludes account identifiers and economic amounts.","Commission and realized-PnL income must be independently deduplicated with fills; timeline coverage flags are supplied evidence, not proven by this wrapper. No production mutation."]}
    with a.private_output.open("x",encoding="utf8",newline="\n") as f:json.dump(private,f,indent=2);f.write("\n")
    with a.aggregate_output.open("x",encoding="utf8",newline="\n") as f:json.dump(out,f,indent=2,sort_keys=True);f.write("\n")
    print(out["normalizedCounts"],out["timelineStatus"],flush=True)
if __name__=="__main__":main()
