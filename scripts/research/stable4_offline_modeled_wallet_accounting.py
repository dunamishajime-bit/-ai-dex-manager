"""Offline synthetic accounting only, not an admission or execution engine.
All opens, closes, prices and funding are externally specified model events.
No venue I/O, signed proof, or real-money order authority.
"""
from decimal import Decimal, localcontext, ROUND_DOWN, InvalidOperation
from collections import defaultdict

RUNNERS=("V4","Q102","PENGU","FET","IDLE","HYPE","V52")
D=Decimal

def dec(x):
    if not isinstance(x,str) or len(x)>80: raise ValueError("DECIMAL_STRING_REQUIRED")
    try: v=D(x)
    except InvalidOperation as e: raise ValueError("DECIMAL_INVALID") from e
    if not v.is_finite() or v.adjusted()>15 or v.as_tuple().exponent< -18:
        raise ValueError("DECIMAL_RANGE")
    return v

def replay(frames, initial="10000", fee_bps=30, sizing="EXPLICIT_QUANTITY", audit_gross=False):
    """Accounting for supplied synthetic events, without entry admission.
    FIXED_INITIAL and CURRENT_EQUITY size supplied gross requests against
    one common pre-entry equity per timestamp (never against later marks).
    All quantities are rounded down to 12 decimal places for the model only.
    The 10/30bps rates are round-trip assumptions split equally by leg.
    """
    if fee_bps not in (10,30): raise ValueError("FEE_SCENARIO")
    if sizing not in ("EXPLICIT_QUANTITY","FIXED_INITIAL","CURRENT_EQUITY"): raise ValueError("SIZING_SCENARIO")
    if type(audit_gross) is not bool: raise ValueError("GROSS_AUDIT_FLAG")
    if not frames: raise ValueError("FRAMES_REQUIRED")
    with localcontext() as ctx:
        ctx.prec=70
        start=dec(initial)
        if start<=0: raise ValueError("INITIAL")
        cash=start; peak=start; maxdd=D(0); prior=start; last=0
        positions={};seen=set()
        pnl={k:D(0) for k in RUNNERS}; prevnet=pnl.copy()
        indexes={k:D(1) for k in RUNNERS}; peaks=indexes.copy(); dds={k:D(0) for k in RUNNERS}
        closed=defaultdict(int); wins=defaultdict(int)
        fee_total=D(0); funding_total=D(0); result=[]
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
                if "funding" not in e: raise ValueError("EXIT_FUNDING_COVERAGE")
                f=price*p["qty"]*fee_rate; funding=dec(e["funding"])
                gross_pnl=p["side"]*(price-p["entry"])*p["qty"]
                delta=gross_pnl-f+funding
                cash+=delta;pnl[p["runner"]]+=delta;fee_total+=f;funding_total+=funding
                closed[p["runner"]]+=1
                wins[p["runner"]]+=int(gross_pnl-f-p["entryFee"]+p["funding"]+funding>0)
            marks=frame["marks"];funding=frame["funding"]
            incoming=[e["id"] for e in frame["opens"]]
            if len(set(incoming))!=len(incoming) or set(incoming)&seen: raise ValueError("OPEN_IDENTITY")
            expected=set(positions)|set(incoming)
            if set(marks)!=expected or set(funding)!=expected: raise ValueError("MARK_OR_FUNDING_COVERAGE")
            prices={k:dec(v) for k,v in marks.items()};funds={k:dec(v) for k,v in funding.items()}
            if any(v<=0 for v in prices.values()): raise ValueError("MARK_PRICE")
            if any(funds[k]!=0 for k in incoming): raise ValueError("PRE_ENTRY_FUNDING")
            unrealized={k:D(0) for k in RUNNERS}
            for ident,p in positions.items():
                f=funds[ident]
                cash+=f;pnl[p["runner"]]+=f;p["funding"]+=f;funding_total+=f
                unrealized[p["runner"]]+=p["side"]*(prices[ident]-p["entry"])*p["qty"]
            before=cash+sum(unrealized.values())
            if before<=0: raise ValueError("NONPOSITIVE_PRE_ENTRY_EQUITY")
            before_crypto=sum((prices[i]*p["qty"] for i,p in positions.items() if p["runner"]!="V52"),D(0))
            before_stock=sum((prices[i]*p["qty"] for i,p in positions.items() if p["runner"]=="V52"),D(0))
            def breaches(c,s,e):
                return c>3*e or s>4*e or c+s>D("4.25")*e
            before_breach=breaches(before_crypto,before_stock,before)
            # A marked breach with no opens is an observed risk event, not an
            # invented liquidation. A new batch cannot add to an over-cap wallet.
            if audit_gross and incoming and before_breach:
                raise ValueError("MODEL_PRE_ENTRY_GROSS_CAP_EXCEEDED:"+str(t))
            basis=start if sizing=="FIXED_INITIAL" else before
            # Simultaneous modeled opens use the same pre-entry sizing basis.
            # No capacity allocation, automatic selection or order placement.
            opened=[]
            for e in frame["opens"]:
                ident=e["id"];runner=e["runner"];symbol=e["symbol"]
                if not isinstance(ident,str) or not ident or ident in seen or runner not in RUNNERS or not isinstance(symbol,str) or not symbol: raise ValueError("OPEN_IDENTITY")
                if e["side"] not in ("LONG","SHORT"): raise ValueError("SIDE")
                price=dec(e["price"])
                if price<=0: raise ValueError("OPEN_QUANTITY_OR_PRICE")
                if sizing=="EXPLICIT_QUANTITY":
                    if "gross" in e:raise ValueError("AMBIGUOUS_SIZE")
                    qty=dec(e["qty"])
                else:
                    if "qty" in e:raise ValueError("AMBIGUOUS_SIZE")
                    gross=dec(e["gross"])
                    if gross<=0:raise ValueError("OPEN_GROSS")
                    qty=(basis*gross/price).quantize(D("0.000000000001"),rounding=ROUND_DOWN)
                if qty<=0: raise ValueError("OPEN_QUANTITY_OR_PRICE")
                f=qty*price*fee_rate
                cash-=f;pnl[runner]-=f;fee_total+=f;seen.add(ident)
                side=D(1 if e["side"]=="LONG" else -1)
                positions[ident]={"runner":runner,"symbol":symbol,"qty":qty,"entry":price,"side":side,"entryFee":f,"funding":D(0),"at":t}
                unrealized[runner]+=side*(prices[ident]-price)*qty
                opened.append({"id":ident,"qty":str(qty),"entryNotional":str(qty*price)})
            net={k:pnl[k]+unrealized[k] for k in RUNNERS}
            crypto=sum((prices[i]*p["qty"] for i,p in positions.items() if p["runner"]!="V52"),D(0))
            stock=sum((prices[i]*p["qty"] for i,p in positions.items() if p["runner"]=="V52"),D(0))
            equity=cash+sum(unrealized.values())
            if equity<=0: raise ValueError("NONPOSITIVE_EQUITY")
            if equity!=start+sum(net.values()): raise ValueError("ACCOUNT_MTM_MISMATCH")
            after_breach=breaches(crypto,stock,equity)
            # Check the entire supplied batch at a common mark after fees.
            # This rejects an inconsistent modeled tape; never clips, prioritizes,
            # or fabricates an accepted subset.
            if audit_gross and incoming and after_breach:
                raise ValueError("MODEL_POST_ENTRY_GROSS_CAP_EXCEEDED:"+str(t))
            peak=max(peak,equity);maxdd=max(maxdd,1-equity/peak)
            for k in RUNNERS:
                factor=1+(net[k]-prevnet[k])/prior
                if factor<=0:raise ValueError("NONPOSITIVE_RUNNER_INDEX")
                indexes[k]*=factor;peaks[k]=max(peaks[k],indexes[k]);dds[k]=max(dds[k],1-indexes[k]/peaks[k])
            result.append({"atMs":t,"equity":str(equity),"preEntryEquity":str(before),"sizingBasis":str(basis),"opened":opened,"cryptoGross":str(crypto/equity),"stockGross":str(stock/equity),"totalGross":str((crypto+stock)/equity),"portfolioMaxDd":str(maxdd),"runnerMtm":{k:str(v) for k,v in net.items()},"runnerContributionMaxDd":{k:str(v) for k,v in dds.items()},"aboveGrossCap":after_breach,"preEntryAboveGrossCap":before_breach})
            prior=equity;prevnet=net
        if positions: raise ValueError("TERMINAL_OPEN_POSITIONS")
        return {"status":"SYNTHETIC_ACCOUNTING_ONLY","sizing":sizing,"grossAdmissionAudit":audit_gross,"feeBps":fee_bps,"initial":initial,"terminal":str(prior),"totalFees":str(fee_total),"totalFunding":str(funding_total),"closedByRunner":{k:closed[k] for k in RUNNERS},"winsByRunner":{k:wins[k] for k in RUNNERS},"frames":result,"fullNativeBt":False,"signedMtm":False,"orderAuthority":False}
