"""Move the seven Runner services as one cohort under the shared account gate."""
import subprocess

import disdex_stable4_pinned_boot_restore as boot
import disdex_runner_scoped_order_enable as gate


class RunnerCohort:
    def __init__(self, previous, successor, *, scopes=None, deferred_fet_owner_rebind=False):
        before = {row["scope"]: row for row in previous["runners"]}
        after = {row["scope"]: row for row in successor["runners"]}
        selected = frozenset(boot.TAGS if scopes is None else scopes)
        gate.require(len(previous["runners"]) == len(successor["runners"]) == len(boot.TAGS)
                     and before.keys() == after.keys() == boot.TAGS.keys()
                     and selected and selected <= before.keys(),
                     "CAPACITY_COHORT_SCOPE_MISMATCH")
        gate.require(all(after[scope] == before[scope] for scope in before.keys() - selected),
                     "CAPACITY_COHORT_UNRELATED_PEER_CHANGED")
        self.before = {scope: row for scope, row in before.items() if scope in selected}
        self.after = {scope: row for scope, row in after.items() if scope in selected}
        self.deferred_scope = "FET_BRK48_RESIDUAL" if deferred_fet_owner_rebind else None
        if self.deferred_scope:
            gate.require(selected == {self.deferred_scope, "QUALITY102_CAUSAL_V1"},
                         "CAPACITY_FET_OWNER_REBIND_SCOPE_INVALID")
        self.deferred_started = False
        self.patterns = []
        for scope, prior in self.before.items():
            target = self.after[scope]
            for row in (prior, target):
                gate.require(boot.SHA.fullmatch(row["sha"]) and boot.UNIT.fullmatch(row["unit"])
                             and row["unit"].endswith("@" + row["sha"] + ".service"),
                             "CAPACITY_COHORT_UNIT_INVALID:" + scope)
            stem = prior["unit"].split("@", 1)[0]
            if scope == self.deferred_scope:
                gate.require((prior["sha"], prior["unit"], prior["pin"]) ==
                             (target["sha"], target["unit"], target["pin"]),
                             "CAPACITY_FET_OWNER_REBIND_CHANGED_AUTHORITY")
            else:
                gate.require(prior["sha"] != target["sha"] and target["unit"].split("@", 1)[0] == stem,
                         "CAPACITY_COHORT_TRANSITION_INVALID:" + scope)
            self.patterns.append(stem + "@*.service")
        gate.require(len(set(self.patterns)) == len(selected), "CAPACITY_COHORT_UNIT_DUPLICATE")

    def _active(self):
        status = boot.sysctl("list-units", "--plain", "--no-legend",
                             "--state=active,activating,reloading,deactivating", *self.patterns)
        return {line.split()[0] for line in status.splitlines() if line.split()}

    def _inactive(self, rows):
        for scope, row in rows.items():
            value = boot.run_state(row["unit"])
            gate.require(value.get("ActiveState") in {"inactive", "failed"}
                         and value.get("MainPID") == "0", "CAPACITY_COHORT_UNIT_STILL_RUNNING:" + scope)

    def _running(self, rows):
        gate.require(self._active() == {row["unit"] for row in rows.values()}, "CAPACITY_COHORT_ACTIVE_SET_CHANGED")
        for scope, row in rows.items():
            state = boot.run_state(row["unit"])
            gate.require(state.get("ActiveState") == "active" and state.get("SubState") == "running"
                         and state.get("WorkingDirectory") == str(boot.RELEASES / row["sha"])
                         and state.get("NeedDaemonReload") == "no" and int(state.get("MainPID", "0")) > 0,
                         "CAPACITY_COHORT_UNIT_NOT_READY:" + scope)

    def before_is_active(self):
        self._running(self.before)

    def successor_is_inactive(self):
        self._inactive({scope: row for scope, row in self.after.items() if scope != self.deferred_scope})

    def both_are_inactive(self):
        gate.require(not self._active(), "CAPACITY_COHORT_ACTIVE_SET_CHANGED")
        self._inactive(self.before)
        self._inactive(self.after)

    def successor_is_active(self):
        self._running({scope: row for scope, row in self.after.items()
                       if scope != self.deferred_scope or self.deferred_started})
        self._inactive({scope: row for scope, row in self.before.items() if scope != self.deferred_scope})
        if self.deferred_scope and not self.deferred_started:
            self._inactive({self.deferred_scope: self.before[self.deferred_scope]})

    @staticmethod
    def _systemctl(action, rows):
        subprocess.run(["/usr/bin/systemctl", action, *[row["unit"] for row in rows.values()]],
                       check=True, timeout=95, capture_output=True)

    def stop_before(self):
        self._systemctl("stop", self.before)

    def start_successor(self):
        self.both_are_inactive()
        self._systemctl("start", {scope: row for scope, row in self.after.items() if scope != self.deferred_scope})

    def resume_rebound_fet(self):
        gate.require(self.deferred_scope is not None and not self.deferred_started,
                     "CAPACITY_FET_OWNER_REBIND_NOT_PENDING")
        self.successor_is_active()
        self._systemctl("start", {self.deferred_scope: self.after[self.deferred_scope]})
        self.deferred_started = True
        self.successor_is_active()

    def stop_successor(self):
        # Starting a group may fail before loading all seven units. Stop only
        # the exact instances with a live or transitional systemd job.
        active = self._active()
        candidates = {scope: row for scope, row in self.after.items() if row["unit"] in active}
        if candidates:
            self._systemctl("stop", candidates)
        self._inactive(self.after)

    def restore_before(self):
        self.successor_is_inactive()
        self._systemctl("start", self.before)
        self.before_is_active()


def switch_runner_cohort(units, open_lease, *, signed_flat, capture, prepare, verify_cycles, publish,
                         restore, rollback_allowed, rollback_flat=None):
    """Run an already-authorized swap. The caller holds the Root deployment lock."""
    units.before_is_active()
    units.successor_is_inactive()

    def recover(lease, *, restore_files):
        lease.assert_held()
        gate.require(rollback_allowed(), "CAPACITY_COHORT_ROLLBACK_REQUIRES_RECONCILIATION")
        try:
            (rollback_flat or signed_flat)()
        except gate.FlatAccountRequired:
            # A successful signed response proved an occupied venue. Leave the
            # staged topology and authority unchanged, and return the verified
            # coordinator lease so the existing owner's protection can proceed.
            if rollback_flat is not None:
                lease.assert_held()
                gate.require(rollback_allowed(), "CAPACITY_COHORT_ROLLBACK_REQUIRES_RECONCILIATION")
                lease.release()
            raise
        lease.assert_held()
        units.stop_successor()
        if restore_files:
            units.both_are_inactive()
            restore()
        lease.assert_held()
        units.restore_before()
        lease.release()

    with open_lease() as lease:
        try:
            signed_flat()
        except Exception:
            # This attempt has made no changes yet.
            lease.release()
            raise
        lease.assert_held()
        try:
            units.stop_before()
            units.both_are_inactive()
            lease.assert_held()
            capture()
        except BaseException:
            recover(lease, restore_files=True)
            raise
        lease.release()

    try:
        # Owned state migrations and the HYPE journal initializer use the same
        # venue lease themselves. All old units are stopped and both new entry
        # authorities must remain absent during preparation and warmup.
        gate.require(rollback_allowed(), "CAPACITY_COHORT_UNEXPECTED_AUTHORITY")
        prepare()
        gate.require(rollback_allowed(), "CAPACITY_COHORT_UNEXPECTED_AUTHORITY")
        units.start_successor()
        units.successor_is_active()
        verify_cycles()
    except BaseException:
        with open_lease() as lease:
            recover(lease, restore_files=True)
        raise

    with open_lease() as lease:
        try:
            units.successor_is_active()
            signed_flat()
            result = publish(lease)
        except BaseException:
            recover(lease, restore_files=True)
            raise
        if result.get("status") == "CAPACITY_JOINT_AUTHORITY_COMMITTED":
            lease.release()
        else:
            gate.require(result.get("status") == "CAPACITY_JOINT_AUTHORITY_AUDIT_REQUIRED",
                         "CAPACITY_COHORT_UNKNOWN_COMMIT_STATUS")
        return result
