"""Check existing local/committed historic UI snapshot without exporting account identifiers.
Never treat source labels, UI strategy tags or normalized IDs as owner certification.
"""
import argparse,collections,hashlib,json,subprocess
from pathlib import Path
BASE_PATH="data/trade-history-git.json"
PINS=("7f66c3c36b4e556b8d98a6c0739330d5a7ef3f63","ef6b3f8f80cb0f70bf7015efac66627c14998cbf","5ba0a7717ee0ea0ddde8914a9489c3b16d80f15e")
UI_SHA="964baa833a6ef8626db7163f4c4b877175935047a653ef2cf848460d2dfc6880"
def sha(b):return hashlib.sha256(b).hexdigest()
def audit(raw):
    d=json.loads(raw);rows=d.get("entries",[])
    if not isinstance(rows,list):raise ValueError("entries schema")
    counts=lambda k:dict(collections.Counter(str(r.get(k)) for r in rows))
    dates=[r["executedAt"] for r in rows if isinstance(r.get("executedAt"),str)]
    fields={k:sum(r.get(k) is not None for r in rows) for k in ("commission","realizedPnlUsd","netPnlUsd","entryPriceUsd","exitPriceUsd","openedAt","closedAt","sourceAmount","destAmount")}
    id_fields={}
    for k in ("tradeId","orderId"):
        vals=[r[k] for r in rows if isinstance(r.get(k),str) and r[k].isascii() and r[k].isdigit()]
        id_fields[k]={"decimalStringRows":len(vals),"distinctDecimalStrings":len(set(vals)),"aboveJsSafeIntegerRows":sum(int(v)>2**53-1 for v in vals)}
    rawfields=("id","orderId","symbol","side","price","quantity","time")
    return {"sha256":sha(raw),"schemaVersion":d.get("schemaVersion"),"generatedAt":d.get("generatedAt"),"source":d.get("source"),"readOnlyClaim":d.get("readOnly"),"tradeMutationClaim":d.get("tradingMutation"),"entryCount":len(rows),"firstExecutedAt":min(dates) if dates else None,"lastExecutedAt":max(dates) if dates else None,"strategyLabels":counts("strategyId"),"statusLabels":counts("tradeStatus"),"positionVerifiedLabels":counts("positionVerified"),"idSchema":id_fields,"fieldPresence":fields,"completeRawTradeSchemaRows":sum(all(k in r for k in rawfields) for r in rows),"hasIncomeRows":bool(d.get("income")),"hasOrderReadbackRows":bool(d.get("orders")),"ownerCertified":False,"fullWindowCertified":False}
def main():
    p=argparse.ArgumentParser()
    for n in ("local","private-copy","report"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();raw=a.local.read_bytes()
    if sha(raw)!=UI_SHA:raise ValueError("known snapshot drift")
    history=[]
    for pin in PINS:
        b=subprocess.check_output(["git","show",pin+":"+BASE_PATH])
        history.append({"commit":pin,"sameAsLocal":b==raw,**audit(b)})
    if [v["sameAsLocal"] for v in history]!=[True,True,False]:raise ValueError("archive lineage mismatch")
    a.private_copy.parent.mkdir(parents=True,exist_ok=True)
    if a.private_copy.exists():
        if a.private_copy.read_bytes()!=raw:raise ValueError("private copy conflict")
    else:
        with a.private_copy.open("xb") as f:f.write(raw)
    if a.private_copy.read_bytes()!=raw:raise ValueError("copy digest")
    doc={"schema":"gpt03-official-ui-snapshot-limited-lineage/v1","sourcePath":BASE_PATH,"privateCopySha256":sha(raw),"local":audit(raw),"historicalVersions":history,"newSignedRequests":0,"official193RawReacquired":False,"officialIncome560RawReacquired":False,"fullMtmCertified":False,"orderAuthority":False,"limits":["Source label is self-reported in a UI-oriented derived snapshot, not signed HTTP response bytes. No numeric precision claim about upstream conversion. No order/client-order owner proof, no complete query window, no verified funding or account-equity history.","Legacy strategy labels V12 and PENGU_V2 must not be mapped to current V4/P91 without independent exact owner evidence.","Existing snapshot preserved in local private evidence only. No wallet addresses, trade IDs, order IDs, actual quantities or amounts are published in this receipt."]}
    with a.report.open("x",encoding="utf8",newline="\n") as f:json.dump(doc,f,sort_keys=True,indent=2);f.write("\n")
    print("local",doc["local"]["entryCount"],"same bytes",sum(v["sameAsLocal"] for v in history),"raw schema rows",doc["local"]["completeRawTradeSchemaRows"],flush=True)
if __name__=="__main__":main()
