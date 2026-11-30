"""Separate ASTER-first IDLE gap sensitivity on the joint Yahoo annual wallet."""
import pathlib,json,gzip,inspect,types,sys,math,collections
import stable4_t14_annual_yahoo_joint as joint
from stable4_t16_annual_handoff_audit import git,sha,START,END,M
D=joint.D
PEER="6dd63047"
P="docs/research/gpt02-secondary-20261129/"
def prepare(out):
    original=json.loads((D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json").read_bytes())
    raw=(D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz").read_bytes()
    assert sha(raw)==original["candidateTapeSha256"]
    tape=json.loads(gzip.decompress(raw))
    alt=git("show",PEER+":"+P+"IDLE-binance-tao-sensitivity.json");a=json.loads(alt)
    proof=json.loads(git("show",PEER+":"+P+"IDLE-binance-wallet-ab-summary.json"))
    assert not a["adopted"] and not a["orderAuthority"] and proof["fallbackSha256"]==sha(alt)
    keys={(x["symbol"],x["entryTs"]) for x in a["rows"] if x["archivedRetained"] and x["native"].get("status")=="MISSING_OR_INVALID_INPUT" and x["missingOnly"].get("retained") is True}
    assert len(keys)==28 and set(proof["recoveredCandidates"])=={f"IDLE:{s}:{t}" for s,t in keys}
    shared=pathlib.Path.home()/"disdex-stable4-dd30-shared-data-20261129/gpt03"
    bars={};rates={};changed=[]
    for c in tape["candidates"]:
        if c["runner"]!="IDLE" or (c["symbol"],c["entryTs"]) not in keys:continue
        assert c["entryFilter"]=="R26_HISTORY_UNVERIFIED"
        sym=c["symbol"];t=c["entryTs"];end=c["exitTs"];assert t<end<END
        if sym not in bars:
            f=f"public-v4/ASTER/{sym}/5m.jsonl.gz";b=(shared/f).read_bytes();assert sha(b)==original["marketPins"][f]
            bars[sym]={z[0]:z for z in map(json.loads,gzip.decompress(b).splitlines())}
            f=next(f for f in original["marketPins"] if f.endswith(f"ASTER/{sym}/funding.jsonl.gz"))
            b=(shared/f).read_bytes();assert sha(b)==original["marketPins"][f]
            rates[sym]=[(int(z[0]),float(z[1])) for z in map(json.loads,gzip.decompress(b).splitlines())]
        assert math.isclose(c["entryPrice"],bars[sym][t][1],rel_tol=1e-10)
        assert not c["fundingEvents"] and c["side"]=="SHORT"
        events=[]
        for ft,rate in rates[sym]:
            if t<ft<end:
                mark=bars[sym][ft//M*M-M][4]
                events.append(dict(atMs=((ft+M-1)//M)*M,sourceTs=ft,rate=rate,markProxy=mark,cashflowPerUnit=rate*mark))
        c["fundingEvents"]=events;c["entryFilter"]=None;changed.append(c["id"])
    assert len(changed)==28
    b=gzip.compress(json.dumps(tape,separators=(",",":"),allow_nan=False).encode(),mtime=0)
    out.mkdir(exist_ok=False);(out/"candidate-tape.json.gz").write_bytes(b)
    receipt=dict(sourceTapeSha256=sha(raw),candidateTapeSha256=sha(b),peerRef=git("rev-parse",PEER).decode().strip(),peerSensitivitySha256=sha(alt),changedIds=sorted(changed),addedFundingEvents=sum(len(c["fundingEvents"]) for c in tape["candidates"] if c["id"] in changed),orderAuthority=False,adopted=False)
    (out/"gap-receipt.json").write_bytes((json.dumps(receipt,indent=2,sort_keys=True)+"\n").encode())
    return receipt
def main(out):
    rec=prepare(out);src=inspect.getsource(joint.main)
    def patch(a,b):
        nonlocal src
        assert src.count(a)==1,(a,src.count(a));src=src.replace(a,b)
    patch("out.mkdir(exist_ok=False)","assert out.is_dir()")
    patch('f=D/"STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz"','f=out/"candidate-tape.json.gz"')
    patch('assert sha(raw)==old["candidateTapeSha256"]','assert sha(raw)==RECEIPT["candidateTapeSha256"] and old["candidateTapeSha256"]==RECEIPT["sourceTapeSha256"]')
    patch('    for variant in ("PROXY","PRIOR_VOLUME"):','    report["schema"]="stable4-t14-annual-yahoo-idle-gap/v1";report["idleGapReceipt"]=RECEIPT;report["limitsAdded"]=["28 previously blocked archived IDLE candidates re-enabled via ASTER-first Binance TAO feature gaps only; native ASTER entry and exit and funding sources unchanged. Counterfactual, no strategy adoption."]\n    for variant in ("PROXY","PRIOR_VOLUME"):')
    ns=dict(vars(joint));ns["RECEIPT"]=rec;exec(compile(src,"<joint_idle_gap>","exec"),ns);ns["main"](out)
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
