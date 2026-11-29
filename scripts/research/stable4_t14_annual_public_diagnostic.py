"""T14 annual public-market candidate diagnostic, not full native parity."""
import ast,inspect,textwrap,collections,json,gzip,pathlib,math,sys
import numpy as np
import stable4_t15_shared_partial_wallet as base
import stable4_t15_aligned_bull_wallet as four
import stable4_t15_common_six_wallet as six
from stable4_t16_annual_handoff_audit import git,sha,START,END,H,M,P3,BRANCHES
ROOT=pathlib.Path(__file__).resolve().parents[2]
DOC=ROOT/"docs/research"
def source():
    s=inspect.getsource(base.replay)
    def patch(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a));s=s.replace(a,b)
    def apply(tree):
        for x in sorted([x for x in ast.walk(tree) if isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id=="patch"],key=lambda x:x.lineno):
            patch(*[ast.literal_eval(a) for a in x.args])
    apply(ast.parse(inspect.getsource(four.main)))
    tree=ast.parse(inspect.getsource(six.run))
    block=next(ast.literal_eval(x.args[1]) for x in ast.walk(tree) if isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id=="p" and isinstance(x.args[1],ast.Constant) and "Additional six-runner lifecycle patches" in str(x.args[1].value))
    apply(ast.parse("if True:\n"+block))
    patch("market_start=start-10*24*H","market_start=start-M")
    patch('def mark(p,t):return p["entryPrice"] if p["entryTs"]==t else float(bars[p["symbol"]][(t-market_start)//M-1,4])','''def mark(p,t):
        price=p["entryPrice"] if p["entryTs"]==t else float(bars[p["symbol"]][(t-market_start)//M-1,4])
        assert math.isfinite(price) and price>0,("MISSING_HELD_MARK",p["id"],t)
        return price''')
    patch('profit=p["partialPnl"]-p["entryFee"]-p["partialFees"]','profit=p["partialPnl"]-p["entryFee"]-p["partialFees"]+p["funded"]')
    patch('"exitFee":p["partialFees"],"funding":0.','"exitFee":p["partialFees"],"funding":p["funded"]')
    patch('sum(p["entryFee"]-p["partialPnl"]+p["partialFees"] for p in active.values())','sum(p["entryFee"]-p["partialPnl"]+p["partialFees"]-p["funded"] for p in active.values())')
    return s
def run(out):
    out.mkdir(exist_ok=False)
    refs={k:git("rev-parse","origin/"+b).decode().strip() for k,b in BRANCHES.items()}
    u=DOC/"STABLE4_T16_ANNUAL_CANDIDATE_UNION_V2_20261129.jsonl.gz";h=json.loads((DOC/"STABLE4_T16_ANNUAL_HANDOFF_V2_20261129.json").read_bytes());raw=u.read_bytes();assert sha(raw)==h["candidateTape"]["sha256"]
    union=list(map(json.loads,gzip.decompress(raw).splitlines()));assert len(union)==2465
    shared=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03"
    market=shared/"public-v4";fund=shared/"public-funding-reference"
    mb=(market/"data-manifest.json").read_bytes();assert sha(mb)==sha(git("show",refs["gpt03"]+":"+P3+"data-manifest-final.json"))
    fb=(fund/"reference-manifest.json").read_bytes();assert sha(fb)==sha(git("show",refs["gpt03"]+":"+P3+"funding-reference-manifest.json"))
    sm=shared/"aster-funding-supplement";sb=(sm/"supplement-manifest.json").read_bytes();assert sha(sb)==sha(git("show",refs["gpt03"]+":"+P3+"aster-funding-supplement-manifest.json"))
    mm={o["path"]:o for g in json.loads(mb)["groups"] for o in g["outputs"]}
    fm={o["path"]:o for o in json.loads(fb)["fundingSeries"]}
    supp=json.loads(sb);print("SUPPLEMENT_SCHEMA",list(supp),flush=True)
    bars={};rates={};pins={};counts=collections.Counter();match=collections.Counter();cand=[]
    def load(sym):
        if sym in bars:return
        rel=f"ASTER/{sym}/5m.jsonl.gz";b=(market/rel).read_bytes();assert sha(b)==mm[rel]["sha256"];pins["public-v4/"+rel]=sha(b)
        a=np.full(((END-START)//M+1,6),np.nan);last=-1
        for z in map(json.loads,gzip.decompress(b).splitlines()):
            t=int(z[0]);assert t>last and t%M==0;last=t
            if START-M<=t<END:a[(t-(START-M))//M]=z[:6]
        bars[sym]=a
        rel=f"ASTER/{sym}/funding.jsonl.gz";f=fund/rel
        if rel in fm and fm[rel]["rows"]>0:
            b=f.read_bytes();assert sha(b)==fm[rel]["sha256"];pins["public-funding-reference/"+rel]=sha(b)
        else:
            # Exact supplement digest located by path; no substitution of Binance rates.
            f=sm/rel
            if not f.is_file():rates[sym]=None;return
            b=f.read_bytes()
            def walk(o):
                if isinstance(o,dict):
                    if o.get("path")==rel:yield o
                    for v in o.values():yield from walk(v)
                elif isinstance(o,list):
                    for v in o:yield from walk(v)
            rec=list(walk(supp));assert len(rec)==1 and rec[0]["sha256"]==sha(b),(sym,rec);pins["aster-funding-supplement/"+rel]=sha(b)
        z=list(map(json.loads,gzip.decompress(b).splitlines()));assert all(int(x[0])<int(y[0]) for x,y in zip(z,z[1:]));rates[sym]=[(int(x[0]),float(x[1])) for x in z]
    for row in union:
        r=row["runner"];sym=row["symbol"];route=row["route"];t=row["entryTs"];sg=1 if row["side"]=="LONG" else -1;status=row["status"];src=row["source"];gross=row["requestedGross"];ep=xt=xp=None;reason=status;partial=[];cool=0;hard=False;rank=999;family=r;allowed=False
        if r=="V4":
            c=src["entry"]["candidate"];rank=c["rank"];family=c["family"]
            mod=src["independentModel"] if route.startswith("R21_") else src["v4IndependentModel"]
            ep=mod["entryPrice"];xt=mod["exitTs"];xp=mod["exitPrice"];reason=mod["reason"]
            allowed=status=="MODEL_EXIT_AVAILABLE" or (status=="MODEL_TERMINAL_OR_UNRESOLVED" and reason=="PERIOD_END_OPEN")
        elif r=="PENGU":
            mod=src["independentModel"];ep=mod["entryPrice"];partial=mod["exits"];xt=partial[-1]["ts"];xp=partial[-1]["price"];reason=partial[-1]["reason"];cool=mod["cooldownUntilTs"];hard=mod["hardStop"];gross=1.;allowed=status=="MODEL_EXIT_AVAILABLE"
        elif r=="Q102":
            mod=src["independentModel"];t=mod.get("modelEntryTs",t+M);ep=mod.get("entryPrice");xt=mod.get("exitTs");xp=mod.get("exitPrice");reason=mod.get("reason",status)
            allowed=status in ("Q102_MODELED_EXIT_NOT_FILL","Q102_STUDY_END_OPEN_POSITION")
        else:
            mod=src["modelFundingAndExit"];ep=mod["entryPrice"];xt=mod["exitTs"];xp=mod["exitPrice"];reason=src["entry"].get("modelExit",{}).get("reason",src["entry"].get("archivedModeledExit",{}).get("exitReason",status))
            if r=="HYPE":gross=1.5;reason=src["entry"]["modelExit"]["model10"]["exitReason"]
            allowed=status in ("MODEL_EXIT_AVAILABLE","HYPE_SIZING_UNVERIFIED")
        filt=None if allowed else status;events=[]
        if allowed:
            assert ep is not None and ep>0 and START<=t<END and t%M==0
            load(sym);a=bars[sym];i=(t-(START-M))//M
            if not np.isfinite(a[i,1]):filt="ENTRY_MARK_MISSING"
            else:match[r+"/ENTRY_OPEN_MATCH" if math.isclose(ep,a[i,1],rel_tol=1e-10) else r+"/ENTRY_OPEN_DIFF"]+=1
            if rates[sym] is None:filt="FUNDING_SOURCE_MISSING"
            if xt is not None and xt>=END:filt="OUT_OF_WINDOW_EXIT_UNRESOLVED"
            if filt is None:
                assert xt is None or t<xt<END and xp>0
                # Retain exact funding timestamp. Post to next M5 accounting clock, strictly interior.
                for ft,rate in rates[sym]:
                    if not t<ft<(xt or END):continue
                    j=(ft-(START-M))//M-1
                    if not 0<=j<len(a) or not np.isfinite(a[j,4]):filt="FUNDING_MARK_MISSING";break
                    mark=float(a[j,4]);events.append(dict(atMs=((ft+M-1)//M)*M,sourceTs=ft,rate=rate,markProxy=mark,cashflowPerUnit=-sg*rate*mark))
        if filt is not None:events=[]
        if r=="Q102" and ep is None:xt=None;xp=None
        if xt is not None and not t<xt<END:xt=xp=None
        counts[r+"/"+(filt or "MODEL_READY")]+=1
        cand.append(dict(id=f"{r}:{sym}:{route}:{t}",runner=r,symbol=sym,side=row["side"],route=route,rank=rank,family=family,entryTs=t,requestedGross=gross,entryFilter=filt,entryPrice=ep,exitTs=xt,exitPrice=xp,exitReason=reason,fundingEvents=events,partialExits=partial,cooldownUntilTs=cool,hardStop=hard))
    assert len({x["id"] for x in cand})==2465
    x=dict(regime="ANNUAL_PUBLIC_DIAGNOSTIC",period=[START,END,END],candidates=cand)
    p=out/"candidate-tape.json.gz";p.write_bytes(gzip.compress(json.dumps(x,separators=(",",":"),allow_nan=False).encode(),mtime=0))
    r=dict(schema="stable4-t14-annual-public-diagnostic/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,scope=["PENGU","V4","Q102","FET","HYPE","IDLE"],excluded=["V52_NATIVE_L2_MISSING"],period=[START,END],peerCommits=refs,sourceUnionSha256=sha(raw),candidateTapeSha256=sha(p.read_bytes()),candidateStatus=dict(counts),entryOpenParity=dict(match),marketPins=pins,marketManifestSha256=sha(mb),fundingManifestSha256=sha(fb),fundingSupplementSha256=sha(sb),results=[],limitations=["Retrospective partial candidate model, not full causal annual BT. Candidates missing historical source or independent exit excluded; Q102 has 7818 blocked clocks; IDLE 51 history-unverified retained candidates blocked. V52 unavailable. Entry prices retain peer source proxies, not actual fills.","All available public ASTER funding events strictly inside modeled holding, previous completed M5 close proxy (conservative clock), settle next M5, no boundary inference. Funding coverage not official account evidence. PENGU strict 1x; HYPE 1.5x cap assumption; FET24; Q102 source requested gross and one slot. No preemption/pending. Runner DD30; diagnostic daily7.5 hold; no forced close."])
    (out/"preflight.json").write_bytes((json.dumps(r,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("PREFLIGHT",dict(counts),dict(match),"funding",sum(len(c["fundingEvents"]) for c in cand),flush=True)
    ns=dict(vars(base));ns["RUNNERS"]=tuple(r["scope"]);ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])};exec(compile(source(),"<annual_replay>","exec"),ns)
    for bps in (10,30):
        for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
            z=ns["replay"](x,bars,bps,mode,out/f"ANNUAL-{bps}-{mode}");r["results"].append(z)
            print("ANNUAL",bps,mode,z["finalEquity"],z["maxDd"],z["closed"],z["wins"],z["funding"],flush=True)
            (out/"summary.json").write_bytes((json.dumps(r,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
if __name__=="__main__":run(pathlib.Path(sys.argv[1]))
