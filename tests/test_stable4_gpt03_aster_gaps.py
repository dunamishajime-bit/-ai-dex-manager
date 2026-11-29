import unittest
from scripts.research.stable4_gpt03_aster_gaps import missing_chunks
class AsterGapContract(unittest.TestCase):
    def test_gap_bounds_and_chunks(self):
        self.assertEqual(list(missing_chunks([0,30],0,60,10,2)),[(10,30),(40,60)])
        self.assertEqual(list(missing_chunks([],0,60,10,2)),[(0,20),(20,40),(40,60)])
