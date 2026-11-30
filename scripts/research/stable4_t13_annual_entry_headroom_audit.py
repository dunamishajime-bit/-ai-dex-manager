"""Independent cash/mark replay and baseline comparison for entry headroom."""
import inspect,pathlib,json,sys,hashlib
import stable4_t14_annual_q102_mixed_strict_audit as strict
from stable4_t14_annual_q102_overdue_joint import prepare
def main(out):
    s=json.loads((out/"summary.json").read_bytes());assert len(s["results"])==4 and not s["headroomAdopted"]
    src=inspect.getsource(strict.main)
    def patch(a,b):
        nonlocal src
        assert src.count(a)==1,(a,src.count(a));src=src.replace(a,b)
    patch('assert len(s["results"])==8','assert len(s["results"])==4')
    patch('assert z["finalEquity"] is None and z["unresolved"] and z["lastKnownTs"]+M==z["unresolved"]["firstUnknownTs"]','assert z["finalEquity"] is not None and z["unresolved"] is None and z["lastKnownTs"]==END and z["notEvaluatedCandidates"]==0')
    patch('assert all(u["id"] in active and cs[u["id"]]["unknownFrom"]==last+M for u in z["unresolved"]["positions"])','assert set(active)==set(z["terminalOpenIds"]) and near(eq,z["finalEquity"]) and n==105121')
    patch('firstUnknownTs=last+M,finalEquity=None','firstUnknownTs=None,finalEquity=eq')
    patch('stable4-t14-q102-mixed-strict-prefix-audit/v1','stable4-t13-annual-entry-headroom-audit/v1')
    ns=dict(vars(strict));ns["prepare"]=prepare;exec(compile(src,"<headroom_audit>","exec"),ns);ns["main"](out)
    a=json.loads((out/"audit.json").read_bytes())
    p=strict.D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_20261130.json";assert strict.sha(p)==s["baselineReportSha256"]
    b=json.loads(p.read_bytes());a["baselineReportSha256"]=strict.sha(p);a["headroomAdopted"]=False;a["comparisons"]=[]
    for z in s["results"]:
        orig=next(x for x in b["results"] if all(z[k]==x[k] for k in ("variant","bps","mode")))
        key=f'{z["variant"]}-{z["bps"]}-{z["mode"]}'
        observed=0;entryrows=0
        ids={d["atMs"] for d in strict.rows(out/key/"decisions.jsonl.gz") if d["reason"]=="MODEL_ADMITTED"}
        for m in strict.rows(out/key/"mtm.jsonl.gz"):
            observed+=m["cryptoGross"]>3+1e-9 or m["stockGross"]>4+1e-9 or m["gross"]>4.25+1e-9
            if m["atMs"] in ids:
                entryrows+=1
                assert m["cryptoGross"]<=2.85+1e-9 and m["stockGross"]<=3.8+1e-9 and m["gross"]<=4.0375+1e-9
        assert observed==z["markGrossBreachRows"]
        a["comparisons"].append(dict(key=key,baseEquity=orig["finalEquity"],headroomEquity=z["finalEquity"],baseDd=orig["maxDd"],headroomDd=z["maxDd"],baseDrift=orig["markGrossBreachRows"],headroomDrift=observed,entryClockChecks=entryrows,baseClosed=orig["closed"],headroomClosed=z["closed"],baseWins=orig["wins"],headroomWins=z["wins"]))
    a["mtmRows"]=sum(z["mtmRows"] for z in a["arms"].values());assert a["mtmRows"]==420484
    (out/"audit.json").write_bytes((json.dumps(a,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
    print("COMPARISONS",json.dumps(a["comparisons"]),flush=True)
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
