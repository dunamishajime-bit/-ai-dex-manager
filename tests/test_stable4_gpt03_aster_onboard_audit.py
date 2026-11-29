import unittest
from scripts.research.stable4_gpt03_aster_onboard_audit import classify
class OnboardClassification(unittest.TestCase):
    def test_pre_straddling_and_post(self):
        self.assertEqual(classify(0,5,5),"BEFORE_REPORTED_ONBOARD")
        self.assertEqual(classify(5,5,7),"ONBOARD_STRADDLING_BUCKET")
        self.assertEqual(classify(10,5,7),"AFTER_REPORTED_ONBOARD")
        self.assertEqual(classify(5,5,5),"AFTER_REPORTED_ONBOARD")
