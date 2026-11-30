"""Q102 overdue exit sensitivity on the seven-sleeve shared wallet.
Preserve strict result; never promote modeled overdue fills to native execution."""
import pathlib,json,gzip,inspect,sys,collections,math
import stable4_t14_annual_q102_mixed_strict as strict
from stable4_t16_annual_handoff_audit import git,sha,START,END,M,H
D=strict.D
REF="a555e507d5c09441daf35c976a90181775cbf07f"
P=strict.P
def comparison():
    def load(ref,folder):
        b=git("show",ref+":"+P+folder+"/T05-independent-exits.json.gz")
        return b,json.loads(gzip.decompress(b))["rows"]
    raw,before=load(strict.REF,"q102-aster-first-exits");alt,after=load(REF,"q102-aster-first-overdue-exits")
    assert len(before)==len(after)==459
    changed=[];delays=[];extra=0
    for x,y in zip(before,after):
        assert x["decisionTs"]==y["decisionTs"] and x["signal"]==y["signal"]
        if x==y:continue
        assert x["exit"]["status"]=="TIME_EXIT_PRICE_UNAVAILABLE" and y["exit"]["status"]=="MODELED_EXIT_NOT_FILL"
        assert {k:v for k,v in x.items() if k not in ("exit","exitVenue","fundingEvents")}=={k:v for k,v in y.items() if k not in ("exit","exitVenue","fundingEvents")}
        assert x["exit"]["entryPrice"]==y["exit"]["entryPrice"] and x["exit"]["modelEntryTs"]==y["exit"]["modelEntryTs"]
        assert y["fundingEvents"][:len(x["fundingEvents"])]==x["fundingEvents"]
        deadline=x["exit"]["modelEntryTs"]+x["signal"]["maxHoldHours"]*H
        delay=y["exit"]["exitTs"]-deadline
        assert 0<delay<=24*H
        changed.append(dict(decisionTs=x["decisionTs"],symbol=x["signal"]["symbol"],deadline=deadline,exitTs=y["exit"]["exitTs"],exitPrice=y["exit"]["exitPrice"],reason=y["exit"]["reason"],delayMs=delay))
        delays.append(delay);extra+=len(y["fundingEvents"])-len(x["fundingEvents"])
    assert len(changed)==34 and extra==1
    return dict(strictTapeSha256=sha(raw),overdueTapeSha256=sha(alt),unchanged=425,changed=changed,extraFundingEvents=extra,maxDelayMs=max(delays),adopted=False,orderAuthority=False)
def prepare(shared,out):
    cmp=comparison()
    src=inspect.getsource(strict.prepare).replace("q102-aster-first-exits/","q102-aster-first-overdue-exits/")
    ns=dict(vars(strict));ns["REF"]=REF;exec(compile(src,"<overdue_prepare>","exec"),ns)
    tape,bars,rec=ns["prepare"](shared,out)
    assert sum(c.get("unknownFrom") is not None for c in tape["candidates"])==0
    # Validate the delayed exit against the first positive-volume source bar after the deadline.
    for x in cmp["changed"]:
        a=bars[("ASTER",x["symbol"])]
        deadline=x["deadline"];t=x["exitTs"]
        # strict deadline bar is [deadline-M,deadline); next bars are checked causally.
        i=(deadline-START)//M
        j=(t-START)//M
        assert a[i,5]==0 and all(a[k,5]==0 for k in range(i,j)) and a[j,5]>0
        if x["reason"]=="TIME_OVERDUE_FIRST_POSITIVE_M5_CLOSE":assert math.isclose(x["exitPrice"],a[j,4],rel_tol=1e-10)
    rec["overdueComparison"]=cmp
    return tape,bars,rec
def main(out):
    src=inspect.getsource(strict.main)
    src=src.replace('schema="stable4-t14-annual-q102-mixed-strict-joint/v1"','schema="stable4-t14-annual-q102-overdue-joint/v1"')
    src=src.replace('report=dict(','report=dict(overdueAdopted=False,')
    src=src.replace('If an unresolved exit is admitted, stop joint accounting before the first unknown clock. No later admissions or annual return asserted. Zero-volume first confirmed M5 blocked causally; future exit availability never used to gate admission.','Separate unadopted overdue sensitivity. Preserve original deadline; first positive-volume M5 close within next 24h; stop and floor checks remain. Strict unresolved results preserved separately. Not a fill claim.')
    ns=dict(vars(strict));ns["prepare"]=prepare;exec(compile(src,"<overdue_joint>","exec"),ns);ns["main"](out)
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
