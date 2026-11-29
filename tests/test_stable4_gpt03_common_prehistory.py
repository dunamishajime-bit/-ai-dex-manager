import unittest
import numpy as np
from scripts.research.stable4_gpt03_common_prehistory import bridge,stitch,START,T,H
class CommonPrehistory(unittest.TestCase):
    def test_bridge_anchor_preserves_volume(self):
        m=np.array([[10.,12.,9.,11.,5.],[11.,13.,10.,12.,7.]])
        h=np.array([[10.,13.,9.,12.,12.,6.]])
        b=h.copy()
        hp,mp,bp=bridge(h,m,b,100.)
        self.assertEqual(mp[-1,3],100.)
        self.assertEqual(hp[-1,3],100.)
        self.assertEqual(bp[-1,3],100.)
        np.testing.assert_array_equal(mp[:,4],m[:,4])
        self.assertEqual(m[-1,3],12.)
    def test_stitch_preserves_common(self):
        p=np.array([[9.,11.,8.,10.,1.]])
        c=np.array([[10.,11.,9.,11.,2.]])
        z=stitch(p,c,T-H,H,(START-T)//H+1)
        np.testing.assert_array_equal(z[1,1:6],c[0])
        self.assertEqual(z[1,0],T)
        with self.assertRaises(ValueError):stitch(p,c+1,T-H,H,(START-T)//H+1)
