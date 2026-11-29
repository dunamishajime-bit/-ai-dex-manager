"""Audit already-published immutable peer evidence. No replay, no venue requests."""
import collections,gzip,hashlib,json,subprocess
from pathlib import Path
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
G1="0edbb8a67d2b2208798dff7e94a9e1254efd933a"
G3="e3c0fdd53e23050dc2603256a2298ad21b8523d9"
G4="d1193efba16cb4ed5f286055afafdeba1ffd8aca"
P="docs/research/gpt03-data-infrastructure/"
Q="docs/research/stable4-dd30-gpt01/"
S,E,H=1759276800000,1790812800000,3600000
REG={"BULL","BULL_PULLBACK","BEAR","RANGE","REVERSAL","SQUEEZE"}
def sha(b):return hashlib.sha256(b).hexdigest()
def git(c,p):return subprocess.check_output(["git","show",c+":"+p])
def read(c,p,expected=None):
 b=git(c,p);h=sha(b)
 if expected:assert h==expected,(p,h,expected)
 return json.loads(gzip.decompress(b) if p.endswith(".gz") else b),{"commit":c,"path":p,"sha256":h,"bytes":len(b)}
def main():
 m,mref=read(G3,P+"common-synthetic-handoff/handoff-manifest.json")
 assert m["baseSourceCommit"]==BASE and m["periodUtc"]==[S,E] and m["seed"]==202611272401
 assert not m["orderAuthority"] and not m["sharedWalletComplete"] and not m["fullNativeBt"]
 a,aref=read(G3,P+"synthetic-gpt01-gpt02-aligned-manifest.json",m["commonManifestSha256"])
 pre,pref=read(G3,P+"synthetic-common-prehistory-manifest.json",m["prehistoryManifestSha256"])
 assert pre["commonManifestSha256"]==aref["sha256"]
 assert len(a["symbols"])==38 and set(a["regimes"])==REG
 assert all(x["peerNumericExact"]==14 for x in a["caseEvidence"])
 assert (a["start"],a["end"],pre["start"],pre["end"])==(S,E,S,E)
 # Verify that current local R21 scenario source bytes agree with peer case pins.
 local_scenarios=[]
 for x in a["caseEvidence"]:
  p=Q+"synthetic/"+x["regime"]+"-202611272401/T02-summary.json"
  d,r=read(G1,p)
  actual=d["inputs"]["SYNTHETIC/scenario.json"]["sha256"]
  assert actual==x["peerScenarioSha256"],(x["regime"],actual,x["peerScenarioSha256"])
  local_scenarios.append({"regime":x["regime"],"localSummary":r,"sourceScenarioSha256":actual,"peerNumericExact":14})
 cases=[];candidate_ids=set()
 for c in m["cases"]:
  reg=c["regime"];files=[];counts={}
  assert c["decisionClocks"]=={"PENGU":8760,"Q102":8760}
  for f in c["files"]:
   d,r=read(G3,P+"common-synthetic-handoff/"+f["path"],f["sha256"])
   assert r["bytes"]==f["bytes"] and not d["orderAuthority"]
   if "PENGU" in f["path"]:
    assert not d["venueFillCertified"]
    assert len(d["decisions"])==8760
    for i,row in enumerate(d["decisions"]):
     assert row["decisionTs"]==S+i*H+300000 and row["sourceReleaseSha"]==BASE
    ids=[str(x["id"]) for x in d["models"]]
    runner="PENGU"
   else:
    assert d["regime"]==reg and len(d["months"])==12
    t=S;ids=[]
    for month in d["months"]:
     assert month["begin"]==t
     for row in month["records"]:
      assert row["decisionTs"]==t
      sig=row.get("signal")
      if sig and sig["side"]:
       assert sig["dataCutoffTs"]==t-H
       ids.append(str(t))
      t+=H
     assert month["finish"]==t
    assert t==E
    runner="Q102"
   assert len(ids)==len(set(ids))==c["candidateCounts"][runner]
   candidate_ids.update((reg,runner,i) for i in ids)
   counts[runner]=len(ids);files.append(r)
  audits=[]
  for runner,f in c["auditReceipts"].items():
   d,r=read(G3,P+f["path"],f["sha256"])
   assert d["commonManifestSha256"]==aref["sha256"] and d["prehistoryManifestSha256"]==pref["sha256"]
   assert d["regime"]==reg and not d["orderAuthority"]
   if runner=="Q102":assert d["nativeParityClocks"]==16 and d["decisionClocks"]==8760
   audits.append({"runner":runner,**r})
  cases.append({"regime":reg,"candidateCounts":counts,"decisionClocks":c["decisionClocks"],"nativeQ102ParityClocks":c["nativeQ102ParityClocks"],"files":files,"audits":audits,"standalone30bpsCompound":{runner:next(x for x in arms if x["bps"]==30 and x["sizing"]=="CURRENT_EQUITY") for runner,arms in c["standaloneChecks"].items()}})
 assert {x["regime"] for x in cases}==REG
 idx,ir=read(G3,P+"common-synthetic-handoff/common-candidate-reference-index.json.gz",m["candidateIndex"]["sha256"])
 keys={(r["regime"],r["runner"],str(r["id"])) for r in idx["rows"]}
 assert len(keys)==len(idx["rows"])==len(candidate_ids)==m["candidateCount"]==6238
 assert keys==candidate_ids,(list(keys-candidate_ids)[:5],list(candidate_ids-keys)[:5])
 assert not idx["orderAuthority"]
 d,dr=read(G3,P+"data-manifest-final.json")
 gaps,gr=read(G3,P+"aster-gap-manifest.json")
 q,qr=read(G1,Q+"q102/T05-d126-reconciled-screen.json")
 assert d["window"]==[S,E] and q["historyHours"]==5400
 cov=[]
 for s in q["symbols"]:
  g=next(x for x in d["groups"] if x["venue"]=="ASTER" and x["symbol"]==s and x["sourceInterval"]=="1h")
  f=next(x for x in g["outputs"] if x["interval"]=="1h")
  cov.append({"symbol":s,**{k:f[k] for k in ("first","last","annualRows","warmupRows","missingBars","gapIntervals","sha256")}})
 earliest=max(S,*(x["first"]+5400*H for x in cov))
 upper=(E-earliest)//H
 assert (upper,q["readyClocks"],q["blockedClocks"])==(942,942,7818)
 empty=[]
 for s in ("FETUSDT","LDOUSDT"):
  rows=[x for x in gaps["results"] if x["symbol"]==s and x["interval"]=="1h"]
  assert len(rows)==8 and all(x["status"]=="EMPTY" and x["rows"]==0 for x in rows)
  empty.extend({"symbol":s,**{k:x[k] for k in ("start","end","status","rows","sha256") if k in x}} for x in rows)
 source,sref=read(G3,P+"source-manifest.json")
 assert source["baseCommit"]==BASE
 pins={}
 for p,h in q["sourcePins"].items():
  if not p.startswith("lib/"):continue
  assert source["files"][p]["sha256"]==h==sha(git(BASE,p))
  pins[p]=h
 w,wr=read(G4,"docs/research/STABLE4_T15_COMMON_SIX_BULL_WALLET_20261130.json")
 audit,au=read(G4,"docs/research/STABLE4_T15_COMMON_SIX_BULL_AUDIT_20261130.json",None)
 assert audit["reportSha256"]==wr["sha256"]
 assert not w["fullSevenRunnerBt"] and not w["orderAuthority"]
 assert w["candidateCounts"]["Q102"]==next(x for x in cases if x["regime"]=="BULL")["candidateCounts"]["Q102"]
 assert w["candidateCounts"]["PENGU"]==next(x for x in cases if x["regime"]=="BULL")["candidateCounts"]["PENGU"]
 assert "V52_ACTIVE_BASIS_OVERLAY" in w["excluded"]
 report={"schema":"gpt01-cross-branch-common-evidence-audit/v1","baseSourceCommit":BASE,"gpt01Commit":G1,"gpt03Commit":G3,"gpt04Commit":G4,"periodUtc":[S,E],"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"fullSevenRunnerBt":False,"peerHandoff":mref,"commonMarketManifest":aref,"commonPrehistoryManifest":pref,"sourceManifest":sref,"q102VerifiedNativeSourcePins":pins,"localScenarioPins":local_scenarios,"commonSymbols":38,"commonCandidateIndex":ir,"candidateCount":len(keys),"verifiedCandidateAndAuditFiles":24,"commonCases":cases,"historicalQ102":{"localReceipt":qr,"peerDataManifest":dr,"peerGapRequestManifest":gr,"requiredHistoryHours":5400,"earliestPossibleReadyClock":earliest,"maximumReadyClocks":upper,"minimumBlockedClocks":8760-upper,"localReadyClocks":q["readyClocks"],"localBlockedClocks":q["blockedClocks"],"series":cov,"emptyPrehistoryRequests":empty},"gpt04ExistingCommonBull":{"wallet":wr,"audit":au,"sourceCommits":w["sourceCommits"],"excluded":w["excluded"],"scope":w["scope"],"candidateCounts":w["candidateCounts"],"results":[{k:x[k] for k in ("bps","mode","closed","wins","finalEquity","maxDd","entryGrossBreaches","markGrossBreachRows")} for x in w["results"]]},"limitations":["Existing GPT03 results validated without rerunning the blocked GPT01 independent scenarios. Different artificial tapes are not interchangeable; common-market evidence is separately labeled.","All candidate/audit bytes, candidate identities, clocks and source pins checked; original native selector parity remains sampled, not all clocks.","Historical first-available times bound possible readiness, not exchange listing dates. No cross-venue imputation.","GPT04 common BULL is six crypto sleeves with V52 active stock basis excluded. No complete seven-runner result certified."]}
 out=Path(Q+"handoff/peer-common-evidence-20261130.json")
 out.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
 print("PASS",len(keys),"peer candidates; 24 candidate/audit files; six common regimes; historical ready upper bound",upper,"native source pins",len(pins))
 for x in cases:print(x["regime"],x["candidateCounts"])
if __name__=="__main__":main()
