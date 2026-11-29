"""Lossless intake for recovered private ASTER raw GET responses.
Only read local authorized exports. No signing, account access or trading.
"""
import argparse,collections,hashlib,json,re
from decimal import Decimal
from pathlib import Path
TRADE_TYPES={"userTrades","order","income"}
EXPECTED={"COMMISSION":190,"REALIZED_PNL":93,"FUNDING_FEE":145,"APOLLOX_DEX_REBATE_RECOMMENDED":132}
def sha(b):return hashlib.sha256(b).hexdigest()
def reject_duplicate_keys(pairs):
    out={}
    for k,v in pairs:
        if k in out:raise ValueError("duplicate JSON key")
        out[k]=v
    return out
def parse(raw):
    return json.loads(raw,parse_int=int,parse_float=Decimal,object_pairs_hook=reject_duplicate_keys,parse_constant=lambda _:(_ for _ in ()).throw(ValueError("nonfinite JSON")))
def exact_id(v):
    if isinstance(v,bool) or not isinstance(v,(int,str)) or not re.fullmatch(r"[0-9]+",str(v)):raise ValueError("ID must be exact decimal integer")
    return str(v)
def int_ms(v):
    if isinstance(v,bool) or not isinstance(v,int) or v<0:raise ValueError("timestamp must be integer ms")
    return v
def audit(manifest,root):
    if manifest.get("schema")!="gpt03-private-aster-raw-capture/v1":raise ValueError("manifest schema")
    if manifest.get("sourceClass")!="AUTHORIZED_SIGNED_GET_RAW_RESPONSE_EXPORT":raise ValueError("source claim missing")
    if manifest.get("orderAuthority") is not False:raise ValueError("research-only")
    windows=manifest["windows"];wi={}
    for w in windows:
        wid=w["windowId"];start=int_ms(w["startTime"]);end=int_ms(w["endTimeExclusive"])
        if wid in wi or start>=end:raise ValueError("window identity or bounds")
        wi[wid]=(start,end)
    if len(wi)!=11:raise ValueError("prior capture requires 11 windows")
    files=manifest["responses"];counts=collections.Counter();income_types=collections.Counter();ids=collections.defaultdict(set);duplicates=collections.Counter();large=collections.Counter();queries=collections.Counter();covered=collections.defaultdict(set);paths=set()
    for f in files:
        rel=Path(f["path"])
        if rel.is_absolute():raise ValueError("response path must be relative")
        p=(root/rel).resolve()
        if not p.is_relative_to(root.resolve()) or p in paths:raise ValueError("response path escape or duplicate")
        paths.add(p);b=p.read_bytes()
        if sha(b)!=f["sha256"]:raise ValueError("response byte mismatch")
        kind=f["kind"];wid=f["windowId"];acc=f["accountScope"]
        if kind not in TRADE_TYPES or wid not in wi or not isinstance(acc,str) or not acc:raise ValueError("response role")
        if f.get("httpStatus")!=200 or f.get("method")!="GET":raise ValueError("not successful GET")
        low,high=wi[wid];data=parse(b)
        rows=[data] if kind=="order" and isinstance(data,dict) else data
        if not isinstance(rows,list) or any(not isinstance(r,dict) for r in rows):raise ValueError("expected official JSON rows")
        if len(rows)!=f["rowCount"]:raise ValueError("response count mismatch")
        queries[kind]+=1;covered[kind].add(wid)
        for r in rows:
            if kind=="userTrades":
                if r.get("symbol")!=f.get("symbol"):raise ValueError("trade symbol mismatch")
                i=exact_id(r["id"]);exact_id(r["orderId"]);key=(acc,r["symbol"],i)
                if not low<=int_ms(r["time"])<high:raise ValueError("trade outside window")
            elif kind=="income":
                i=exact_id(r["tranId"]);typ=r["incomeType"];key=(acc,typ,i);income_types[typ]+=1
                if not low<=int_ms(r["time"])<high:raise ValueError("income outside window")
            else:
                i=exact_id(r["orderId"]);key=(acc,r["symbol"],i)
                if not isinstance(r.get("clientOrderId"),str) or not r["clientOrderId"]:raise ValueError("order client ID missing")
            if int(i)>2**53-1:large[kind]+=1
            if key in ids[kind]:duplicates[kind]+=1
            ids[kind].add(key);counts[kind]+=1
    if counts["userTrades"]!=193 or counts["income"]!=560 or dict(income_types)!=EXPECTED:raise ValueError("prior capture counts differ; preserve as separate new capture")
    if queries["userTrades"]!=57 or covered["income"]!=set(wi):raise ValueError("prior capture query coverage differs")
    # Exact IDs cannot prove wire provenance, completeness, or owner attestation.
    return {"schema":"gpt03-private-aster-raw-intake-review/v1","status":"RAW_BYTES_AND_PRIOR_CAPTURE_COUNTS_REVIEWED","windows":len(wi),"queries":dict(queries),"rows":dict(counts),"incomeTypes":dict(income_types),"unsafeJsIntegerRangeRows":dict(large),"duplicateIdentityRows":dict(duplicates),"verifiedResponseFiles":len(paths),"ownerCertified":False,"mtmCertified":False,"orderAuthority":False,"limits":["Byte hashes bind supplied exports; manifest source claim is not independent authentication of signed wire origin. Counts match previously requested 11 windows, not complete account history.","Owner attestation, order lifecycle, funding and rebates, exact opening equity and marks still require reconciliation. No account identifiers or transaction IDs in output."]}
def main():
    p=argparse.ArgumentParser()
    for n in ("manifest","root","report"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();repo=Path(__file__).resolve().parents[2]
    if a.root.resolve().is_relative_to(repo) or a.manifest.resolve().is_relative_to(repo):raise ValueError("private raw evidence must stay outside repo")
    raw=a.manifest.read_bytes();result=audit(parse(raw),a.root);result["manifestSha256"]=sha(raw)
    with a.report.open("x",encoding="utf8",newline="\n") as f:json.dump(result,f,sort_keys=True,indent=2);f.write("\n")
    print(result["status"],result["rows"],flush=True)
if __name__=="__main__":main()
