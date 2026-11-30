"""Independent first-public-trade price sensitivity, preserving 5m accounting clocks."""
import gzip,json,pathlib,sys,math,collections
import dd30_updated_annual_reference as u
from stable4_t16_annual_handoff_audit import sha,START,END,M
def main(out,delta,public):
    out.mkdir(exist_ok=False)
    evidence=json.loads((public/"receipt.json").read_bytes())
    assert evidence["counts"]=={"PUBLIC_TRADE_REFERENCE_VERIFIED":34} and not evidence["venueFillCertified"]
    mapping={}
    for z in evidence["rows"]:
        name=f'{z["symbol"]}-{z["deadline"]}'
        for suffix,key in (("1m","minuteSha256"),("aggTrades","aggSha256")):
            b=gzip.decompress((public/(name+"-"+suffix+".json.gz")).read_bytes())
            assert sha(b)==z[key]
        mapping[(z["symbol"],z["decisionTs"]+M)]=z
    shared,p,a,r,vol,ages,overlay,pins=u.joint.inputs()
    tape,bars,receipt=u.overdue.prepare(shared,out)
    tape,bars,rec=u.update(tape,bars,shared,delta,receipt,out)
    changed=[];price_changed=0;funding_removed=0
    for c in tape["candidates"]:
        if c["runner"]!="Q102":continue
        z=mapping.get((c["symbol"],c["entryTs"]))
        if z is None:continue
        assert c["exitReason"]=="TIME_OVERDUE_FIRST_POSITIVE_M5_CLOSE" and c["exitTs"]==z["accountingClock"]==z["oldReferenceExitTs"]
        before=c["exitPrice"];after=float(z["firstTrade"]["p"]);assert after>0
        ts=z["firstTrade"]["T"]
        # Keep cash settlement at next M5 clock; do not count post-reference funding.
        n=len(c["fundingEvents"]);c["fundingEvents"]=[f for f in c["fundingEvents"] if f["sourceTs"]<ts]
        funding_removed+=n-len(c["fundingEvents"])
        c.update(exitPrice=after,exitReason="TIME_FIRST_PUBLIC_TRADE_REFERENCE",referenceTradeTs=ts,referenceTradeQuantity=float(z["firstTrade"]["q"]))
        price_changed+=before!=after
        changed.append(dict(id=c["id"],deadline=z["deadline"],referenceTradeTs=ts,accountingClock=c["exitTs"],previousPrice=before,referencePrice=after,tradeQuantity=c["referenceTradeQuantity"],sameAggressor=z["firstTrade"]["m"]==(z["side"]==1)))
    assert len(changed)==34 and price_changed==11
    b=gzip.compress(json.dumps(tape,separators=(",",":"),allow_nan=False).encode(),mtime=0)
    (out/"first-trade-tape.json.gz").write_bytes(b)
    report=dict(schema="dd30-first-public-trade-joint-sensitivity/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,venueFillCertified=False,period=[START,END],evidenceSha256=sha((public/"receipt.json").read_bytes()),priorTapeSha256=rec["updatedTapeSha256"],candidateTapeSha256=sha(b),changes=changed,priceChanges=price_changed,postReferenceFundingRemoved=funding_removed,results=[],limits=["First historical public trade at/after deadline used only as price proxy; M5 accounting clock retained. Public trade quantity does not prove actual counterfactual fill or order book liquidity. No change to approved exit policy or strict unresolved result.","V52 Yahoo proxy, HYPE 1.5x assumed cap, IDLE history gaps, no venue-certified execution."])
    ns=dict(vars(u.joint.base));ns["RUNNERS"]=("V52","PENGU","V4","Q102","FET","HYPE","IDLE");ns["PRIORITY"]={k:i for i,k in enumerate(ns["RUNNERS"])}
    exec(compile(u.strict.source(),"<first_public_trade_joint>","exec"),ns);Stock=u.joint.stock_type()
    for variant in ("PROXY","PRIOR_VOLUME"):
        for bps in (10,30):
            for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
                methods,risk,yahoo=p.load_methods();stock=Stock(p,a,r,overlay,methods,risk,yahoo)
                stock.priorVolume=(lambda sym,t:(t-START)//M>0 and vol[sym][(t-START)//M-1]>0) if variant=="PRIOR_VOLUME" else None
                z=ns["replay"](tape,bars,bps,mode,out/f"{variant}-{bps}-{mode}",stock)
                z.update(variant=variant);report["results"].append(z)
                print(variant,bps,mode,z["finalEquity"],z["maxDd"],z["closed"],z["wins"],flush=True)
                (out/"summary.json").write_text(json.dumps(report,indent=2,sort_keys=True,allow_nan=False)+"\n",encoding="utf8")
if __name__=="__main__":main(*map(pathlib.Path,sys.argv[1:]))
