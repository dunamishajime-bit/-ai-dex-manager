"""Verifier for one reviewed HP page retirement. No credential or shared-data reads."""
from pathlib import Path,PurePosixPath
import sys,hashlib,json,tarfile,subprocess,re,shutil
OLD='8a5cbb7db2673527f1da44be95b6d3b411d4fcf7'
NEW='9ef501f93ffb4f8907bd8acd8972e74784396e7d'
TREE='2773068bacf0410c7654cc724a44f8ff7096f23b'
OLD_ROUTES='46d5e544bfd314610a9b558f62239858f0c78dd00574c0caaa2e4a10ecf29486'
NEW_ROUTES='f674675702ef3f85196bf3b28bc158592abc2252de53be1edcc1a47186de74fc'
PUBLIC='a006ec5043086bcc6525910973c353aaaa84c3d98ba4f7c1564bffbf04b9fc85'
def ck(ok,reason):
    if not ok: raise ValueError(reason)
def sha(b):return hashlib.sha256(b).hexdigest()
def rows(xs):return sha(('\n'.join(sorted(xs))+'\n').encode())
def inspect(stage):
    path=stage/'hp-data-runtime.tgz'
    ck(0<path.stat().st_size<64*2**20,'archive size')
    ck(re.fullmatch('[0-9a-f]{64}',(digest:=(stage/'hp-data-runtime.sha256').read_text().strip())) and sha(path.read_bytes())==digest,'archive digest')
    with tarfile.open(path,'r:gz') as t:
        seen={};total=0
        for m in t:
            name=m.name[2:] if m.name.startswith('./') else m.name
            if name=='.' and m.isdir():continue
            p=PurePosixPath(name)
            ck(name==p.as_posix() and not p.is_absolute() and '..' not in p.parts and name not in seen,'invalid path')
            ck((m.isfile() or m.isdir()) and not m.mode&0o7000 and m.size<64*2**20,'nonordinary entry')
            ck(p.parts[0] in {'node_modules','config','docs','public','data','.next','.disdex-release-sha','server.js','package.json'} and not any(x.startswith('.env') for x in p.parts),'root names')
            total+=m.size;ck(len(seen)<12000 and total<180*2**20,'expanded-size limit'); seen[name]=m
        def read(n,limit):
            m=seen[n];ck(m.isfile() and m.size<=limit,'bounded file');return t.extractfile(m).read()
        ck(read('.disdex-release-sha',100).decode().strip()==NEW,'target')
        ck(rows(json.loads(read('.next/server/app-paths-manifest.json',300000)))==NEW_ROUTES,'target routes')
        public=[n[7:]+' '+sha(read(n,4*2**20)) for n,m in seen.items() if n.startswith('public/') and m.isfile()]
        ck(len(public)==30 and rows(public)==PUBLIC,'target public')
        ck('server.js' in seen and '.next/BUILD_ID' in seen,'standalone')
    return total
def main(args):
    mode=args[0]
    if mode=='source':
        def git(*a):return subprocess.check_output(['git',*a],text=True).strip()
        ck(git('rev-parse','HEAD')==NEW and git('rev-parse','HEAD^')==OLD and git('rev-parse','HEAD^{tree}')==TREE,'candidate ancestry')
        ck(rows(git('diff','--name-only',OLD,NEW).splitlines())=='8cdaa07743f9ec97db01e39bcd7d8aa027134469aba90cbb5b85a7ad6ece87fc','changed paths')
    elif mode in ('archive','live-pre'):
        stage=Path(args[1]); expanded=inspect(stage)
        if mode=='live-pre':
            current,selector=map(Path,args[2:])
            ck(shutil.disk_usage(current.parent).free >= 2500000*1024 + expanded + 64*2**20,'free floor plus release/headroom')
            ck(rows(json.loads((current/'.next/server/app-paths-manifest.json').read_bytes()))==OLD_ROUTES,'old routes')
            pp=current/'public'; entries=list(pp.rglob('*'));ck(not any(f.is_symlink() for f in entries),'public link')
            files=[f for f in entries if f.is_file()];ck(len(files)==30 and all(f.stat().st_size<4*2**20 for f in files),'old public scope')
            ck(rows(f.relative_to(pp).as_posix()+' '+sha(f.read_bytes()) for f in files)==PUBLIC,'old public')
            ss=selector.read_text();ck(ss.splitlines().count('WorkingDirectory='+str(current))==1 and ss.count(str(current))==1 and ss.count('DISDEX_UI_RELEASE_SHA='+OLD)==1,'selector')
    else:raise ValueError('invalid mode')
    print('HP_RETIRE_VERIFIED',mode)
if __name__=='__main__':main(sys.argv[1:])
