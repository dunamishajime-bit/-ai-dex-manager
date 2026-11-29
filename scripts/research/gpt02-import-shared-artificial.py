"""Import the exact shared GPT03 legacy synthetic series into the GPT02 observer.
Retains original native H1 volumes instead of reaggregated floating-point sums.
No venue calls or live authority.
"""
import hashlib,json,gzip,sys
from pathlib import Path
import numpy as np
shared,out=map(Path,sys.argv[1:3])
raw=(shared/"aligned-manifest.json").read_bytes()
m=json.loads(raw);assert m["orderAuthority"] is False
START,END,T=1759276800000,1790812800000,1758412800000
assert (m["start"],m["end"],m["dataStart"])==(START,END,T)
assert m["generatorSha256"]=="f39d036c612921a8e4e3b3358ea49c75cca0e53f8bb45f9fbb5789cfe3a94dbe"
assert m["fundingPolicy"]=="SYNTHETIC_NO_FUNDING_BY_DESIGN"
syms="BTC TAO TIA DOT JUP RENDER FET HYPE".split()
def sha(b):return hashlib.sha256(b).hexdigest()
out.mkdir(exist_ok=False)
lookup={x["path"]:x for x in m["results"]}
files=[]
for reg in m["regimes"]:
    o={"regime":reg,"seed":202611272401,"start":START,"end":END,"origin":T,"warmupDays":10,"generatorSha256":m["generatorSha256"],"numpyVersion":m["numpyVersion"],"originalSymbolsExact":True,"h":{},"m":{}}
    pins={}
    for sym in syms:
        rel=f"{reg}-202611272401/{sym}.json.gz"
        b=(shared/rel).read_bytes();assert sha(b)==lookup[rel]["sha256"]
        j=json.loads(gzip.decompress(b))
        assert j["startH"]==j["startM"]==T
        h=np.array(j["h"],dtype=np.float64)[:,:5];a=np.array(j["m"],dtype=np.float64)
        assert h.shape==(9000,5) and a.shape==(108000,5) and np.isfinite(h).all() and np.isfinite(a).all()
        o["h"][sym+"USDT"]=h.tolist();o["m"][sym+"USDT"]=a.tolist()
        pins[rel]=sha(b)
    btcH=np.array(o["h"]["BTCUSDT"],dtype=np.float64)
    btcM=np.array(o["m"]["BTCUSDT"],dtype=np.float64)
    p=out/(reg+".json");p.write_text(json.dumps(o,separators=(",",":"),allow_nan=False),encoding="utf8")
    files.append({"regime":reg,"file":p.name,"sha256":sha(p.read_bytes()),"btcH1ArraySha256":sha(btcH.tobytes()),"btcM5ArraySha256":sha(btcM.tobytes()),"sourcePins":pins})
    print(reg,"8 manifest-pinned shared native H1/M5 series imported",flush=True)
(out/"manifest.json").write_text(json.dumps({"schema":"gpt02-gpt03-shared-native-h1-adapter/v1","sourceManifestSha256":sha(raw),"generatorSha256":m["generatorSha256"],"start":START,"end":END,"warmupDays":10,"seed":202611272401,"fundingPolicy":m["fundingPolicy"],"files":files,"orderAuthority":False},indent=2),encoding="utf8")
