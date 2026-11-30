"""Freeze P91 source-gross replay and documented source-contract differences."""
import json,gzip,pathlib,hashlib,shutil,csv,collections,math,subprocess
D=pathlib.Path("docs/research/stable4-dd30-integration")
H=pathlib.Path.home()
def sha(b):return hashlib.sha256(b).hexdigest()
def verify_model(root,report,expected):
    assert len(report["results"])==expected and not report["orderAuthority"]
    pins={}
    for z in report["results"]:
        key=(z["variant"] if expected==8 else z["regime"])+"-"+str(z["bps"])+"-"+z["mode"]
        p=root/key if expected==8 else root/z["regime"]/key
        files={f.name:sha(f.read_bytes()) for f in p.glob("*.jsonl.gz")}
        assert files==z["ledgerSha256"],(key,files,z["ledgerSha256"])
        assert z["entryGrossBreaches"]==0
        pins[key]=files
    return pins
def main():
    ar=H/"disdex-dd30-p91-source-gross-annual-20261130"
    sr=H/"disdex-dd30-p91-source-gross-synthetic-v2-20261130"
    a=json.loads((ar/"summary.json").read_bytes());s=json.loads((sr/"summary.json").read_bytes())
    assert len(a["changes"])==4 and sum(len(v["changes"]) for v in s["regimes"].values())==55
    ap=verify_model(ar,a,8);sp=verify_model(sr,s,24)
    target=D/"p91-source-gross";target.mkdir(exist_ok=False)
    for name,root,r,pins in (("annual",ar,a,ap),("synthetic",sr,s,sp)):
        t=target/name;t.mkdir()
        shutil.copyfile(root/"summary.json",t/"summary.json")
        (t/"ledger-pins.json").write_bytes((json.dumps(pins,indent=2)+"\n").encode())
        if name=="annual":
            f=root/"candidate-tape.json.gz";assert sha(f.read_bytes())==r["candidateTapeSha256"];shutil.copyfile(f,t/f.name)
        else:
            for reg,rec in r["regimes"].items():
                f=root/reg/"candidate-tape.json.gz";assert sha(f.read_bytes())==rec["candidateTapeSha256"]
                (t/reg).mkdir();shutil.copyfile(f,t/reg/f.name)
    print("P91_PINNED",len(ap),len(sp),flush=True)
if __name__=="__main__":main()
