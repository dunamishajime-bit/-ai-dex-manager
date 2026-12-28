import sys,unittest,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"/"ops"/"deploy"))
import disdex_sealed_approval as relay

class Scoped(unittest.TestCase):
 def setUp(self):
  self.gid="11111111-1111-1111-1111-111111111111"
  self.p=dict(operation="V12_V4_SCOPED_ORDER_ENABLE",strategyId="sealed-"+"a"*64,scope="V12_V4",subject="V12_V4",
              kind="SWITCH_STRATEGY_LOGIC",target=relay.DEPLOYMENT_TARGET,ordersEnabled=True)
  self.doc=dict(self.p,schema="disdex-owner-purpose-release/v1",sourceBinding="GITHUB_RUN_HEAD_SHA",
                executionPlanSha256="c"*64,goalFingerprint="b"*64,executorSha256="d"*64,
                safeguards=dict.fromkeys(relay.GUARDS,True))
  self.doc.update(dict.fromkeys("singleOnly independentCertification sealedRelease preserveAuthority signedBeforeAfter preserveCumulativeDd preserveGlobalHold preservePositions noRiskReset preserveOtherProcesses futureEntriesOnly preserveStops checkRollback".split(),True))
  self.ap=dict(id=self.gid,status="APPROVED",approvedAt=123,planSha256="b"*64,ordersEnabled=True,
               goal=dict(self.p,fingerprint="b"*64,safeguardProfile="FAIL_CLOSED_SIGNED_ROOT_V1"))
  self.doc.update(liveGoalId=self.gid.replace("1","2"),liveGoalFingerprint="e"*64)
  self.live=dict(self.ap,id=self.doc["liveGoalId"],planSha256="e"*64,
                 goal=dict(self.ap["goal"],operation="V12_V4_LIVE",fingerprint="e"*64))
  self.proof=dict(self.doc,operation="V12_V4_LIVE",goalFingerprint="e"*64,ordersEnabled=False,
      executionPlanSha256="1"*64,activationGoalId=self.gid,activationPlanSha256="c"*64,preparationOnly=True)
  for k in ("liveGoalId","liveGoalFingerprint","singleOnly"):del self.proof[k]
 def test_proof_is_narrow_and_separate(self):
  self.assertEqual(self.validate()[-1][0],self.live["id"])
  for k,v in dict(ordersEnabled=True,preparationOnly=False,goalFingerprint="a"*64,executionPlanSha256="c"*64,
     activationGoalId=self.live["id"],activationPlanSha256="e"*64,operation=self.p["operation"],preserveStops=False).items():
   with self.subTest(key=k),patch.dict(self.proof,{k:v}),self.assertRaises(ValueError):self.validate()
  with self.assertRaises(ValueError):self.validate(preparationCampaignSha256="0"*64)
 def test_independent_operation(self):
  with self.assertRaises(ValueError):self.validate(operation="V12_V4_LIVE")
  self.live["goal"]["strategyId"]="sealed-"+"f"*64
  with self.assertRaises(ValueError):self.validate()
 def validate(self,**updates):
  proof=json.dumps(self.proof).encode()
  updates.setdefault("preparationCampaignSha256",relay.sha(proof))
  with patch.object(Path,"read_bytes",side_effect=[json.dumps(dict(self.doc,**updates)).encode(),proof]),patch.object(relay,"bridge",side_effect=[{"approval":self.ap},{"approval":self.live}]):
   return relay.single_document(self.gid,"c"*64)
 def test_approved(self):
  compile(relay.BOOT,"remote","exec")
  self.assertEqual(self.validate()[0][0],self.gid)
 def test_binding(self):
  for key,val in dict(restoreOnly=True,pairedPlanSha256="c"*64,kind="RESTORE_RUNNER_LIVE",scope="HYPE_TREND_LONG",strategyId="sealed-"+"f"*64,executionPlanSha256="d"*64,ordersEnabled=False).items():
   with self.subTest(key=key),self.assertRaises(ValueError):self.validate(**{key:val})
 def test_guard(self):
  for k,v in self.doc.items():
   if v is True:
    with self.subTest(key=k),self.assertRaises(ValueError): self.validate(**{k:False})
 def test_claim(self):
  self.ap["goalActiveClaim"]={"runId":"123"}
  with self.assertRaises(ValueError): self.validate()
 def test_readback(self):
  result=dict.fromkeys("signedChecksPassed otherProcessesUnchanged cumulativeDdPreserved positionsUnchanged globalHoldUnchanged stopsUnchanged rollbackVerified futureEntriesOnly samePid time37Verified permitVerified bootVerified noDuplicate".split(),True)
  result.update(starts=1,cycles=3)
  relay.single_result(result,"apply")
  for k in result:
   with self.subTest(key=k),self.assertRaises(ValueError):relay.single_result(dict(result,**{k:0}),"apply")
  with self.assertRaises(ValueError):relay.single_result(dict(result,cycles=2),"apply")
  with self.assertRaises(ValueError):relay.single_result(result,"preflight")