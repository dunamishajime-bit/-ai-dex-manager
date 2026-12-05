"""Fixture-only tests of the minute/envelope acceptance boundary."""
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import runpy,unittest
M=runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts/research/gpt05-h48-minute-envelope-interface-20261205.py'))
class EnvelopeInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.one={'formalDdAdmissible':False,'officialAccountObservation':False,'points':[{'time':i*60000,'walletUSDT':'100','unrealizedUSDT':str(i),'conditionalEquityUSDT':str(100+i),'positionCount':int(i>0)} for i in range(6)]}
        self.part={'formalDdAdmissible':False,'orderAuthority':False,'points':[{'time':i*60000,'formalDdAdmissible':False,'accountConditionalEquityUSDT':str(100+i),'candidateAndResidualNetMtmUSDT':{'CANDIDATE:test':str(i),'UNASSIGNED:test':'0'},'unassignedNetMtmUSDT':'0'} for i in range(6)]}
        self.five={'formalDdAdmissible':False,'orderAuthority':False,'points':deepcopy([self.part['points'][0],self.part['points'][5]])}
        self.env={'formalDdAdmissible':False,'observedPath':False,'intervals':[{'start':i*60000,'endExclusive':(i+1)*60000,'conditionalLowerUSDT':str(100+i),'conditionalUpperUSDT':str(101+i),'eventCount':0,'hadPosition':True} for i in range(5)]}
    def check(self):return M['compare'](self.one,self.part,self.five,self.env,Fraction(100),{'CANDIDATE:test','UNASSIGNED:test'},count=6,start=0)
    def test_valid(self):self.assertEqual(self.check()['endpointChecks'],10)
    def test_observed_path_promotion_rejected(self):
        self.env['observedPath']=True
        with self.assertRaises(ValueError):self.check()
    def test_missing_interval_rejected(self):
        self.env['intervals'].pop()
        with self.assertRaises(ValueError):self.check()
    def test_endpoint_outside_rejected(self):
        self.env['intervals'][0]['conditionalUpperUSDT']='100'
        with self.assertRaises(ValueError):self.check()
    def test_cross_resolution_partition_mismatch(self):
        self.five['points'][1]['unassignedNetMtmUSDT']='1'
        with self.assertRaises(ValueError):self.check()
    def test_hidden_residual_rejected(self):
        self.part['points'][2]['unassignedNetMtmUSDT']='1'
        with self.assertRaises(ValueError):self.check()
    def test_nonformal_row_required(self):
        self.part['points'][1]['formalDdAdmissible']=True
        with self.assertRaises(ValueError):self.check()
if __name__=='__main__':unittest.main()
