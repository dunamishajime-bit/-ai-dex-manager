"""Generate synthetic tapes from the frozen owner's R21 market function only.
No market download, no production import, no funding estimation.
"""
import argparse,ast,gzip,hashlib,json,math,subprocess
from pathlib import Path
import numpy as np

PIN="f39d036c612921a8e4e3b3358ea49c75cca0e53f8bb45f9fbb5789cfe3a94dbe"
REGIMES=("BULL","BULL_PULLBACK","BEAR","RANGE","SQUEEZE","REVERSAL")
SEEDS=(202611272401,202611272402,202611272403,202611272404)
SYMS="BTC ETH BNB SOL LINK AVAX DOGE INJ XRP ADA LTC ATOM AAVE NEAR".split()
M=300000; H=3600000; START=1759276800000; END=1790812800000
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("archive_source",type=Path)
    ap.add_argument("work",type=Path)
    ap.add_argument("output",type=Path)
    ap.add_argument("--seed",type=int,default=SEEDS[0],choices=SEEDS)
    ap.add_argument("--regime",choices=REGIMES,required=True)
    a=ap.parse_args()
    raw=a.archive_source.read_bytes()
    if sha(raw)!=PIN:raise ValueError("FROZEN_GENERATOR_SHA_MISMATCH")
    tree=ast.parse(raw.decode("utf-8-sig"))
    nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="market"]
    if len(nodes)!=1:raise ValueError("EXPECTED_ONE_MARKET_FUNCTION")
    n=nodes[0]
    N=(END-START)//M+10*288
    env={"np":np,"math":math,"N":N,"SYMS":SYMS}
    exec(compile(ast.Module(body=[n],type_ignores=[]),"<frozen market function>","exec"),env)
    hs,ms,af,bf=env["market"](a.regime,a.seed)
    case=a.work/(a.regime+"-"+str(a.seed));case.mkdir(parents=True,exist_ok=True)
    start=START-10*24*H
    for s in SYMS:
        # Original generator models venue-specific flow, not a separately simulated Binance price tape.
        h=np.c_[hs[s],af[s][:,1]]
        b=np.c_[hs[s][:,:4],bf[s]]
        assert h.shape==(N//12,6) and b.shape==h.shape and ms[s].shape==(N,5)
        obj={"startH":start,"startM":start,"h":h.tolist(),"m":ms[s].tolist(),"bin":b.tolist()}
        with gzip.GzipFile(filename=str(case/(s+".json.gz")),mode="wb",mtime=0) as f:
            f.write(json.dumps(obj,separators=(",",":"),allow_nan=False).encode())
    scenario={"schema":"gpt01-r21-synthetic-scenario/v1","regime":a.regime,"seed":a.seed,"generatorSha256":PIN,"generatorAstSha256":sha(ast.dump(n,include_attributes=False).encode()),"numpyVersion":np.__version__,"start":START,"end":END,"warmupDays":10,"fundingPolicy":"SYNTHETIC_NO_FUNDING_BY_DESIGN","pricePathPolicy":"original ASTER price path with distinct ASTER/Binance flow; Binance OHLC shared, not independent price path","regimeNotes":"Unmodified original generator, 375 total days instead of 72; REVERSAL still switches at day 36 of generated path; eight SQUEEZE jumps across extended path."}
    (case/"scenario.json").write_text(json.dumps(scenario,indent=2)+"\n",encoding="utf-8")
    dest=a.output/(a.regime+"-"+str(a.seed))
    if (dest/"T02-summary.json").exists():raise ValueError("OUTPUT_ALREADY_EXISTS")
    subprocess.run(["node","--import","tsx","scripts/research/gpt01-r21-annual-model.ts",str(case),"SYNTHETIC_NO_FUNDING",str(dest)],check=True)
    print("SYNTHETIC_CASE_COMPLETE",a.regime,a.seed,flush=True)
if __name__=="__main__":main()

