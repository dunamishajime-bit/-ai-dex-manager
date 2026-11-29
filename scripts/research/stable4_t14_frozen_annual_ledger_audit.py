"""Verify the four annual frozen-model ledgers; fail on missing data or checksum drift."""
from __future__ import annotations
import csv,datetime as dt,hashlib,json,math,pathlib,collections
import stable4_t14_frozen_annual_four_arm as t14
KEYS=("crypto_gross_x","stock_gross_x","total_gross_x")
CAPS=(3.,4.,4.25)
RUNNERS={"V4","PENGU","Q102","IDLE","FET","HYPE","V52"}
def iso(t):return dt.datetime.fromisoformat(t.replace("Z","+00:00"))
def near(a,b):return math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-6)
def rows(p):
    with p.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def audit(root):
    report=json.loads((root/t14.REPORT).read_bytes())
    assert set(report["arms"])=={f"{m}/{b}" for m in ("CURRENT_EQUITY","FIXED_INITIAL") for b in (10,30)}
    assert set(report["candidateCounts"])==RUNNERS and sum(report["candidateCounts"].values())==2083
    assert not report["currentNativeBtComplete"] and not report["officialFillsCertified"] and not report["orderAuthority"]
    out={"schema":"stable4-t14-frozen-annual-ledger-audit/v1","status":"FROZEN_MODEL_LEDGER_AUDIT_NOT_NATIVE_APPROVAL","reportSha256":t14.sha(root/t14.REPORT),"arms":{},"orderAuthority":False,"currentNativeBtComplete":False}
    for key,item in report["arms"].items():
        mode,bps=key.split("/"); s=item["result"]; folder=root/mode/bps
        for name,meta in item["ledgerHashes"].items():
            p=folder/name
            assert p.is_file() and p.stat().st_size==meta["bytes"] and t14.sha(p)==meta["sha256"],p
        prefix=f"R21_ONE_{bps}BPS_"
        fills=rows(folder/(prefix+"FILLS.csv")); decisions=rows(folder/(prefix+"DECISIONS.csv")); eq=rows(folder/(prefix+"EQUITY_30MIN.csv"))
        assert len(fills)==s["modeled_fills"] and len(decisions)==2083
        assert len({r["signal_id"] for r in decisions})==2083
        assert len({r["trade_id"] for r in fills})==len(fills)
        assert all(r["signed_execution_verified"].lower()=="false" for r in fills)
        assert all(iso(r["entry_utc"])<=iso(r["exit_utc"]) for r in fills)
        net=0.; errors=[]
        for r in fills:
            n=float(r["net_pnl_jpy"]); c=sum(float(r[k])*sign for k,sign in (("pnl_before_cost_jpy",1),("entry_fee_jpy",-1),("exit_fee_jpy",-1),("funding_model_jpy",1)))
            assert near(n,c),r["trade_id"]; errors.append(abs(n-c)); net+=n
        wins=sum(float(r["net_pnl_jpy"])>0 for r in fills)
        assert near(100*wins/len(fills),s["win_rate_pct"])
        admitted=collections.Counter(r["strategy"] for r in decisions if r["decision"]=="MODEL_ENTER")
        assert dict(admitted)==s["admitted_by_runner"]
        assert sum(admitted.values())==len(fills)+s["terminal_open_count"]
        assert iso(eq[0]["utc"])==iso(report["periodUtc"][0]) and iso(eq[-1]["utc"])==iso(report["periodUtc"][1])
        peak=10000.;dd=0.;maxgross=[0.]*3;breaches=[0]*3;missing=0;badgross=0;steps=collections.Counter();prev=None
        for r in eq:
            t=iso(r["utc"])
            if prev:
                step=(t-prev).total_seconds();assert step>0;steps[str(int(step))]+=1
            prev=t
            if not r["compounded_mtm_equity_jpy"]:missing+=1;continue
            v=float(r["compounded_mtm_equity_jpy"]);assert math.isfinite(v) and v>0;peak=max(peak,v);dd=min(dd,100*(v/peak-1))
            g=[]
            for i,k in enumerate(KEYS):
                if r[k] and math.isfinite(float(r[k])):g.append(float(r[k]));maxgross[i]=max(maxgross[i],g[-1]);breaches[i]+=g[-1]>CAPS[i]+1e-8
                else:g.append(None)
            if any(x is None for x in g):badgross+=1
            else:assert near(g[0]+g[1],g[2])
        assert near(dd,s["max_hourly_dd_pct"])
        assert near(float(eq[-1]["compounded_mtm_equity_jpy"]),s["final_compounded_jpy"])
        assert int(eq[-1]["open_count"])==s["terminal_open_count"]
        out["arms"][key]={"closed":len(fills),"admitted":sum(admitted.values()),"winRatePct":100*wins/len(fills),"closedNetPnlJpy":net,"maximumClosedFillComponentErrorJpy":max(errors),"mtmRows":len(eq),"mtmStepSecondsCounts":dict(steps),"missingMtmRows":missing,"missingOrNonfiniteGrossRows":badgross,"maxDdPctRecomputed":dd,"maxMarkedGross":dict(zip(KEYS,maxgross)),"markedGrossBreachRows":dict(zip(KEYS,breaches)),"terminalCashJpy":float(eq[-1]["wallet_cash_jpy"]),"terminalEquityJpy":float(eq[-1]["compounded_mtm_equity_jpy"]),"terminalOpenCount":s["terminal_open_count"],"terminalOpenMarkDeltaJpy":float(eq[-1]["compounded_mtm_equity_jpy"])-float(eq[-1]["wallet_cash_jpy"]),"closedNetToTerminalCashResidualJpy":float(eq[-1]["wallet_cash_jpy"])-10000-net}
        print(key,json.dumps(out["arms"][key]),flush=True)
    out["limitations"]=["Gross mark observations are pre-admission ticks, not proof of instantaneous order admission compliance.","Marked exposures may exceed caps after prices or equity move; no fabricated close.","Source engine uses archived price and fee proxies; latest cumulative-DD gates and official ownership are not certified.","Terminal positions are marked, not counted as closed wins."]
    return out
if __name__=="__main__":
    out=audit(t14.OUT)
    p=t14.OUT/"STABLE4_T14_FROZEN_ANNUAL_LEDGER_AUDIT_20261129.json"
    p.write_bytes((json.dumps(out,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("T14_LEDGER_AUDIT_COMPLETE",t14.sha(p))
