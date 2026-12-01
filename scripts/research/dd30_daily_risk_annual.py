"""Annual controlled risk parity comparison on immutable P91 source-gross tape."""
import inspect,json,gzip,pathlib,sys,math
import dd30_updated_annual_reference as u
import dd30_shared_daily_replay as risk
from stable4_t16_annual_handoff_audit import sha
DOC=pathlib.Path("docs/research/stable4-dd30-integration")
def stock_class(margin):
    seven=u.joint.seven
    s=risk.stock_source(inspect.getsource(seven.Stock),margin)
    for a,b in [('elif not c:reason="NATIVE_REJECTED"','elif not c:reason="NATIVE_REJECTED"\n        elif self.priorVolume and not self.priorVolume(c["symbol"],t):reason="DIAGNOSTIC_PRIOR_M5_ZERO_VOLUME"'),('"SYNTHETIC_ONLY"','"MODELED_ASTER_PREVIOUS_M5_CLOSE"'),('"SYNTHETIC_STOCK_REFERENCE"','"YAHOO_H1_CAUSAL_PROXY"')]:
        assert s.count(a)==1;s=s.replace(a,b)
    ns=dict(vars(seven));exec(compile(s,"<risk_stock>","exec"),ns);return ns["Stock"]
def run(out):
    out.mkdir(exist_ok=False)
    root=DOC/"p91-source-gross/annual";raw=(root/"candidate-tape.json.gz").read_bytes()
    ctl=json.loads((root/"summary.json").read_bytes());assert sha(raw)==ctl["candidateTapeSha256"]
    tape=json.loads(gzip.decompress(raw))
    shared,p,a,r,vol,ages,overlay,pins=u.joint.inputs()
    tmp=out/"market-input";tmp.mkdir()
    base,bars,receipt=u.overdue.prepare(shared,tmp)
    delta=DOC/"updated-annual/v4-supplemental-exits.json.gz"
    if not delta.exists():delta=pathlib.Path.home()/"disdex-dd30-v4-updated-union-20261130/exits/T03-independent-model-exits.json.gz"
    base,bars,rec=u.update(base,bars,shared,delta,receipt,tmp)
    assert {c["id"] for c in base["candidates"]}=={c["id"] for c in tape["candidates"]}
    report=dict(schema="dd30-daily-risk-source-comparison/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,candidateTapeSha256=sha(raw),results=[],limitations=["Public price model only. Shared risk formula and sticky UTC latch restored; PENGU/Q102 only flatten at last completed mark proxy. V52 gate blocks new exposure on shared trip, V52 own flatten unchanged. Crypto settlement clock is M5; normal scheduled exits precede risk check, checks before and after stock phase; PENGU existing modeled DD overlay retained on forced exit with native 6h cooldown. No H48 preemption. V52 margin capital is historical proxy minimum 5 USD using archival conversion, dynamic 4/4.25 equity; actual configured capital not verified. No L2/fills or production changes."])
    for label,sr,margin in (("SHARED_ONLY",True,False),("V52_CAPITAL_ONLY",False,True),("BOTH",True,True)):
        src=u.strict.source()
        if sr:src=risk.patch_source(src)
        ns=dict(vars(u.joint.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])};ns["SharedDaily"]=risk.SharedDaily
        exec(compile(src,"<risk_replay>","exec"),ns);Stock=stock_class(margin)
        for bps in (30,10):
            for mode in ("CURRENT_EQUITY","FIXED_INITIAL"):
                methods,rr,yahoo=p.load_methods();stock=Stock(p,a,r,overlay,methods,rr,yahoo);stock.priorVolume=None
                z=ns["replay"](tape,bars,bps,mode,out/f"{label}-{bps}-{mode}",stock);z.update(variant=label)
                old=next(v for v in ctl["results"] if v["variant"]=="PROXY" and v["bps"]==bps and v["mode"]==mode)
                z.update(controlFinalEquity=old["finalEquity"],controlMaxDd=old["maxDd"])
                report["results"].append(z);print(label,bps,mode,z["finalEquity"],z["maxDd"],z["closed"],z.get("sharedRiskTrips"),z.get("sharedRiskFlattens"),z["stockDailyTrips"],flush=True)
                (out/"summary.json").write_bytes((json.dumps(report,indent=2,allow_nan=False)+"\n").encode())
if __name__=="__main__":run(pathlib.Path(sys.argv[1]))
