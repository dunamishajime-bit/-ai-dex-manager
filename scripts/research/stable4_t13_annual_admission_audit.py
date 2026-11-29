"""T13 annual audit: classify archived admissions and mark-only gross crossings.
No candidate, risk, position, fee or entry decisions are changed."""
import csv,json,pathlib,hashlib,math,collections
import stable4_t14_frozen_annual_four_arm as t14
from stable4_idle_r26_only_all_runner_ab_replay import require_once
OUT=pathlib.Path.home()/"disdex-t13-annual-admission-audit-20261129-v4"
REPORT="STABLE4_T13_ANNUAL_ADMISSION_AUDIT_20261129.json"
original=t14.patch_engine
def once(s,a,b):return require_once(s,a,b,"T13:"+repr(a)+":COUNT="+str(s.count(a)))
def patch(s):
    s=original(s)
    old=" v4_stop8_missing=0"
    new=''' t13_audit=[]
 def t13_snapshot(t):
  e=mark_current(t);g=mtm_gross_state(t,e)
  if g is None or not math.isfinite(e) or e<=0:raise RuntimeError("T13_INVALID_MTM")
  return e,g
 v4_stop8_missing=0'''
    s=once(s,old,new)
    old='   m=c["model"];notional=eq*g'
    new='''   t13_before_eq,t13_before=t13_snapshot(t)
   t13_dd_runner=runner_dd[s];t13_dd_account=1-eq/peak if peak>0 else float("inf")
   t13_dd_max=-mdd/100.
   m=c["model"];notional=eq*g'''
    s=once(s,old,new)
    old='   opened[pid]=q'
    new='''   opened[pid]=q
   t13_after_eq,t13_after=t13_snapshot(t)
   t13_audit.append(dict(utc=iso(t),signal_id=c["id"],runner=s,route=c["route"],symbol=c["symbol"],requested_effective_gross=g,entry_sizing_equity_jpy=eq,before_equity_jpy=t13_before_eq,after_equity_jpy=t13_after_eq,notional_jpy=notional,fee_jpy=cost,runner_max_dd=t13_dd_runner,account_current_dd=t13_dd_account,account_max_dd=t13_dd_max,**{f"before_{k}":t13_before[k] for k in ("crypto","stock","total","v4")},**{f"after_{k}":t13_after[k] for k in ("crypto","stock","total","v4")}))'''
    s=once(s,old,new)
    old=' wr(pp+"_FILLS.csv",fills,'
    new=''' wr(pp+"_T13_ADMISSION_AUDIT.csv",t13_audit,list(t13_audit[0]))
 wr(pp+"_FILLS.csv",fills,'''
    return once(s,old,new)
def summarize():
    r=json.loads((OUT/t14.REPORT).read_bytes())
    prior=json.loads((t14.OUT/t14.REPORT).read_bytes()) if t14.OUT!=OUT else json.loads((pathlib.Path.home()/"disdex-t14-frozen-annual-four-arm-20261129"/t14.REPORT).read_bytes())
    summary={"schema":"stable4-t13-annual-admission-audit/v1","status":"ARCHIVED_MODEL_AUDIT_NOT_NATIVE_APPROVAL","orderAuthority":False,"currentNativeBtComplete":False,"sourceReportSha256":t14.sha(OUT/t14.REPORT),"arms":{},"caps":{"crypto":3.,"stock":4.,"total":4.25,"v4":2.}}
    for key,item in r["arms"].items():
        mode,bps=key.split("/");a=item["result"];b=prior["arms"][key]["result"];assert a==b,key
        p=OUT/mode/bps/f"R21_ONE_{bps}BPS_T13_ADMISSION_AUDIT.csv"
        with p.open(encoding="utf-8-sig",newline="") as f:rows=list(csv.DictReader(f))
        assert len(rows)==sum(a["admitted_by_runner"].values());assert len({x["signal_id"] for x in rows})==len(rows)
        stats={k:{"alreadyOverBefore":0,"crossedAtEntry":0,"stillOverAfter":0,"maxAfter":0.} for k in summary["caps"]}
        dd={"runnerAbove30":0,"accountAbove30":0}
        cross_by_runner=collections.Counter();multi=collections.Counter();max_fee_eq_error=0.
        for x in rows:
            dd["runnerAbove30"]+=float(x["runner_max_dd"])>.30+1e-12
            dd["accountAbove30"]+=float(x["account_max_dd"])>.30+1e-12
            multi[x["utc"]]+=1
            max_fee_eq_error=max(max_fee_eq_error,abs(float(x["before_equity_jpy"])-float(x["fee_jpy"])-float(x["after_equity_jpy"])))
            for k,cap in summary["caps"].items():
                before=float(x["before_"+k]);after=float(x["after_"+k]);z=stats[k];z["maxAfter"]=max(z["maxAfter"],after)
                z["alreadyOverBefore"]+=before>cap+1e-10
                z["stillOverAfter"]+=after>cap+1e-10
                if before<=cap+1e-10 and after>cap+1e-10:
                    z["crossedAtEntry"]+=1;cross_by_runner[k+"/"+x["runner"]]+=1
        summary["arms"][key]={"admissions":len(rows),"gross":stats,"ddAtAdmission":dd,"crossedByRunner":dict(cross_by_runner),"sameClockMultiEntryClocks":sum(v>1 for v in multi.values()),"maxSameClockEntries":max(multi.values()),"maxImmediateEquityMinusFeeErrorJpy":max_fee_eq_error,"auditCsvSha256":t14.sha(p),"referenceResultExact":True}
        print("T13_AUDIT",key,json.dumps(summary["arms"][key]),flush=True)
    summary["limitations"]=["Archived price-model source, not current native all-runner integration.","Admissions audited without changing decisions. Gross uses mark_current and mtm_gross_state before and after each modeled entry.","Entry-time crossings and pre-existing breaches are distinguished; pre-entry tick gross alone is insufficient.","DD at admission is the archived prior tick maximum; same-tick fee/preemption changes may not be included until next tick. No signed provenance.","No live risk change or order."]
    (OUT/REPORT).write_bytes((json.dumps(summary,sort_keys=True,indent=2,allow_nan=False)+"\n").encode())
if __name__=="__main__":
    t14.patch_engine=patch
    t14.OUT=OUT
    t14.main()
    summarize()
