"""Generate a research-only cache of monthly Q102 training from a pinned Git source.
No change to production sources. Identical closed prefix -> identical monthly selection.
"""
from pathlib import Path
import subprocess
import re
PIN = "8303425a65435642da9213bd214e99415b4ad1b2"
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "scripts/research/stable4-q102-offline-cache-generated"
OUT.mkdir(exist_ok=True)
def source(name):
    path = "lib/disdex-quality102-causal-" + name + "-signal.ts"
    raw = subprocess.check_output(["git", "show", PIN+":"+path], cwd=ROOT)
    assert (ROOT/path).read_bytes().replace(b"\r\n",b"\n") == raw.replace(b"\r\n",b"\n")
    s = raw.decode("utf-8")
    return re.sub(r'from "\./([^"]+)"',r'from "../../../lib/\1"',s).replace('from "../config/','from "../../../config/')
v1 = source("v1")
needle = "function monthlySelection(symbol: string, rows: readonly Quality102Candle[], dataCutoffTs: number): MonthlySelection | undefined {"
assert v1.count(needle)==1
v1 = v1.replace(needle,needle.replace("monthlySelection(", "monthlySelectionUncached("))
wrapper = """
// Research-only memoization. Selection checks first timestamp and only consumes
// completed training data through the end of the previous UTC month.
import {createHash} from "node:crypto";
const researchMonthlyCache = new Map<string, MonthlySelection | undefined>();
function monthlySelection(symbol: string, rows: readonly Quality102Candle[], dataCutoffTs: number): MonthlySelection | undefined {
    const month = monthStartUtc(dataCutoffTs);
    const trainingEnd = month - QUALITY102_HOUR_MS;
    const first = rows[0]?.timestampMs;
    const index = (trainingEnd-first)/QUALITY102_HOUR_MS;
    if (!Number.isInteger(index) || index<0 || index>=rows.length || rows[index].timestampMs!==trainingEnd)
        return monthlySelectionUncached(symbol,rows,dataCutoffTs);
    const prefix=rows.slice(0,index+1);
    const hash=createHash("sha256").update(JSON.stringify(prefix)).digest("hex");
    const key=JSON.stringify([symbol,month,hash]);
    if(!researchMonthlyCache.has(key))
        researchMonthlyCache.set(key,monthlySelectionUncached(symbol,prefix,dataCutoffTs));
    return researchMonthlyCache.get(key);
}
"""
v1 += wrapper
v4 = source("v4")
old='from "../../../lib/disdex-quality102-causal-v1-signal"'
assert v4.count(old)==1
v4=v4.replace(old,'from "./v1"')
for name,content in (("v1",v1),("v4",v4)):
    (OUT/(name+".ts")).write_bytes(content.encode("utf-8"))
print("OFFLINE_CACHE_GENERATED")

