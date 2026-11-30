"""Reconcile same-clock V52 DD crossings against modeled entry spread and commission."""
import pathlib,json,gzip,math
import stable4_t15_seven_basis_stress as seven
from stable4_t16_annual_handoff_audit import sha,M
DOC=pathlib.Path("docs/research/stable4-dd30-integration")
def main():
    audit=json.loads((DOC/"dd30-crossing-attribution-20261130.json").read_bytes())
    targets=[(n,k,z["firstCross"]) for n,a in audit["arms"].items() for k,z in a["runners"].items() if z["sameClockAdmissions"]]
    assert len(targets)==2 and all(k=="V52" and n.startswith("synthetic/BEAR/") for n,k,_ in targets)
    p,peerhash=seven.peer()
    shared=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03/synthetic-gpt01-gpt02-aligned-v2"
    raw=(shared/"aligned-manifest.json").read_bytes();m=json.loads(raw)
    a,r,pins=p.load_case(shared,m,"BEAR");overlay=p.make_overlay(a,"BEAR")
    out=[]
    for name,k,x in targets:
        path=pathlib.Path.home()/"disdex-dd30-updated-synthetic-20261130"/name.removeprefix("synthetic/").split("/")[0]/"joint"/name.split("/")[-1]
        rows=[z for z in map(json.loads,gzip.open(path/"decisions.jsonl.gz","rt")) if z["id"] in x["sameClockAdmissions"] and z["reason"]=="MODEL_ADMITTED"]
        assert len(rows)==1 and not x["priorHeld"] and not x["sameClockExits"]
        z=rows[0];t=z["atMs"];c=z["candidate"];sym=c["symbol"];i=(t-p.ORIGIN)//M
        basis,spread,depth=overlay[sym]
        mid=float(a[sym][i,1])*(1+float(basis[i])/10000)
        ep=float(c["entryPrice"]);qty=z["notional"]/ep
        sign=1 if c["side"]=="BUY" else -1
        fee=z["notional"]*30/20000;spread_pnl=sign*qty*(mid-ep)
        residual=x["runnerPnlDelta"]-(spread_pnl-fee)
        assert abs(residual)<1e-8,(name,residual)
        out.append(dict(arm=name,runner=k,atMs=t,decisionId=z["id"],ddBefore=x["ddBefore"],ddAfter=x["ddAfter"],notional=z["notional"],entryPrice=ep,mid=mid,qty=qty,modeledEntryFee=fee,entrySpreadMtm=spread_pnl,runnerMtmDelta=x["runnerPnlDelta"],residual=residual,classification="ENTRY_COST_CAUSED_CROSSING",orderAuthority=False))
    report=dict(schema="dd30-v52-same-clock-cost-crossing/v1",sourceSha256=peerhash,marketManifestSha256=sha(raw),crossings=out,orderAuthority=False,limit="Modeled spread and commission reconcile observed crossing. Pre-entry DD was under 30%; post-entry crossed. Not an already-over-DD admission.")
    (DOC/"dd30-v52-same-clock-cost-crossing-20261130.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
    print(json.dumps(out,indent=2))
if __name__=="__main__":main()
