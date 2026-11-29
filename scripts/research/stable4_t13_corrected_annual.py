"""T13 corrected archived-model allocation sensitivity, no native or live authority."""
import csv,json,pathlib,math,collections,hashlib
from decimal import Decimal
import stable4_t14_frozen_annual_four_arm as t14
import stable4_t13_annual_admission_audit as audit
from stable4_idle_r26_only_all_runner_ab_replay import require_once
from stable4_t13_offline_admission import Exposure,project,CAPS
OUT=pathlib.Path.home()/"disdex-t13-corrected-annual-20261129-v2"
REPORT="STABLE4_T13_CORRECTED_ANNUAL_20261129.json"
def once(s,a,b):return require_once(s,a,b,"T13_CORRECTED:"+repr(a)+":"+str(s.count(a)))
def patch(s):
    s=audit.patch(s)
    s=once(s,'def simulate(name,bps,priority,include_v4):','from stable4_t13_offline_admission import Exposure,project,CAPS\nfrom decimal import Decimal\n def simulate(name,bps,priority,include_v4):'.replace('\n def','\ndef'))
    anchor=" v4_stop8_missing=0"
    helper=''' def t13_mark(q,t):
  if q["s"]=="V52":
   px=v52_mark5(q["symbol"],t)
   return q["entry"] if px is None else px
  z=completed_h1(q["symbol"],t)
  if z is None:raise RuntimeError("T13_MISSING_MARK")
  return q["entry"] if z[0]+H<=q.get("active_ts",q["ts"]) else z[4]
 def t13_projection(c,t,g,excluded=()):
  e=mark_current(t)
  if e is None or e<=0 or c["model"] is None or not math.isfinite(g) or g<=0:return None
  marks=[]; pnl=dict(runner_cash); projected_equity=e
  for pid,q in opened.items():
   mark=t13_mark(q,t); n=q["notional"]
   upnl=n*(1 if q["side"]=="LONG" else -1)*(mark/q["entry"]-1)
   pnl[q["s"]]=pnl.get(q["s"],0.)+upnl
   if q["s"] in excluded:
    px=priority_price(q["symbol"],t)
    if px is None:return None
    delta=n*(1 if q["side"]=="LONG" else -1)*(px/q["entry"]-1)-n*fee-upnl
    projected_equity+=delta;pnl[q["s"]]+=delta
   else:marks.append(Exposure(pid,q["s"],Decimal(str(n*mark/q["entry"])),"OPEN"))
  if projected_equity<=0:return None
  # Same-clock DD evaluated against last reconciled tick, without pretending signed evidence.
  rdd=runner_dd[c["s"]]
  if runner_prev_eq>0:
   idx=runner_idx[c["s"]]*(1+(pnl.get(c["s"],0.)-runner_prev[c["s"]])/runner_prev_eq)
   rdd=max(rdd,1-idx/max(runner_peak[c["s"]],idx))
  add=max(-mdd/100.,1-projected_equity/max(peak,projected_equity))
  ep=c["model"]["entryPrice"];mark=ep
  if c["s"]=="V52":
   px=v52_mark5(c["symbol"],t)
   if px is not None:mark=px
  n=e*g
  # The hypothetical preemption check uses the preemption-adjusted sizing denominator.
  if excluded:n=projected_equity*g
  immediate=n*(1 if c["side"]=="LONG" else -1)*(mark/ep-1)
  adjusted=projected_equity+immediate
  if adjusted<=0:return None
  return project(adjusted,marks,Exposure(c["id"],c["s"],Decimal(str(n*mark/ep)),"PENDING",Decimal(str(n*fee))),rdd,add)
 def t13_fit(c,t,g):
  if not math.isfinite(g) or g<=0 or c["model"] is None:return g
  p=t13_projection(c,t,g)
  if p is not None and p.allowed:return g
  if c["s"] not in ("FET","V52"):return g
  lo=0.;hi=g
  for _ in range(48):
   mid=(lo+hi)/2;p=t13_projection(c,t,mid)
   if p is not None and p.allowed:lo=mid
   else:hi=mid
  return lo*(1-1e-10)
'''
    s=once(s,anchor,helper+anchor)
    anchor='   s=c["s"];g=c["gross"];reason=""'
    s=once(s,anchor,anchor+'''
   eq=mark_current(t);gs=mtm_gross_state(t,eq)
   if gs is None:used_crypto=used_stock=used_total=usedv4=usedv4rec=float("inf")
   else:used_crypto=gs["crypto"];used_stock=gs["stock"];used_total=gs["total"];usedv4=gs["v4"];usedv4rec=gs.get("v4_recovery",0.)
'''.rstrip())
    # Preserve original priority and local checks; do not evict a sidecar for a
    # candidate failing the new projected hard-cap/DD check.
    s=once(s,'    if _hcap:','    if _hcap and (p13:=t13_projection(c,t,g,("HYPE",))) is not None and p13.allowed:')
    # RESIDUAL is absent from the frozen seven-runner tape; refuse any unexpected use.
    s=once(s,'     preempt_residual(t,"FORMAL_PRIORITY")','     raise RuntimeError("T13_UNEXPECTED_RESIDUAL_PREEMPTION")')
    anchor='    if v4_mtm_overcap:reason="V4_MTM_POSITION_OVER_CAP"'
    # Actual leading indent after wrapper is three spaces.
    if anchor not in s:anchor=anchor[1:]
    new='''   eq=mark_current(t);gs=mtm_gross_state(t,eq)
   if gs is None:used_crypto=used_stock=used_total=usedv4=usedv4rec=float("inf")
   else:used_crypto=gs["crypto"];used_stock=gs["stock"];used_total=gs["total"];usedv4=gs["v4"];usedv4rec=gs.get("v4_recovery",0.)
   if T14_FIXED_INITIAL:g=t14_fixed_gross(c,eq,used_crypto,used_stock,used_total)
   elif s=="FET":g=max(0.,min(1.,CRYPTO_CAP-used_crypto,TOTAL_CAP-used_total))
   elif s=="V52":g=max(0.,min(2.,(STOCK_CAP-used_stock)/1.002,(TOTAL_CAP-used_total)/1.002))
   g=t13_fit(c,t,g)
'''
    s=once(s,anchor,new+anchor)
    anchor='   if reason:\n'
    new='''   if not reason:
    p13=t13_projection(c,t,g)
    if p13 is None:reason="T13_PROJECTED_MARK_UNAVAILABLE"
    elif not p13.allowed:reason="T13_"+p13.reasons[0]
'''
    s=once(s,anchor,new+anchor)
    anchor='   t13_after_eq,t13_after=t13_snapshot(t)'
    s=once(s,anchor,anchor+'''
   for _k,_cap in (("crypto",3.),("stock",4.),("total",4.25),("v4",2.)):
    assert t13_after[_k]<=_cap+1e-9,("T13_POST_ENTRY_CAP",_k,t,c["id"],t13_after[_k])
'''.rstrip())
    return s
def main():
    # Reuse the immutable loader and ledger writer, but not baseline-equality
    # assertions: this is an explicit counterfactual allocation correction.
    import inspect
    source=inspect.getsource(t14.main)
    source=once(source,'if mode=="CURRENT_EQUITY":','if False:')
    source=once(source,'            else:\n                for x in fills:','            elif mode=="FIXED_INITIAL":\n                for x in fills:')
    ns=dict(vars(t14));ns.update(OUT=OUT,REPORT=REPORT,patch_engine=patch)
    exec(compile(source,"t14_corrected_isolated_main","exec"),ns)
    ns["main"]()
    path=OUT/REPORT; r=json.loads(path.read_bytes());r["schema"]="stable4-t13-corrected-annual/v1";r["status"]="CORRECTED_ARCHIVED_ALLOCATION_MODEL_NOT_NATIVE_BT"
    r["limitations"].extend(["T13 re-marks equity before each candidate; includes entry fee and immediate V52 price/mark proxy in gross projection; only FET/V52 residual sizing can be reduced.","Uses archived exits, priority, daily controls and contribution DD; not current native source parity. Preemption check uses hypothetical close proxy. No signed data.","Mark-only breaches can still occur; no forced liquidations invented."])
    base=json.loads((t14.OUT/t14.REPORT).read_bytes());r["baselineReportSha256"]=t14.sha(t14.OUT/t14.REPORT)
    r["comparison"]={}
    for key,item in r["arms"].items():
        mode,bps=key.split("/");folder=OUT/mode/bps
        p=folder/f"R21_ONE_{bps}BPS_T13_ADMISSION_AUDIT.csv"
        with p.open(encoding="utf-8-sig",newline="") as f:rows=list(csv.DictReader(f))
        a=item["result"];b=base["arms"][key]["result"]
        assert len(rows)==sum(a["admitted_by_runner"].values())
        maxima={k:max(float(x["after_"+k]) for x in rows) for k in ("crypto","stock","total","v4")}
        assert all(maxima[k]<=v+1e-9 for k,v in (("crypto",3.),("stock",4.),("total",4.25),("v4",2.)))
        r["comparison"][key]={"admissions":len(rows),"maximumAfterEntryGross":maxima,"entryCapBreaches":0,"finalEquityDeltaJpy":a["final_compounded_jpy"]-b["final_compounded_jpy"],"ddDeltaPercentagePoints":abs(a["max_hourly_dd_pct"])-abs(b["max_hourly_dd_pct"]),"closedTradeDelta":a["modeled_fills"]-b["modeled_fills"],"newGateBlockReasons":{k:v for k,v in a["blocked_by_reason"].items() if k.startswith("T13_")}}
        print("T13_CORRECTED",key,a["final_compounded_jpy"],a["max_hourly_dd_pct"],a["modeled_fills"],a["win_rate_pct"],r["comparison"][key],flush=True)
    path.write_bytes((json.dumps(r,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("T13_CORRECTED_COMPLETE",t14.sha(path),flush=True)
if __name__=="__main__":main()
