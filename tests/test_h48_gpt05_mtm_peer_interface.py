"""Synthetic contract tests; no private records or trade replay required."""
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import runpy
import unittest

M = runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts/research/gpt05-h48-mtm-peer-interface-20261205.py'))
join = M['join']

class PeerInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.one = {'formalDdAdmissible':False,'officialAccountObservation':False,'points':[
            {'time':i*60000,'walletUSDT':'100','unrealizedUSDT':str(i),'conditionalEquityUSDT':str(100+i),'positionCount':int(i>0)} for i in range(6)]}
        self.five = {'formalDdAdmissible':False,'officialAccountObservation':False,'points':deepcopy([self.one['points'][0],self.one['points'][5]])}
        self.part = {'formalDdAdmissible':False,'orderAuthority':False,'points':[
            {'time':0,'formalDdAdmissible':False,'accountConditionalEquityUSDT':'100','candidateAndResidualNetMtmUSDT':{},'unassignedNetMtmUSDT':'0'},
            {'time':300000,'formalDdAdmissible':False,'accountConditionalEquityUSDT':'105','candidateAndResidualNetMtmUSDT':{'CANDIDATE:test':'3','UNASSIGNED:test':'2'},'unassignedNetMtmUSDT':'2'}]}
    def check(self):
        return join(self.one,self.five,self.part,Fraction(100),{'CANDIDATE:test','UNASSIGNED:test'},one_count=6,five_count=2,start=0)
    def test_valid_diagnostic(self):
        self.assertEqual(self.check()['nonzeroResidualPoints'],1)
    def test_formal_promotion_rejected(self):
        self.part['formalDdAdmissible']=True
        with self.assertRaises(ValueError):self.check()
    def test_missing_authority_rejected(self):
        del self.one['officialAccountObservation']
        with self.assertRaises(ValueError):self.check()
    def test_row_authority_rejected(self):
        self.part['points'][1]['formalDdAdmissible']=True
        with self.assertRaises(ValueError):self.check()
    def test_wrong_boundary_rejected(self):
        self.part['points'][1]['time']+=1
        with self.assertRaises(ValueError):self.check()
    def test_cross_grid_mismatch_rejected(self):
        self.five['points'][1]['unrealizedUSDT']='6';self.five['points'][1]['conditionalEquityUSDT']='106'
        with self.assertRaises(ValueError):self.check()
    def test_missing_residual_rejected(self):
        del self.part['points'][1]['candidateAndResidualNetMtmUSDT']['UNASSIGNED:test']
        with self.assertRaises(ValueError):self.check()
    def test_hidden_residual_rejected(self):
        self.part['points'][1]['unassignedNetMtmUSDT']='0'
        with self.assertRaises(ValueError):self.check()
    def test_unreviewed_label_rejected(self):
        self.part['points'][1]['candidateAndResidualNetMtmUSDT']={'CANDIDATE:unreviewed':'3','UNASSIGNED:test':'2'}
        with self.assertRaises(ValueError):self.check()
    def test_residual_folded_into_candidate_rejected(self):
        self.part['points'][1]['candidateAndResidualNetMtmUSDT']={'CANDIDATE:test':'5'};self.part['points'][1]['unassignedNetMtmUSDT']='0'
        with self.assertRaises(ValueError):self.check()

if __name__=='__main__':unittest.main()
