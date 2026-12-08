"""Hold the existing Runner account lease across a coordinated Root operation."""
from pathlib import Path
import json
import os
import selectors
import subprocess
import time

from disdex_aster_capacity_config_packet import immutable_bytes
import disdex_runner_scoped_order_enable as gate


SHARED_LOCK = Path("/var/lib/disdex/shared/account-order.lock")
LOCK_MODULE = "lib/disdex-account-order-lock.ts"
LOCK_SHA256 = "210818dec8806f20770c5047e8205a626a10218b9f158ba206857fe3da169135"


def lease_program(path, *, maximum_wait_ms=2500):
    gate.require(type(maximum_wait_ms) is int and 2500 <= maximum_wait_ms <= 210000,
                 "CAPACITY_ACCOUNT_LEASE_WAIT_INVALID")
    return (
        r"""
import { createInterface } from 'node:readline';
import { setTimeout as wait } from 'node:timers/promises';
import { FileAccountOrderLock } from './lib/disdex-account-order-lock.ts';
async function main() {
    const run = process.argv[1];
    if (!/^[0-9]{1,20}$/.test(run)) throw Error("LEASE_RUN_INVALID");
    const lock = new FileAccountOrderLock(""" + json.dumps(path.as_posix()) + r""", 120000);
    let lease = null;
    const deadline = Date.now() + """ + str(maximum_wait_ms) + r""";
    for (let attempt = 0; Date.now() < deadline && lease === null; attempt += 1) {
        if (attempt !== 0) await wait(350);
        lease = await lock.acquire("STABLE4_ASTER_CAPACITY:" + run, "ASTER_FUTURES");
    }
    if (!lease) {
        process.stdout.write("BUSY\n");
        return;
    }
    process.stdout.write("ACQUIRED\n");
    const stdin = createInterface({input: process.stdin, crlfDelay: Infinity});
    for await (const command of stdin) {
        if (command === "VERIFY") {
            await lease.renew();
            process.stdout.write("OWNED\n");
        } else if (command === "RELEASE") {
            await lease.document();
            await lease.release();
            stdin.close();
            process.stdout.write("RELEASED\n");
            return;
        } else {
            throw Error("LEASE_COMMAND_INVALID");
        }
    }
    // Closing or losing the operator is not a commit decision. The shared
    // file remains in place for the existing signed expired-lock recovery.
}
main().catch(() => { process.stdout.write("LOST\n"); process.exitCode = 1; });
"""
    )


class LeaseSession:
    def __init__(self, command, *, cwd, acquire_timeout=15):
        self.acquire_timeout = acquire_timeout
        self.proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, bufsize=0)

    def _expect(self, expected, timeout=15):
        with selectors.DefaultSelector() as selector:
            selector.register(self.proc.stdout, selectors.EVENT_READ)
            if not selector.select(timeout):
                raise RuntimeError("CAPACITY_ACCOUNT_LEASE_TIMEOUT")
            response = os.read(self.proc.stdout.fileno(), 128)
        if response == b"BUSY\n":
            raise RuntimeError("CAPACITY_ACCOUNT_LEASE_BUSY")
        if response != expected:
            raise RuntimeError("CAPACITY_ACCOUNT_LEASE_LOST")

    def __enter__(self):
        try:
            self._expect(b"ACQUIRED\n", self.acquire_timeout)
        except BaseException:
            self._close()
            raise
        self.acquired_at_ms = time.time_ns() // 1_000_000
        return self

    def _send(self, command, response):
        try:
            self.proc.stdin.write(command)
        except BrokenPipeError:
            raise RuntimeError("CAPACITY_ACCOUNT_LEASE_LOST") from None
        self._expect(response)

    def assert_held(self):
        self._send(b"VERIFY\n", b"OWNED\n")

    def release(self):
        self._send(b"RELEASE\n", b"RELEASED\n")

    def _close(self):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=3)
        finally:
            self.proc.stdout.close()

    def __exit__(self, *_):
        self._close()


def account_lease(predecessor_v4, run):
    gate.require(os.geteuid() == 0 and gate.SHA_RE.fullmatch(predecessor_v4)
                 and gate.RUN_ID_RE.fullmatch(run), "CAPACITY_ACCOUNT_LEASE_IDENTITY_INVALID")
    release = gate.RELEASE_ROOT / predecessor_v4
    gate.require(immutable_bytes(release / ".disdex-release-sha").decode("ascii").strip() == predecessor_v4,
                 "CAPACITY_ACCOUNT_LEASE_SOURCE_CHANGED")
    immutable_bytes(release / LOCK_MODULE, 0o444, release_digest=LOCK_SHA256)
    tsx = gate._validate_tsx_runtime_for_release(release=release, tsx=release / "node_modules/.bin/tsx")
    return LeaseSession(["/usr/sbin/runuser", "--user", "deploy", "--", str(tsx),
                         "--eval", lease_program(SHARED_LOCK, maximum_wait_ms=210000), run],
                        cwd=release, acquire_timeout=215)
