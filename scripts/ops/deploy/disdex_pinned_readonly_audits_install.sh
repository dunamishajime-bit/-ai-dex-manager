#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

fail() {
    printf 'PINNED_READONLY_AUDITS_REJECTED %s\n' "$1" >&2
    exit 1
}

stage=$1
source=$2
digest=$3
mode=$4
[[ $(id -u) == 0 && "$stage" =~ ^/var/lib/disdex/unified-deploy/pinned-readonly-audits/[0-9]+$ ]] || fail INVALID_STAGE_SCOPE
[[ "$source" =~ ^[0-9a-f]{40}$ && "$digest" =~ ^[0-9a-f]{64}$ && "$mode" =~ ^(preflight|apply)$ ]] || fail INVALID_RUN_IDENTITY
[[ -d "$stage" && ! -L "$stage" && $(stat -c '%u:%a' "$stage") == 0:700 ]] || fail UNTRUSTED_STAGE
exec 9</var/lib/disdex/unified-deploy/deployment-execution.lock
flock -w 15 9 || fail PRODUCTION_DEPLOYMENT_LOCK_BUSY

files=(disdex-seven-runner-readonly-audit.py disdex-v4-resident-stop-crosscheck.py disdex-fet-preemption-readiness-guard.py)
units=(disdex-seven-runner-readonly-audit.service disdex-v4-resident-stop-crosscheck.service disdex-fet-preemption-readiness-audit.service)
old=(/opt/disdex-readonly-ops/disdex-seven-runner-readonly-audit.py /usr/local/libexec/disdex-v4-resident-stop-crosscheck.py /usr/local/libexec/disdex-fet-preemption-readiness-guard.py)
old_hashes=(0389f2e3807759d4b78ae3672ce479608209182b40ebeb8053acce830b6560d9 2a63d7a92d7090e6f623d5e4a434f715ebaf39e07c088a56935b300c5c265f2c 1a906addcf3f8ea34239d3c021154548f62b5aad3e26d6b2ba6c3247b50875ae)
options=("" "" "--audit --status-path /var/lib/disdex/shared/fet-preemption-readiness.json")
[[ -f "$stage/SHA256SUMS" && ! -L "$stage/SHA256SUMS" ]]
printf '%s  %s\n' "$digest" "$stage/SHA256SUMS" | sha256sum -c -
for i in "${!files[@]}"; do
    name=${files[i]}
    f="$stage/$name"
    [[ -f "$f" && ! -L "$f" && $(stat -c '%u' "$f") == 0 ]]
    (cd "$stage"; grep -E "^[0-9a-f]{64}  $name$" SHA256SUMS | sha256sum -c -)
    [[ -f "${old[i]}" && ! -L "${old[i]}" && $(stat -c '%u' "${old[i]}") == 0 ]]
    printf '%s  %s\n' "${old_hashes[i]}" "${old[i]}" | sha256sum -c -
    systemctl show "${units[i]}" -p ExecStart --value | grep -Fq "${old[i]}"
    systemctl is-active --quiet "${units[i]%.service}.timer"
done

# FET can correctly report a readiness block while its V52 peer is running.
# The preflight requires a bound process observation even in that case.
python3 -I -B "$stage/${files[0]}" --no-write >"$stage/seven.preflight.json"
python3 -I -B "$stage/${files[1]}" --inspect-only >"$stage/v4.preflight.json"
rc=0
python3 -I -B "$stage/${files[2]}" --audit >"$stage/fet.preflight.json" || rc=$?
[[ $rc == 0 || $rc == 1 ]]
python3 -I -B - "$stage" <<'PY'
import json, sys
from pathlib import Path
base = Path(sys.argv[1])
rows = {name: json.loads((base / (name + ".preflight.json")).read_bytes()) for name in ("seven", "v4", "fet")}
assert rows["seven"]["runnerCount"] == 7 and rows["seven"]["status"] == "PASS"
assert rows["v4"]["readOnly"] is True and rows["v4"]["status"] == "HEALTHY"
assert all(rows["v4"][name] == 0 for name in ("ordersSent", "cancelsSent", "positionChangesSent"))
assert rows["fet"]["v52ProcessStatus"] == "CURRENT"
assert all(rows["fet"][name] == 0 for name in ("ordersSent", "cancelsSent", "killSwitchChanges"))
print("PINNED_READONLY_AUDITS_PREFLIGHT_PASS")
PY
[[ "$mode" == apply ]] || exit 0

artifact="/etc/disdex/pinned-readonly-audits/$source"
[[ ! -e "$artifact" && ! -L "$artifact" ]]
hold=/var/lib/disdex/shared/kill-switch.json
pins=/etc/disdex/runner-pins.json
boot=/var/lib/disdex/unified-deploy/stable4-pinned-boot-restore/plan.json
before=$(sha256sum "$hold" "$pins" "$boot")
created=()
rollback() {
    local result=$?
    trap - ERR
    for file in "${created[@]}"; do rm -f -- "$file"; done
    systemctl daemon-reload
    exit "$result"
}
for unit in "${units[@]}"; do
    prior="/etc/systemd/system/$unit.d/~~~~~~disdex-pinned-readonly-audits.conf"
    [[ ! -e "$prior" && ! -L "$prior" ]]
done
trap rollback ERR
install -d -o root -g root -m 0755 "$artifact"
for i in "${!files[@]}"; do
    program="$artifact/${files[i]}"
    unit=${units[i]}
    install -o root -g root -m 0444 "$stage/${files[i]}" "$program"
    drop="/etc/systemd/system/$unit.d/~~~~~~disdex-pinned-readonly-audits.conf"
    install -d -o root -g root -m 0755 "${drop%/*}"
    created+=("$drop")
    (
        umask 022
        set -o noclobber
        printf '[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I -B %s %s\n' "$program" "${options[i]}" >"$drop"
    )
done
systemctl daemon-reload
for i in "${!units[@]}"; do
    systemctl show "${units[i]}" -p ExecStart --value | grep -Fq "$artifact/${files[i]}"
    systemctl is-active --quiet "${units[i]%.service}.timer"
done
# The regular timers publish the records; do not trigger other production work.
[[ $(sha256sum "$hold" "$pins" "$boot") == "$before" ]]
trap - ERR
echo "PINNED_READONLY_AUDITS_INSTALLED source=$source"
