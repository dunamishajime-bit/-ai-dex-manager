"""GPT02 read-only cross-check of fixed GPT01 recapture. No account API or DD reset.
Only aggregate counts leave the authorized PC; never serialize raw rows.
"""
import argparse
from collections import Counter
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess

PIN = "899c445fc3295c5799b9490ec225b74a6769a486"
BASE = "docs/research/h48-gpt01-official-mtm-20261202/"
MANIFEST = "477e1c4d0606bd1fd03f4c10f178952bc824d820306dced0b84f0aecb4defb32"

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def digest(b):
    return hashlib.sha256(b).hexdigest()

def pairs(items):
    out = {}
    for k,v in items:
        require(k not in out, "duplicate JSON key")
        out[k] = v
    return out

def parse(b):
    return json.loads(b, parse_float=Decimal, parse_int=int, object_pairs_hook=pairs)

def exact_id(x):
    require(type(x) in (str,int) and str(x).isascii() and str(x).isdigit(), "nonexact ID")
    return str(x)

def amount(x):
    a = Decimal(str(x))
    require(a.is_finite(), "nonfinite amount")
    return a

def pinned(name):
    return parse(subprocess.check_output(["git","show",PIN+":"+BASE+name]))

def audit(root):
    root = root.resolve()
    repo = Path(__file__).resolve().parents[2]
    require(not root.is_relative_to(repo), "private evidence inside repository")
    joined = pinned("aster-signed-joined-review.json")
    old = pinned("manifest.json")
    manifest_bytes = (root/"aster-joined-recapture-20261204"/"linked-raw-manifest.json").read_bytes()
    require(digest(manifest_bytes) == MANIFEST == joined["rawManifestSha256"], "manifest hash")
    m = parse(manifest_bytes)
    require(m["orderAuthority"] is False and m["recaptureNotOriginalArchive"] is True, "authority")
    windows = {w["windowId"]:(w["startTime"],w["endTimeExclusive"]) for w in m["windows"]}
    spans = sorted(windows.values())
    require(len(spans)==11 and all(a<b for a,b in spans) and all(b==c for (a,b),(c,d) in zip(spans,spans[1:])), "window gap")
    paths=set()
    seen_hashes=set()
    trade={}
    income={}
    orders=set()
    types=Counter()
    queries=Counter()
    coverage=Counter()
    large=0
    for f in m["responses"]:
        p=(root/f["path"]).resolve()
        require(p.is_relative_to(root) and p not in paths, "duplicate/escaping file")
        paths.add(p)
        b=p.read_bytes()
        require(digest(b)==f["sha256"] and f["method"]=="GET" and f["httpStatus"]==200, "response evidence")
        seen_hashes.add(digest(b))
        rows=parse(b)
        require(isinstance(rows,list) and len(rows)==f["rowCount"], "row count")
        kind=f["kind"]; queries[kind]+=1
        lo,hi=windows[f["windowId"]]
        if kind=="income":
            coverage[f["windowId"]]+=1
        for row in rows:
            require(type(row["time"]) is int and lo<=row["time"]<hi,"row time")
            if kind=="userTrades":
                require(row["symbol"]==f["symbol"],"symbol")
                key=(row["symbol"],exact_id(row["id"]))
                require(key not in trade,"duplicate trade")
                trade[key]=row
                orders.add((row["symbol"],exact_id(row["orderId"])))
            elif kind=="income":
                ident=exact_id(row["tranId"])
                key=(row["incomeType"],ident)
                require(key not in income,"duplicate income")
                income[key]=row
                types[key[0]]+=1
                large+=int(int(ident)>2**53-1)
            else:
                raise ValueError("unexpected response kind")
    require(len(paths)==68 and queries=={"income":11,"userTrades":57} and set(coverage)==set(windows) and all(x==1 for x in coverage.values()),"response coverage")
    require(len(trade)==193 and len(income)==560 and len(orders)==165,"aggregate counts")
    require(dict(types)==joined["rawIntake"]["incomeTypes"],"income type counts")
    require(large==145,"large integer count")
    matches=Counter()
    joined_keys=set()
    for (typ,_),row in income.items():
        if typ not in ("COMMISSION","REALIZED_PNL"):
            continue
        k=(row["symbol"],exact_id(row["tradeId"]))
        require(k in trade and (typ,k) not in joined_keys,"income join identity")
        t=trade[k]
        if typ=="COMMISSION":
            require(row["asset"]==t["commissionAsset"] and amount(row["income"])==-amount(t["commission"]),"commission mismatch")
        else:
            require(row["asset"]==t["marginAsset"] and amount(row["income"])==amount(t["realizedPnl"]),"pnl mismatch")
        joined_keys.add((typ,k));matches[typ]+=1
    missing=Counter()
    for k,t in trade.items():
        for typ,field in (("COMMISSION","commission"),("REALIZED_PNL","realizedPnl")):
            if (typ,k) not in joined_keys:
                require(amount(t[field])==0,"unmatched nonzero")
                missing[typ]+=1
    require(matches=={"COMMISSION":190,"REALIZED_PNL":93} and missing=={"COMMISSION":3,"REALIZED_PNL":100},"join counts")
    require(joined["ownerCertified"] is False and joined["formalDdAdmissible"] is False and old["formalDdAdmissible"] is False and old["resetAllowed"] is False,"unexpected approval state")
    require(all(v is None for v in old["runnerCumulativeMtm"].values()),"unexpected MTM values")
    return {"sourceSha":PIN,"responseHashesVerified":len(paths),"trades":len(trade),"orders":len(orders),"income":len(income),"exactJoins":dict(matches),"zeroWithoutIncome":dict(missing),"largeIncomeIds":large,"ownerUnresolved":joined["linkedReviewOwnerCounts"]["UNRESOLVED_OWNER"],"formalDdAdmissible":False,"ddCalculated":False,"orderAuthority":False}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(audit(a.root),sort_keys=True))
