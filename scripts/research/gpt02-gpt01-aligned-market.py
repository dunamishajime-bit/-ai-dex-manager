"""Extend GPT01's exact frozen market function by appending secondary symbols.
Original symbols/order, seed, duration and generator unchanged. No funding.
"""
import ast,hashlib,json,math,sys
from pathlib import Path
import numpy as np
PIN="f39d036c612921a8e4e3b3358ea49c75cca0e53f8bb45f9fbb5789cfe3a94dbe"
ORIGINAL="BTC ETH BNB SOL LINK AVAX DOGE INJ XRP ADA LTC ATOM AAVE NEAR".split()
EXTRA="TAO TIA DOT JUP RENDER FET HYPE".split()
REGIMES=("BULL","BULL_PULLBACK","BEAR","RANGE","SQUEEZE","REVERSAL")
SEED=202611272401; START=1759276800000; END=1790812800000; M=300000; H=3600000
N=(END-START)//M+10*288; T=START-10*24*H
def sha(x):return hashlib.sha256(x).hexdigest()
def main():
    src,out=map(Path,sys.argv[1:3]);raw=src.read_bytes();assert sha(raw)==PIN
    node=[n for n in ast.parse(raw.decode("utf-8-sig")).body if isinstance(n,ast.FunctionDef) and n.name=="market"]
    assert len(node)==1
    env={"np":np,"math":math,"N":N,"SYMS":ORIGINAL}
    exec(compile(ast.Module(body=node,type_ignores=[]),"<frozen market function>","exec"),env)
    out.mkdir(exist_ok=False);manifest=[]
    for reg in REGIMES:
        env["SYMS"]=ORIGINAL; a,b,c,d=env["market"](reg,SEED)
        env["SYMS"]=ORIGINAL+EXTRA; h,m,af,bf=env["market"](reg,SEED)
        assert all(np.array_equal(x[s],y[s]) for x,y in ((a,h),(b,m),(c,af),(d,bf)) for s in ORIGINAL)
        del a,b,c,d
        data={"regime":reg,"seed":SEED,"start":START,"end":END,"origin":T,"warmupDays":10,"generatorSha256":PIN,"numpyVersion":np.__version__,"originalSymbolsExact":True,"h":{},"m":{}}
        for s in ["BTC"]+EXTRA:
            data["h"][s+"USDT"]=h[s].tolist();data["m"][s+"USDT"]=m[s].tolist()
        p=out/(reg+".json");p.write_text(json.dumps(data,separators=(",",":"),allow_nan=False),encoding="utf-8")
        manifest.append({"regime":reg,"file":p.name,"sha256":sha(p.read_bytes()),"originalSymbolsExact":True,"btcH1ArraySha256":sha(h["BTC"].tobytes()),"btcM5ArraySha256":sha(m["BTC"].tobytes())})
        print(reg,"14 original symbols exact",flush=True)
    (out/"manifest.json").write_text(json.dumps({"generatorSha256":PIN,"seed":SEED,"start":START,"end":END,"warmupDays":10,"numpyVersion":np.__version__,"fundingPolicy":"SYNTHETIC_NO_FUNDING_BY_DESIGN","files":manifest},indent=2),encoding="utf-8")
if __name__=="__main__":main()
