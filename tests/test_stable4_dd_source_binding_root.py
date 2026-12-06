import importlib.util
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from contextlib import ExitStack
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('dd_source_binding_root',ROOT/'scripts/ops/deploy/disdex_stable4_live_dd_prepare.py')
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)

class RootDdSourceBindingTests(unittest.TestCase):
 def check_existing(self,mutation=None):
  with tempfile.TemporaryDirectory() as name,ExitStack() as stack:
   base=Path(name);state=base/'state';state.mkdir()
   a='a'*40;b='b'*40;now=1800000000000;goal='8f987580-4c83-4838-b18f-92c4c2f256bf'
   ledger={'schema':'stable4-cumulative-dd-ledger/v1','state':{'releaseSha':a,'updatedAt':now-1,'runners':{'HYPE':{'maximumDd':.31}}},
    'liveEvidence':{'source':'SIGNED_LIVE_ACCOUNT_MTM_SINCE_BASELINE','status':'RECONCILED','writerPid':123,'baselineAt':now-1000}}
   raw=json.dumps(ledger).encode();(state/'dd-ledger.json').write_bytes(raw);os.chmod(state/'dd-ledger.json',0o660)
   binding_root=base/'bindings';path=binding_root/'HYPE'/(b+'.json');path.parent.mkdir(parents=True)
   existing={'schema':'stable4-live-dd-source-binding/v1','runner':'HYPE','runtimeSha':b,'accountingSourceSha':a,
    'baselineAt':now-1000,'ownerGoalId':goal,'issuedAt':now-2,'orderAuthority':False,'resetsAccounting':False}
   if mutation:existing.update(mutation)
   path.write_text(json.dumps(existing))
   baseline={'schema':'stable4-live-baseline/v1','releaseSha':a,'atMs':now-1000}
   empty=hashlib.sha256(b'source').hexdigest()
   manifest={'sourceSha256':{p:empty for p in ['lib/stable4-live-preorder-dd.ts','lib/stable4-live-dd-source-binding.ts','lib/aster-v3-client.ts']}}
   def trusted(p):
    if str(p).endswith('SOURCE_MANIFEST_20261123.json'):return json.dumps(manifest).encode()
    if str(p).endswith('stable4-live-dd-baseline.json'):return json.dumps(baseline).encode()
    if p==path:return path.read_bytes()
    return b'source'
   # This issuer-transition fixture models production-owned metadata. GitHub's
   # unprivileged uid is not the VPS deploy uid; trust rejection is tested separately.
   original_lstat=Path.lstat
   def linux_metadata(p,*a,**kw):
    meta=original_lstat(p,*a,**kw)
    if p==state/'dd-ledger.json':return SimpleNamespace(st_mode=0o100660,st_uid=0,st_size=meta.st_size)
    return meta
   stack.enter_context(patch.object(Path,'lstat',linux_metadata))
   stack.enter_context(patch.object(mod,'BASE',base))
   stack.enter_context(patch.object(mod,'STATE',state))
   stack.enter_context(patch.object(mod,'DD_BINDING_ROOT',binding_root))
   stack.enter_context(patch.object(mod,'_trusted_source',side_effect=trusted))
   stack.enter_context(patch.object(mod.os,'geteuid',return_value=0,create=True))
   stack.enter_context(patch.object(mod.time,'time',return_value=now/1000))
   stack.enter_context(patch.object(mod,'run',side_effect=lambda *a,**kw:'123' if '--property=MainPID' in a else str(base/('a'*40))))
   if mutation:
    with self.assertRaisesRegex(RuntimeError,'DD_BINDING_EXISTING_CONTRACT_MISMATCH'):mod.bind_live_dd_source(b,'HYPE',goal)
   else:
    result=mod.bind_live_dd_source(b,'HYPE',goal)
    self.assertEqual(result['status'],'EXISTING_DD_BINDING_PRESERVED')
    self.assertFalse(result['orderAuthority']);self.assertFalse(result['resetsAccounting'])
   self.assertEqual((state/'dd-ledger.json').read_bytes(),raw)
   self.assertEqual(json.loads(path.read_text()),existing)
 def test_binding_retry_preserves_dd_peak_and_artifact(self):self.check_existing()
 def test_wrong_baseline_or_runtime_or_authority_cannot_replace_existing_binding(self):
  for mutation in ({'baselineAt':1},{'runtimeSha':'c'*40},{'orderAuthority':True},{'resetsAccounting':True}):
   self.check_existing(mutation)
if __name__=='__main__':unittest.main()
