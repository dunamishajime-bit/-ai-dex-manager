import importlib.util
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / 'scripts/ops/deploy'
SPEC = importlib.util.spec_from_file_location('renewal_action', DEPLOY / 'disdex_v4_scoped_certification_action.py')
ACTION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ACTION)
READY = 'V4_ISOLATED_READY_FOR_FRESH_SIGNATURE'
DONE = 'V4_ISOLATED_TIME37_CERTIFICATES_PREPARED'


@unittest.skipUnless(os.name == 'posix', 'production pipe selector is verified on Linux CI')
class IsolatedRenewalTransportTests(unittest.TestCase):
    def root_program(self):
        native = (
            "import json,sys\n"
            "print(json.dumps({'status':" + repr(READY) + "}),flush=True)\n"
            "if sys.stdin.buffer.readline().strip()!=b'nextToken':sys.exit(2)\n"
            "print(json.dumps({'status':" + repr(DONE) + "}),flush=True)\n"
        )
        return (
            'import sys,os,json\n'
            'sys.path.insert(0,' + repr(str(DEPLOY)) + ')\n'
            'from disdex_v4_isolated_certification_session import run_isolated_issuer\n'
            "assert sys.stdin.buffer.readline().strip()==b'initialToken'\n"
            'try:\n'
            ' r=run_isolated_issuer([sys.executable,"-c",' + repr(native) + '],cwd=os.getcwd(),env=os.environ.copy(),'
            'stdin=sys.stdin.buffer,emit=lambda v:print(json.dumps(v),flush=True),timeout=5)\n'
            ' print(json.dumps(r),flush=True)\n'
            'except Exception:sys.exit("FIXTURE_FAILED")\n'
        )

    def test_real_two_hop_stdin_handoff_renews_once_then_delivers_receipt(self):
        renew = Mock(return_value='nextToken')
        receipt = ACTION.run_isolated_remote([sys.executable, '-c', self.root_program()],
                                             'initialToken', renew, timeout=10)
        self.assertEqual(receipt, {'status': DONE})
        renew.assert_called_once_with()

    def test_renewal_refusal_closes_transport_without_a_receipt(self):
        renew = Mock(side_effect=ValueError('GOAL_NOT_APPROVED'))
        with self.assertRaisesRegex(ValueError, 'GOAL_NOT_APPROVED'):
            ACTION.run_isolated_remote([sys.executable, '-c', self.root_program()],
                                        'initialToken', renew, timeout=10)

    def test_unknown_request_data_does_not_request_a_signature(self):
        renew = Mock(return_value='nextToken')
        code = 'import json;print(' + repr(json.dumps({'status': READY, 'untrusted': 'private'})) + ',flush=True)'
        with self.assertRaisesRegex(ValueError, 'V4_ISOLATED_REMOTE_SEQUENCE_INVALID'):
            ACTION.run_isolated_remote([sys.executable, '-c', code], 'initialToken', renew, timeout=5)
        renew.assert_not_called()


if __name__ == '__main__':
    unittest.main()
