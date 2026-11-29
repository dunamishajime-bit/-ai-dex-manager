"""T13 fee-net sizing comparison, archived model only. No live changes."""
import json, pathlib, math
import stable4_t13_corrected_annual as strict
import stable4_t14_frozen_annual_four_arm as t14
from stable4_idle_r26_only_all_runner_ab_replay import require_once
OUT=pathlib.Path.home()/"disdex-t13-fee-net-annual-20261129"
REPORT="STABLE4_T13_FEE_NET_ANNUAL_20261129.json"
strict_patch=strict.patch
def fee_net_gross(g,fee,fixed_initial=False):
    if fixed_initial or not math.isfinite(g) or g<=0:return g
    if not math.isfinite(fee) or fee<0:raise ValueError("INVALID_FEE")
    return g/(1+fee*g)*(1-1e-12)
def patch(s):
    s=strict_patch(s)
    old='   g=t13_fit(c,t,g)'
    new='   g=t13_fit(c,t,t13_fee_net_gross(g,fee,T14_FIXED_INITIAL))'
    s=require_once(s,old,new,"FEE_NET_FINAL_SIZING")
    old='p13:=t13_projection(c,t,g,("HYPE",))'
    new='p13:=t13_projection(c,t,t13_fee_net_gross(g,fee,T14_FIXED_INITIAL),("HYPE",))'
    s=require_once(s,old,new,"FEE_NET_PREEMPT_PROJECTION")
    # Actual code has no external import of this module: inject pure helper.
    import inspect
    old='def simulate(name,bps,priority,include_v4):'
    src=inspect.getsource(fee_net_gross).replace("def fee_net_gross(","def t13_fee_net_gross(",1)
    s=require_once(s,old,src+"\n"+old,"FEE_NET_HELPER")
    return s
def main():
    strict_report=strict.OUT/strict.REPORT
    sr=json.loads(strict_report.read_bytes())
    strict.patch=patch;strict.OUT=OUT;strict.REPORT=REPORT
    strict.main()
    p=OUT/REPORT;r=json.loads(p.read_bytes())
    r["schema"]="stable4-t13-fee-net-annual/v1";r["status"]="FEE_NET_ARCHIVED_MODEL_COMPARISON_NOT_NATIVE_APPROVAL"
    r["strictReportSha256"]=t14.sha(strict_report)
    r["sizingDefinition"]="Compound requested gross targets post-entry-fee equity: n=E*g/(1+fee*g), tiny numerical safety factor. Fixed-initial target unchanged. FET/V52 may reduce to remaining capacity."
    r["limitations"].append("Requested gross remains the original route setting; compound notional is marginally lower than pre-fee equity sizing. Fixed-initial arm is unchanged. Not a user-approved policy change.")
    r["strictComparison"]={}
    for k,v in r["arms"].items():
        a=v["result"];b=sr["arms"][k]["result"]
        if k.startswith("FIXED_INITIAL"):assert a==b,k
        r["strictComparison"][k]={"equityDelta":a["final_compounded_jpy"]-b["final_compounded_jpy"],"admissionDeltaByRunner":{runner:a["admitted_by_runner"].get(runner,0)-b["admitted_by_runner"].get(runner,0) for runner in r["candidateCounts"]}}
        print("FEE_NET",k,a["final_compounded_jpy"],a["max_hourly_dd_pct"],a["modeled_fills"],a["win_rate_pct"],a["admitted_by_runner"],r["comparison"][k],flush=True)
    p.write_bytes((json.dumps(r,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("FEE_NET_COMPLETE",t14.sha(p),flush=True)
if __name__=="__main__":main()
