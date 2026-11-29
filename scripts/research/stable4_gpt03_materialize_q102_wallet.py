"""Materialize peer Q102 wallet against the same external tape as the selector.
No source policy changes; no execution or account IO.
"""
import hashlib,json,subprocess
from pathlib import Path
from stable4_gpt03_materialize_peer_models import new_or_exact,replace_one
PEER="ed86e6febd850fcdd057e1fc701ee159d901395a"
SOURCE="scripts/research/gpt01-q102-synthetic-wallet.ts"
MODEL="scripts/research/gpt03-q102-common-model.ts"
OUT="scripts/research/gpt03-q102-common-wallet.ts"
def sha(b):return hashlib.sha256(b).hexdigest()
def main():
    raw=subprocess.check_output(["git","show",PEER+":"+SOURCE])
    s=raw.decode("utf8")
    model=Path(MODEL).read_text(encoding="utf8")
    start=model.index("function generate(");end=model.index("type Outcome=",start)
    loader=model[start:end]
    s=s[:s.index("function rng(")]+loader+s[s.index("const [checkpoints,out,regime,historyMode]"): ]
    s=replace_one(s,'import {gzipSync} from "node:zlib";','import {gzipSync,gunzipSync} from "node:zlib";')
    s=replace_one(s,'const regimes=[["BULL",.005,.035],["BEAR",-.006,.06],["RANGE",0,.04],["REVERSAL",.006,.06]] as const;', 'const regimes=[["BULL"],["BULL_PULLBACK"],["BEAR"],["RANGE"],["SQUEEZE"],["REVERSAL"]] as const;')
    # END must precede loader invocation.
    s=replace_one(s,'const x=generate(regimes[i],2026112901+i),END=T+N*H;', 'const END=T+N*H;const x=generate(regimes[i],202611272401);')
    s=replace_one(s,'assert.ok(checkpoints&&out&&regime);','assert.ok(checkpoints&&out&&regime&&rolling,"ROLLING_225D_REQUIRED");')
    s=replace_one(s,'const files=readdirSync(checkpoints)', 'const commonManifest=readFileSync(join(process.env.GPT03_COMMON_TAPE!,"aligned-manifest.json"));\nconst addonManifest=readFileSync(join(process.env.GPT03_COMMON_ADDON!,"prehistory-manifest.json"));\nconst identity=createHash("sha256").update(commonManifest).update(addonManifest).digest("hex");\nassert.ok(checkpoints.endsWith("."+regime+"."+identity+".monthly"),"CHECKPOINT_TAPE_IDENTITY_MISMATCH");\nconst files=readdirSync(checkpoints)')
    s=replace_one(s,'assert.ok(files.length>0&&files.length<=12);','assert.equal(files.length,12,"FULL_12_MONTHS_REQUIRED");')
    s=replace_one(s,'const markEnd=cursor;','const markEnd=cursor;assert.equal(markEnd,END,"FULL_ANNUAL_CLOCKS_REQUIRED");')
    s=replace_one(s,'generatorSourceSha256:sha(readFileSync(rolling?"scripts/research/gpt01-q102-rolling-annual-synthetic.ts":"scripts/research/gpt01-q102-screened-annual-synthetic.ts")),regime,seed:2026112901+i,','generatorSourceSha256:sha(readFileSync("scripts/research/gpt03-q102-common-model.ts")),commonManifestSha256:sha(commonManifest),prehistoryManifestSha256:sha(addonManifest),regime,seed:202611272401,')
    s=replace_one(s,'Synthetic generator replay, exact 5400-bar rolling selector input and native necessary-condition screen, no market substitution.','SHA-pinned common tape replay, exact 5400-bar rolling selector input and native necessary-condition screen, no market substitution. Independent synthetic prehistory and modeled quote volume.')
    b=s.encode("utf8");new_or_exact(Path(OUT),b)
    d={"schema":"gpt03-common-q102-wallet-materialization/v1","peerCommit":PEER,"sourcePath":SOURCE,"sourceSha256":sha(raw),"outputPath":OUT,"outputSha256":sha(b),"modelSha256":sha(Path(MODEL).read_bytes()),"orderAuthority":False,"limits":["External tape reader copied from common Q102 selector. Original wallet rules unchanged. Require full twelve months, exact checkpoint tape identity, strict rolling mode.","Standalone modeled equity, no foreign occupancy or actual fills."]}
    new_or_exact(Path("docs/research/gpt03-data-infrastructure/q102-wallet-materialization.json"),(json.dumps(d,sort_keys=True,indent=2)+"\n").encode())
    print(json.dumps(d,sort_keys=True),flush=True)
if __name__=="__main__":main()
