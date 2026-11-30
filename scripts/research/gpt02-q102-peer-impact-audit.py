"""Quantify secondary-sleeve evaluation coverage in pinned peer04 models.
No new Q102 policy or wallet simulation; distinguish censored from rejected."""
import gzip,json,hashlib,subprocess,sys
from pathlib import Path
from collections import Counter
P="f0441a6c6ddb3a4a7a8880103d6807c0b3d7e4ff"
RUNNERS=("IDLE","FET","HYPE","V52")
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(n):return subprocess.check_output(["git","show",P+":docs/research/"+n])
def read(n):return json.loads(blob(n))
def tape(n):
    b=blob(n);return b,json.loads(gzip.decompress(b))
a_name="STABLE4_T14_ANNUAL_Q102_MIXED_STRICT_20261130.json"
b_name="STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_20261130.json"
a,b=read(a_name),read(b_name)
base=read("STABLE4_T14_ANNUAL_YAHOO_IDLE_GAP_20261130.json")
ar,at=tape("STABLE4_T14_ANNUAL_Q102_MIXED_STRICT_TAPE_20261130.json.gz")
br,bt=tape("STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_TAPE_20261130.json.gz")
assert sha(ar)==a["inputReceipt"]["candidateTapeSha256"] and sha(br)==b["inputReceipt"]["candidateTapeSha256"]
assert not any(x[k] for x in (a,b,base) for k in ("fullNativeSevenRunnerBt","orderAuthority","actualVenueFillCertified"))
assert b["overdueAdopted"] is False
assert len(at["candidates"])==len(bt["candidates"])
am={x["id"]:x for x in at["candidates"]};bm={x["id"]:x for x in bt["candidates"]}
assert len(am)==len(at["candidates"]) and am.keys()==bm.keys()
diff=[k for k in am if am[k]!=bm[k]]
assert len(diff)==34 and all(am[k]["runner"]=="Q102" for k in diff)
counts=Counter(x["runner"] for x in at["candidates"])
assert counts["IDLE"]==849 and counts["FET"]==11 and counts["HYPE"]==27 and counts["Q102"]==459
cases=[]
for s in a["results"]:
    key=(s["variant"],s["bps"],s["mode"])
    o=next(x for x in b["results"] if (x["variant"],x["bps"],x["mode"])==key)
    old=next(x for x in base["results"] if (x["variant"],x["bps"],x["mode"])==key)
    assert s["finalEquity"] is None and s["unresolved"] and o["finalEquity"] is not None
    assert len(s["unresolved"]["positions"])==1
    unknown=s["unresolved"]["positions"][0]
    assert unknown["id"] in diff and unknown["id"] in s["terminalOpenIds"]
    assert len(s["terminalOpenIds"])==s["terminalOpen"]==7
    assert all(am[k]["runner"]=="V4" for k in s["terminalOpenIds"] if k!=unknown["id"])
    assert o["notEvaluatedCandidates"]==0 and o["unresolved"] is None
    coverage={}
    for r in RUNNERS:
        total=1002 if r=="V52" else counts[r]
        strict=s["counts"].get(r,{})
        overdue=o["counts"].get(r,{})
        previous=old["counts"].get(r,{})
        evaluated=sum(strict.values())
        assert sum(overdue.values())==sum(previous.values())==total and evaluated<=total
        coverage[r]={"total":total,"strictEvaluated":evaluated,"strictCensored":total-evaluated,
            "strictAdmitted":strict.get("MODEL_ADMITTED",0),"overdueAdmitted":overdue.get("MODEL_ADMITTED",0),
            "priorFundedJointAdmitted":previous.get("MODEL_ADMITTED",0),
            "overdueAdmissionDeltaVsPriorFundedJoint":overdue.get("MODEL_ADMITTED",0)-previous.get("MODEL_ADMITTED",0),
            "strictReasons":strict,"overdueReasons":overdue,"priorFundedJointReasons":previous,
            "overdueRunnerMaxDd":o["runnerMaxDd"][r]}
    assert sum(sum(v.values()) for r,v in s["counts"].items() if r!="V52")+s["notEvaluatedCandidates"]==len(am)
    cases.append({"variant":key[0],"bps":key[1],"mode":key[2],"strictFirstUnknownTs":s["unresolved"]["firstUnknownTs"],"strictLastKnownTs":s["lastKnownTs"],"strictUnknownExit":unknown,"strictOtherOpenPositions":s["terminalOpen"]-1,"strictFinalEquity":None,"strictNotEvaluatedCryptoCandidates":s["notEvaluatedCandidates"],"overdueFinalEquity":o["finalEquity"],"overdueMaxDd":o["maxDd"],"coverage":coverage})
out={"schema":"gpt02-q102-peer-impact-audit/v1","peerCommit":P,"orderAuthority":False,"adopted":False,"fullNativeSevenRunnerBt":False,"strictReportSha256":sha(blob(a_name)),"overdueReportSha256":sha(blob(b_name)),"strictTapeSha256":sha(ar),"overdueTapeSha256":sha(br),"unchangedSecondaryCandidates":sum(counts[r] for r in RUNNERS if r!="V52"),"changedQ102Only":len(diff),"cases":cases,"limits":["Strict result is right-censored at one unresolved Q102 exit; six V4 positions still open at cutoff are not six extra unknown exits. Unevaluated candidates are not rejected trades.","Overdue arm is a separate unadopted hypothetical price proxy, not proven fills or a cure for strict unknown. Admission differences vs prior funded joint combine revised Q102 candidate union and overdue exits; not isolated Q102 capital effect or causal opportunity PnL.","V52 counts are scheduled decision clocks; crypto counts are candidates. No duplicate peer replay, no production or authorization changes."]}
with Path(sys.argv[1]).open("x",encoding="utf8",newline="\n") as f:json.dump(out,f,indent=2,allow_nan=False);f.write("\n")
print(json.dumps([{k:v for k,v in c.items() if k!="coverage"}|{"coverage":{r:{k:v for k,v in x.items() if not k.endswith("Reasons")} for r,x in c["coverage"].items()}} for c in cases]))
