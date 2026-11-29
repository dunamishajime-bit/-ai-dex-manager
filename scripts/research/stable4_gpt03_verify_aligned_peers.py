"""Compare shared synthetic bytes/numeric arrays against actual GPT01/GPT02 data."""
import argparse,gzip,json,hashlib,subprocess
from pathlib import Path
import numpy as np
from stable4_gpt03_gpt01_aligned_synthetic import REGIMES,SEED,LEGACY,SECONDARY,START,END,T,PIN,sha
GPT02="2fb0873e282cd1c4391f4e0fe6df462c253fe171"
def main():
    p=argparse.ArgumentParser()
    for n in ("root","peer1","peer2","report"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    m=json.loads((a.root/"aligned-manifest.json").read_bytes())
    assert m["schema"]=="gpt03-gpt01-gpt02-aligned-annual-synthetic/v2"
    expected=json.loads(subprocess.check_output(["git","show",GPT02+":docs/research/gpt02-secondary-20261129/gpt01-aligned-market-manifest.json"]))
    assert expected["seed"]==SEED and expected["generatorSha256"]==PIN and expected["start"]==START and expected["end"]==END
    idx={(r["case"],r["symbol"]):r for r in m["results"]}
    result=[];nfiles=0
    for item in expected["files"]:
        reg=item["regime"];case=reg+"-"+str(SEED)
        raw=a.peer2/item["file"]
        if sha(raw)!=item["sha256"]:raise ValueError("GPT02 market file hash mismatch")
        peer=json.loads(raw.read_bytes())
        assert (peer["start"],peer["end"],peer["origin"],peer["seed"])==(START,END,T,SEED)
        p1exact=0;p2exact=0
        for sym in [x.removesuffix("USDT") for x in m["symbols"]]:
            r=idx[(reg,sym+"USDT")];p=a.root/r["path"]
            if sha(p)!=r["sha256"]:raise ValueError("common tape hash mismatch")
            with gzip.open(p,"rt",encoding="utf8") as f:d=json.load(f)
            if sym in LEGACY:
                p1=a.peer1/case/(sym+".json.gz")
                if sha(p1)!=r["peerSha256"]:raise ValueError("GPT01 source changed")
                with gzip.open(p1,"rt",encoding="utf8") as f:other=json.load(f)
                if d!=other:raise ValueError("GPT01 JSON numeric mismatch")
                p1exact+=1
            if sym in ["BTC"]+SECONDARY:
                key=sym+"USDT"
                if not np.array_equal(np.asarray(d["h"])[:,:5],np.asarray(peer["h"][key])) or not np.array_equal(np.asarray(d["m"]),np.asarray(peer["m"][key])):raise ValueError("GPT02 numeric mismatch "+reg+" "+sym)
                p2exact+=1
            nfiles+=1
            for f in r["series"]:
                if sha(a.root/f["path"])!=f["sha256"]:raise ValueError("array digest mismatch")
                nfiles+=1
        result.append({"regime":reg,"gpt01ExactSymbols":p1exact,"gpt02ExactSymbols":p2exact,"gpt02FileSha256":item["sha256"]})
        print(reg,"GPT01",p1exact,"GPT02",p2exact,flush=True)
    assert len(result)==6 and all(r["gpt01ExactSymbols"]==14 and r["gpt02ExactSymbols"]==8 for r in result)
    doc={"schema":"gpt03-three-way-synthetic-market-audit/v1","sourceClass":"SYNTHETIC_ONLY","orderAuthority":False,"gpt02Commit":GPT02,"commonManifestSha256":sha(a.root/"aligned-manifest.json"),"start":START,"end":END,"seed":SEED,"verifiedFiles":nfiles,"regimes":result,"limits":["Peer comparisons only cover actual peer inputs on overlapping symbols; not proof of full seven-runner replay","Q102 native long warmup and V52 L2 not satisfied","Only original H1/M5 price and volume and GPT01 H1 flow compared; derived intrahour flow availability guard still required"]}
    a.report.write_text(json.dumps(doc,sort_keys=True,indent=2)+"\n",encoding="utf8",newline="\n")
    print("verified files",nfiles,flush=True)
if __name__=="__main__":main()
