"""T16 adjudicate R21 time-exit proxy against pinned public-v4 M5.
Does not change native source or certify executable fills."""
import collections,gzip,json,pathlib,sys,subprocess
from stable4_t16_annual_handoff_audit import sha,BASE
def main(folder):
    root=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129"/"gpt03"/"public-v4"
    report=json.loads((folder/"summary.json").read_bytes())
    manifest_raw=(root/"data-manifest.json").read_bytes()
    pin=report["inputPins"]["gpt03/docs/research/gpt03-data-infrastructure/data-manifest-final.json"]["sha256"]
    assert sha(manifest_raw)==pin
    manifest=json.loads(manifest_raw)
    m={o["path"]:o for g in manifest["groups"] for o in g["outputs"]}
    before=(folder/"union.jsonl.gz").read_bytes();assert sha(before)==report["candidateTape"]["sha256"]
    union=[json.loads(l) for l in gzip.decompress(before).splitlines()]
    bad=[x for x in union if x["status"]=="R21_EXIT_MODEL_CONFLICT"];assert len(bad)==22
    src=subprocess.check_output(["git","show",BASE+":lib/stable4-seven-runner-dryrun-gate.ts"])
    assert b'price:expiryOpen.open' in src
    evidence=[];pins={}
    for sym in sorted({x["symbol"] for x in bad}):
        rel=f"ASTER/{sym}/5m.jsonl.gz";raw=(root/rel).read_bytes();assert sha(raw)==m[rel]["sha256"];pins[rel]=sha(raw)
        target={x["source"]["independentModel"]["exitTs"] for x in bad if x["symbol"]==sym}
        bars={int(b[0]):b for b in (json.loads(l) for l in gzip.decompress(raw).splitlines()) if int(b[0]) in target}
        for x in bad:
            if x["symbol"]!=sym:continue
            a=x["source"]["independentModel"];v=x["source"]["v4IndependentModel"];t=a["exitTs"];b=bars[t]
            assert t==v["exitTs"] and a["entryPrice"]==v["entryPrice"] and a["reason"] in ("R21_TIME24","R21_TIME48") and v["reason"]=="TIME"
            assert t-x["entryTs"]==(24 if x["route"]=="R21_OLD24" else 48)*3600000
            assert float(b[1])==a["exitPrice"]!=v["exitPrice"]
            x["status"]="MODEL_EXIT_AVAILABLE"
            x["source"]["selectedExitModel"]="independentModel"
            x["source"]["r21ConflictAdjudication"]="PINNED_EXPIRY_M5_OPEN_MATCH"
            evidence.append({"symbol":sym,"route":x["route"],"entryTs":x["entryTs"],"exitTs":t,"expiryM5Open":float(b[1]),"expiryM5Volume":float(b[5]),"r21Price":a["exitPrice"],"v4Price":v["exitPrice"]})
    data="".join(json.dumps(x,separators=(",",":"),allow_nan=False)+"\n" for x in union).encode()
    dest=folder/"union-adjudicated.jsonl.gz";dest.write_bytes(gzip.compress(data,mtime=0,compresslevel=9))
    report["priorUnadjudicatedTape"]=report["candidateTape"]
    report["candidateTape"]={"sha256":sha(dest.read_bytes()),"decodedSha256":sha(data)}
    report["statusCounts"]=dict(collections.Counter(x["runner"]+"/"+x["status"] for x in union))
    report["r21TimeExitAdjudication"]={"resolved":len(evidence),"sourceKernelSha256":sha(src),"marketPins":pins,"rows":evidence,"orderAuthority":False,"modelOnly":True}
    (folder/"summary-adjudicated.json").write_bytes((json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("R21_TIME_EXIT_ADJUDICATED",len(evidence),report["statusCounts"],flush=True)
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
