import hashlib, importlib.util, pathlib, unittest
p=pathlib.Path(__file__).with_name('disdex_pending_q102_observer_upgrade.py')
spec=importlib.util.spec_from_file_location('p',p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Contract(unittest.TestCase):
 def test_preflight_refusal_is_before_writes(self):
  hit=[]
  def refuse():hit.append('pre');raise RuntimeError('missing STOP')
  with self.assertRaises(RuntimeError):m.strict_trial(refuse,lambda:hit.append('write'),lambda:hit.append('verify'),lambda:hit.append('restore'))
  self.assertEqual(hit,['pre'])
 def test_native_receipt_failure_restores_only_reader(self):
  hit=['old']
  def publish():hit[0]='new'
  def verify():raise RuntimeError('not proven')
  with self.assertRaises(RuntimeError):m.strict_trial(lambda:None,publish,verify,lambda:hit.__setitem__(0,'old'))
  self.assertEqual(hit,['old'])
 def test_no_preexisting_receipt_can_pass_and_health_timestamp_must_match(self):
  r=dict(completedAt=201,result={'verifiedAt':199});self.assertTrue(m.eligible_row(r,150,199,202))
  for lower,latest,now in [(200,199,202),(150,198,202),(150,199,200)]:self.assertFalse(m.eligible_row(r,lower,latest,now))
 def test_root_imports_only_exact_pinned_helpers(self):
  s=p.read_text();self.assertNotIn('sys.path.insert(0,str(REL',s);self.assertIn('dig(data)==STATIC[source]',s);self.assertIn("dir='/run'",s)
 def test_valid_receipt_required(self):
  r=dict(status='PENDING_READONLY_RECONCILE_VERIFIED',ordersSent=0,cancelsSent=0,positionChangesSent=0,ownershipMode='PINNED_OWNER_PROOF',positionCount=1,openOrderCount=1,registryEntries=60,beforeHash='a'*64,afterHash='a'*64,currentUpdatedAt=22,priorUpdatedAt=22)
  m.receipt(r)
  for k,v in [('ordersSent',False),('cancelsSent',1),('positionChangesSent',1),('ownershipMode','FLAT_NO_OPEN_ORDERS'),('afterHash','b'*64),('currentUpdatedAt',23),('positionCount',0),('openOrderCount',2)]:
   with self.subTest(k=k):
    with self.assertRaises(RuntimeError):m.receipt(dict(r,**{k:v}))
  a=dict(r,status='PENDING_READONLY_RECONCILE_APPLIED',afterHash='b'*64,currentUpdatedAt=23);m.receipt(a,True)
 def test_proven_installed_profile_and_no_order_changes(self):
  self.assertEqual(m.dig(m.profile(m.OLD)),'7957289bb162f5e3e81e81bbab6255666434b87922a16cbba7a8e9d5eb10adcf')
  self.assertEqual(m.profile(m.OLD).replace(m.OLD.encode(),m.NEW.encode()),m.profile(m.NEW))
  s=p.read_text();self.assertNotIn('systemctl restart',s);self.assertNotIn('systemctl start',s)
  self.assertNotIn('grant_path=',s);self.assertIn('credentials=credentials,verify_owned=True',s);self.assertIn('NO_VERIFIED_NATIVE_TIMER_RECEIPT',s)
if __name__=='__main__':unittest.main()
