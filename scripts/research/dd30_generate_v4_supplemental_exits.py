import subprocess,pathlib
ref="2e15f95b0951748f0b1ae48c95c8be1303233014"
p="scripts/research/gpt01-v4-r21-m5-parity-model.ts"
s=subprocess.check_output(["git","show",ref+":"+p]).decode("utf-8-sig")
def patch(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a))
    s=s.replace(a,b)
patch('const entries=JSON.parse(read(entry)).candidates as Entry[];if(!synthetic)assert.equal(entries.length,1464);','const entries=JSON.parse(read(entry)).candidates as Entry[];if(!synthetic)assert.equal(entries.length,18);else assert.ok(entries.length>0);')
a=s.index("function loadTape(");b=s.index("type Model=",a)
s=s[:a]+'''function loadTape(sym:string,width:number){
 const map=new Map<number,Bar>();let reject=0;
 const paths=synthetic?(width===H?[join(root,"aster-public-v3-h1",sym+"-synthetic.jsonl.gz")]:[join(root,"aster-public-v3-5m-prefix",sym+"-synthetic.jsonl.gz"),join(root,"aster-public-v3-5m-suffix",sym+"-synthetic.jsonl.gz")]):[join(root,sym,width===H?"1h.jsonl.gz":"5m.jsonl.gz")];
 for(const path of paths)for(const l of read(path).trim().split(/\\r?\\n/)){const a=JSON.parse(l),[t,open,high,low,close,volume,ct]=a.slice(0,7).map(Number);if(t<START||t>=END)continue;
 if(t%width||ct!==t+width-1||![open,high,low,close,volume].every(Number.isFinite)||low<=0||low>Math.min(open,close)||high<Math.max(open,close)||volume<0){reject++;continue;}
 assert.ok(!map.has(t));map.set(t,{openTs:t,open,high,low,close,volume});
 }rejected[sym+":"+width]=reject;return map;
}
for(const sym of [...new Set(entries.map(e=>e.candidate.symbol))]){
 h1.set(sym,loadTape(sym,H));m5.set(sym,loadTape(sym,M));funds.set(sym,[]);
}
'''+s[b:]
s=s[:s.index("const byTime=")]+'''const receipt={schema:"dd30-v4-supplemental-exits/v1",sourceCommit:PIN,sourcePins,inputs,rejected,candidates:models.length,exitCounts:Object.fromEntries([...new Set(models.map(m=>m.reason))].map(k=>[k,models.filter(m=>m.reason===k).length])),funding:synthetic?"ABSENT_BY_DESIGN":"DEFERRED_TO_JOINT_PUBLIC_FUNDING",orderAuthority:false,venueFillCertified:false};
writeFileSync(join(out,"summary.json"),JSON.stringify(receipt,null,2)+"\\n");
console.log(JSON.stringify(receipt));
'''
pathlib.Path("scripts/research/dd30-v4-supplemental-exits.ts").write_text(s,encoding="utf-8")
