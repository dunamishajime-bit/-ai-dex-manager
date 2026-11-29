"""Match provider S3 listing exports against frozen annual V52 source-key inventory.
Offline metadata only; no credentials, download, purchase or order capability.
A listed object is not a validated or initialized order book.
"""
import argparse,collections,gzip,hashlib,json,re
from pathlib import Path
SCOPE=("aster_futures/","hyperliquid_futures/")
def sha(b):return hashlib.sha256(b).hexdigest()
def load_grid(path,manifest):
    raw=path.read_bytes()
    if sha(raw)!=manifest["index"]["sha256"]:raise ValueError("inventory digest")
    rows=[json.loads(l) for l in gzip.decompress(raw).splitlines()]
    if len(rows)!=manifest["files"] or len({r["path"] for r in rows})!=len(rows):raise ValueError("inventory keys")
    return rows
def match(grid,listing):
    # The listing document records exact pages and completed prefixes.
    # Absence from a partial or filtered listing is never declared missing.
    if listing.get("schema")!="gpt03-v52-provider-s3-listing/v1":raise ValueError("listing schema")
    prefixes=listing["prefixes"];objects={};complete=set();seen=set()
    for item in prefixes:
        prefix=item["prefix"]
        if prefix not in SCOPE or prefix in seen:raise ValueError("unexpected/duplicate prefix")
        seen.add(prefix);pages=item["pages"]
        if not pages:continue
        previous=None
        for i,page in enumerate(pages):
            if page.get("Prefix")!=prefix or page.get("ContinuationToken")!=previous:raise ValueError("listing page lineage")
            if "IsTruncated" not in page or type(page["IsTruncated"])!=bool:raise ValueError("missing pagination state")
            contents=page.get("Contents",[])
            if page.get("KeyCount")!=len(contents) or page.get("CommonPrefixes"):raise ValueError("listing filtered or incomplete page")
            for obj in contents:
                k=obj["Key"];size=obj["Size"]
                if not isinstance(k,str) or not k.startswith(prefix) or k in objects or type(size)!=int or size<0:raise ValueError("invalid listing object")
                objects[k]={"size":size,"etag":obj.get("ETag"),"lastModified":obj.get("LastModified")}
            token=page.get("NextContinuationToken")
            if page["IsTruncated"]:
                if not isinstance(token,str) or not token or token==previous:raise ValueError("missing continuation")
                previous=token
            else:
                if token is not None or i!=len(pages)-1:raise ValueError("unexpected listing after terminal page")
                complete.add(prefix)
    rows=[];counts=collections.Counter()
    for r in grid:
        k=r["path"];prefix=next((p for p in SCOPE if k.startswith(p)),None)
        if prefix is None:raise ValueError("inventory prefix")
        alternate=k.replace("/xyz:","/XYZ:") if "/xyz:" in k else None
        matches=[x for x in (k,alternate) if x and x in objects]
        status="LOCAL_HASH_VERIFIED_FILE" if r["status"]=="LOCAL_HASH_VERIFIED_FILE" else "AMBIGUOUS_CASE_KEYS" if len(matches)>1 else "LISTED_NOT_ACQUIRED" if matches else "NOT_LISTED_COMPLETE_PREFIX" if prefix in complete else "UNCONFIRMED_PARTIAL_LISTING"
        entry={"path":k,"priority":r["priority"],"status":status,"listingMatches":[{"key":x,**objects[x]} for x in matches]}
        if status=="LOCAL_HASH_VERIFIED_FILE":
            entry["localSha256"]=r["sha256"];entry["localBytes"]=r["bytes"]
            entry["sizeMatchesCurrentListing"]=len(matches)==1 and objects[matches[0]]["size"]==r["bytes"]
        rows.append(entry);counts[status]+=1
    candidates=[r for r in rows if r["status"]=="LISTED_NOT_ACQUIRED"]
    counts_by_priority=collections.Counter(r["priority"] for r in candidates)
    return {"schema":"gpt03-v52-s3-acquisition-match/v1","statusCounts":dict(counts),"completeListingPrefixes":sorted(complete),"listedDownloadCandidates":len(candidates),"candidateBytes":sum(r["listingMatches"][0]["size"] for r in candidates),"candidatesByPriority":dict(counts_by_priority),"fullAnnualL2Certified":False,"orderAuthority":False,"limits":["Listing completeness means only the supplied unfiltered paginated namespace, not provider historical completeness. ETag is not SHA256. An uppercase alias must be inspected for exact market identity; two matching keys are ambiguous.","Metadata only; no download, no fill inference, no replacement of local source.","Full listing requires authorized provider export; acquisition and book continuity remain separately gated."],"rows":rows}
def main():
    p=argparse.ArgumentParser()
    for n in ("grid","manifest","listing","output"):p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args();m=json.loads(a.manifest.read_bytes());raw=a.listing.read_bytes()
    d=match(load_grid(a.grid,m),json.loads(raw));d["listingSha256"]=sha(raw);d["gridSha256"]=m["index"]["sha256"]
    with a.output.open("x",encoding="utf8",newline="\n") as f:json.dump(d,f,sort_keys=True,separators=(",",":"));f.write("\n")
    print(json.dumps({k:v for k,v in d.items() if k!="rows"},sort_keys=True),flush=True)
if __name__=="__main__":main()
