"""Independently reconcile the overdue full-year sensitivity using same-venue marks."""
import inspect,pathlib,sys,json,gzip,math
import stable4_t14_annual_q102_mixed_strict_audit as strict
from stable4_t14_annual_q102_overdue_joint import prepare,comparison
def main(out):
    s=json.loads((out/"summary.json").read_bytes())
    assert len(s["results"])==8 and not s["overdueAdopted"]
    assert s["inputReceipt"]["overdueComparison"]==comparison()
    src=inspect.getsource(strict.main)
    def patch(a,b):
        nonlocal src
        assert src.count(a)==1,(a,src.count(a));src=src.replace(a,b)
    patch('assert z["finalEquity"] is None and z["unresolved"] and z["lastKnownTs"]+M==z["unresolved"]["firstUnknownTs"]','assert z["finalEquity"] is not None and z["unresolved"] is None and z["lastKnownTs"]==END and z["notEvaluatedCandidates"]==0')
    patch('assert all(u["id"] in active and cs[u["id"]]["unknownFrom"]==last+M for u in z["unresolved"]["positions"])','assert set(active)==set(z["terminalOpenIds"]) and near(eq,z["finalEquity"]) and n==105121')
    patch('firstUnknownTs=last+M,finalEquity=None','firstUnknownTs=None,finalEquity=eq')
    patch('stable4-t14-q102-mixed-strict-prefix-audit/v1','stable4-t14-q102-overdue-joint-audit/v1')
    ns=dict(vars(strict));ns["prepare"]=prepare;exec(compile(src,"<overdue_audit>","exec"),ns);ns["main"](out)
    a=json.loads((out/"audit.json").read_bytes())
    a["overdueAdopted"]=False;a["comparison"]=s["inputReceipt"]["overdueComparison"]
    a["mtmRows"]=sum(z["mtmRows"] for z in a["arms"].values())
    assert a["mtmRows"]==840968
    (out/"audit.json").write_bytes((json.dumps(a,indent=2,sort_keys=True,allow_nan=False)+"\n").encode())
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
