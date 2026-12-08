import io
import unittest
from urllib.error import HTTPError

from disdex_aster_capacity_root_action import bridge_failure_reason


class BridgeFailureTests(unittest.TestCase):
    def error(self, status, body):
        return HTTPError('https://example.invalid', status, 'error', {}, io.BytesIO(body))

    def test_records_fixed_attestation_code_without_printing_response_body(self):
        error = self.error(409, b'{"error":"GOAL_GITHUB_ATTESTATION_UNAVAILABLE","token":"PRIVATE"}')
        self.assertEqual(bridge_failure_reason(error),
                         'CAPACITY_BRIDGE_GOAL_GITHUB_ATTESTATION_UNAVAILABLE')

    def test_records_approval_store_contention(self):
        error = self.error(409, b'{"error":"APPROVAL_STORE_BUSY_FAIL_CLOSED"}')
        self.assertEqual(bridge_failure_reason(error),
                         'CAPACITY_BRIDGE_APPROVAL_STORE_BUSY_FAIL_CLOSED')

    def test_arbitrary_messages_and_non_json_are_reduced_to_status(self):
        for body in (b'{"error":"secret text with token"}', b'<html>private</html>',
                     b'{"error":"PRIVATE_TOKEN_VALUE"}', b'[]'):
            with self.subTest(body=body):
                self.assertEqual(bridge_failure_reason(self.error(502, body)), 'CAPACITY_BRIDGE_HTTP_502')


if __name__ == '__main__':
    unittest.main()
