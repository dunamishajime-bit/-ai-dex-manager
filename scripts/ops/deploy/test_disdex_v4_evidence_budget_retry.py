import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).parent))
import disdex_v4_evidence_budget_retry as retry


def blocked(reason, effects=retry.COUNTERS):
    return subprocess.CompletedProcess([],1,"",json.dumps({
        "status":"V4_DYNAMIC_EVIDENCE_REFRESH_BLOCKED","reason":reason,"readOnly":True,
        "authorizesTrading":False,"tradingEffects":effects,
    }))


class BudgetRetryTest(unittest.TestCase):
    def test_h48_certificate_reader_refreshes_its_exact_read_only_lease(self):
        source = "df6aee89bf0243cef89ee741a53858129a9647ec"
        success = subprocess.CompletedProcess([], 0, "ok", "")
        run, sleep = Mock(return_value=success), Mock()
        self.assertIs(retry.run_refresh(run, sleep, lambda: 0, source=source), success)
        command = run.call_args.args[0]
        self.assertEqual(Path(command[2]).parts[-4:], ("scripts", "ops", "root", "disdex-v4-dynamic-evidence-refresh.ts"))
        self.assertEqual(command[3:], ["--sha", source, "--apply", "--lease",
                                      f"/var/lib/disdex/unified-deploy/refresh-leases/v4/{source}.json"])
        self.assertEqual(run.call_args.kwargs["cwd"].name, source)
        sleep.assert_not_called()

    def test_recovered_release_retries_only_its_read_only_collector(self):
        source = "c2ba5e184b37fb191dda508ca64a27b815f8dd49"
        accepted = subprocess.CompletedProcess([], 0, "ok", "")
        run = Mock(side_effect=[blocked("ASTER_GLOBAL_RATE_BUDGET_SATURATED:4156"), accepted])
        sleep = Mock()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIs(retry.run_refresh(run, sleep, lambda: 0, source=source), accepted)
        sleep.assert_called_once_with(4.856)
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertEqual(call.args[0][-5:], ["--sha", source, "--apply", "--lease",
                                                f"/var/lib/disdex/unified-deploy/refresh-leases/v4/{source}.json"])
            self.assertEqual(call.kwargs["cwd"].name, source)
        with self.assertRaisesRegex(ValueError, "V4_EVIDENCE_RETRY_SOURCE_INVALID"):
            retry.run_refresh(run, sleep, lambda: 0, source="0" * 40)
        self.assertEqual(run.call_count, 2)

    def test_entry_roundtrip_refresh_accepts_the_exact_live_candidate(self):
        source = "24d3bd0ccc739e02a01a1e9c1794aed7f77c1572"
        success = subprocess.CompletedProcess([], 0, "ok", "")
        run = Mock(side_effect=[blocked("ASTER_GLOBAL_RATE_BUDGET_SATURATED:4000"), success])
        sleep = Mock()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIs(retry.run_refresh(run, sleep, lambda: 0, source=source), success)
        sleep.assert_called_once_with(4.7)
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertEqual(call.args[0][3:], ["--sha", source, "--apply", "--lease",
                                                f"/var/lib/disdex/unified-deploy/refresh-leases/v4/{source}.json"])
            self.assertEqual(call.kwargs["cwd"].name, source)

    def test_retries_local_deferral_then_returns_normal_result(self):
        success = subprocess.CompletedProcess([],0,"ok","")
        run = Mock(side_effect=[blocked("ASTER_GLOBAL_RATE_BUDGET_SATURATED:4000"),success])
        sleep = Mock()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIs(retry.run_refresh(run,sleep,lambda:0),success)
        sleep.assert_called_once_with(4.7)
        self.assertEqual(run.call_count,2)

    def test_writes_unknown_results_and_venue_rejections_never_retry(self):
        for failure in (blocked("HTTP 429"), blocked("V4_DYNAMIC_REFRESH_PENDING_EXPOSURE_STALE"),
                        blocked("ASTER_GLOBAL_RATE_BUDGET_SATURATED:9000"),
                        blocked("ASTER_GLOBAL_RATE_BUDGET_SATURATED:4000",{"ordersSent":1})):
            run, sleep = Mock(return_value=failure), Mock()
            self.assertIs(retry.run_refresh(run,sleep,lambda:0),failure)
            run.assert_called_once()
            sleep.assert_not_called()

    def test_at_most_three_attempts(self):
        failure=blocked("ASTER_GLOBAL_RATE_BUDGET_SATURATED:4000")
        run,sleep=Mock(return_value=failure),Mock()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIs(retry.run_refresh(run,sleep,lambda:0),failure)
        self.assertEqual(run.call_count,3)
        self.assertEqual(sleep.call_count,2)


if __name__ == "__main__":
    unittest.main()
