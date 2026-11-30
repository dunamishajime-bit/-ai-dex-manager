import pathlib, json, gzip, hashlib, shutil, collections
home=pathlib.Path.home()
src=home/"disdex-dd30-updated-annual-20261130"
v=home/"disdex-dd30-v4-updated-union-20261130"
dest=pathlib.Path("docs/research/stable4-dd30-integration/updated-annual")
dest.mkdir(exist_ok=False)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
for p,name in [(src/"summary.json","summary.json"),(v/"receipt.json","v4-union.json"),(v/"union.json.gz","v4-union.json.gz"),(v/"delta.json.gz","v4-delta.json.gz"),(v/"exits/summary.json","v4-exits.json"),(v/"exits/T03-independent-model-exits.json.gz","v4-exit-models.json.gz")]:
    shutil.copyfile(p,dest/name)
s=json.loads((src/"summary.json").read_bytes())
assert len(s["results"])==16 and not s["orderAuthority"]
assert len([r for r in s["results"] if r["exitPolicy"]=="STRICT" and r["finalEquity"] is None])==8
assert len([r for r in s["results"] if r["exitPolicy"]=="OVERDUE_SENSITIVITY" and r["finalEquity"] is not None])==8
ledger={}
for label in ("STRICT","OVERDUE_SENSITIVITY"):
    p=src/label
    rec=json.loads((p/"updated-receipt.json").read_bytes())
    assert sha(p/"updated-candidate-tape.json.gz")==rec["updatedTapeSha256"]
    shutil.copyfile(p/"updated-receipt.json",dest/(label+"-receipt.json"))
    shutil.copyfile(p/"updated-candidate-tape.json.gz",dest/(label+"-tape.json.gz"))
    for arm in p.iterdir():
        if not arm.is_dir():continue
        files={f.name:sha(f) for f in arm.glob("*.jsonl.gz")}
        assert set(files)=={"decisions.jsonl.gz","mtm.jsonl.gz","trades.jsonl.gz","v52daily.jsonl.gz"}
        ledger[label+"/"+arm.name]=files
assert len(ledger)==16
(dest/"ledger-pins.json").write_text(json.dumps(dict(schema="dd30-annual-ledger-pins/v1",results=ledger,orderAuthority=False),indent=2)+"\n")
print("ANNUAL_EVIDENCE_PINNED",len(ledger))
