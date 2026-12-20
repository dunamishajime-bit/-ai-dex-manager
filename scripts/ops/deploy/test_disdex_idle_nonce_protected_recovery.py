import copy
import hashlib
import unittest
from unittest.mock import patch

import disdex_idle_nonce_protected_recovery as recovery


STOP = 'v12-v4-existing-stop'
PLAN = {'stopIdSha256': hashlib.sha256(STOP.encode()).hexdigest(),
        'position': {'symbol': 'INJUSDT', 'quantity': '3.5', 'side': 'LONG'}}
LEDGER = {
    'releaseSha': recovery.V4_SOURCE,
    'state': {'legs': {'owned': {'qty': 3.5, 'status': 'OPEN',
                                  'candidate': {'symbol': 'INJUSDT', 'effectiveSide': 'LONG'}}}},
    'protections': {'owned': {'phase': 'STOP_CONFIRMED', 'protectedQty': 3.5, 'stopClientOrderId': STOP}},
    'intents': {STOP: {'legId': 'owned', 'stage': 'ACKNOWLEDGED', 'action': 'STOP'}},
}
READ = {
    'at': 1000,
    'positions': [{'symbol': 'INJUSDT', 'positionAmt': '3.5', 'positionSide': 'BOTH'}],
    'orders': [{'symbol': 'INJUSDT', 'clientOrderId': STOP, 'origQty': '3.5', 'reduceOnly': True,
                'side': 'SELL', 'type': 'STOP_MARKET', 'status': 'NEW', 'stopPrice': '4.68', 'executedQty': '0'}],
}


class ProtectedRecoveryTests(unittest.TestCase):
    def test_proves_exact_foreign_v4_position_and_existing_stop(self):
        proof = recovery.signed_protection(READ, LEDGER, PLAN, 1050)
        self.assertEqual(proof['stopIdSha256'], PLAN['stopIdSha256'])
        self.assertEqual(proof['trigger'], '4.68')

    def test_refuses_an_unsettled_intent(self):
        ledger = copy.deepcopy(LEDGER)
        ledger['intents']['other'] = {'stage': 'PLANNED', 'action': 'ENTRY'}
        with self.assertRaisesRegex(ValueError, 'STOP_PROOF_FAILED'):
            recovery.signed_protection(READ, ledger, PLAN, 1050)

    def test_rejects_stop_replacement_side_or_partial_fill(self):
        for changes in ({'clientOrderId': 'replacement'}, {'origQty': '3.4'}, {'side': 'BUY'},
                        {'reduceOnly': False}, {'executedQty': '0.1'}):
            with self.subTest(changes=changes):
                read = copy.deepcopy(READ)
                read['orders'][0].update(changes)
                with self.assertRaisesRegex(ValueError, 'STOP_PROOF_FAILED'):
                    recovery.signed_protection(read, LEDGER, PLAN, 1050)

    def test_rejects_a_flat_account_or_extra_order(self):
        for update in ({'positions': []}, {'orders': READ['orders'] * 2}):
            with self.subTest(update=update):
                with self.assertRaisesRegex(ValueError, 'POSITION_SET_CHANGED'):
                    recovery.signed_protection({**READ, **update}, LEDGER, PLAN, 1050)

    def test_flat_review_validation_does_not_clear_any_other_reason(self):
        initial = {'schema': 'disdex-idle-priority-state/v2', 'runtimeSha': recovery.SOURCE,
                   'positions': [], 'pending': None, 'manualReview': recovery.REVIEW}
        residual = {'schema': 'disdex-idle-residual-long-state/v1', 'runtimeSha': recovery.SOURCE,
                    'position': None, 'pending': None, 'manualReview': None}
        with patch.object(recovery, 'read_deploy_state', side_effect=[({}, b'', initial), ({}, b'', residual)]):
            self.assertEqual(recovery.flat_idle(True)[2], initial)
        for fields in ({'manualReview': 'UNKNOWN_SEND'}, {'pending': {'action': 'ENTRY'}},
                       {'positions': [{'symbol': 'DOTUSDT'}]}):
            with self.subTest(fields=fields), patch.object(recovery, 'read_deploy_state',
                    side_effect=[({}, b'', {**initial, **fields}), ({}, b'', residual)]):
                with self.assertRaisesRegex(ValueError, 'NOT_EXACT_FLAT'):
                    recovery.flat_idle(True)


if __name__ == '__main__':
    unittest.main()
