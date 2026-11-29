"""Distinguish unavailable pre-onboarding bars from gaps after published ASTER onboarding.
Public GET only. No substitute prices, no trading permissions.
"""
import argparse,datetime,gzip,hashlib,json,urllib.request
from pathlib import Path
URL="https://fapi.asterdex.com/fapi/v3/exchangeInfo"
STEP={"1h":3600000,"5m":300000}
def sha(b):return hashlib.sha256(b).hexdigest()
def classify(t,step,onboard):
    if t+step<=onboard:return "BEFORE_REPORTED_ONBOARD"
    if t<onboard:return "ONBOARD_STRADDLING_BUCKET"
    return "AFTER_REPORTED_ONBOARD"
def iso(t):return datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).isoformat()
def audit(manifest,raw,root):
    e=json.loads(raw);by={s["symbol"]:s for s in e["symbols"]}
    if len(by)!=len(e["symbols"]):raise ValueError("duplicate market metadata")
    m=json.loads(manifest);start,end=m["window"];results=[];totals={}
    for g in m["groups"]:
        if g["venue"]!="ASTER":continue
        sym=g["symbol"]
        for o in g["outputs"]:
            if o["interval"] not in STEP or o["derived"]:continue
            step=STEP[o["interval"]];p=root/o["path"];b=p.read_bytes()
            if sha(b)!=o["sha256"]:raise ValueError("data digest "+str(p))
            rows=[json.loads(x) for x in gzip.decompress(b).splitlines()]
            times=[int(r[0]) for r in rows if start<=int(r[0])<end]
            if len(times)!=len(set(times)) or len(times)!=o["annualRows"]:raise ValueError("source clock mismatch")
            seen=set(times);missing=[t for t in range(start,end,step) if t not in seen]
            if len(missing)!=o["missingBars"]:raise ValueError("manifest gap mismatch")
            meta=by.get(sym);on=meta.get("onboardDate") if meta else None
            if not isinstance(on,int) or on<=0:status="UNKNOWN_METADATA";counts={"UNKNOWN_METADATA":len(missing)};before=None;after=None
            else:
                counts={k:0 for k in ("BEFORE_REPORTED_ONBOARD","ONBOARD_STRADDLING_BUCKET","AFTER_REPORTED_ONBOARD")}
                for t in missing:counts[classify(t,step,on)]+=1
                before=sum(t+step<=on for t in times)
                after=[t for t in missing if t>=on]
                status="COMPLETE_FROM_REPORTED_ONBOARD" if not after else "POST_ONBOARD_GAPS_REMAIN"
                if before:status="ONBOARD_METADATA_NOT_HISTORICAL_LISTING_PROOF"
            row={"symbol":sym,"interval":o["interval"],"currentContractMetadata":{k:meta.get(k) for k in ("symbol","onboardDate","deliveryDate","contractType","status","baseAsset","quoteAsset")} if meta else None,"onboardUtc":iso(on) if isinstance(on,int) and on>0 else None,"firstAnnualUtc":iso(min(times)) if times else None,"firstAnnual":min(times) if times else None,"annualRows":len(times),"missingBars":len(missing),"missingByClass":counts,"presentBeforeReportedOnboard":before,"firstPostOnboardMissing":after[0] if after else None,"postOnboardMissingExamples":after[:10] if after else [],"dataSha256":o["sha256"],"classification":status}
            results.append(row)
            t=totals.setdefault(o["interval"],{"series":0,"missingBars":0,"before":0,"straddling":0,"after":0,"unknown":0})
            t["series"]+=1;t["missingBars"]+=len(missing);t["before"]+=counts.get("BEFORE_REPORTED_ONBOARD",0);t["straddling"]+=counts.get("ONBOARD_STRADDLING_BUCKET",0);t["after"]+=counts.get("AFTER_REPORTED_ONBOARD",0);t["unknown"]+=counts.get("UNKNOWN_METADATA",0)
    if len(results)!=76:raise ValueError("expected ASTER 38 x two timeframes")
    return {"schema":"gpt03-aster-onboard-gap-audit/v1","sourceUrl":URL,"sourceClass":"PUBLIC_CURRENT_EXCHANGE_METADATA","exchangeInfoSha256":sha(raw),"serverTime":e.get("serverTime"),"marketManifestSha256":sha(manifest),"window":[start,end],"counts":totals,"series":results,"orderAuthority":False,"limits":["Current exchangeInfo onboardDate describes the currently reported contract; relisting, earlier symbols or metadata corrections may exist. Does not establish that historical trading was impossible on all venues.","Missing buckets before onboardDate are classified against that timestamp; straddling and later gaps reported separately. No zero fill, forward fill or Binance substitution. Current metadata is not used as a historical trading signal.","Completeness of OHLCV after reported onboarding does not establish executable fills, historical L2 or signed MTM."]}
def main():
    p=argparse.ArgumentParser()
    for n in ("manifest","market","raw","report"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    if a.raw.exists():raw=a.raw.read_bytes()
    else:
        with urllib.request.urlopen(urllib.request.Request(URL,headers={"User-Agent":"DisDexResearchPublicSourceAudit/1.0"}),timeout=20) as r:raw=r.read()
        a.raw.parent.mkdir(parents=True,exist_ok=True)
        with a.raw.open("xb") as f:f.write(raw)
    d=audit(a.manifest.read_bytes(),raw,a.market)
    with a.report.open("x",encoding="utf8",newline="\n") as f:json.dump(d,f,indent=2,sort_keys=True);f.write("\n")
    print(json.dumps(d["counts"],sort_keys=True),flush=True)
    for r in d["series"]:
        if r["missingBars"] or r["presentBeforeReportedOnboard"]:print(r["symbol"],r["interval"],r["onboardUtc"],r["firstAnnualUtc"],r["missingByClass"],"pre-onboard present",r["presentBeforeReportedOnboard"],flush=True)
if __name__=="__main__":main()
