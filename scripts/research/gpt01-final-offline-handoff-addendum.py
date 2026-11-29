"""Seal GPT01's completed offline work against T16 without promoting diagnostics."""
import collections,gzip,hashlib,json,math,subprocess
from pathlib import Path
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
CORE="c5872860b09b2546f476ef734cd35ed073d9dd89"
DATA="57c272868a37ed45fbdf2e8e001670e3a52aaa58"
FINAL="816c36e09a160b70815b2f570de4a63aae1f1123"
P="docs/research/stable4-dd30-gpt01/"
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(rev,p):return subprocess.check_output(["git","show",rev+":"+p])
def read(rev,p):
 b=blob(rev,p);return json.loads(gzip.decompress(b) if p.endswith(".gz") else b),sha(b)
def main():
 files={}
 def get(rev,p):
  x,h=read(rev,p);files[rev+":"+p]=h;return x
 manifest=get(CORE,P+"handoff/handoff-manifest.json")
 assert manifest["baseSourceCommit"]==BASE and not manifest["orderAuthority"]
 # Preserve the original immutable reference index; no candidate duplication.
 idx=get(CORE,P+"handoff/historical-candidate-reference-index.json.gz")
 rows=idx["rows"]
 assert len(rows)==1578
 counts=collections.Counter(x["runner"] for x in rows)
 assert counts=={"V4":1464,"PENGU":76,"Q102":38}
 r=get(CORE,P+"T02-summary.json")
 v=get(CORE,P+"v4-r21-m5-parity/T03-exit-summary.json")
 p=get(CORE,P+"p91-strict/T04-summary.json")
 q=get(CORE,P+"q102-all-ready-canonical/T05-ready-clock-canonical-selector.json")
 c=get(CORE,P+"q102/T05-cache-source-prefix-equivalence.json")
 t=get(CORE,P+"handoff/v4-native-timing-gap-audit.json")
 m=get(CORE,P+"handoff/peer-matrix-acceptance.json")
 s=get(CORE,P+"handoff/peer-common-acceptance.json")
 n=get(CORE,P+"q102/T05-real-96-clock-rolling-parity.json")
 assert r["candidates"]==390 and v["candidates"]==1464 and p["candidateCount"]==76 and q["candidates"]==38
 assert q["readyClocks"]==942 and q["blockedClocks"]==7818 and n["fullNativeSelectorClocks"]==96
 assert c["symbolClockWindowChecks"]==18840 and c["monthSymbolChecks"]==40
 assert len(q["rows"])==942 and sum(x["signal"]["side"]!=0 for x in q["rows"])==38
 assert t["knownIssue"]["classificationMismatch"] and not t["actualPollingCertified"]
 assert s["candidateTotals"]=={"PENGU":896,"Q102":5342}
 assert m["sevenRunnerSyntheticBasis"]["cases"]==24
 f=get(FINAL,"docs/research/STABLE4_T16_FINAL_RESEARCH_AUDIT_20261130.json")
 assert f["base"]==BASE and f["status"]=="RESEARCH_AUDIT_COMPLETE_CERTIFICATION_BLOCKED"
 assert f["baselineModifiedFiles"]==0 and not f["releaseRecommended"] and not f["officialMtmCertified"]
 # Verify every cross-branch input hash in the immutable T16 receipt.
 for path,h in f["inputPins"].items():
  who,pth=path.split("/",1)
  assert sha(blob(f["pinnedCommits"][who],pth))==h,path
 for path,h in f["officialReceipts"].items():
  assert sha(blob(BASE,path))==h,path
 annual=get(FINAL,"docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json")
 aa=get(FINAL,"docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_AUDIT_20261130.json")
 tape=blob(FINAL,"docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_TAPE_20261130.json.gz")
 assert aa["reportSha256"]==files[FINAL+":docs/research/STABLE4_T14_ANNUAL_PUBLIC_DIAGNOSTIC_20261130.json"]
 assert sha(tape)==aa["candidateTapeSha256"]==annual["candidateTapeSha256"]
 assert sum(annual["candidateStatus"].values())==2465
 assert sum(v for k,v in annual["candidateStatus"].items() if k.endswith("/MODEL_READY"))==1750
 assert aa["verifiedFundingEvents"]==7043
 tapeRows={x["id"]:x for x in json.loads(gzip.decompress(tape))["candidates"]}
 shared=Path.home()/"disdex-stable4-dd30-shared-data-20261129"/"gpt03"
 ars=[]
 for x in annual["results"]:
  a=aa["arms"][f'ANNUAL-{x["bps"]}-{x["mode"]}']
  assert a["closed"]==x["closed"] and a["terminalOpen"]==x["terminalOpen"]==1
  assert sum(y["closed"] for y in a["byRunner"].values())==x["closed"]
  assert sum(y["wins"] for y in a["byRunner"].values())==x["wins"]
  # Open legs have already paid entry fees and interior funding, which are
  # absent from the closed-trade byRunner totals. Independently bridge cash.
  assert len(x["terminalOpenIds"])==1
  leg=tapeRows[x["terminalOpenIds"][0]]
  assert leg["exitTs"] is None and not leg["partialExits"]
  name="public-v4/ASTER/"+leg["symbol"]+"/5m.jsonl.gz"
  raw=(shared/name).read_bytes();assert sha(raw)==annual["marketPins"][name]
  mark=next(float(y[4]) for y in map(json.loads,gzip.decompress(raw).splitlines()) if int(y[0])==1790812800000-300000)
  ep=leg["entryPrice"];sg=1 if leg["side"]=="LONG" else -1
  qty=a["terminalUnrealized"]/(sg*(mark-ep));assert qty>0
  entryFee=qty*ep*x["bps"]/20000
  funding=sum(z["cashflowPerUnit"]*qty for z in leg["fundingEvents"])
  delta=funding-entryFee
  assert math.isclose(10000+sum(y["pnl"] for y in a["byRunner"].values())+delta,x["terminalCash"],rel_tol=1e-10,abs_tol=1e-6)
  assert math.isclose(x["terminalCash"]+a["terminalUnrealized"],x["finalEquity"],rel_tol=1e-10,abs_tol=1e-6)
  assert a["afterObservedRunnerDD30"]==a["entryGrossBreaches"]==0
  ars.append({"bps":x["bps"],"mode":x["mode"],"finalEquity":x["finalEquity"],"maxDd":x["maxDd"],"closed":x["closed"],"wins":x["wins"],"terminalOpen":1,"terminalCash":x["terminalCash"],"terminalUnrealized":a["terminalUnrealized"],"openEntryFee":entryFee,"openFunding":funding,"openCashAdjustment":delta,"terminalMark":mark,"terminalMarkSha256":sha(raw)})
 l2=get(DATA,"docs/research/gpt03-data-infrastructure/v52-annual-l2-inventory/manifest.json")
 l2raw=blob(DATA,"docs/research/gpt03-data-infrastructure/v52-annual-l2-inventory/"+l2["index"]["path"])
 assert sha(l2raw)==l2["index"]["sha256"] and len(l2raw)==l2["index"]["bytes"]
 assert l2["files"]==87600 and l2["verifiedLocalFiles"]==22 and l2["notAcquiredFiles"]==87578 and not l2["fullAnnualL2Certified"]
 changes=subprocess.check_output(["git","diff","--name-status",BASE,CORE]).decode().splitlines()
 assert all(x.startswith("A\t") for x in changes),changes[:5]
 out={"schema":"gpt01-final-offline-handoff-addendum/v1","baseCommit":BASE,"gpt01EvidenceCommit":CORE,"gpt03L2InventoryCommit":DATA,"gpt04FinalAuditCommit":FINAL,"periodUtc":manifest["periodUtc"],"inputPins":files,"gpt01PriorCiRun":46315875934,"baselineModifiedFiles":0,"addedFiles":len(changes),"t16CrossBranchHashesVerified":len(f["inputPins"]),"t16OfficialReceiptHashesVerified":len(f["officialReceipts"]),"candidateCounts":dict(counts),"r21SubsetOfV4":390,"q102":{"historicalReady":942,"historicalBlocked":7818,"fullMemoizedSelectorClocks":942,"directNativeClocksCertified":96,"fullAnnualCertified":False,"candidateCount":38,"symbolClockChecks":18840},"v4":{"nativeTimingAndOwnershipFixtures":7,"auditedArms":28,"laterTickAdmissionsAtMinimum":985,"expiryClassificationMismatch":True,"actualTimingCertified":False},"commonSyntheticCandidates":s["candidateTotals"],"annualPartialDiagnostic":{"candidateRows":2465,"modelReady":1750,"fundingEvents":7043,"results":ars,"fullNativeBt":False},"v52Inventory":{"indexedFiles":87600,"localHashVerifiedFiles":22,"notAcquiredFiles":87578,"fullAnnualL2Certified":False},"blockers":f["blockers"],"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"releaseRecommended":False,"status":"CORE_RESEARCH_EVIDENCE_SEALED_CERTIFICATION_BLOCKED","limitations":["T16 older GPT01 evidence is retained; this addendum pins the newer 942-clock memoized result and timing audit without changing candidate count or any adopted source.","Direct untouched-native comparison for the additional 846 clocks is not certified in this snapshot. Pending calculation results cannot be treated as evidence.","V52 inventory counts are expected file keys, not proof of provider availability or initialized book coverage. Annual partial diagnostic excludes V52 and unavailable sources.","Independent summary and hash audit, not full raw replay, not official owner/MTM certification."]}
 Path(P+"handoff/final-offline-handoff-addendum.json").write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8",newline="\n")
 print("FINAL_CORE_HANDOFF",len(changes),len(f["inputPins"]),len(f["officialReceipts"]),len(ars))
if __name__=="__main__":main()
