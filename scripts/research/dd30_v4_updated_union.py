"""Build nonduplicated V4 supplemental candidates from pinned research evidence."""
import pathlib,json,gzip,hashlib,subprocess,collections,sys
P="docs/research/stable4-dd30-gpt01/"
REF="2e15f95b0951748f0b1ae48c95c8be1303233014"
def sha(b):return hashlib.sha256(b).hexdigest()
def blob(p):return subprocess.check_output(["git","show",REF+":"+P+p])
def main(out):
    root=pathlib.Path("docs/research/stable4-dd30-integration")
    raw=blob("v4-entry/T03-unique-candidates.json.gz")
    gap=blob("v4-single-btc-gap/T03-gap-recovery.json.gz")
    fix=(root/"v4-recovered-selected.json").read_bytes()
    old={r["key"]:r for r in json.loads(gzip.decompress(raw))["candidates"]}
    assert len(old)==1464
    new=dict(old);changes={};counts={}
    for label,rows in [("BTC_GAP",json.loads(gzip.decompress(gap))["records"]),("NATIVE_REPAIR",json.loads(fix)["rows"])]:
        prior=set(new);prior_late={k for k,v in new.items() if not v["firstObservedAtEligibleClock"]}
        for r in rows:
            assert not r["errors"]
            t=r.get("t",r.get("clock"))
            for c in r.get("selectedCandidates",r.get("candidates",[])):
                assert not c["orderEnabled"] and c["eligibleEntryTs"]<=t
                k="|".join(map(str,[c["symbol"],c["route"],c["effectiveSide"],c["eligibleEntryTs"]]))
                a=r["entryAtrByCandidate"][k];assert a>0
                if k in new and new[k]["firstObservedTs"]<=t:continue
                new[k]=dict(key=k,firstObservedTs=t,entryEligibleTs=c["eligibleEntryTs"],firstObservedAtEligibleClock=t==c["eligibleEntryTs"],candidate=c,entryAtr=a,status="OBSERVED")
                changes[k]=label
        counts[label]=dict(new=len(set(new)-prior),lateRecovered=sum(new[k]["firstObservedAtEligibleClock"] for k in prior_late))
    assert counts["BTC_GAP"]==dict(new=17,lateRecovered=1)
    delta=[new[k] for k in sorted(changes)]
    report=dict(schema="dd30-v4-updated-union/v1",sourceRef=REF,oldSha256=sha(raw),gapSha256=sha(gap),repairSha256=sha(fix),priorCount=len(old),unionCount=len(new),deltaCount=len(delta),counts=counts,changes=changes,orderAuthority=False,venueFillCertified=False)
    out.mkdir(exist_ok=False)
    (out/"union.json.gz").write_bytes(gzip.compress(json.dumps(dict(candidates=list(new.values())),separators=(",",":")).encode(),mtime=0))
    (out/"delta.json.gz").write_bytes(gzip.compress(json.dumps(dict(candidates=delta),separators=(",",":")).encode(),mtime=0))
    (out/"receipt.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
