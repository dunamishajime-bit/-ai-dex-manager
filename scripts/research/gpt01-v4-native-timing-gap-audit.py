"""Native tick-window evidence audit. No quote interpolation or actual fills."""
import collections,gzip,hashlib,json,subprocess
from pathlib import Path
P=Path("docs/research/stable4-dd30-gpt01")
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
EVIDENCE="b04b16efbab5397ee602b2ab15c8ac0b0ce26c00"
def sha(b):return hashlib.sha256(b).hexdigest()
def git(rev,p):return subprocess.check_output(["git","show",rev+":"+p])
def read(p):
 b=git(EVIDENCE,str(p).replace("\\","/"));return json.loads(gzip.decompress(b) if p.suffix==".gz" else b),sha(b)
def main():
 sources={p:git(BASE,p) for p in ["lib/v12-v4-runner-engine.ts","lib/v12-v4-production-lifecycle.ts","scripts/v12-v4-production-runner.ts"]}
 engine=sources["lib/v12-v4-runner-engine.ts"].decode()
 lifecycle=sources["lib/v12-v4-production-lifecycle.ts"].decode()
 runner=sources["scripts/v12-v4-production-runner.ts"].decode()
 assert 'now-candidate.eligibleEntryTs>15*60000' in engine
 assert 'observedAtMs-input.ts>15*60_000' in lifecycle
 assert 'V12_V4_TICK_INTERVAL_MS||60000' in runner
 assert 'Math.max(15000,Number(process.env.V12_V4_TICK_INTERVAL_MS||60000))' in runner
 assert 'if(d.store.read().state.legs[legId])continue' in engine
 assert 'a.eligibleEntryTs-b.eligibleEntryTs||a.symbol.localeCompare(b.symbol)' in engine
 assert 'ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED' in lifecycle
 block=engine[engine.index('catch(error){',engine.index('try{ordinaryPlan=await planProductionEntry')):engine.index('let plan=ordinaryPlan')]
 assert 'ENTRY_LIVE_OBSERVATION_EXPIRED' in block and 'ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED' not in block
 assert 'R21_EXACT_NEW_ROUTE_CERT_REQUIRED' in engine
 assert 'return {status:"submitted"' in engine
 dirs=[("HISTORICAL",P/"v4-r21-m5-parity")]+[(x.name,x) for x in sorted((P/"v4-synthetic-strict-rank").iterdir()) if x.is_dir()]
 assert len(dirs)==7
 result=[]
 for name,folder in dirs:
  for bps in (10,30):
   for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):
    doc,digest=read(folder/f"T03-{bps}-{mode}.json.gz")
    entries=collections.Counter(x["ts"] for x in doc["admission"] if x["reason"]=="MODEL_ENTER")
    total=sum(entries.values())
    assert total==doc["summary"]["entered"]
    extra=sum(n-1 for n in entries.values() if n>1)
    assert extra==total-len(entries)
    result.append({"scenario":name,"bps":bps,"mode":mode,"ledgerSha256":digest,"modeledEntries":total,"distinctEntryClocks":len(entries),"multiEntryClocks":sum(n>1 for n in entries.values()),"entriesRequiringLaterTickAtMinimum":extra,"maxEntriesAtOneClock":max(entries.values(),default=0),"maxOptimisticLaterTickOffsetMs":(max(entries.values(),default=1)-1)*60000,"clockCounts":dict(collections.Counter(entries.values())),"actualPollingCertified":False})
 assert len(result)==28
 report={"schema":"gpt01-v4-native-timing-gap-audit/v1","baseSourceCommit":BASE,"evidenceCommit":EVIDENCE,"sourcePins":{p:sha(b) for p,b in sources.items()},"entryWindowMs":900000,"defaultWaitAfterTickMs":60000,"minimumConfiguredWaitMs":15000,"oneSubmissionPerTick":True,"actualPollingCertified":False,"knownIssue":{"plannerError":"ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED","engineHoldAllowlistContains":"ENTRY_LIVE_OBSERVATION_EXPIRED","classificationMismatch":True,"reproduction":"Clock crosses expiry during mocked price read; planner rejects, no authority call, exception propagates from candidate loop.","recommendedRepair":"Separate elapsed-expiry from reversed journal time; classify only elapsed expiry as bounded admission hold. Keep reversed clock/state integrity fail-closed. Validate before and after delayed quote acquisition. Never relax 900000 ms expiry.","productionSourceChanged":False},"cases":result,"totals":{"arms":len(result),"multiEntryClocks":sum(x["multiEntryClocks"] for x in result),"entriesRequiringLaterTickAtMinimum":sum(x["entriesRequiringLaterTickAtMinimum"] for x in result),"maxEntriesAtOneClock":max(x["maxEntriesAtOneClock"] for x in result)},"orderAuthority":False,"venueFillCertified":False,"fullNativeBt":False,"limitations":["Timing lower bound is hypothetical zero-duration ticks and default wait; actual start, completion, quote, lease, partial fill and account ledger timing unknown. No reprice or PnL change inferred.","Old research 15-minute polling terminology corrected: 15 minutes is candidate eligibility window. Wait is configurable and starts after tick work; lock contention changes it.","R21 certificate gate remains closed at frozen source; modeled candidate replay is not actual certified runner execution."]}
 (P/"handoff/v4-native-timing-gap-audit.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8",newline="\n")
 print("V4_TIMING_AUDIT",report["totals"])
if __name__=="__main__":main()
