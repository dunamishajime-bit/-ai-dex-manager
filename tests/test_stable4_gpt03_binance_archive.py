import unittest
from scripts.research.stable4_gpt03_binance_archive import months,checksum_text
class ArchiveContract(unittest.TestCase):
    def test_month_window(self):
        self.assertEqual(len(list(months(2025,3))),19)
        self.assertEqual(len(list(months(2025,9))),13)
        self.assertEqual(list(months(2025,9))[-1],"2026-09")
    def test_checksum_strict(self):
        self.assertEqual(checksum_text("a"*64+"  a.zip","a.zip"),"a"*64)
        with self.assertRaises(ValueError):checksum_text("a"*64+"  b.zip","a.zip")
        with self.assertRaises(ValueError):checksum_text("xyz a.zip","a.zip")
