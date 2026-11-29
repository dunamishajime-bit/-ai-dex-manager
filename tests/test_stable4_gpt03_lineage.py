import unittest
from scripts.research.stable4_gpt03_lineage import exact_or_crlf
class ByteLineage(unittest.TestCase):
    def test_exact_and_crlf_only(self):
        self.assertTrue(exact_or_crlf(b'a\nb\n',b'a\nb\n'))
        self.assertTrue(exact_or_crlf(b'a\r\nb\r\n',b'a\nb\n'))
        self.assertFalse(exact_or_crlf(b'a\r\nb \r\n',b'a\nb\n'))
        self.assertFalse(exact_or_crlf(b'a\r\nb\n',b'a\nb\n'))
        self.assertFalse(exact_or_crlf(b'a\r\r\n',b'a\r\n'))
