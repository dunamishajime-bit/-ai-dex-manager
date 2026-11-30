"""Reproduce archived QAON7 fixed policy without rewriting its inputs or outputs."""
import pathlib,sys,json,hashlib,gzip,math,collections
import numpy as np
ROOT=pathlib.Path(r"C:\tmp\disdex-bt-20251001-20261001")
SRC=ROOT/"q102_avax_qaon7_local_jitter_v1_20261113.py"
REF=ROOT/"DIRECTION_RESEARCH_20261109/q102_avax_qaon7_local_jitter_v1_20261113.json"
DOC=pathlib.Path("docs/research/stable4-dd30-integration/q102-r21-original-lineage")
def sha(b):return hashlib.sha256(b).hexdigest()
def run():
    src=SRC.read_bytes();ref=REF.read_bytes()
    expected=next(x for x in json.loads(ref)["grid"] if x["threshold"]==.013 and x["agree"]==.65)
    text=src.decode("utf-8-sig").replace("\r\n","\n")
    marker="rs=rows();pp=predictions(rs);grid=[]"
    assert text.count(marker)==1
    ns={"__name__":"qaon7_archive_readonly"}
    exec(compile(text[:text.index(marker)],str(SRC),"exec"),ns)
    rs=ns["rows"]();pp=ns["predictions"](rs)
    actual=ns["select"](rs,pp,*ns["TARGET"],.013,.65)
    assert len(actual)==54 and actual==expected["targetRows"]
    # Verify predictions use only labels whose 24-hour outcome already completed.
    # Archive rows() conditions include future contiguity for outcome availability.
    # Rebuild decision features without future OHLC/continuity requirements, retaining
    # a separate outcome map only for completed historical training observations.
    code=text[:text.index(marker)]
    replacements=[
      ("for i in range(168,len(a)-26):","for i in range(168,len(a)):"),
      ("range(i-168,i+26)","range(i-168,i+1)"),
      ('et=t[i]+H;xt=et+24*H;ep=a[i+1][1];xp=a[i+25][1]\n  out.append({"entryTs":et,"exitTs":xt,"raw":xp/ep-1,"f":f})',
       'et=t[i]+H;xt=et+24*H\n  label=next((x["raw"] for x in original if x["entryTs"]==et),None)\n  out.append({"entryTs":et,"exitTs":xt,"raw":float("nan") if label is None else label,"f":f})'),
      ("idx=np.flatnonzero(ext<=ent[i])","idx=np.flatnonzero((ext<=ent[i]) & np.isfinite(y))")]
    for a,b in replacements:
        assert code.count(a)==1,a;code=code.replace(a,b)
    nn={"__name__":"qaon7_causal_features","original":rs}
    exec(compile(code,"<causal_feature_separation>","exec"),nn)
    # All labels remain original archived 24h forward targets. Missing labels never
    # train a prediction. Decision features have no future data dependency.
    cr=nn["rows"]();cp=nn["predictions"](cr)
    orig={x["entryTs"]:(x,p) for x,p in zip(rs,pp)}
    caus={x["entryTs"]:(x,p) for x,p in zip(cr,cp)}
    assert set(orig)<=set(caus)
    matches=0;predchanges=[]
    for t,(x,p) in orig.items():
        y,q=caus[t]
        assert x["f"]==y["f"] and x["raw"]==y["raw"]
        if p==q:matches+=1
        else:predchanges.append(dict(at=t,original=p,causal=q))
    # Compare raw decisions before future exit-path eligibility or occupancy.
    def signal(p):
        if p and abs(p["pred"])>=.013 and p["agree"]>=.65:return "LONG" if p["pred"]>0 else "SHORT"
    start,end=ns["TARGET"]
    os={t:signal(p) for t,(x,p) in orig.items() if start<=t<end and signal(p)}
    cs={t:signal(p) for t,(x,p) in caus.items() if start<=t<end and signal(p)}
    diff=[dict(at=t,old=os.get(t),causal=cs.get(t)) for t in sorted(set(os)|set(cs)) if os.get(t)!=cs.get(t)]
    # Original select() additionally uses future exit availability to start a 24h
    # spacing lock. Never classify that as certified executable live entry.
    data=[ROOT/"aster-public-v3-h1-early"/f"{sym}-1h-20250301-20250924.jsonl.gz" for sym in ("AVAXUSDT","BTCUSDT")]
    data += [ROOT/"aster-public-v3-h1"/f"{sym}-1h-20250924-20261001.jsonl.gz" for sym in ("AVAXUSDT","BTCUSDT")]
    data += [ROOT/"FORWARD_HOLDOUT_20261001_20261108"/"aster-h1"/f"{sym}-1h-20261001-20261108T20.jsonl.gz" for sym in ("AVAXUSDT","BTCUSDT")]
    data += [ROOT/"PREPERIOD_TRAIN_20250322_20251001"/"aster-m5"/"AVAXUSDT-5m-20250322-20251001.jsonl.gz",ROOT/"aster-public-v3-5m-prefix"/"AVAXUSDT-5m-20250924-20260803.jsonl.gz",ROOT/"aster-public-v3-5m-suffix"/"AVAXUSDT-5m-20260803-20261001.jsonl.gz",ROOT/"FORWARD_HOLDOUT_20261001_20261108"/"aster-m5"/"AVAXUSDT-5m-20261001-20261108T20.jsonl.gz"]
    receipt={"schema":"qaon7-archive-causal-feature-audit/v1","orderAuthority":False,"venueFillCertified":False,"sourceSha256":sha(src),"referenceSha256":sha(ref),"inputPins":{str(p.relative_to(ROOT)):sha(p.read_bytes()) if p.exists() else None for p in data},"selectedRows":len(actual),"exactOriginalMatch":True,"originalFeatureRows":len(rs),"causalFeatureRows":len(cr),"predictionMatches":matches,"predictionChanges":predchanges,"rawTargetSignalsOriginal":len(os),"rawTargetSignalsCausal":len(cs),"rawTargetSignalChanges":diff,"selectedMetrics30bps":ns["st"](actual,.003),"selectedMetrics10bps":ns["st"](actual,.001),"limitations":["Original row construction checks future H1 continuity and includes forward labels; prediction trains only on exitTs<=entryTs. Causal feature audit removes future inclusion gate but preserves original training-label availability; this is not a fresh full-native KNN implementation.","Original spacing uses 24h after selected entry and execrow can reject based on future M5 availability. No injection of historical selected rows into live source. Native causal decision/occupancy/unknown exit lifecycle still needs verification."]}
    (DOC/"qaon7-reproduction.json").write_bytes((json.dumps(receipt,indent=2,allow_nan=False)+"\n").encode())
    (DOC/"qaon7-original-source.py.txt").write_bytes(src)
    print({k:v for k,v in receipt.items() if k not in ("inputPins","predictionChanges","rawTargetSignalChanges","limitations")},flush=True)
    print("PRED_CHANGES",len(predchanges),"RAW_SIGNAL_CHANGES",len(diff),flush=True)
if __name__=="__main__":run()
