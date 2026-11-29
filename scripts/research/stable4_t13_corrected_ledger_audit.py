"""Verify all archived corrected allocation ledgers; no signed-fill claims."""
import csv,hashlib,json,math,pathlib,sys
from collections import Counter
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):
    with p.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def audit(root,report):
    p=root/report;r=json.loads(p.read_bytes());assert not r["orderAuthority"] and not r["currentNativeBtComplete"]
    assert len(r["arms"])==4 and sum(r["candidateCounts"].values())==2083
    out={"schema":"stable4-t13-corrected-ledger-audit/v1","sourceReportSha256":sha(p),"orderAuthority":False,"nativeCertified":False,"arms":{}}
    for k,v in r["arms"].items():
        mode,bps=k.split("/");d=root/mode/bps;prefix=f"R21_ONE_{bps}BPS_";s=v["result"]
        for name,x in v["ledgerHashes"].items():
            f=d/name;assert f.stat().st_size==x["bytes"] and sha(f)==x["sha256"],f
        fills=read(d/(prefix+"FILLS.csv"));dec=read(d/(prefix+"DECISIONS.csv"));adm=read(d/(prefix+"T13_ADMISSION_AUDIT.csv"));mtm=read(d/(prefix+"EQUITY_30MIN.csv"))
        assert len(dec)==2083 and len({x["signal_id"] for x in dec})==2083
        assert len(adm)==len(fills)+s["terminal_open_count"] and len(fills)==s["modeled_fills"]
        assert {x["signal_id"] for x in adm}=={x["signal_id"] for x in dec if x["decision"]=="MODEL_ENTER"}
        assert all(x["signed_execution_verified"].lower()=="false" for x in fills)
        assert dict(Counter(x["runner"] for x in adm))==s["admitted_by_runner"]
        maxerr=max(abs(float(x["net_pnl_jpy"])-(float(x["pnl_before_cost_jpy"])-float(x["entry_fee_jpy"])-float(x["exit_fee_jpy"])+float(x["funding_model_jpy"]))) for x in fills)
        assert maxerr<1e-6
        assert len(mtm)==105121
        eq=[float(x["compounded_mtm_equity_jpy"]) for x in mtm];assert all(math.isfinite(x) and x>0 for x in eq)
        peak=10000.;dd=0.
        for x in eq:peak=max(peak,x);dd=min(dd,100*(x/peak-1))
        assert math.isclose(dd,s["max_hourly_dd_pct"],abs_tol=1e-8)
        assert math.isclose(eq[-1],s["final_compounded_jpy"],abs_tol=1e-6)
        caps={"crypto":3.,"stock":4.,"total":4.25,"v4":2.}
        after={i:max(float(x["after_"+i]) for x in adm) for i in caps}
        assert all(after[i]<=cap+1e-9 for i,cap in caps.items())
        mark_cross={i:sum(float(x[i+"_gross_x"])>cap+1e-9 for x in mtm) for i,cap in caps.items()}
        out["arms"][k]={"closed":len(fills),"admissions":len(adm),"mtmRows":len(mtm),"entryCapBreaches":0,"maxAfterEntry":after,"markedGrossBreachRows":mark_cross,"maxFillComponentError":maxerr,"maxDdPct":dd}
        print(k,out["arms"][k],flush=True)
    return out
if __name__=="__main__":
    root=pathlib.Path(sys.argv[1]);report=sys.argv[2]
    out=audit(root,report)
    p=root/(report.removesuffix(".json")+"_LEDGER_AUDIT.json")
    p.write_bytes((json.dumps(out,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("AUDIT_COMPLETE",sha(p))
