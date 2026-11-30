"""Read-only source-contract comparison for the approved historical R21/R26 archive."""
import pathlib,json,hashlib,gzip,csv,collections,subprocess,math
D=pathlib.Path("docs/research/stable4-dd30-integration")
A=pathlib.Path(r"C:\tmp\disdex-d126-crossrunner-research-20261126")
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    archive=A/"replay_v4_y06_stop8_gap2pct_base_v2.py"
    wrapper=A/"y06_r26_single_arm_reexec_20261127.py"
    a=archive.read_bytes();w=wrapper.read_bytes()
    assert sha(a)=="d39f1bdaeda85f453a1bf6987ffdc97e00af8ee2015282341997215eb13a0c43"
    assert sha(w)=="ddafe69b010b68864edf0f644f92d94f115dc32cd96db864664fd9d23bd7d191"
    text=a.decode("utf8")
    for x in ('P={"V52":0,"PENGU":1,"V4":2,"Q102":3,"FET":4,"HYPE":5,"IDLE":6,"RESIDUAL":7}',
      'def preempt_hype_for_v4(t,reason):','def shared_crypto_risk_snapshot(t):',
      'ref=cash-settled','loss=max(0.0,-(settled+unreal)/ref)',
      'if q["s"] in ("PENGU","Q102")','_capital=max(_mincap,eq_v52*min(1.0,STOCK_CAP/TOTAL_CAP))'):
        assert x in text,x
    ref=json.loads((A/"Y06_R26_SINGLE_ARM_REEXEC_RESULTS_20261127.json").read_bytes())
    current=json.loads((D/"p91-source-gross/annual/summary.json").read_bytes())
    tape=json.loads(gzip.decompress((D/"p91-source-gross/annual/candidate-tape.json.gz").read_bytes()))
    idle=collections.Counter(c["entryFilter"] or "RETAINED" for c in tape["candidates"] if c["runner"]=="IDLE")
    assert idle=={"R26_FILTERED":652,"RETAINED":174,"R26_HISTORY_UNVERIFIED":23}
    files=["lib/pengu-adopted-p91.ts","lib/hype-stable4-time-only-contract.ts","lib/hype-h48-native-stop8-coordinator.ts","lib/hype-h48-allrunner-risk-precheck.ts","lib/disdex-quality102-causal-v1-runner.ts","lib/pengu-dual-ls-v2-portfolio-runner.ts","scripts/disdex_v52_aster_only_legacy_engine.py","scripts/disdex_v52_daily_loss.py","scripts/research/stable4_t15_seven_basis_stress.py","scripts/research/stable4_t15_shared_partial_wallet.py"]
    pins={f:sha(subprocess.check_output(["git","show","HEAD:"+f])) for f in files}
    by={}
    for bps in (10,30):
        old=ref["results"]["R21_ONE"][str(bps)]
        new=next(z for z in current["results"] if z["variant"]=="PROXY" and z["mode"]=="CURRENT_EQUITY" and z["bps"]==bps)
        by[str(bps)]={"archived":{"equity":old["final_compounded_jpy"],"maxDdPct":old["max_hourly_dd_pct"],"closed":old["modeled_fills"],"winsPct":old["win_rate_pct"],"admittedByRunner":old["admitted_by_runner"],"blockedByReason":old["blocked_by_reason"]},"latest":{"equity":new["finalEquity"],"maxDdPct":-100*new["maxDd"],"closed":new["closed"],"wins":new["wins"],"counts":new["counts"]}}
    report={"schema":"dd30-adopted-archive-contract-difference/v1","orderAuthority":False,"archiveEngineSha256":sha(a),"archiveWrapperSha256":sha(w),"sourcePins":pins,"idleStatus":dict(idle),"annualComparison":by,"contractDifferences":[
    {"id":"P91_GROSS","archive":"source 0.5/0.75 short; current selected four at 0.75","reference":"intentional separate strict 1x arm; source-gross arm restored","status":"SOURCE_GROSS_REFERENCE_REPLAYED"},
    {"id":"IDLE_R26","archive":"197/849 retained","reference":"652 rejected; 174 evaluable; 23 missing historical evidence","status":"FILTER_MATCH_HISTORY_GAP_REMAINS"},
    {"id":"HYPE_PRIORITY","archive":"HYPE blocked by formal open; V4 preempts HYPE if local/cap checks pass","reference":"HYPE entry block modeled; no preemption","native":"H48 time-only exit metadata + resident STOP8; no matching preemption authority in coordinator","status":"REQUIRES_EXACT_APPROVED_PRIORITY_EXIT_CONTRACT"},
    {"id":"SHARED_DAILY","archive":"7.5% on crypto UTC realized/fees/funding and unrealized; ref=cash-settled; flatten PENGU/Q102","reference":"account equity daily 7.5% hold only; no flatten","native":"PENGU and Q102 explicitly flatten on verified daily loss trip","status":"MODELED_DAILY_RISK_PARITY_MISSING"},
    {"id":"V52_DAILY","archive":"3.5% only V52; capital proxy max(minimum, equity*min(1,4/4.25)); flatten pending persists","reference":"first tradable UTC account equity denominator","native":"configured capital or max(minimum_entry_usd, excess_margin_usd()); exact configured/live value not verified","status":"CAPITAL_SOURCE_UNVERIFIED"},
    {"id":"V4_RANK","archive":"sort same clock by runner and V4 rank; R21 one slot; preemption checks","reference":"same runner priority; higher-ranked rejection blocks later V4 batch; no preemption","status":"RANK_HOLD_NATIVE_PARITY_REQUIRES_REVIEW"},
    {"id":"MARKS_AND_DATA","archive":"historical H1 marks, M5 exit proxies, source-filled archive","reference":"M5 marks, public funding, Yahoo V52 reference and no historical L2","status":"NO_FULL_NATIVE_PARITY"}],
    "limits":["Historical engine is archived research, not authorization to change H48 exits or risk policy. Preserve both archived and current arms; no attribution of full equity gap to one factor.","No source logic, approval, service or order changes. No official account MTM."]}
    (D/"adopted-archive-contract-differences-20261130.json").write_bytes((json.dumps(report,indent=2,allow_nan=False)+"\n").encode())
    print("ARCHIVE_VS_CURRENT",[(k,v["archived"]["equity"],v["latest"]["equity"]) for k,v in by.items()],flush=True)
if __name__=="__main__":main()
