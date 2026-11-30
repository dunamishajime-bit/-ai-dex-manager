"""Read-only modeled shared-risk lifecycle; no order or live authority."""
import collections,math
CRYPTO=("V4","PENGU","Q102","FET","HYPE","IDLE")
DAY=86400000
H=3600000
class SharedDaily:
    def __init__(self):
        self.day=None;self.baseline=0.;self.held=False;self.events=[]
    def begin(self,t,net):
        day=t//DAY
        if self.day!=day:
            self.day=day;self.baseline=sum(net[r] for r in CRYPTO);self.held=False
    def observe(self,t,cash,net,pnl):
        assert t//DAY==self.day
        settled=sum(net[r] for r in CRYPTO)-self.baseline
        unreal=sum(pnl[r]-net[r] for r in CRYPTO)
        ref=cash-settled
        if not (math.isfinite(ref) and ref>0 and math.isfinite(settled) and math.isfinite(unreal)):
            raise ValueError("SHARED_RISK_MODEL_EVIDENCE_INVALID")
        loss=max(0.,-(settled+unreal)/ref)
        snap=dict(atMs=t,utcDay=self.day,settled=settled,unrealized=unreal,reference=ref,loss=loss)
        if not self.held and loss>=.075:
            self.held=True;self.events.append(dict(snap,event="TRIP"))
        return self.held,snap
def patch_source(s):
    def p(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a));s=s.replace(a,b)
    p("    counts=collections.Counter();","    sharedRisk=SharedDaily()\n    counts=collections.Counter();")
    p("    max_crypto=max_stock=0.;",'''    def apply_shared(t):
        nonlocal cash,fee_total,pengu_cool,pengu_index,pengu_peak,pengu_hold,daily_hold
        eq,pnl,ex=snapshot(t);advance(eq,pnl)
        daily_hold,snap=sharedRisk.observe(t,cash,net,pnl)
        stock.sharedHold=daily_hold
        if daily_hold:
            for id,p in list(active.items()):
                r=p["runner"]
                if r not in ("PENGU","Q102"):continue
                xp=mark(p,t)
                q=p["qty"];gain=p["sign"]*q*(xp-p["entryPrice"]);xf=q*xp*fee
                cash+=gain-xf;net[r]+=gain-xf;fee_total+=xf
                if r=="PENGU":
                    p["partialPnl"]+=gain;p["partialFees"]+=xf
                    profit=p["partialPnl"]-p["entryFee"]-p["partialFees"]+p["funded"]
                    pengu_cool=max(pengu_cool,(t//H)*H-H+6*H)
                    assert 1+profit/p["basis"]>0
                    pengu_index*=1+profit/p["basis"];pengu_peak=max(pengu_peak,pengu_index)
                    if pengu_index/pengu_peak-1<=-.17:pengu_hold=max(pengu_hold,t+72*H)
                    q=p["originalQty"];xf=p["partialFees"]
                else:profit=gain-xf-p["entryFee"]+p["funded"]
                trades.append(dict(id=id,runner=r,symbol=p["symbol"],entryTs=p["entryTs"],exitTs=t,entryPrice=p["entryPrice"],exitPrice=xp,qty=q,entryFee=p["entryFee"],exitFee=xf,funding=p["funded"],netPnl=profit,exitReason="SHARED_RISK_FLATTEN"))
                sharedRisk.events.append(dict(snap,event="FLATTEN",id=id,runner=r,price=xp,remainingQty=p["qty"],netPnl=profit))
                del active[id]
            eq,pnl,ex=snapshot(t);advance(eq,pnl)
        return eq,pnl,ex
    max_crypto=max_stock=0.;''')
    p("            stock.tick(t)","            sharedRisk.begin(t,net)\n            stock.tick(t)")
    p("            stock.step(t,active,snapshot,advance,ddr,fee,mode,stock_entry,stock_close)","            eq,pnl,ex=apply_shared(t)\n            stock.step(t,active,snapshot,advance,ddr,fee,mode,stock_entry,stock_close)")
    p("            if t//(24*H)!=daily:daily=t//(24*H);day_start=eq;daily_hold=False\n            daily_hold=daily_hold or eq<day_start*.925","            eq,pnl,ex=apply_shared(t)")
    p('("v52daily",stock.daily))','("v52daily",stock.daily),("sharedrisk",sharedRisk.events))')
    p('"stockDailyTrips":len(stock.daily),','"stockDailyTrips":len(stock.daily),"sharedRiskTrips":sum(z["event"]=="TRIP" for z in sharedRisk.events),"sharedRiskFlattens":sum(z["event"]=="FLATTEN" for z in sharedRisk.events),')
    return s
def stock_source(s,margin_capital):
    def p(a,b):
        nonlocal s
        assert s.count(a)==1,(a,s.count(a));s=s.replace(a,b)
    p('        elif ddr["V52"]>.30:reason="RUNNER_CUMULATIVE_DD30"','        elif getattr(self,"sharedHold",False):reason="SHARED_CRYPTO_DAILY_7P5_HOLD"\n        elif ddr["V52"]>.30:reason="RUNNER_CUMULATIVE_DD30"')
    if margin_capital:
        p('self.daycapital,t,3.5,True','max(10000.*5./62.50520405,eq*4./4.25),t,3.5,True')
    return s
