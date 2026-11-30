"""Pin historical H48 priority-exit evidence and compare current protected contract."""
import pathlib,hashlib,csv,json,subprocess,datetime
import stable4_idle_r26_only_all_runner_ab_replay as original
D=pathlib.Path("docs/research/stable4-dd30-integration")
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    original.load_sha_pins()
    p=original.ARTIFACT/"R26_197"
    results=[];pins={}
    for bps in (10,30):
        def read(name):
            f=p/f"R21_ONE_{bps}BPS_{name}.csv";pins[f.name]=sha(f.read_bytes())
            with f.open(encoding="utf-8-sig",newline="") as stream:return list(csv.DictReader(stream))
        fills=read("FILLS");decs=read("DECISIONS");preempt=read("RESIDUAL_PREEMPTIONS")
        hype=[r for r in fills if r["strategy"]=="HYPE"];assert len(hype)==4
        for h in hype:
            assert h["exit_model_reason"]=="FORMAL_PRIORITY" and float(h["gross_x"])==1.5
            v=[r for r in fills if r["strategy"]=="V4" and r["entry_utc"]==h["exit_utc"]];assert len(v)==1
            d=[r for r in decs if r["strategy"]=="V4" and r["signal_id"]==v[0]["source_signal_id"] and r["utc"]==h["exit_utc"]];assert len(d)==1 and d[0]["decision"]=="MODEL_ENTER"
            e=[r for r in preempt if r["trade_id"]==h["trade_id"]];assert len(e)==1 and e[0]["reason"]=="FORMAL_PRIORITY"
            assert e[0]["utc"]==h["exit_utc"]
            duration=(datetime.datetime.fromisoformat(h["exit_utc"].replace("Z","+00:00"))-datetime.datetime.fromisoformat(h["entry_utc"].replace("Z","+00:00"))).total_seconds()/3600
            assert 0<duration<48
            results.append(dict(bps=bps,entryUtc=h["entry_utc"],exitUtc=h["exit_utc"],holdHours=duration,route=h["route"],gross=float(h["gross_x"]),priceProxy=float(h["model_exit_price"]),netPnlJpy=float(h["net_pnl_jpy"]),v4Route=v[0]["route"],v4Symbol=v[0]["symbol"],v4SignalId=v[0]["source_signal_id"],signedExecutionVerified=False))
    sourcepaths=["lib/hype-h48-stop8-policy-intent.ts","lib/hype-h48-native-stop8-coordinator.ts","lib/hype-zec-priority-capacity.ts","lib/hype-stable4-time-only-contract.ts"]
    sources={p:subprocess.check_output(["git","show","HEAD:"+p]) for p in sourcepaths}
    assert b"p.takeProfitPrice>0" in sources[sourcepaths[2]] and b"TAKE_PROFIT_MARKET" in sources[sourcepaths[2]]
    assert b"H48_R4_RESIDENT_STOP8" in sources[sourcepaths[0]]
    assert b"input.now<c.logicalExitTs" in sources[sourcepaths[0]]
    z=dict(schema="dd30-h48-priority-contract-conflict/v1",orderAuthority=False,sourceSha=subprocess.check_output(["git","rev-parse","HEAD"]).decode().strip(),archiveSourcePins={k:v[1] for k,v in original.FILES.items()},archiveLedgerPins=pins,currentSourcePins={p:sha(b) for p,b in sources.items()},matchedPriorityExits=len(results),rows=results,status="OWNER_CONTRACT_CONFLICT_NO_PRIORITY_EXIT_AUTHORITY",limits=["All historical exits are modeled proxies, not venue fills. Original research exits full HYPE at eligible V4 entry, even if no capacity reduction is needed. Current legacy capacity reduction requires a STOP and TP owner state and repairs both orders. H48 resident STOP8 contract has no resident TP; current time exit requires exact H48 position proof and deadline. Do not reuse a legacy state or manufacture TP to authorize priority exits. Preserve STOP8 and existing formal gate. A separately authorized H48 priority contract would require signed ownership, reconciliation, single writer, protected retirement and new formal approval."])
    (D/"h48-priority-original-contract-conflict-20261201.json").write_bytes((json.dumps(z,indent=2,allow_nan=False)+"\n").encode())
    print("MATCHED",len(results),"durations",[r["holdHours"] for r in results],flush=True)
if __name__=="__main__":main()
