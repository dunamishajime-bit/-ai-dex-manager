import pathlib,sys,json,collections,gzip,hashlib
sys.path.insert(0,str(pathlib.Path("scripts/research").resolve()))
import stable4_idle_r26_only_all_runner_ab_replay as a
a.load_sha_pins()
out=pathlib.Path(sys.argv[1]);out.mkdir(exist_ok=False)
script=(a.ARCHIVE/a.FILES["wrapper"][0]).read_text(encoding="utf8")
head=script[:script.index("# Reconstruct R21 candidates without modifying archived files.")]
mid=script[script.index("# Reconstruct R21 candidates without modifying archived files."):script.index("arms=[('R21_ONE'")]
head=a.require_once(head,"assert not P23.exists() and not O23.exists()","assert P23.is_file() and O23.is_file()","IMMUTABLE_REFERENCE")
head=a.require_once(head,"P23.write_text(json.dumps(p23,indent=2),encoding='utf8')","# no archive write","PROTOCOL")
injection="""assert s.count('O=R/"STABLE4_R26_SINGLE_ARM_REEXEC_RESEARCH_20261127";O.mkdir(exist_ok=False)')==1
s=s.replace('O=R/"STABLE4_R26_SINGLE_ARM_REEXEC_RESEARCH_20261127";O.mkdir(exist_ok=False)', 'O=pathlib.Path(r"__ABS_FOLDER__");O.mkdir(exist_ok=False)')
""".replace("__ABS_FOLDER__",(out/"engine").as_posix())
head=a.require_once(head,"compile(s,str(src),'exec')",injection+"\ncompile(s,str(src),'exec')","OUTPUT_ONLY")
ctx={"__name__":"dd30_original_lineage","__file__":str(a.ARCHIVE/a.FILES["wrapper"][0])}
exec(compile(head+mid,ctx["__file__"],"exec"),ctx)
ns=ctx["ns"]
assert len(ctx["newraw"])==378
raw=[x for x in ns["raw"] if x["s"]=="Q102"]
r21=[ctx["reshape"](c,.30,"NATIVE") for c in ctx["newraw"]]
def project(x):
    m=x.get("model") or {}
    return dict(id=x["id"],runner=x["s"],symbol=x["symbol"],route=x.get("route"),side=x["side"],entryTs=int(x["t"]),gross=float(x["gross"]),model={k:m[k] for k in ("entryTs","entryPrice","exitTs","exitPrice","exitReason") if k in m})
rows=[project(x) for x in raw+r21]
b=gzip.compress(json.dumps(rows,allow_nan=False,separators=(",",":"),default=lambda x:x.item()).encode(),mtime=0)
(out/"original-tape.json.gz").write_bytes(b)
print("ORIGINAL",collections.Counter(x["runner"] for x in rows),collections.Counter((x["runner"],x["route"]) for x in rows),flush=True)
print("SAMPLE",rows[:2],rows[-2:],flush=True)
