"""Offline-only synthetic accounting for explicit modeled executions.
No venue clients, order generation, signed proof, or production dependencies.
Prices, quantities and funding are supplied by separately tested price models.
"""
from decimal import Decimal, localcontext
from collections import defaultdict
from typing import Mapping

RUNNERS=("V4","Q102","PENGU","FET","IDLE","HYPE","V52")
D=Decimal

def dec(x):
    if not isinstance(x,str) or len(x)>80: raise ValueError("DECIMAL_STRING_REQUIRED")
    v=D(x)
    if not v.is_finite() or v.adjusted()>15 or v.as_tuple().exponent< -18:
        raise ValueError("DECIMAL_RANGE")
    return v

def replay(frames, initial="10000", fee_bps=30):
    """Process strictly increasing complete mark frames.
    Each frame includes explicit model exits first, then opens, then all open
    marks and funding per open position. No inferred fill or zero funding.
    This accounts for supplied modeled executions; it is not a signal engine.
    """
    if fee_bps not in (10,30): raise ValueError("FEE_SCENARIO")
    if not frames: raise ValueError("FRAMES_REQUIRED")
    with localcontext() as ctx:
        ctx.prec=50
        cash=dec(initial)
        if cash<=0: raise ValueError("INITIAL")
        peak=cash; maxdd=D(0); prior=cash; last=0
        positions={};seen=set()
        pnl={k:D(0) for k in RUNNERS}; prevnet=pnl.copy()
        indexes={k:D(1) for k in RUNNERS}; peaks=indexes.copy(); dds={k:D(0) for k in RUNNERS}
        closed=defaultdict(int); wins=defaultdict(int)
        fee_total=D(0); result=[]
        fee_rate=D(fee_bps)/D(20000)
        for frame in frames:
            t=frame["atMs"]
            if type(t) is not int or t<=last: raise ValueError("FRAME_CLOCK")
            last=t
            if frame.get("kind")!="SYNTHETIC_MODELED_FRAME": raise ValueError("NOT_SYNTHETIC")
            for e in frame["exits"]:
                ident=e["id"]
                if ident not in positions: raise ValueError("EXIT_OWNER_UNKNOWN")
                p=positions.pop(ident)
                if e["runner"]!=p["runner"] or e["symbol"]!=p["symbol"]: raise ValueError("EXIT_OWNER_MISMATCH")
                price=dec(e["price"])
                if price<=0 or t<=p["at"]: raise ValueError("EXIT_PRICE_OR_CLOCK")
                f=price*p["qty"]*fee_rate
                delta=p["side"]*(price-p["entry"])*p["qty"]-f
                cash+=delta;pnl[p["runner"]]+=delta;fee_total+=f
                closed[p["runner"]]+=1
                wins[p["runner"]]+=int(p["side"]*(price-p["entry"])*p["qty"]-f-p["entryFee"]+p["funding"]>0)
            for e in frame["opens"]:
                ident=e["id"]; runner=e["runner"];symbol=e["symbol"]
                if not isinstance(ident,str) or not ident or ident in seen or runner not in RUNNERS or not isinstance(symbol,str) or not symbol: raise ValueError("OPEN_IDENTITY")
                if e["side"] not in ("LONG","SHORT"): raise ValueError("SIDE")
                qty=dec(e["qty"]);price=dec(e["price"])
                if min(qty,price)<=0: raise ValueError("OPEN_QUANTITY_OR_PRICE")
                f=qty*price*fee_rate
                cash-=f;pnl[runner]-=f;fee_total+=f;seen.add(ident)
                positions[ident]={"runner":runner,"symbol":symbol,"qty":qty,"entry":price,"side":D(1 if e["side"]=="LONG" else -1),"entryFee":f,"funding":D(0),"at":t}
            marks=frame["marks"];funding=frame["funding"]
            if set(marks)!=set(positions) or set(funding)!=set(positions): raise ValueError("MARK_OR_FUNDING_COVERAGE")
            net=pnl.copy(); crypto=D(0);stock=D(0)
            for ident,p in positions.items():
                m=dec(marks[ident]);f=dec(funding[ident])
                if m<=0: raise ValueError("MARK_PRICE")
                # Funding values are explicit modeled cash effects for this frame.
                # No implicit zero, and entry-frame amounts cannot include past funding.
                if p["at"]==t and f!=0: raise ValueError("PRE_ENTRY_FUNDING")
                cash+=f;pnl[p["runner"]]+=f;p["funding"]+=f
                net[p["runner"]]+=f+p["side"]*(m-p["entry"])*p["qty"]
                if p["runner"]=="V52":stock+=m*p["qty"]
                else:crypto+=m*p["qty"]
            equity=cash+sum(net.values())-sum(pnl.values())
            if equity<=0: raise ValueError("NONPOSITIVE_EQUITY")
            if equity!=dec(initial)+sum(net.values()): raise ValueError("ACCOUNT_MTM_MISMATCH")
            peak=max(peak,equity);maxdd=max(maxdd,1-equity/peak)
            for k in RUNNERS:
                factor=1+(net[k]-prevnet[k])/prior
                if factor<=0:raise ValueError("NONPOSITIVE_RUNNER_INDEX")
                indexes[k]*=factor;peaks[k]=max(peaks[k],indexes[k]);dds[k]=max(dds[k],1-indexes[k]/peaks[k])
            result.append({"atMs":t,"equity":str(equity),"cryptoGross":str(crypto/equity),"stockGross":str(stock/equity),"totalGross":str((crypto+stock)/equity),"portfolioMaxDd":str(maxdd),"runnerMtm":{k:str(v) for k,v in net.items()},"runnerContributionMaxDd":{k:str(v) for k,v in dds.items()},"aboveGrossCap":crypto/equity>3 or stock/equity>4 or (crypto+stock)/equity>D("4.25")})
            prior=equity;prevnet=net
        if positions: raise ValueError("TERMINAL_OPEN_POSITIONS")
        return {"status":"SYNTHETIC_ACCOUNTING_ONLY","feeBps":fee_bps,"initial":initial,"terminal":str(prior),"totalFees":str(fee_total),"closedByRunner":{k:closed[k] for k in RUNNERS},"winsByRunner":{k:wins[k] for k in RUNNERS},"frames":result,"fullNativeBt":False,"signedMtm":False,"orderAuthority":False}
