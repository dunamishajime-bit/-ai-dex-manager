import unittest
from scripts.research.stable4_gpt03_aligned_contract import available,check_peer_receipt,START,END,SEED
class AlignedSyntheticContract(unittest.TestCase):
    def test_closed_candle_and_flow_timestamp(self):
        r=[0,1,2,.5,1,10,299999,3,1,3600000]
        self.assertFalse(available(r,299999))
        self.assertTrue(available(r,300000))
        self.assertFalse(available(r,300000,True))
        self.assertTrue(available(r,3600000,True))
    def test_peer_different_seed_or_digest_rejected(self):
        r={"start":START,"end":END,"seed":SEED,"regime":"BULL","commonManifestSha256":"digest","fundingPolicy":"SYNTHETIC_NO_FUNDING_BY_DESIGN"}
        self.assertTrue(check_peer_receipt(r,"digest","BULL"))
        with self.assertRaises(ValueError):check_peer_receipt(r,"other","BULL")
        r["seed"]+=1
        with self.assertRaises(ValueError):check_peer_receipt(r,"digest","BULL")
