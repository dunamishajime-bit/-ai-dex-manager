"""Independently reconstruct Q102 public funding-rate lineage and event coverage.
No signed endpoint, private account history or wallet simulation.
"""
import argparse,collections,csv,gzip,hashlib,io,json,math,subprocess,zipfile
from decimal import Decimal
from pathlib import Path
from stable4_gpt03_peer01_mixed_source_audit import load,M,START,END
PIN="a555e507d5c09441daf35c976a90181775cbf07f"
P="docs/research/stable4-dd30-gpt01/q102-aster-first-overdue-exits/"
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p,h):
    b=p.read_bytes()
    if sha(b)!=h:raise ValueError("source hash mismatch "+p.name)
    return b
def raw_rates(r,sym):
    out={}
    for x in r:
        assert x["symbol"]==sym
        t=int(x["fundingTime"]);v=Decimal(x["fundingRate"])
        assert v.is_finite()
        if START<=t<END:
            assert t not in out or out[t]==v
            out[t]=v
    return out
def merge(dest,src):
    for t,v in src.items():
        assert t not in dest or dest[t]==v
        dest[t]=v
def main():
    p=argparse.ArgumentParser()
    for n in ("root","peer","legacy","input-audit","output"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();fr=a.root/"public-funding-reference";sr=a.root/"aster-funding-supplement"
    sm=json.loads(subprocess.check_output(["git","show",PIN+":"+P+"T05-independent-exit-summary.json"]))
    fb=read(fr/"reference-manifest.json",sm["fundingManifestSha256"]);sb=read(sr/"supplement-manifest.json",sm["fundingSupplementSha256"]);fm=json.loads(fb);supp=json.loads(sb)
    tb=subprocess.check_output(["git","show",PIN+":"+P+"T05-independent-exits.json.gz"]);assert sha(tb)==sm["tapeSha256"]
    tape=json.loads(gzip.decompress(tb))["rows"]
    ia=a.input_audit.read_bytes();audit=json.loads(ia)
    pins={x["symbol"]:x["sha256"] for x in audit["series"] if x["interval"]=="5m"}
    archive={x["name"]:x for x in fm["fundingArchive"]}
    rates={};verified=[];nfiles=0
    for key,h in sm["fundPins"].items():
        venue,sym=key.split("/")
        sp=next((x for x in supp["funding"] if x["symbol"]==sym),None) if venue=="ASTER" else None
        meta=sp or next(x for x in fm["fundingSeries"] if x["symbol"]==sym and x["venue"]==venue)
        assert meta["sha256"]==h
        normalized=[json.loads(l) for l in gzip.decompress(read((sr if sp else fr)/meta["path"],h)).splitlines()]
        want={r[0]:Decimal(r[1]) for r in normalized}
        assert len(want)==len(normalized)==meta["rows"]
        raw={};files=0
        if sp:
            for x in sp["pages"]:
                b=read(sr/x["path"],x["sha256"]);z=json.loads(b);assert len(z)==x["rows"]
                merge(raw,raw_rates(z,sym));files+=1
        elif venue=="ASTER":
            for x in meta["sources"]:
                b=read(a.legacy/x["name"],x["sha256"]);z=json.loads(b);assert len(z)==x["rows"]
                merge(raw,raw_rates(z,sym));files+=1
        else:
            for x in meta["sources"]:
                arc=archive[x["name"]];assert arc["status"]=="VERIFIED" and arc["publisherSha256"]==x["sha256"]
                b=read(fr/"binance-raw"/x["name"],x["sha256"])
                with zipfile.ZipFile(io.BytesIO(b)) as z:
                    assert z.namelist()==[Path(x["name"]).stem+".csv"]
                    rr=list(csv.DictReader(io.TextIOWrapper(z.open(z.namelist()[0]),encoding="utf-8-sig")))
                assert len(rr)==x["rows"]
                d={}
                for v in rr:
                    t=int(v["calc_time"]);r=Decimal(v["last_funding_rate"])
                    assert r.is_finite() and t not in d
                    if START<=t<END:d[t]=r
                merge(raw,d);files+=1
        assert raw==want,("normalized differs from raw",key)
        rates[key]=want;verified.append({"key":key,"rows":len(want),"rawFiles":files,"normalizedSha256":h});nfiles+=files
    stats=collections.Counter();boundary=collections.Counter();skips=0;examples=[]
    for sym in sorted({r["signal"]["symbol"] for r in tape}):
        bars=load(a.peer/"gpt01-aster-first-q102-inputs"/(sym+"-5m.jsonl.gz"),pins[sym])
        for x in tape:
            sig=x["signal"];z=x["exit"]
            if sig["symbol"]!=sym or "entryPrice" not in z:continue
            entry=z["modelEntryTs"];end=z.get("exitTs",z.get("observedThrough"));expected=[]
            for venue in ("ASTER","BINANCE"):
                for t,r in rates[venue+"/"+sym].items():
                    if t==entry or t==end:
                        if venue==x["entryVenue"]:boundary["entry" if t==entry else "exit"]+=1
                    if not entry<t<end:continue
                    mt=t//M*M-M;bar=bars.get(mt)
                    if bar is None or bar[-1]!=venue:skips+=1;continue
                    expected.append({"sourceTs":t,"venue":venue,"rate":r,"markTs":mt,"atMs":(t+M-1)//M*M,"markProxy":bar[4],"cashflowPerUnit":-sig["side"]*float(r)*bar[4]})
            expected.sort(key=lambda z:z["sourceTs"]);actual=x["fundingEvents"]
            assert len(expected)==len(actual)
            for u,v in zip(expected,actual):
                assert all(u[k]==v[k] for k in ("sourceTs","venue","markTs","atMs","markProxy"))
                assert u["rate"]==Decimal(str(v["rate"]))
                assert math.isclose(u["cashflowPerUnit"],v["cashflowPerUnit"],rel_tol=1e-12,abs_tol=1e-12)
                stats[u["venue"]]+=1
    assert sum(stats.values())==1009
    d={"schema":"gpt03-q102-public-funding-raw-lineage/v1","peerCommit":PIN,"tapeSha256":sha(tb),"inputAuditSha256":sha(ia),"referenceManifestSha256":sha(fb),"supplementManifestSha256":sha(sb),"series":verified,"seriesCount":len(verified),"rawFilesVerified":nfiles,"rawRateRowsVerified":sum(x["rows"] for x in verified),"modeledEventCounts":dict(stats),"sameVenueBoundaryRatesExcluded":dict(boundary),"otherVenueOrMissingMarkRatesExcluded":skips,"rateMismatch":0,"modeledEventMismatch":0,"orderAuthority":False,"officialAccountFundingCertified":False,"limits":["All normalized timestamps/rates matched captured raw public API responses or publisher-SHA-pinned ZIPs. Completeness of exchange historical endpoint is not proven. Exact entry/exit boundary rates excluded under original model. No actual account income or signed funding evidence.","No new orders, trading policy or wallet replay."]}
    with a.output.open("x",encoding="utf8",newline="\n") as f:json.dump(d,f,indent=2,sort_keys=True);f.write("\n")
    print(json.dumps({k:v for k,v in d.items() if k not in ("series","limits")}),flush=True)
if __name__=="__main__":main()
