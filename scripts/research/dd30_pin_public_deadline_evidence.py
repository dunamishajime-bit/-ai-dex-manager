"""Freeze public Q102 evidence and first-trade sensitivity checkpoint."""
import pathlib,json,gzip,hashlib,shutil
D=pathlib.Path("docs/research/stable4-dd30-integration")
H=pathlib.Path.home()
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    pub=H/"disdex-dd30-q102-public-deadlines-20261130"
    model=H/"disdex-dd30-first-trade-joint-20261130"
    receipt=json.loads((pub/"receipt.json").read_bytes())
    report=json.loads((model/"summary.json").read_bytes())
    assert receipt["counts"]=={"PUBLIC_TRADE_REFERENCE_VERIFIED":34}
    assert len(report["results"])==8 and report["priceChanges"]==11 and not report["orderAuthority"]
    assert report["evidenceSha256"]==sha((pub/"receipt.json").read_bytes())
    assert report["candidateTapeSha256"]==sha((model/"first-trade-tape.json.gz").read_bytes())
    target=D/"q102-public-deadline-evidence";target.mkdir(exist_ok=False)
    for row in receipt["rows"]:
        name=f'{row["symbol"]}-{row["deadline"]}'
        for suffix,key in (("1m","minuteSha256"),("aggTrades","aggSha256")):
            f=pub/(name+"-"+suffix+".json.gz")
            assert sha(gzip.decompress(f.read_bytes()))==row[key]
            shutil.copyfile(f,target/f.name)
    shutil.copyfile(pub/"receipt.json",target/"receipt.json")
    m=target/"joint";m.mkdir()
    for name in ("summary.json","first-trade-tape.json.gz","updated-receipt.json"):
        shutil.copyfile(model/name,m/name)
    pins={}
    for p in model.iterdir():
        if not p.is_dir():continue
        files={f.name:sha(f.read_bytes()) for f in p.glob("*.jsonl.gz")}
        assert set(files)=={"decisions.jsonl.gz","mtm.jsonl.gz","trades.jsonl.gz","v52daily.jsonl.gz"}
        pins[p.name]=files
    assert len(pins)==8
    (m/"ledger-pins.json").write_bytes((json.dumps(pins,indent=2)+"\n").encode())
    print("Q102_PUBLIC_EVIDENCE_PINNED",len(receipt["rows"]),len(pins),flush=True)
if __name__=="__main__":main()
