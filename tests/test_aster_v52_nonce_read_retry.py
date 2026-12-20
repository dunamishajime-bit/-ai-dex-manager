from types import SimpleNamespace
import unittest
from unittest.mock import patch

import disdex_v13d_v11eq_stock_live_engine as engine


class AsterReadNonceRetryTests(unittest.TestCase):
    def setUp(self):
        self.client = engine.AsterClient(live=False)
        self.client._signer = SimpleNamespace(address='0x' + '11' * 20)

    @patch.object(engine.time, 'sleep')
    @patch.object(engine, 'next_aster_signer_nonce')
    def test_signed_read_recovers_once_without_resetting_the_counter(self, nonce, sleep):
        self.client._nonce = 7
        nonce.side_effect = [RuntimeError('ASTER_NONCE_LOCK_BUSY'), 8]
        self.assertEqual(self.client._next_nonce(read_only=True), 8)
        self.assertEqual(self.client._nonce, 8)
        self.assertEqual([call.kwargs['previous'] for call in nonce.call_args_list], [7, 7])
        sleep.assert_called_once_with(0.15)

    @patch.object(engine.time, 'sleep')
    @patch.object(engine, 'next_aster_signer_nonce')
    def test_still_busy_reads_are_bounded_and_order_paths_do_not_retry(self, nonce, sleep):
        nonce.side_effect = RuntimeError('ASTER_NONCE_LOCK_BUSY')
        with self.assertRaisesRegex(RuntimeError, 'ASTER_NONCE_LOCK_BUSY'):
            self.client._signed('GET', '/fapi/v3/balance', {})
        self.assertEqual(nonce.call_count, 2)
        sleep.assert_called_once()
        for method in ('POST', 'DELETE'):
            with self.subTest(method=method):
                nonce.reset_mock()
                sleep.reset_mock()
                with self.assertRaisesRegex(RuntimeError, 'ASTER_NONCE_LOCK_BUSY'):
                    self.client._signed(method, '/fapi/v3/order', {})
                self.assertEqual(nonce.call_count, 1)
                sleep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
