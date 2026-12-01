"""Audit and pin six synthetic QAON7 observation and shared wallet cases."""
import pathlib,sys,json,hashlib,shutil
from dd30_pin_daily_risk_replay import validate
from dd30_crossing_attribution import audit_arm
D=pathlib.Path("docs/research/stable4-dd30-integration/qaon7-native-observation/synthetic")
def sha(b):return hashlib.sha256(b).hexdigest()
def main(root,obs):
    b=(root/"summary.json").read_bytes();s=json.loads(b)
    assert len(s["results"])==24 and not s["orderAuthority"]
    records={}
    for z in s["results"]:
        reg=z["regime"];k=f"{reg}-{z['bps']}-{z['mode']}";p=root/reg/k
        a=validate(p,z,True);c=audit_arm(p,z["ledgerSha256"],z)
        assert all(not v["postCrossAdmissions"] for v in c["runners"].values());assert z["entryGrossBreaches"]==0
        a["ddCrossingAudit"]=c;records[k]=a;print("PASS",k,c["mtmRows"],flush=True)
    D.mkdir(exist_ok=False)
    for reg,meta in s["regimes"].items():
        d=D/reg;d.mkdir()
        tape=root/reg/"candidate-tape.json.gz";o=obs/reg/"observations.json"
        assert sha(tape.read_bytes())==meta["candidateTapeSha256"]
        assert sha(o.read_bytes())==meta["observationsSha256"]
        shutil.copyfile(tape,d/tape.name);shutil.copyfile(o,d/o.name)
    (D/"summary.json").write_bytes(b)
    (D/"audit.json").write_bytes((json.dumps(records,indent=2,allow_nan=False)+"\n").encode())
    print("AUDIT_PASS",len(records),sum(v["ddCrossingAudit"]["mtmRows"] for v in records.values()),flush=True)
if __name__=="__main__":main(*map(pathlib.Path,sys.argv[1:]))
