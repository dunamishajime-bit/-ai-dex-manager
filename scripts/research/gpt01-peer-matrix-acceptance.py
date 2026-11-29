"""Independent read-only cross-check of peer synthetic matrix and source boundaries.
Offline evidence acceptance; no trading or replay, no peer branch edits."""
import json,hashlib,subprocess,math,collections
from pathlib import Path
G3="6ac9a9fd31ece6c3aa79ccac62adc8a921699d15"
G4="f36a987c17481d2584a384905a0870c9db483430"
ROOT=Path("docs/research/stable4-dd30-gpt01")
REGIMES=["BULL","BULL_PULLBACK","BEAR","RANGE","SQUEEZE","REVERSAL"]
RUNNERS={"V4","PENGU","Q102","IDLE","FET","HYPE"}
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(rev,p):return subprocess.check_output(["git","show",rev+":"+p])
def read(rev,p):
 b=blob(rev,p);return json.loads(b),sha(b)
def close(a,b):return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-7)
def check(label,seven):
 path="docs/research/STABLE4_T15_"+label+"_MATRIX_20261130.json"
 m,mhash=read(G4,path)
 assert m["period"]==[1759276800000,1790812800000] and m["seed"]==202611272401
 assert m["orderAuthority"] is False
 assert m["fullNativeSevenRunnerBt" if seven else "fullSevenRunnerBt"] is False
 assert len(m["files"])==12 and len(m["results"])==24
 assert m["entryGrossBreaches"]==0 and m["mtmRows"]==24*105121
 rows=[];drift=0;post=0;daily=0;stock=0
 for reg in REGIMES:
  stem="STABLE4_T15_"+label+"_"+reg
  wf=stem+"_WALLET_20261130.json";af=stem+"_AUDIT_20261130.json"
  w,wh=read(G4,"docs/research/"+wf);a,ah=read(G4,"docs/research/"+af)
  assert wh==m["files"][wf] and ah==m["files"][af] and a["reportSha256"]==wh
  assert not w["orderAuthority"] and not a["orderAuthority"]
  assert len(a["arms"])==len(w["results"])==4
  for bps in (10,30):
   for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
    x=next(x for x in m["results"] if (x["regime"],x["bps"],x["mode"])==(reg,bps,mode))
    y=next(y for y in w["results"] if (y["bps"],y["mode"])==(bps,mode))
    z=a["arms"][f"{reg}-{bps}-{mode}"]
    for k in ["finalEquity","maxDd","closed","wins","runnerMaxDd","terminalOpen","entryGrossMax","markGrossMax"]:
     assert x[k]==y[k],(reg,bps,mode,k)
    by=z["byRunner"]
    assert set(by)==RUNNERS|({"V52"} if seven else set())
    assert x["closed"]==sum(v["closed"] for v in by.values()) and x["wins"]==sum(v["wins"] for v in by.values())
    assert z["mtmRows"]==105121 and z["entryGrossBreaches"]==0
    assert x["entryGrossMax"]<=(4.25 if seven else 3)+1e-8
    after=z["admissionsAfterObservedRunnerDD30" if seven else "afterObservedRunnerDD30"]
    d=z["markGrossBreachRows" if seven else "markGrossBreaches"]
    assert after==0
    if not x["terminalOpen"]:
     assert close(x["finalEquity"],10000+sum(v["pnl"] for v in by.values())),(reg,bps,mode,x["finalEquity"],sum(v["pnl"] for v in by.values()))
    post+=after;drift+=d
    if seven:
     assert z["admissionsAfterV52DailyTrip"]==0
     daily+=z["admissionsAfterV52DailyTrip"];stock+=z["stockAdmissions"]
    rows.append({"regime":reg,"bps":bps,"mode":mode,"finalEquity":x["finalEquity"],"portfolioMaxDd":x["maxDd"],"runnerMaxDd":x["runnerMaxDd"],"closed":x["closed"],"wins":x["wins"],"terminalOpen":x["terminalOpen"],"markGrossDriftRows":d,"entryGrossMax":x["entryGrossMax"],"markGrossMax":x["markGrossMax"],"walletSha256":wh,"auditSha256":ah,"cashReconciledWhenFlat":not x["terminalOpen"]})
 assert drift==m["markGrossBreachRows" if seven else "markGrossBreaches"]
 if seven:assert stock==m["stockAdmissions"] and daily==m["admissionsAfterV52DailyTrip"]==0
 return {"path":path,"sha256":mhash,"cases":len(rows),"verifiedFiles":len(m["files"]),"markGrossDriftRows":drift,"admissionsAfterObservedRunnerDD30":post,"runnerDd30OvershootCases":sum(any(v>.30 for v in x["runnerMaxDd"].values()) for x in rows),"portfolioDd30OvershootCases":sum(x["portfolioMaxDd"]>.30 for x in rows),"flatCashReconciledCases":sum(x["cashReconciledWhenFlat"] for x in rows),"rows":rows}
def main():
 six=check("COMMON_SIX",False);seven=check("SEVEN_BASIS",True)
 p="docs/research/gpt03-data-infrastructure/"
 a,ah=read(G3,p+"aster-onboard-gap-audit.json")
 b,bh=read(G3,p+"binance-q102-feb-reference.json")
 assert not a["orderAuthority"] and not b["orderAuthority"]
 assert b["nativeAster"] is False and b["allUniverseReadyClocks"]==8760 and b["allUniverseBlockedClocks"]==0 and b["historyHours"]==5400
 peer=json.loads((ROOT/"handoff/peer-common-acceptance.json").read_bytes())
 assert peer["asterPublicProbe"]["historicalReadyClocksUnchanged"]==942
 report={"schema":"gpt01-peer-matrix-acceptance/v1","gpt03Commit":G3,"gpt04Commit":G4,"periodUtc":[1759276800000,1790812800000],"sixRunnerZeroBasis":six,"sevenRunnerSyntheticBasis":seven,"historicalQ102":{"asterReady":942,"asterBlocked":7818,"binanceReferenceReady":8760,"binanceIsAdoptedSource":False,"asterOnboardAuditSha256":ah,"binanceReferenceSha256":bh,"asterOnboardCounts":a["counts"]},"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"limitations":["Read-only immutable summary and independent audit comparison, not an independent replay of all raw MTM.","Do not interpret portfolio DD as the user-defined per-runner DD threshold. Runner new-entry latch does not cap marked losses after entry.","Seven-runner V52 basis is synthetic, no historical L2 certification. Pending/partial and exact reversal preemption remain unmodeled.","Binance reference coverage is not an ASTER replacement. Historical Q102 source coverage is unresolved."]}
 (ROOT/"handoff/peer-matrix-acceptance.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
 print("MATRIX_ACCEPTANCE",[(x["cases"],x["verifiedFiles"],x["flatCashReconciledCases"],x["runnerDd30OvershootCases"],x["portfolioDd30OvershootCases"],x["markGrossDriftRows"]) for x in (six,seven)])
if __name__=="__main__":main()
