"""Prepare an offline-only V4 expiry repair patch and run native mocked tests.
The frozen source files are never edited. No adapters are called."""
import pathlib,subprocess,json,hashlib,difflib,os,re,sys
ROOT=pathlib.Path(__file__).resolve().parents[2]
BASE="41a7674285f6db85714d7030beac9c7c458655ff"
PEER="c5872860"
DOC=ROOT/"docs/research"
def git(*a):return subprocess.check_output(["git",*a],cwd=ROOT)
def sha(b):return hashlib.sha256(b).hexdigest()
def replace(s,a,b):
    assert s.count(a)==1,(a,s.count(a))
    return s.replace(a,b)
def main():
    life="lib/v12-v4-production-lifecycle.ts";eng="lib/v12-v4-runner-engine.ts"
    originals={p:git("show",BASE+":"+p).decode() for p in (life,eng)}
    a=originals[life];b=originals[eng]
    a=replace(a,"/** Normalization reuses the existing floor/min-notional contract. Only normalizeMarketQuantity is called. */",'''/** Reject invalid/reversed observation before classifying ordinary elapsed expiry. */
export function assertV4EntryObservation(state: State, eligibleTs: number, observedAtMs: number, minimumObservedAtMs=eligibleTs): void {
  if(!Number.isFinite(eligibleTs)||!Number.isFinite(observedAtMs)||!Number.isFinite(minimumObservedAtMs)||
    observedAtMs<eligibleTs||observedAtMs<minimumObservedAtMs||
    observedAtMs<(state.journal.at(-1)?.ts??0))throw Error("ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED");
  if(observedAtMs-eligibleTs>15*60_000)throw Error("ENTRY_LIVE_OBSERVATION_EXPIRED");
}
/** Normalization reuses the existing floor/min-notional contract. Only normalizeMarketQuantity is called. */''')
    a=replace(a,'''  if(!Number.isFinite(observedAtMs)||observedAtMs<input.ts||observedAtMs-input.ts>15*60_000||
    observedAtMs<(state.journal.at(-1)?.ts??0))throw Error("ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED");''','''  assertV4EntryObservation(state,input.ts,observedAtMs);''')
    b=replace(b,'import {applyProductionEvent,planProductionEntry,','import {applyProductionEvent,assertV4EntryObservation,planProductionEntry,')
    b=replace(b,'   let ordinaryPlan:Awaited<ReturnType<typeof planProductionEntry>>;','''   const validateElapsed=():V4TickResult|undefined=>{
    try{assertV4EntryObservation(d.store.read().state,candidate.eligibleEntryTs,this.now(),baseInput.observedAtMs);}
    catch(error){
     if(!(error instanceof Error)||error.message!=="ENTRY_LIVE_OBSERVATION_EXPIRED")throw error;
     return {status:"blocked",reason:"V4_ENTRY_ADMISSION_HOLD:ENTRY_LIVE_OBSERVATION_EXPIRED",
      eventTs:this.now(),candidateCount:decision.candidateCount,orderEnabled:false};
    }
   };
   let ordinaryPlan:Awaited<ReturnType<typeof planProductionEntry>>;''')
    b=replace(b,'   let plan=ordinaryPlan;','''   const afterNormalization=validateElapsed();
   if(afterNormalization)return afterNormalization;
   let plan=ordinaryPlan;''')
    b=replace(b,'   const command:V4DurableOrderCommand={legId:plan.leg.id,action:"ENTRY",sequence:0,','''   const beforeAuthority=validateElapsed();
   if(beforeAuthority)return beforeAuthority;
   const command:V4DurableOrderCommand={legId:plan.leg.id,action:"ENTRY",sequence:0,''')
    b=replace(b,'   await d.assertAuthority(command);\n   if(!hasFreshV4SharedAccountLedger','''   await d.assertAuthority(command);
   const afterAuthority=validateElapsed();
   if(afterAuthority)return afterAuthority;
   if(!hasFreshV4SharedAccountLedger''')
    edited={life:a,eng:b}
    patch="".join("".join(difflib.unified_diff(originals[p].splitlines(True),edited[p].splitlines(True),fromfile="a/"+p,tofile="b/"+p)) for p in (life,eng))
    peer=git("show",PEER+":tests/gpt01-v4-native-timing.test.ts").decode()
    peer=replace(peer,'await assert.rejects(plan(s,c,t+900001,"late"),/ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED/);','await assert.rejects(plan(s,c,t+900001,"late"),/ENTRY_LIVE_OBSERVATION_EXPIRED/);')
    peer=replace(peer,'function fixture(state:State,now:number,advanceOnRead=0){','function fixture(state:State,now:number,advanceOnRead=0,advanceOnNormalize=0,advanceOnAuthority:number|null=null){')
    peer=replace(peer,'  quantityNormalizer:normalizer,\n  assertAuthority:async()=>{authority++;throw Error("FIXTURE_AUTHORITY_DENIED_NO_SEND");}','''  quantityNormalizer:{normalizeMarketQuantity:async(...args:any[])=>{clock+=advanceOnNormalize;return normalizer.normalizeMarketQuantity(...args);}},
  assertAuthority:async()=>{authority++;if(advanceOnAuthority===null)throw Error("FIXTURE_AUTHORITY_DENIED_NO_SEND");clock+=advanceOnAuthority;}''')
    peer=replace(peer,'''test("V4 delayed quote crossing deadline fails before authority; classify planner error mismatch",async()=>{
 const f=fixture(createProductionState(init),t+899999,2);
 await assert.rejects(f.run([make("ETHUSDT",1)]),/ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED/);
 assert.equal(f.authority(),0);assert.deepEqual(f.calls,["ETHUSDT"]);
});''','''test("V4 delayed quote crossing deadline is an ordinary hold before authority",async()=>{
 const f=fixture(createProductionState(init),t+899999,2);
 const out=await f.run([make("ETHUSDT",1)]);
 assert.equal(out.reason,"V4_ENTRY_ADMISSION_HOLD:ENTRY_LIVE_OBSERVATION_EXPIRED");assert.equal(out.orderEnabled,false);
 assert.equal(f.authority(),0);assert.deepEqual(f.calls,["ETHUSDT"]);
});
test("V4 expiry during quantity normalization is blocked before authority",async()=>{
 const f=fixture(createProductionState(init),t+899999,0,2);
 const out=await f.run([make("ETHUSDT",1)]);
 assert.equal(out.reason,"V4_ENTRY_ADMISSION_HOLD:ENTRY_LIVE_OBSERVATION_EXPIRED");assert.equal(out.orderEnabled,false);assert.equal(f.authority(),0);
});
test("V4 expiry during mocked authority proof never reaches reservation or dispatcher",async()=>{
 const f=fixture(createProductionState(init),t+899999,0,0,2);
 const out=await f.run([make("ETHUSDT",1)]);
 assert.equal(out.reason,"V4_ENTRY_ADMISSION_HOLD:ENTRY_LIVE_OBSERVATION_EXPIRED");assert.equal(out.orderEnabled,false);assert.equal(f.authority(),1);
});
test("V4 clock reversal during normalization is never classified as elapsed expiry",async()=>{
 const f=fixture(createProductionState(init),t+60000,0,-1);
 await assert.rejects(f.run([make("ETHUSDT",1)]),/ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED/);assert.equal(f.authority(),0);
});
test("V4 clock reversal after mocked authority proof fails closed",async()=>{
 const f=fixture(createProductionState(init),t+60000,0,0,-1);
 await assert.rejects(f.run([make("ETHUSDT",1)]),/ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED/);assert.equal(f.authority(),1);
});
test("V4 reversed journal wins over elapsed expiry",async()=>{
 const p=await plan(createProductionState(init),make("ETHUSDT",1,t+HOUR),t+HOUR,"first");
 const s=applyProductionEvent(createProductionState(init),p);
 await assert.rejects(plan(s,make("SOLUSDT",1),t+900001,"reversed"),/ENTRY_LIVE_OBSERVATION_STALE_OR_REVERSED/);
});''')
    # Keep executable fixture outside original production file names.
    suffix="-gpt04-expiry-fixture"
    lp=ROOT/life.replace(".ts",suffix+".ts");ep=ROOT/eng.replace(".ts",suffix+".ts")
    tp=ROOT/"tests/gpt04-v4-expiry-fixture-temporary.test.ts"
    files={lp:a,ep:b.replace('"./v12-v4-production-lifecycle"','"./v12-v4-production-lifecycle'+suffix+'"'),tp:peer.replace('"../lib/v12-v4-production-lifecycle"','"../lib/v12-v4-production-lifecycle'+suffix+'"').replace('"../lib/v12-v4-runner-engine"','"../lib/v12-v4-runner-engine'+suffix+'"')}
    assert all(not p.exists() for p in files)
    # All transitive dependencies are the pinned committed source except known EOL checkout.
    created=[]
    try:
        for p,s in files.items():p.write_bytes(s.encode());created.append(p)
        proc=subprocess.run(["node","--import","tsx","--test","--test-reporter=tap",str(tp)],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        output=proc.stdout.decode("utf8",errors="replace");print(output,flush=True)
        assert proc.returncode==0
        assert "# pass 10" in output and "# fail 0" in output
    finally:
        for p in created:p.unlink()
    # Validate patch against original, preserve production files.
    out=DOC/"STABLE4_T16_V4_EXPIRY_REPAIR_CANDIDATE_20261130.patch";out.write_bytes(patch.encode())
    subprocess.check_call(["git","apply","--cached","--check",str(out)],cwd=ROOT)
    fixture=DOC/"STABLE4_T16_V4_EXPIRY_REPAIR_FIXTURE_20261130.ts.txt";fixture.write_bytes(peer.encode())
    for p,s in originals.items():assert git("show","HEAD:"+p).decode()==s
    report={"schema":"stable4-t16-v4-expiry-repair-candidate/v1","base":BASE,"peer":git("rev-parse",PEER).decode().strip(),"orderAuthority":False,"productionChanged":False,"patchSha256":sha(out.read_bytes()),"fixtureSha256":sha(fixture.read_bytes()),"sourcePins":{p:sha(s.encode()) for p,s in originals.items()},"candidatePins":{p:sha(s.encode()) for p,s in edited.items()},"testsPassed":10,"testsFailed":0,"guardMs":900000,"limitations":["Patch candidate only; not merged, deployed, or live certified. Fixture has no venue adapter or dispatch capability. Production guards and R21 certificate gate preserved.","Tested elapsed expiry at quote, normalization and after mocked authority; reversed/nonfinite/journal-invalid times stay fail closed. No assertion of actual polling or signed fills."]}
    (DOC/"STABLE4_T16_V4_EXPIRY_REPAIR_CANDIDATE_20261130.json").write_bytes((json.dumps(report,indent=2,sort_keys=True)+"\n").encode())
    print("V4_EXPIRY_PATCH_CANDIDATE_PASS",flush=True)
if __name__=="__main__":main()
