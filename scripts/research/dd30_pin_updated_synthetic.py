"""Pin updated synthetic matrix receipts and detailed local ledger hashes."""
import pathlib,json,gzip,hashlib,shutil,collections,math
root=pathlib.Path.home()/"disdex-dd30-updated-synthetic-20261130"
dest=pathlib.Path("docs/research/stable4-dd30-integration/updated-synthetic")
dest.mkdir(exist_ok=False)
regs=("BULL","BEAR","BULL_PULLBACK","RANGE","REVERSAL","SQUEEZE")
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
matrix=[];ledger={};totals=collections.Counter()
for reg in regs:
    p=root/reg;d=dest/reg;d.mkdir()
    receipt=json.loads((p/"receipt.json").read_bytes())
    model=json.loads(gzip.decompress((p/"exits/T03-independent-model-exits.json.gz").read_bytes()))
    summary=json.loads((p/"joint/summary.json").read_bytes())
    upd=json.loads((p/"joint/updated-receipt.json").read_bytes())
    assert receipt["remainingErrors"]==0 and not receipt["orderAuthority"] and len(model["models"])==receipt["deltaCount"]==upd["deltaCount"]
    assert not summary["orderAuthority"] and not summary["fullNativeSevenRunnerBt"] and len(summary["results"])==4
    assert sha(p/"joint/updated-candidate-tape.json.gz")==upd["updatedTapeSha256"]
    assert sha(p/"exits/T03-independent-model-exits.json.gz")==upd["modelSha256"]
    assert all(not m["funding"] for m in model["models"])
    totals["repairedClocks"]+=receipt["clockCount"];totals["restoredCandidates"]+=receipt["deltaCount"]
    totals["modeledExits"]+=sum(m["entryPrice"] is not None and m["exitTs"] is not None for m in model["models"])
    for a in summary["results"]:
        assert a["finalEquity"] is not None and math.isfinite(a["maxDd"])
        matrix.append(dict(regime=reg,**{k:a[k] for k in ("bps","mode","finalEquity","maxDd","runnerMaxDd","closed","wins","terminalOpen","entryGrossMax","maxCryptoGross","maxStockGross","markGrossMax","stockDecisions")}))
    for name in ("receipt.json","delta.json.gz","exits/summary.json","exits/T03-independent-model-exits.json.gz","joint/summary.json","joint/updated-receipt.json","joint/updated-candidate-tape.json.gz"):
        out=d/name;out.parent.mkdir(exist_ok=True);shutil.copyfile(p/name,out)
    for arm in (p/"joint").iterdir():
        if arm.is_dir():
            files={f.name:sha(f) for f in arm.glob("*.jsonl.gz")}
            assert set(files)=={"decisions.jsonl.gz","mtm.jsonl.gz","trades.jsonl.gz","v52daily.jsonl.gz"}
            ledger[reg+"/"+arm.name]=files
assert len(matrix)==len(ledger)==24 and totals["repairedClocks"]==224 and totals["restoredCandidates"]==60
report=dict(schema="dd30-updated-synthetic-matrix/v1",orderAuthority=False,fullNativeSevenRunnerBt=False,allSevenModeled=True,totals=dict(totals),results=matrix,limits=["V52 synthetic basis, HYPE ceiling sizing assumption, immediate modeled fills; no actual venue authority or certified L2.","Original candidate tapes retained, only recovered V4 candidates appended. No strategy selection or tuning."])
(dest/"matrix.json").write_text(json.dumps(report,indent=2)+"\n")
(dest/"ledger-pins.json").write_text(json.dumps(ledger,indent=2)+"\n")
print("MATRIX",dict(totals),len(matrix))
for x in matrix:
    if x["bps"]==30 and x["mode"]=="CURRENT_EQUITY":print(x["regime"],round(x["finalEquity"],2),round(x["maxDd"]*100,4),x["closed"],x["wins"],x["runnerMaxDd"])
