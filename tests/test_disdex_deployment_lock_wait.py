import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/ops/deploy'))
from disdex_owner_approval import acquire_deployment_lock


@unittest.skipUnless(os.name == 'posix', 'real kernel flock is checked on Linux CI')
class DeploymentLockWaitTests(unittest.TestCase):
    def test_waits_for_the_real_reader_without_unlinking_or_stealing(self):
        import fcntl
        with tempfile.TemporaryFile() as holder:
            # A separate open description must contend even in this process.
            fd = os.open('/proc/self/fd/' + str(holder.fileno()), os.O_RDONLY)
            try:
                fcntl.flock(holder.fileno(), fcntl.LOCK_SH)
                timer = threading.Timer(.25, lambda: fcntl.flock(holder.fileno(), fcntl.LOCK_UN))
                timer.start()
                start = time.monotonic()
                acquire_deployment_lock(fd, timeout=2)
                self.assertGreaterEqual(time.monotonic() - start, .2)
                timer.join()
            finally:
                os.close(fd)

    def test_shared_observation_keeps_maintenance_running_and_blocks_mutators(self):
        import fcntl
        with tempfile.TemporaryFile() as holder:
            others = [os.open('/proc/self/fd/' + str(holder.fileno()), os.O_RDONLY) for _ in range(2)]
            try:
                acquire_deployment_lock(holder.fileno(), shared=True)
                acquire_deployment_lock(others[0], shared=True, timeout=.1)
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(others[1], fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                for fd in others:
                    os.close(fd)

    def test_timeout_leaves_the_existing_reader_locked(self):
        import fcntl
        with tempfile.TemporaryFile() as holder:
            others = [os.open('/proc/self/fd/' + str(holder.fileno()), os.O_RDONLY) for _ in range(2)]
            try:
                acquire_deployment_lock(holder.fileno(), shared=True)
                with self.assertRaisesRegex(TimeoutError, 'DISDEX_DEPLOYMENT_LOCK_BUSY'):
                    acquire_deployment_lock(others[0], timeout=.03)
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(others[1], fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                for fd in others:
                    os.close(fd)


if __name__ == '__main__':
    unittest.main()
