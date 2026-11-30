"""Attribute all 18 remaining Q102 differences from pinned original and native clocks."""
import pathlib,json,gzip,subprocess,hashlib,datetime,collections
D=pathlib.Path("docs/research/stable4-dd30-integration")
REF="d7c2170807c292f9fd0dd0aa6490f50990971b4d"
P="docs/research/stable4-dd30-gpt01/q102-aster-first-selector/"
def sha(b):return hashlib.sha256(b).hexdigest()
def git(p):return subprocess.check_output(["git","show",REF+":"+P+p])
def main():
    src=(D/"q102-r21-original-lineage/comparison.json").read_bytes()
    q=json.loads(src)["runners"]["Q102"];rows=[x for x in q["oldOnlyRows"] if "ONLINE_KNN" not in x["route"]]
    assert len(rows)==18
    progress=git("T05-mixed-selector-progress.json");p=json.loads(progress);pins={x["name"]:x["sha256"] for x in p["checkpoints"]}
    months={};records=[]
    for x in rows:
        t=x["entryTs"];name=datetime.datetime.fromtimestamp(t/1000,datetime.timezone.utc).strftime("%Y-%m")+".json.gz"
        if name not in months:
            b=git("monthly/"+name);assert sha(b)==pins[name];z=json.loads(gzip.decompress(b));assert z["pin"]==p["pin"];months[name]={v["decisionTs"]:v for v in z["records"]}
        r=months[name][t];s=r["signal"];id=f"S34:{x['route']}:{t}:{1 if x['side']=='LONG' else -1}"
        assert id in r["s34CandidateIds"],(x,r)
        if s["side"] and s["family"]=="HIGH_VOL":reason="HIGH_VOL_PRIORITY"
        elif s["side"]:reason="S34_OTHER_ROUTE_PRIORITY"
        else:
            assert s["reason"] in ("QUALITY102_CAUSAL_V4_REV_LONG_RET14_BELOW_24PCT_NO_BACKFILL","Q102_BRK_FET_SHORT_EXHAUSTION")
            reason="SELECTED_ROUTE_REJECT_NO_BACKFILL"
        records.append(dict(original=x,matchedRawCandidate=id,classification=reason,nativeClock=r,checkpoint=name,checkpointSha256=pins[name]))
    counts=dict(collections.Counter(r["classification"] for r in records))
    assert sum(counts.values())==18
    result=dict(schema="dd30-q102-residual-route-attribution/v1",orderAuthority=False,sourceComparisonSha256=sha(src),selectorCommit=REF,selectorProgressSha256=sha(progress),rawCandidatesMatched=18,counts=counts,records=records,limits=["Raw eligibility reproduced at all 18 decision clocks. Selection behavior explained, not an owner decision to alter native priority. Archived portfolio tape and current native selector are distinct contracts. Do not append these rejected lower-priority rows or bypass no-backfill."])
    out=D/"q102-r21-original-lineage/residual18-attribution.json"
    out.write_bytes((json.dumps(result,indent=2,allow_nan=False)+"\n").encode())
    print("RESIDUAL18",counts,flush=True)
if __name__=="__main__":main()
