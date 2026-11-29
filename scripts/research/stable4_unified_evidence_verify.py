"""Verify unified immutable tree and peer evidence, offline only."""
import pathlib,subprocess,json
ROOT=pathlib.Path(__file__).resolve().parents[2]
def git(*args):return subprocess.check_output(["git",*args],cwd=ROOT)
def tree(ref):
    result={}
    for x in git("ls-tree","-r","-z",ref).split(b"\0"):
        if x:
            head,p=x.split(b"\t",1);mode,kind,oid=head.decode().split()
            result[p.decode()]=(mode,kind,oid)
    return result
m=json.loads((ROOT/"docs/research/STABLE4_UNIFIED_RESEARCH_EVIDENCE_V2_20261130.json").read_bytes())
assert not any(m[k] for k in ("orderAuthority","productionChanged","fullNativeSevenRunnerBt","officialMtmCertified","sizingCertified"))
b=tree(m["base"]);h=tree("HEAD");expected=dict(b)
for k,ref in m["parents"].items():
    p=tree(ref);assert all(p.get(x)==v for x,v in b.items())
    additions={x:v for x,v in p.items() if x not in b};assert not set(additions)&set(expected)
    assert len(additions)==m["addedFiles"][k]
    assert additions=={x["path"]:(x["mode"],"blob",x["gitBlob"]) for x in m["peerFiles"][k]}
    expected.update(additions)
assert all(h.get(x)==v for x,v in expected.items())
assert set(h)-set(expected)==set(m["integrationOnlyPaths"])
assert len(m["yahooCases"])==8
for c in m["yahooCases"]:
    assert c["closed"]==(6 if "prior-volume" in c["variant"] else 71)
print("UNIFIED_EVIDENCE_PASS",len(b),sum(m["addedFiles"].values()),len(m["integrationOnlyPaths"]))
