"""Guard common tape consumption, do not admit mismatched synthetic evidence."""
import json,hashlib
from pathlib import Path
from .stable4_gpt03_gpt01_aligned_synthetic import START,END,T,SEED,REGIMES,LEGACY,SECONDARY,PIN
def validate_contract(m):
    if m.get("schema")!="gpt03-gpt01-gpt02-aligned-annual-synthetic/v2":raise ValueError("wrong synthetic version")
    if (m["start"],m["end"],m["dataStart"],m["seed"],m["generatorSha256"])!=(START,END,T,SEED,PIN):raise ValueError("different clock or generator")
    if m["fundingPolicy"]!="SYNTHETIC_NO_FUNDING_BY_DESIGN" or m["orderAuthority"] is not False:raise ValueError("wrong policy")
    if tuple(m["regimes"])!=REGIMES or m["symbols"][:len(LEGACY+SECONDARY)]!=[s+"USDT" for s in LEGACY+SECONDARY]:raise ValueError("different regime/symbol order")
    if len(m["symbols"])!=38 or len(set(m["symbols"]))!=38:raise ValueError("incomplete universe")
    pairs={(r["case"],r["symbol"]):r for r in m["results"]}
    if len(pairs)!=len(m["results"]) or set(pairs)!={(r,s) for r in REGIMES for s in m["symbols"]}:raise ValueError("incomplete cases")
    for (reg,sym),r in pairs.items():
        if r["h1Rows"]!=9000 or r["m5Rows"]!=108000 or r["evaluationHours"]!=8760:raise ValueError("incomplete data clock")
        if sym in {s+"USDT" for s in LEGACY} and (not r["peerExactNumeric"] or not r["peerSha256"]):raise ValueError("missing GPT01 proof")
    return pairs
def available(row,asof,requires_flow=False):
    # closeTime is inclusive. flowAvailableAt is exclusive end of original H1.
    if len(row)!=10:raise ValueError("unsupported row schema")
    return row[6]<asof and (not requires_flow or row[9]<=asof)
def check_peer_receipt(receipt,m,regime):
    if (receipt.get("start"),receipt.get("end"),receipt.get("seed"),receipt.get("regime"))!=(START,END,SEED,regime):raise ValueError("peer period/seed/regime mismatch")
    if receipt.get("commonManifestSha256")!=m:raise ValueError("missing common tape pin")
    if receipt.get("fundingPolicy")!="SYNTHETIC_NO_FUNDING_BY_DESIGN":raise ValueError("different fee/funding policy")
    return True
