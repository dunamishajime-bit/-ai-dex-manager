"""Read public archives only; never repair missing or conflicting bars."""
import csv,gzip,json,hashlib,zipfile,io
from pathlib import Path
root=Path(r"C:\tmp\disdex-bt-20251001-20261001")
br=Path(r"C:\Users\dis\disdex-stable4-1128-binance-public-h1")
er=Path(r"C:\tmp\disdex-d126-crossrunner-research-20261126\Y06_BINANCE_PUBLIC_1H_20261127")
out=Path("gpt01-pengu-inputs");out.mkdir(exist_ok=True)
pins={}
def read(p):
 b=p.read_bytes();pins[str(p)]=hashlib.sha256(b).hexdigest();return b
def raw_aster(s,folders):
 rows={}
 for folder in folders:
  for f in sorted((root/folder).glob(s+"-*.jsonl.gz")):
   for l in gzip.decompress(read(f)).splitlines():
    r=json.loads(l); t=int(r[0])
    if t in rows and rows[t]!=r:raise ValueError("CONFLICTING_DUPLICATE "+s+" "+str(t))
    rows[t]=r
 return [rows[t] for t in sorted(rows)]
def binfile(s):
 f=br/(s+"_H1_20250720_20261001.json")
 return [[r["openTime"],r["open"],r["high"],r["low"],r["close"],r["volume"],r["closeTime"]] for r in json.loads(read(f))]
eth={}
for f in sorted(er.glob("ETHUSDT-1h-*.zip")):
 with zipfile.ZipFile(io.BytesIO(read(f))) as z:
  for r in csv.reader(io.StringIO(z.read(z.namelist()[0]).decode("utf-8-sig"))):
   try:t=int(r[0])
   except ValueError:continue
   if t<1752969600000 or t>=1790812800000:continue
   a=[t,*map(float,r[1:6]),int(r[6])]
   if t in eth and eth[t]!=a:raise ValueError("CONFLICT_ETH")
   eth[t]=a
fund=[]
for f in sorted((root/"aster-public-funding").glob("PENGUUSDT-*.json")):
 fund+=json.loads(read(f))
d={"asterPengu":raw_aster("PENGUUSDT",["aster-public-v3-h1-early","aster-public-v3-h1"]),"asterBtc":raw_aster("BTCUSDT",["aster-public-v3-h1-early","aster-public-v3-h1"]),"binancePengu":binfile("PENGUUSDT"),"binanceBtc":binfile("BTCUSDT"),"binanceEth":[eth[t] for t in sorted(eth)],"asterM5":raw_aster("PENGUUSDT",["aster-public-v3-5m-prefix","aster-public-v3-5m-suffix"]),"funding":[{"fundingTime":r["fundingTime"],"fundingRate":float(r["fundingRate"])} for r in fund],"inputPins":pins}
(out/"market.json.gz").write_bytes(gzip.compress(json.dumps(d,separators=(",",":"),allow_nan=False).encode(),mtime=0))
print({k:len(v) for k,v in d.items()})

