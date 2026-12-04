"""GPT02 audit of historical candidate extension and exact Income join coverage.
Historical table bytes are not supplied: do not certify historical source or owner.
No raw identifiers or amounts leave the PC.
"""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import runpy
import subprocess

h=runpy.run_path(str(Path(__file__).with_name("gpt02-h48-order-notification-audit-20261204.py")))
require,read,parse,ident,qty=(h[k] for k in ("require","read","parse","ident","qty"))
PIN="9596b55853305f4e59673fd3ec61c81330de0fa7"
OLD="fd6ff9eeb46339e9a90e853fa65d7ee457e56852"
def git_json(pin,path):
    return parse(subprocess.check_output(["git","show",pin+":"+path]))
def audit(root):
    root=root.resolve()
    require(not root.is_relative_to(Path(__file__).resolve().parents[2]),"private input in repo")
    j=git_json(PIN,"docs/research/h48-gpt01-official-mtm-20261202/aster-historical-lineage-review.json")
    old=git_json(OLD,"docs/research/STABLE4_MTM_HISTORICAL_FILL_LINEAGE_REVIEW_20261128.json")
    q=j["review"];table=q["historicalTableSha256"]
    require(old["historicalTableSha256"]==table and old["historicalTableEntries"]==q["tableEntries"]==26,"historical receipt mismatch")
    require(j["formalDdAdmissible"] is False and j["ownerCertified"] is False,"unexpected formal state")
    r=root/"aster-orders-recapture-20261204"
    p=read(r,"historical-lineage-review/private-lineage-candidates.json",q["privateEvidenceSha256"])
    a=read(r,"historical-lineage-review/aggregate-lineage-review.json",j["reviewSha256"])
    require(p["formalDdAdmissible"] is False and a==q,"candidate aggregate mismatch")
    n=read(r,"notification-review/private-notification-candidates.json","3ebc13e89d9fe58784acbe8a4481d518663cc33d81d14418cfbe7fcc9c55e697")
    m=read(r,"recapture-manifest.json","765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732")
    orders={}
    for f in m["pages"]:
        for o in read(r,f["file"],f["sha256"]):
            k=(o["symbol"],ident(o["orderId"]))
            require(k not in orders,"order conflict");orders[k]=o
    l=read(root,"aster-joined-recapture-20261204/linked-raw-manifest.json","477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32")
    trades={}; counts=Counter(); income=[]
    for f in l["responses"]:
        rows=read(root,f["path"],f["sha256"])
        if f["kind"]=="income":income.extend(rows);continue
        require(f["kind"]=="userTrades","unexpected response type")
        for t in rows:
            k=(t["symbol"],ident(t["id"]));o=(t["symbol"],ident(t["orderId"]))
            require(k not in trades,"duplicate trade");trades[k]=o;counts[o]+=1
    require(len(trades)==193 and len(counts)==165 and len(income)==560,"source counts")
    canon=lambda row:json.dumps(row,sort_keys=True,separators=(",",":"))
    prior=Counter(canon(row) for row in n["rows"])
    merged=Counter(); historical=set(); all_candidates=set(); previous=set()
    for row in p["rows"]:
        k=(row["symbol"],ident(row["orderId"]))
        require(k in orders and k in counts and k not in all_candidates,"candidate order conflict")
        all_candidates.add(k)
        owners=set()
        for e in row["evidence"]:
            require((e["symbol"],ident(e["orderId"]))==k and e["clientOrderId"]==orders[k]["clientOrderId"],"official triple mismatch")
            owners.add(e["candidateOwner"])
            if "notificationSha256" in e:
                merged[canon(e)]+=1;previous.add(k)
            else:
                require(e.get("tableSha256")==table and k not in historical,"historical pin or duplicate")
                historical.add(k)
        require(len(owners)==1 and set(row["candidateOwners"])==owners,"candidate owner conflict")
    require(prior==merged and len(previous)==105 and sum(counts[k] for k in previous)==122,"notification subset mismatch")
    require(not(previous&historical) and len(historical)==10 and sum(counts[k] for k in historical)==12,"historical extension mismatch")
    require(len(all_candidates)==115 and all_candidates==previous|historical and sum(counts[k] for k in all_candidates)==134,"combined coverage")
    # Coverage of exact trade-ID-linked Income only. Candidate does not mean allocation.
    breakdown=defaultdict(Counter); seen=set()
    for x in income:
        typ=x["incomeType"]; ik=(typ,ident(x["tranId"]))
        require(ik not in seen,"duplicate Income");seen.add(ik)
        if typ in ("COMMISSION","REALIZED_PNL"):
            k=(x["symbol"],ident(x["tradeId"]))
            require(k in trades,"missing joined trade")
            bucket="candidate" if trades[k] in all_candidates else "unresolved"
        else:
            bucket="not_allocated"
        breakdown[typ][bucket]+=1
    require(sum(sum(v.values()) for v in breakdown.values())==560,"Income coverage")
    return {"historicalTableReceiptMatches":True,"historicalTableBytesVerified":False,"historicalTripleMatches":len(historical),"additionalCandidateFills":12,"combinedCandidateFills":134,"unresolvedFills":59,"incomeCoverage":dict(breakdown),"ownerAttested":0,"formalDdAdmissible":False,"ddCalculated":False}
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--root",type=Path,required=True)
    print(json.dumps(audit(a.parse_args().root),sort_keys=True))
