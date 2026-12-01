"""T15 seven-sleeve common wallet with dynamic synthetic V52 basis stress.
Pinned peer pure methods only, no exchange I/O or production authority."""
import ast,inspect,textwrap,types,sys,json,gzip,pathlib,collections,math,datetime as dt
from decimal import Decimal
import numpy as np
import stable4_t15_shared_partial_wallet as base
import stable4_t15_aligned_bull_wallet as four
import stable4_t15_common_six_wallet as six
from stable4_t16_annual_handoff_audit import git,sha,START,END,H,M
from stable4_t13_offline_admission import Exposure,project,CAPS
PIN="6df5ee23"
ROOT=pathlib.Path(__file__).resolve().parents[2]
PEER="scripts/research/gpt02-v52-annual-synthetic.py"
def peer():
    raw=git("show",PIN+":"+PEER)
    mod=types.ModuleType("gpt02_pinned_v52_model");mod.__file__=str(ROOT/PEER);sys.modules[mod.__name__]=mod
    exec(compile(raw,mod.__file__,"exec"),mod.__dict__)
    return mod,sha(raw)
class Stock:
    def __init__(self,p,a,r,overlay,ns,risk,yahoo):
        self.p=p;self.a=a;self.r=r;self.overlay=overlay;self.ns=ns;self.risk=risk
        self.state={};self.now=START;self.current=None;self.last=None;self.positions={};self.events=[];self.daily=[];self.telemetry=[];self.latch=None;self.flatten=None;self.day=None;self.daycapital=10000.;self.day_trades=[];self.nyday=None;self.attempted=set();self.closed_today=0
        self.gatebars=p.synthetic_yahoo(r)
        b=types.SimpleNamespace(**{k:v for k,v in ns.items() if k.startswith("V11_") or k=="SYMBOLS"})
        b.now_ms=lambda:self.now;b.finite=p.finite;b.bps_change=lambda x,y:(x/y-1)*10000;b.ny_seconds=lambda:p.seconds(self.now);b.clock=p.clock
        ns.update(base=b,now_ms=b.now_ms,finite=p.finite,bps_change=b.bps_change,append_v52_diagnostic=lambda _state,**kw:self.telemetry.append(kw["row"]))
        s=types.SimpleNamespace(state=self.state,v11_notional=20000.,stock_gross_cap=4.,aster_maker_fee_bps=0.,aster_taker_fee_bps=6.,v11_safety_buffer_bps=5.,spreads={},mids={})
        s.estimate_v11_cost=types.MethodType(ns["estimate_v11_cost"],s);s.positions=lambda:self.positions;s.current_local_time=lambda:p.local(self.now)
        s.save=lambda:None;s.log=lambda *a,**kw:None
        s._amzn_short_yahoo_gate=lambda t:yahoo["evaluate_amzn_short_yahoo_gate"](decision_ms=t,bars=[b for b in self.gatebars if t-7*86400000<=b["start_ms"]<t])
        self.s=s
    def rows(self,t):
        p=self.p;i=(t-p.ORIGIN)//M
        if not 0<=i<len(self.a[p.SYMS[0]]) or not self.a[p.SYMS[0]][i,8]:return None
        result={}
        for sym in p.SYMS:
            ref=float(self.r[sym][i,1]);mid=float(self.a[sym][i,1]);b,sp,d=self.overlay[sym]
            mid*=1+float(b[i])/10000;spread=float(sp[i]);dep=float(d[i]);bid,ask=mid*(1-spread/20000),mid*(1+spread/20000);qb,qa=dep/bid,dep/ask
            book=self.ns["Book"]("SYNTHETIC_ONLY",sym,bid,qb,ask,qa,[(bid,qb)],[(ask,qa)],t,t)
            result[sym]=(book,book,self.ns["ReferenceQuote"](sym,ref,t,t,"SYNTHETIC_STOCK_REFERENCE"))
        return result
    def tick(self,t):
        self.now=t;self.current=self.rows(t) if t<END else None
        if self.current is not None:self.last=self.current
    def mark(self,p):
        assert self.last is not None
        return self.last[p["symbol"]][0].mid
    def step(self,t,active,snapshot,advance,ddr,fee,mode,entry,close):
        p=self.p;ns=self.ns;s=self.s;cur=self.current
        if cur is None:return
        ny=p.local(t);sec=p.seconds(t);nyday=ny.date().isoformat();day=self.risk["utc_day"](t)
        if nyday!=self.nyday:self.state.clear();self.attempted=set();self.closed_today=0;self.nyday=nyday
        eq,_,ex=snapshot(t)
        if day!=self.day:self.day=day;self.daycapital=eq;self.day_trades=[]
        unreal=sum(z["sign"]*z["qty"]*(self.mark(z)-z["entryPrice"]) for z in self.positions.values())
        before=bool(self.latch and self.latch["tripped"] and self.latch["utcDay"]==day)
        self.latch=self.risk["update_v52_strategy_daily_latch"](self.latch,self.day_trades,unreal,self.daycapital,t,3.5,True)
        self.flatten=self.risk["update_v52_strategy_daily_flatten"](self.flatten,self.latch,t)
        if self.latch["tripped"] and not before:self.daily.append({"at":t,"latch":self.latch})
        def close_slot(slot,reason):
            z=self.positions.pop(slot);book=cur[z["symbol"]][0];xp=book.bid if z["sign"]==1 else book.ask
            pnl,xf=close(z,xp,reason)
            self.day_trades.append({"closedAt":t,"realizedPnl":pnl,"commission":xf+z["entryFee"]})
            if slot==p.V50:self.closed_today+=1
        s.close_slot=close_slot
        def gross_snapshot():
            eq,_,ex=snapshot(t);used=sum(float(x.marked_notional) for x in ex if x.runner=="V52")
            return {"equityUsd":eq,"stockGross":used/eq,"totalGross":sum(float(x.marked_notional) for x in ex)/eq}
        s.gross_snapshot=gross_snapshot
        if self.flatten.get("pending"):
            for slot in list(self.positions):close_slot(slot,"V52_STRATEGY_DAILY_LOSS_3P5")
            self.flatten=self.risk["complete_v52_strategy_daily_flatten"](self.flatten,t)
        else:ns["manage_positions"](s,cur)
        eq,pnl,ex=snapshot(t);advance(eq,pnl)
        if sec==p.clock("10:00:00"):ns["record_v11_signal"](s,cur)
        if sec==p.clock("10:30:00"):slot=p.V11;window="10:30"
        elif sec in tuple(p.clock(w+":00") for w in p.WINDOWS):
            slot=p.V50;window=ny.strftime("%H:%M");prior=self.rows(t-10000)
            if prior is not None:self.now=t-10000;ns["capture_v50_signal"](s,window,prior);self.now=t
        else:return
        stock=sum(float(x.marked_notional) for x in ex if x.runner=="V52");total=sum(float(x.marked_notional) for x in ex)
        n=max(0.,min(2*(10000 if mode=="FIXED_INITIAL" else eq),2*eq/(1+2*fee),(4*eq-stock)/(1+4*fee),(4.25*eq-total)/(1+4.25*fee)))*(1-1e-10)
        s.v11_notional=n;prior=self.rows(t-2000);history=[(u,self.rows(u)) for u in range(t-30000,t,5000)]
        for sym in p.SYMS:
            s.spreads[sym]=[(u,q[sym][0].spread_bps) for u,q in history if q is not None];s.mids[sym]=[(t-2000,prior[sym][0].mid)] if prior else []
        self.telemetry.clear()
        if n<=0:c,reject=None,{"ROUTER":["NO_GROSS_CAPACITY"]}
        elif slot==p.V11:c,reject=ns["v11_candidates"](s,cur)
        else:c,reject=ns["v50_candidate"](s,window,cur,n)
        reason=None
        if self.latch["tripped"]:reason="V52_DAILY_HOLD"
        elif ddr["V52"]>.30:reason="RUNNER_CUMULATIVE_DD30"
        elif slot in self.positions:reason="SLOT_OCCUPIED"
        elif slot==p.V50 and self.closed_today>=3:reason="V50_MAX_DAILY_TRADES"
        elif (slot,window) in self.attempted:reason="ATTEMPTED"
        elif not c:reason="NATIVE_REJECTED"
        elif any(z["symbol"]==c["symbol"] for z in self.positions.values()):reason="SAME_SYMBOL_ACTIVE"
        id=f"V52:{slot}:{t}"
        if reason is None:
            ep=float(c["entryPrice"]);q=n/ep;sign=1 if c["side"]=="BUY" else -1;mid=cur[c["symbol"]][0].mid
            gain=sign*q*(mid-ep)
            proj=project(eq+gain,ex,Exposure(id,"V52",Decimal(str(q*mid)),"PENDING",Decimal(str(n*fee))),ddr["V52"],0)
            if not proj.allowed:reason="|".join(proj.reasons)
            else:
                z=dict(id=id,runner="V52",slot=slot,symbol=c["symbol"],route=slot,side="LONG" if sign==1 else "SHORT",sign=sign,entryTs=t,entryPrice=ep,qty=q,entryFee=n*fee,entryBasisBps=c["basisBps"],nextCheckpointAt=t+H,checksCompleted=0,maximumExitAt=t+3*H,exitTs=None,exitPrice=None,fundingEvents=[],fi=0,funded=0.)
                self.positions[slot]=z;self.attempted.add((slot,window));entry(z,n);reason="MODEL_ADMITTED"
        self.events.append(dict(id=id,runner="V52",atMs=t,slot=slot,window=window,reason=reason,candidate=c,rejections=reject,requestedGross=2,notional=n if reason=="MODEL_ADMITTED" else None))
def source():
    s=inspect.getsource(base.replay)
    def patch(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a));s=s.replace(a,b)
    def apply(tree):
        calls=[x for x in ast.walk(tree) if isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id=="patch"]
        for x in sorted(calls,key=lambda n:n.lineno):patch(*[ast.literal_eval(a) for a in x.args])
    apply(ast.parse(inspect.getsource(four.main)))
    tree=ast.parse(inspect.getsource(six.run))
    block=next(ast.literal_eval(x.args[1]) for x in ast.walk(tree) if isinstance(x,ast.Call) and isinstance(x.func,ast.Name) and x.func.id=="p" and isinstance(x.args[1],ast.Constant) and "Additional six-runner lifecycle patches" in str(x.args[1].value))
    apply(ast.parse("if True:\n"+block))
    patch('def replay(x,bars,fee_bps,mode,out):','def replay(x,bars,fee_bps,mode,out,stock):')
    patch('def mark(p,t):return','def mark(p,t):return stock.mark(p) if p["runner"]=="V52" else')
    patch('for t in range(start,end+1,M):','for t in range(start,end+1,M):\n            stock.tick(t)')
    patch('for id,p in list(active.items()):','for id,p in list(active.items()):\n                if p["runner"]=="V52":continue')
    patch('    out.mkdir(parents=True,exist_ok=False)','''    def ratios(ex,eq):
        c=sum(float(z.marked_notional) for z in ex if z.runner!="V52")/eq
        s=sum(float(z.marked_notional) for z in ex if z.runner=="V52")/eq
        return c,s,c+s
    def check_entry(t):
        nonlocal entry_max,entry_breaches
        eq,pnl,ex=snapshot(t);advance(eq,pnl)
        c,s,total=ratios(ex,eq)
        entry_max=max(entry_max,total);bad=c>3+1e-9 or s>4+1e-9 or total>4.25+1e-9
        entry_breaches+=bad;assert not bad,(c,s,total)
    def stock_entry(z,n):
        nonlocal cash,fee_total
        cash-=z["entryFee"];net["V52"]-=z["entryFee"];fee_total+=z["entryFee"]
        active[z["id"]]=z;check_entry(z["entryTs"])
    def stock_close(z,xp,reason):
        nonlocal cash,fee_total
        gain=z["sign"]*z["qty"]*(xp-z["entryPrice"]);xf=z["qty"]*xp*fee
        cash+=gain-xf;net["V52"]+=gain-xf;fee_total+=xf
        trades.append({"id":z["id"],"runner":"V52","symbol":z["symbol"],"entryTs":z["entryTs"],"exitTs":stock.now,"entryPrice":z["entryPrice"],"exitPrice":xp,"qty":z["qty"],"entryFee":z["entryFee"],"exitFee":xf,"funding":0.,"netPnl":gain-xf-z["entryFee"],"exitReason":reason})
        del active[z["id"]];return gain,xf
    max_crypto=max_stock=0.;crypto_drift=stock_drift=total_drift=0
    out.mkdir(parents=True,exist_ok=False)''')
    patch('            if t//(24*H)!=daily:','            stock.step(t,active,snapshot,advance,ddr,fee,mode,stock_entry,stock_close)\n            eq,pnl,ex=snapshot(t);advance(eq,pnl)\n            if t//(24*H)!=daily:')
    patch('used=sum(float(e.marked_notional) for e in ex)\n                    n=min(n,max(0.,(3*eq-used)/(1+3*fee)))*(1-1e-12)','used=sum(float(e.marked_notional) for e in ex if e.runner!="V52")\n                    total=sum(float(e.marked_notional) for e in ex)\n                    n=min(n,max(0.,(3*eq-used)/(1+3*fee)),max(0.,(4.25*eq-total)/(1+4.25*fee)))*(1-1e-12)')
    patch('("V4","FET","PENGU","Q102")','("V4","FET","PENGU","Q102","V52")')
    patch('                    after,ap,ae=snapshot(t);advance(after,ap)\n                    gross=sum(float(v.marked_notional) for v in ae)/after\n                    entry_max=max(entry_max,gross);entry_breaches+=gross>3+1e-9;assert gross<=3+1e-9','                    check_entry(t)')
    patch('eq,pnl,ex=snapshot(t);advance(eq,pnl);gross=sum(float(v.marked_notional) for v in ex)/eq\n            mark_max=max(mark_max,gross);mark_breaches+=gross>3+1e-9','eq,pnl,ex=snapshot(t);advance(eq,pnl);cg,sg,gross=ratios(ex,eq)\n            max_crypto=max(max_crypto,cg);max_stock=max(max_stock,sg);crypto_drift+=cg>3+1e-9;stock_drift+=sg>4+1e-9;total_drift+=gross>4.25+1e-9\n            mark_max=max(mark_max,gross);mark_breaches+=cg>3+1e-9 or sg>4+1e-9 or gross>4.25+1e-9')
    patch('"gross":gross,"dd":dd','"gross":gross,"cryptoGross":cg,"stockGross":sg,"dd":dd')
    patch('    assert sum(counts.values())==len(x["candidates"])','    assert sum(counts.values())==len(x["candidates"])\n    for z in stock.events:counts[("V52",z["reason"])]+=1;decisions.append(z)')
    patch('sum(p["entryFee"]-p["partialPnl"]+p["partialFees"] for p in active.values())','sum(p["entryFee"]-p.get("partialPnl",0)+p.get("partialFees",0) for p in active.values())')
    patch('for name,data in (("decisions",decisions),("trades",trades)):','for name,data in (("decisions",decisions),("trades",trades),("v52daily",stock.daily)):')
    patch('"closed":len(trades),"terminalOpen"','"maxCryptoGross":max_crypto,"maxStockGross":max_stock,"cryptoDriftRows":crypto_drift,"stockDriftRows":stock_drift,"totalDriftRows":total_drift,"stockDecisions":len(stock.events),"stockDailyTrips":len(stock.daily),"closed":len(trades),"terminalOpen"')
    return s
def run(reg,out):
    out.mkdir(exist_ok=False);p,peerhash=peer();shared=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03/synthetic-gpt01-gpt02-aligned-v2"
    local=pathlib.Path.home()/f"disdex-t15-common-six-{reg}-20261130"
    report=json.loads((ROOT/f"docs/research/STABLE4_T15_COMMON_SIX_{reg}_WALLET_20261130.json").read_bytes())
    tape=(local/"candidate-tape.json.gz").read_bytes();assert sha(tape)==report["candidateTapeSha256"];x=json.loads(gzip.decompress(tape))
    mb=(shared/"aligned-manifest.json").read_bytes();m=json.loads(mb);assert sha(mb)==report["inputPins"]["gpt03/docs/research/gpt03-data-infrastructure/synthetic-gpt01-gpt02-aligned-manifest.json"]
    bars={}
    for f,h in report["marketPins"].items():
        path=shared/f;assert sha(path.read_bytes())==h;bars[f.split("/")[-2]]=np.load(path,allow_pickle=False)
    a,r,ip=p.load_case(shared,m,reg);overlay=p.make_overlay(a,reg)
    ns=dict(vars(base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])}
    src=source();exec(compile(src,"<seven_replay>","exec"),ns)
    summary=dict(schema="stable4-t15-seven-basis-stress/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,regime=reg,seed=m["seed"],period=[START,END],cryptoTapeSha256=sha(tape),peerSourceSha256=peerhash,peerSourceRef=PIN,marketPins=ip,commonManifestSha256=sha(mb),results=[],limitations=["Explicit synthetic basis overlay; no actual L2 or venue fills. V52 native candidate methods re-evaluated on joint equity and marked exposure at each clock, not standalone trade list.","No virtual preemption, pending or queue; immediate modeled fills; previous observed stock mid carried during closed sessions; 5m management cadence; early-close research change not adopted.","Runner-only DD30 and V52 daily 3.5% modeled on joint equity at first tradable observation. Existing diagnostic daily equity hold for crypto retained. HYPE ceiling sizing assumed, FET24; crypto fee-net sizing retained."])
    for bps in (10,30):
        for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
            methods,risk,yahoo=p.load_methods();stock=Stock(p,a,r,overlay,methods,risk,yahoo)
            result=ns["replay"](x,bars,bps,mode,out/f"{reg}-{bps}-{mode}",stock)
            summary["results"].append(result);print(reg,bps,mode,result["finalEquity"],result["maxDd"],result["closed"],result["stockDecisions"],result["stockDailyTrips"],flush=True)
    (out/"summary.json").write_bytes((json.dumps(summary,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
if __name__=="__main__":run(sys.argv[1],pathlib.Path(sys.argv[2]))
