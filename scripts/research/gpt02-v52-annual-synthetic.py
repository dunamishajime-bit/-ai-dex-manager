"""Annual V52 native-method model using GPT03 shared stock reference path.
Separate, explicitly simulated basis/book overlay. No venue client/order calls.
The shared control has no artificial basis. This is not historical L2 or fills.
"""
import ast,dataclasses,datetime as dt,hashlib,json,math,subprocess,sys,types
from pathlib import Path
from typing import List,Tuple,Dict,Optional
from collections import Counter
from zoneinfo import ZoneInfo
import numpy as np
ROOT=Path(__file__).resolve().parents[2]
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
START,END,ORIGIN=1759276800000,1790812800000,1758412800000
M,H=300000,3600000
NY=ZoneInfo("America/New_York")
SEED=202611272401
SYMS=("AMZN","META","MSFT","NVDA","TSLA")
V11,V50="V11_EQ","V50_POST_OPEN_BASIS"
WINDOWS=("11:30","12:30","13:30")
def sha(b):return hashlib.sha256(b).hexdigest()
pins={}
def frozen(rel):
    b=subprocess.check_output(["git","show",BASE+":"+rel],cwd=ROOT)
    assert (ROOT/rel).read_bytes().replace(b"\r\n",b"\n")==b.replace(b"\r\n",b"\n"),("SOURCE_CHANGED",rel)
    pins[rel]=sha(b)
    return b
def cls(tree,name):return next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name==name)
def method(tree,c,m):return next(n for n in cls(tree,c).body if isinstance(n,ast.FunctionDef) and n.name==m)
def compile_nodes(nodes,ns):
    future=ast.ImportFrom(module="__future__",names=[ast.alias(name="annotations")],level=0)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[future,*nodes],type_ignores=[])),"<frozen-methods>","exec"),ns)
def clock(s):return sum(int(v)*60**i for i,v in enumerate(reversed(s.split(":"))))
def local(t):return dt.datetime.fromtimestamp(t/1000,dt.timezone.utc).astimezone(NY)
def seconds(t):d=local(t);return d.hour*3600+d.minute*60+d.second
def finite(x,d=0):
    try:
        z=float(x);return z if math.isfinite(z) else d
    except (ValueError,TypeError):return d
def load_methods():
    base=ast.parse(frozen("scripts/disdex_v13d_v11eq_stock_live_engine.py"))
    v52=ast.parse(frozen("scripts/disdex_v52_aster_only_legacy_engine.py"))
    cfg=json.loads(frozen("config/v52V50Runtime.json"))
    # Verify the adopted legacy wrapper too; no import of its live engine.
    frozen("scripts/disdex_v11eq_aster_only_live_engine.py")
    ns={"__name__":__name__,"dataclasses":dataclasses,"List":List,"Tuple":Tuple,"Dict":Dict,"Optional":Optional}
    constants=[n for n in base.body if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and (n.targets[0].id.startswith("V11_") or n.targets[0].id=="SYMBOLS")]
    compile_nodes(constants+[cls(base,"Book"),cls(base,"ReferenceQuote"),*[method(base,"StockEngine",m) for m in ("estimate_v11_cost","v11_candidates","record_v11_signal")]],ns)
    ns.update(V11_SLOT=V11,V50_SLOT=V50,V50_MIN_ENTRY_BASIS_BPS=cfg["minimumEntryBasisBps"],V50_MAX_ADVERSE_BASIS_MOVE_BPS=10.,V50_MAX_ROUND_TRIP_COST_BPS=cfg["maximumRoundTripCostBps"],V50_CONVERGENCE_BPS=cfg["convergenceBps"],V50_MIN_NET_EDGE_BPS=cfg["minimumNetEdgeBps"],V50_MAX_SPREAD_BPS=cfg["maximumSpreadBps"],V50_BASIS_STOP_MULTIPLE=cfg["basisStopMultiple"],V50_MAX_HOLDING_HOURS=cfg["maximumHoldingHours"])
    compile_nodes([method(v52,"V52AsterOnlyEngine",m) for m in ("capture_v50_signal","v50_candidate","manage_positions")],ns)
    risk={}
    exec(compile(frozen("scripts/disdex_v52_daily_loss.py"),"<daily-risk>","exec"),risk)
    yahoo={}
    # Pure evaluator definition only; no network function is ever invoked.
    exec(compile(frozen("scripts/dd-reduction/v52_amzn_yahoo_gate.py"),"<amzn-gate>","exec"),yahoo)
    return ns,risk,yahoo
def load_case(root,m,reg):
    a={};r={};ip={}
    for s in SYMS:
        rec=next(x for x in m["results"] if x["path"]==f"{reg}-{SEED}/{s}.json.gz")
        for venue,target in [("ASTER",a),("STOCK_REFERENCE",r)]:
            x=next(x for x in rec["series"] if x["venue"]==venue and x["interval"]=="5m")
            p=root/x["path"];assert sha(p.read_bytes())==x["sha256"]
            z=np.load(p,allow_pickle=False)
            assert z.shape==(108000,10) and np.array_equal(z[:,0],np.arange(ORIGIN,END,M)) and np.all(z[:,6]==z[:,0]+M-1)
            target[s]=z;ip[x["path"]]=x["sha256"]
        assert np.array_equal(a[s][:,8],r[s][:,8])
        assert np.array_equal(a[s][:,1:5],r[s][:,1:5]),"CONTROL_PRICE_PATH_NOT_EQUAL"
    assert all(np.array_equal(a[s][:,8],a[SYMS[0]][:,8]) for s in SYMS)
    return a,r,ip
def make_overlay(a,reg):
    rng=np.random.default_rng(SEED+10000+sum(map(ord,reg)))
    # Fixed stress design, not calibrated to historical venue data. Session-open
    # dislocation N(0,90bps), AR(0.98) on successive 5m quotes, innovation 12bps.
    # Independent spread/depth disturbance, no future candle fields.
    result={}
    for s in SYMS:
        n=len(a[s]);basis=np.zeros(n);spread=np.full(n,4.);depth=np.full(n,200000.)
        old=0.;prev=False
        for i,active in enumerate(a[s][:,8].astype(bool)):
            if not active:prev=False;continue
            old=float(rng.normal(0,90)) if not prev else .98*old+float(rng.normal(0,12))
            basis[i]=float(np.clip(old,-600,600));spread[i]=max(1.,float(rng.lognormal(math.log(5),.55)))
            if rng.random()<.025:spread[i]*=5
            depth[i]=200000. if rng.random()>.025 else 10000.
            prev=True
        result[s]=(basis,spread,depth)
    return result
def synthetic_yahoo(r):
    # Derive synthetic session-aligned one-hour bars from fully active M5
    # reference closes. Never make a full H1 bar from a partial session.
    a=r["AMZN"];bars=[]
    for i in np.flatnonzero(a[:,8]):
        t=int(a[i,0])
        if seconds(t)%3600!=1800:continue
        if i+12<=len(a) and np.all(a[i:i+12,8]==1):
            bars.append({"start_ms":t,"close":float(a[i+11,4])})
    return bars
def replay(ns,risk,yahoo,a,r,overlay,reg,bps,sizing,out,control=False,*,early_close_guard=False):
    out.mkdir(exist_ok=False)
    state={};positions={};trades=[];decisions=[];daily_events=[];native_telemetry=[];trace=[]
    now=START;cash=10000.;peak=10000.;maxdd=0.;maxgross=0.;latch=None;flatten=None;day=None;daycapital=10000.
    fees=0.;wins=0;closed_today=0;attempted=set();gatebars=synthetic_yahoo(r)
    last_rows=None;last_t=None;last_day=None;prev_ny=None;day_trades=[]
    rate=bps/20000
    base=types.SimpleNamespace(**{k:v for k,v in ns.items() if k.startswith("V11_") or k=="SYMBOLS"})
    base.now_ms=lambda:now;base.finite=finite;base.bps_change=lambda x,y:(x/y-1)*10000
    base.ny_seconds=lambda:seconds(now);base.clock=clock
    ns.update(base=base,now_ms=base.now_ms,finite=finite,bps_change=base.bps_change,append_v52_diagnostic=lambda _state,**kw:native_telemetry.append(kw["row"]))
    s=types.SimpleNamespace(state=state,v11_notional=20000.,stock_gross_cap=4.,aster_maker_fee_bps=0.,aster_taker_fee_bps=6.,v11_safety_buffer_bps=5.,spreads={},mids={})
    s.estimate_v11_cost=types.MethodType(ns["estimate_v11_cost"],s);s.positions=lambda:positions;s.current_local_time=lambda:local(now)
    s.save=lambda:None;s.log=lambda *a,**kw:None
    s._amzn_short_yahoo_gate=lambda t:yahoo["evaluate_amzn_short_yahoo_gate"](decision_ms=t,bars=[b for b in gatebars if t-7*86400000<=b["start_ms"]<t])
    Book,Quote=ns["Book"],ns["ReferenceQuote"]
    def rows(t):
        i=(t-ORIGIN)//M
        if not (0<=i<len(a[SYMS[0]]) and a[SYMS[0]][i,8]):return None
        result={}
        for sym in SYMS:
            ref=float(r[sym][i,1]);mid=float(a[sym][i,1])
            b,sp,d=overlay[sym];basis=float(b[i]) if not control else 0.
            mid*=1+basis/10000;spread=float(sp[i]) if not control else 4.;dep=float(d[i]) if not control else 200000.
            bid,ask=mid*(1-spread/20000),mid*(1+spread/20000)
            qbid,qask=dep/bid,dep/ask
            book=Book("SYNTHETIC_ONLY",sym,bid,qbid,ask,qask,[(bid,qbid)],[(ask,qask)],t,t)
            result[sym]=(book,book,Quote(sym,ref,t,t,"SYNTHETIC_STOCK_REFERENCE"))
        return result
    def snapshot(q):
        unreal=sum(p["sign"]*p["qty"]*(q[p["symbol"]][0].mid-p["entryPrice"]) for p in positions.values())
        used=sum(p["qty"]*q[p["symbol"]][0].mid for p in positions.values())
        eq=cash+unreal
        assert eq>0
        return eq,unreal,used
    current=None
    s.gross_snapshot=lambda:{"equityUsd":snapshot(current)[0],"stockGross":snapshot(current)[2]/snapshot(current)[0],"totalGross":snapshot(current)[2]/snapshot(current)[0]}
    def close(slot,reason):
        nonlocal cash,fees,wins,closed_today
        p=positions.pop(slot);book=current[p["symbol"]][0]
        ep=book.bid if p["sign"]==1 else book.ask
        gross=p["sign"]*p["qty"]*(ep-p["entryPrice"]);f=ep*p["qty"]*rate
        cash+=gross-f;fees+=f;net=gross-f-p["entryFee"];wins+=net>0
        row={**p,"exitTs":now,"exitPrice":ep,"exitReason":reason,"grossPnl":gross,"exitFee":f,"netPnl":net}
        trades.append(row);day_trades.append({"closedAt":now,"realizedPnl":gross,"commission":f+p["entryFee"]})
        if slot==V50:closed_today+=1
    s.close_slot=close
    for i in np.flatnonzero(a[SYMS[0]][:,8]):
        t=int(a[SYMS[0]][i,0])
        if not START<=t<END:continue
        now=t;current=rows(t);assert current is not None
        ny=local(t);sec=seconds(t);nyday=ny.date().isoformat();utcday=dt.datetime.fromtimestamp(t/1000,dt.timezone.utc).date().isoformat()
        if nyday!=prev_ny:
            state.clear();attempted=set();closed_today=0;prev_ny=nyday
        eq,unreal,used=snapshot(current)
        if utcday!=day:day=utcday;daycapital=eq;day_trades=[]
        peak=max(peak,eq);maxdd=max(maxdd,1-eq/peak)
        previous_trip=bool(latch and latch["tripped"] and latch["utcDay"]==day)
        latch=risk["update_v52_strategy_daily_latch"](latch,day_trades,unreal,daycapital,t,3.5,True)
        flatten=risk["update_v52_strategy_daily_flatten"](flatten,latch,t)
        if latch["tripped"] and not previous_trip:daily_events.append({"at":t,"latch":latch})
        if flatten.get("pending"):
            for slot in list(positions):close(slot,"V52_STRATEGY_DAILY_LOSS_3P5")
            flatten=risk["complete_v52_strategy_daily_flatten"](flatten,t)
        else:ns["manage_positions"](s,current)
        # Research-only alternative: retain the native 30-minute exit buffer
        # on the two documented 13:00 ET reference-market early closes.
        cutoff=(clock("12:30:00") if early_close_guard and nyday in {"2025-11-28","2025-12-24"} else None)
        if cutoff is not None and sec>=cutoff:
            for held_slot in list(positions):close(held_slot,"EARLY_CLOSE_1230_RESEARCH")
        # V11 pre-signal at 10:00. V50 snapshots at entry-10s are
        # constructed from the last already observable 5m OPEN, not its close.
        if sec==clock("10:00:00"):ns["record_v11_signal"](s,current)
        if sec==clock("10:30:00"):
            slot=V11;window="10:30"
        elif sec in tuple(clock(w+":00") for w in WINDOWS):
            slot=V50;window=ny.strftime("%H:%M")
            old=rows(t-10000)
            if old is not None:
                now=t-10000;ns["capture_v50_signal"](s,window,old);now=t
        else:slot=None;window=None
        if slot:
            eq,unreal,used=snapshot(current);peak=max(peak,eq);maxdd=max(maxdd,1-eq/peak)
            basis=10000. if sizing=="simple" else eq
            # Post-fee caps and 2x slot cap. Standalone V52 only; other peers
            # explicitly absent, Q102 preemption and margin not simulated.
            maxnot=max(0.,min(2*eq/(1+2*rate),(4*eq-used)/(1+4*rate),(4.25*eq-used)/(1+4.25*rate)))
            notional=min(2*basis,maxnot)
            s.v11_notional=notional
            prev=rows(t-2000)
            history=[(u,rows(u)) for u in range(t-30000,t,5000)]
            for sym in SYMS:
                hist=[(u,q[sym][0].spread_bps) for u,q in history if q is not None]
                s.spreads[sym]=hist;s.mids[sym]=[(t-2000,prev[sym][0].mid)] if prev is not None else []
            native_telemetry.clear()
            # Assess all native entry clocks even when account admission blocked.
            if notional<=0:
                candidate,reject=None,{"ROUTER":["NO_GROSS_CAPACITY"]}
            elif slot==V11:candidate,reject=ns["v11_candidates"](s,current)
            else:candidate,reject=ns["v50_candidate"](s,window,current,notional)
            reason=None
            if cutoff is not None and sec>=cutoff:reason="EARLY_CLOSE_ENTRY_CUTOFF_RESEARCH"
            elif latch["tripped"]:reason="V52_DAILY_HOLD"
            elif maxdd>.30+1e-12:reason="RUNNER_CUMULATIVE_DD30"
            elif slot in positions:reason="SLOT_OCCUPIED"
            elif slot==V50 and closed_today>=3:reason="V50_MAX_DAILY_TRADES"
            elif (slot,window) in attempted:reason="ATTEMPTED"
            elif not candidate:reason="NATIVE_REJECTED"
            elif any(p["symbol"]==candidate["symbol"] for p in positions.values()):reason="SAME_SYMBOL_ACTIVE"
            if reason is None:
                ep=float(candidate["entryPrice"]);qty=notional/ep;f=notional*rate
                cash-=f;fees+=f
                positions[slot]={"slot":slot,"symbol":candidate["symbol"],"entryTs":t,"entryPrice":ep,"qty":qty,"sign":1 if candidate["side"]=="BUY" else -1,"entryFee":f,"entryBasisBps":candidate["basisBps"],"nextCheckpointAt":t+H,"checksCompleted":0,"maximumExitAt":t+3*H}
                attempted.add((slot,window));reason="MODELED_MAKER_ENTRY"
            decisions.append({"at":t,"slot":slot,"window":window,"reason":reason,"candidate":candidate,"rejections":reject,"allSymbolBasisBps":{sym:(z[0].mid/z[2].price-1)*10000 for sym,z in current.items()},"notional":notional,"modelEquity":eq,"nativeTelemetry":[{k:v for k,v in x.items() if not isinstance(v,float) or math.isfinite(v)} for x in native_telemetry]})
        eq,unreal,used=snapshot(current);peak=max(peak,eq);maxdd=max(maxdd,1-eq/peak);maxgross=max(maxgross,used/eq)
        last_rows=current;last_t=t
        yieldrow={"at":t,"equity":eq,"stockGross":used/eq,"positions":len(positions),"maximumDd":maxdd,"dailyHeld":bool(latch["tripped"])}
        trace.append(yieldrow)
    assert last_rows is not None
    eq,_,_=snapshot(last_rows)
    # No forced exit on period end. For closed market, last valid mark is used
    # and its clock retained; not falsely labeled a current executable quote.
    terminal=[{**p,"mark":last_rows[p["symbol"]][0].mid,"markTs":last_t} for p in positions.values()]
    def clean(v):
        if isinstance(v,float):return v if math.isfinite(v) else None
        if isinstance(v,dict):return {k:clean(x) for k,x in v.items()}
        if isinstance(v,(list,tuple)):return [clean(x) for x in v]
        return v
    for name,data in [("decisions",decisions),("trades",trades),("mtm",trace),("daily-loss",daily_events),("terminal",terminal)]:
        (out/(name+".jsonl")).write_text("".join(json.dumps(clean(x),separators=(",",":"),allow_nan=False)+"\n" for x in data),encoding="utf8")
    return {"regime":reg,"control":control,"feeBps":bps,"sizing":sizing,"terminal":eq,"maxDd":maxdd,"maximumObservedGross":maxgross,"entries":sum(x["reason"]=="MODELED_MAKER_ENTRY" for x in decisions),"closed":len(trades),"wins":wins,"fees":fees,"terminalOpen":len(terminal),"lastTradableMarkTs":last_t,"decisionCount":len(decisions),"dailyTrips":len(daily_events),"decisionReasons":dict(Counter(x["reason"] for x in decisions)),"exitReasons":dict(Counter(x["exitReason"] for x in trades)),"files":{p.name:sha(p.read_bytes()) for p in out.iterdir()}}
def main():
    root,out=map(Path,sys.argv[1:3]);out.mkdir(exist_ok=False)
    mb=(root/"aligned-manifest.json").read_bytes();m=json.loads(mb);assert (m["start"],m["end"],m["dataStart"])==(START,END,ORIGIN)
    ns,risk,yahoo=load_methods()
    result={"schema":"gpt02-v52-annual-synthetic-diagnostic/v1","orderAuthority":False,"fullNativeSevenRunnerBt":False,"actualHistoricalL2":False,"sourceSha":BASE,"sourcePins":pins,"sharedManifestSha256":sha(mb),"periodUtc":["2025-10-01T00:00Z","2026-10-01T00:00Z"],"seed":SEED,"limitations":["Control uses identical ASTER/reference price path; separately labeled stochastic basis overlay is invented stress data, not calibration or historical L2.","Native V11/V50 selected methods, pre-signal and exit intent, source daily loss latch; 5m management cadence and causal piecewise-constant synthetic 30s/2s quote samples, not live 250ms ticks.","Instant full maker entry at source candidate bid/ask; exit top price; artificial single-level depth, fees 10/30 bps split per leg. No queue/TTL/partial fill, tick/lot, signed receipts or funding.","Standalone normalized cash units, other runners flat as declared counterfactual, no Q102 preemption/margin/pending. 2x slots, stock4x,total4.25x fee-aware caps; runner DD30 sticky, source daily flatten 3.5% of modeled UTC starting equity.","Session mask from shared source (including early close); no new orders or fabricated marks when reference closed. Synthetic AMZN Yahoo-like H1 from completed 09:30-aligned shared reference bars, not actual Yahoo."],"inputs":{},"results":[]}
    for reg in m["regimes"]:
        a,r,ip=load_case(root,m,reg);result["inputs"][reg]=ip;overlay=make_overlay(a,reg)
        for control,bps,sizing in [(True,30,"compound")]+[(False,b,s) for b in (10,30) for s in ("simple","compound")]:
            folder=out/(reg+("-CONTROL" if control else "-BASIS_STRESS")+f"-{bps}-{sizing}")
            z=replay(ns,risk,yahoo,a,r,overlay,reg,bps,sizing,folder,control)
            result["results"].append(z)
            print(json.dumps({k:v for k,v in z.items() if k!="files"}),flush=True)
    (out/"summary.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf8")
if __name__=="__main__":main()
