"""Separate Binance Q102 coverage diagnostic; fill only missing publisher-verified February history.
Never merge into adopted ASTER source; no signed or account requests.
"""
import argparse,collections,csv,gzip,hashlib,io,json,zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from stable4_gpt03_binance_archive import fetch,sha
from stable4_gpt03_q102_readiness import ready_clocks,valid_bar,START,END,N,H,utc
def parse_zip(path,sym):
    with zipfile.ZipFile(path) as z:
        names=z.namelist()
        if len(names)!=1 or names[0]!=path.stem+".csv":raise ValueError("unexpected archive member "+str(path))
        rows=[]
        for r in csv.reader(io.TextIOWrapper(z.open(names[0]),encoding="utf-8-sig")):
            if r and r[0]=="open_time":continue
            if len(r)<11:raise ValueError("short archive row")
            x=[int(r[0]),*[float(v) for v in r[1:6]],int(r[6]),float(r[7]),int(r[8]),float(r[9]),float(r[10])]
            if not valid_bar(x) or x[0]%H:raise ValueError("invalid February bar "+sym)
            rows.append(x)
        return rows
def main():
    p=argparse.ArgumentParser()
    for n in ("market","manifest","reference","output","report"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    m=json.loads(a.manifest.read_bytes());ref=json.loads(a.reference.read_bytes());syms=ref["symbols"]
    assert len(syms)==20 and ref["historyHours"]==N
    a.output.mkdir(parents=True,exist_ok=False)
    idx={(g["symbol"],g["sourceInterval"]):g["outputs"][0] for g in m["groups"] if g["venue"]=="BINANCE"}
    by={};needed=[]
    for s in syms:
        o=idx[(s,"1h")];p=a.market/o["path"]
        if sha(p)!=o["sha256"]:raise ValueError("source hash")
        with gzip.open(p,"rt",encoding="utf8") as f:rows=[json.loads(x) for x in f]
        by[s]=(rows,o["sha256"])
        if any(t not in {r[0] for r in rows} for t in (START-N*H,START-N*H+H)):needed.append(s)
    with ThreadPoolExecutor(max_workers=4) as pool:receipts=list(pool.map(lambda s:fetch((s,"1h","2025-02"),a.output,{}),needed))
    report=[];allready=set(range(START,END,H))
    for s in syms:
        rows,digest=by[s];before=ready_clocks(rows)
        r=next((x for x in receipts if x["symbol"]==s),None)
        additions=0;overlap=0
        if r and r["status"].startswith("VERIFIED_"):
            p=a.output/r["name"]
            if sha(p)!=r["publisherSha256"]:raise ValueError("publisher hash")
            existing={x[0]:x for x in rows}
            for x in parse_zip(p,s):
                if x[0]<START-N*H:continue
                if x[0] in existing:
                    y=existing[x[0]]
                    if x[:8]!=y[:8]:raise ValueError("conflicting source bar "+s)
                    overlap+=1
                else:existing[x[0]]=x;additions+=1
            rows=list(existing.values())
        after=ready_clocks(rows)
        if not before<=after:raise ValueError("coverage regression")
        allready.intersection_update(after)
        report.append({"symbol":s,"sourceH1Sha256":digest,"archive":r,"additionalWarmupRows":additions,"exactOverlapRows":overlap,"beforeReady":len(before),"afterReady":len(after),"firstReady":utc(min(after) if after else None)})
        print(s,len(before),"->",len(after),flush=True)
    d={"schema":"gpt03-binance-q102-full-225d-reference/v1","sourceClass":"BINANCE_COMPARISON_ONLY","orderAuthority":False,"nativeAster":False,"studyWindow":[START,END],"historyHours":N,"marketManifestSha256":sha(a.manifest),"requestedArchives":len(needed),"verifiedArchives":sum(r["status"].startswith("VERIFIED_") for r in receipts),"symbols":report,"allUniverseReadyClocks":len(allready),"allUniverseBlockedClocks":8760-len(allready),"limits":["Binance reference coverage only, not adopted ASTER source, not Q102 signal/BT result.","Do not merge these bars with ASTER or change source universe. Existing evaluation prices unchanged."]}
    text=json.dumps(d,sort_keys=True,indent=2)+"\n"
    (a.output/"reference-manifest.json").write_text(text,encoding="utf8",newline="\n")
    with a.report.open("x",encoding="utf8",newline="\n") as f:f.write(text)
    print("READY",len(allready),flush=True)
if __name__=="__main__":main()
