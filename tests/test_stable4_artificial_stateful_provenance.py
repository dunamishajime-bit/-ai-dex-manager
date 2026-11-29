"""Verify immutable offline stateful report bytes, source lineage and non-overlap."""
import hashlib,json,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
DOC=ROOT/'docs/research'
def sha(b): return hashlib.sha256(b).hexdigest()
class StatefulEvidence(unittest.TestCase):
 def test_receipt_and_scope(self):
  r=json.loads((DOC/'STABLE4_ARTIFICIAL_STATEFUL_PROVENANCE_20261129.json').read_bytes())
  self.assertFalse(r['orderAuthority']); self.assertFalse(r['fullNativeBt'])
  for name,meta in r['reports'].items():
   raw=(DOC/name).read_bytes(); self.assertEqual(sha(raw),meta['sha256'])
   a=json.loads(raw)
   for flag in ('orderAuthority','venueFillCertified','fullNativeBt'): self.assertIs(a[flag],False)
   self.assertEqual(a['sourceCommit'],r['sourceCommit'])
   self.assertEqual(set(meta['sourcePins']),set(a['sourcePins']))
   for path,pin in meta['sourcePins'].items():
    b=(ROOT/path).read_bytes()
    if sha(b)!=pin['canonicalSha256']:
     b=b.replace(b'\r\n',b'\n')
    self.assertEqual(sha(b),pin['canonicalSha256'],path)
    observed=b.replace(b'\n',b'\r\n') if pin['transform']=='LF_TO_CRLF' else b
    self.assertEqual(sha(observed),pin['observedSha256'],path)
    self.assertEqual(pin['observedSha256'],a['sourcePins'][path])
   total=closed=blocked=0
   for regime in a.get('rows',a.get('results',[])):
    rows=regime.get('decisions',regime.get('rows')); total+=len(rows)
    self.assertEqual(len(rows),sum(regime['counts'].values()))
    previous=active=0
    for row in rows:
     t=row.get('decisionTs',row.get('checkpoint')); self.assertGreater(t,previous); previous=t
     if row['status'] in ('MODELED_EXIT_NOT_FILL','MODELED_SOURCE_EXIT_NOT_FILL'):
      self.assertGreaterEqual(t,active)
      e=row['exit']; active=e.get('exitTs',e.get('observedAt')); self.assertGreater(active,t); closed+=1
     if row['status'] in ('OCCUPIED','BLOCKED_OCCUPIED_MODEL_SLOT'): blocked+=1
   if 'Q102' in name:
    self.assertEqual((total,closed,blocked),(3360,11,134)); self.assertEqual(sum(x['parityChecks'] for x in a['rows']),24)
   else: self.assertEqual((total,closed,blocked),(167,8,12))
if __name__=='__main__':unittest.main()
