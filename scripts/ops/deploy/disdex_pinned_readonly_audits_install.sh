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
predecessor=/etc/disdex/pinned-readonly-audits/565bab0afd57b1499d7e474bbc1e76c279a0fcc7
old_hashes=(672cba42d22d39961ae4eea9b5c4279950ba479336e1595a8de1fd95dced8435 94299b5a073c0b25e08fda962f04a80d9672e6409445cd62d4fa6dd97c98f33f eb84b59b0ff19da75830cd8a6f75a6fa980ce679fe8c9e06b467f180792de30a)
old_drop_hashes=(1ef690b94133cbe1ff6f3d1b726d8233cf20aced6bd48a357c8cf01cd097136f e911d8a313e022e342baf4306192ee61851d82c2571ed8620980e243ba261d91 58abe7926fca99600ec0648b6640e7525c706d82aea3c72a02847f4279ce9451)
drop_suffix='~~~~~~disdex-pinned-readonly-audits.conf'
options=("" "" "--audit --status-path /var/lib/disdex/shared/fet-preemption-readiness.json")
[[ -f "$stage/SHA256SUMS" && ! -L "$stage/SHA256SUMS" ]]
printf '%s  %s\n' "$digest" "$stage/SHA256SUMS" | sha256sum -c -
for i in "${!files[@]}"; do
    name=${files[i]}
    f="$stage/$name"
    [[ -f "$f" && ! -L "$f" && $(stat -c '%u' "$f") == 0 ]]
    (cd "$stage"; grep -E "^[0-9a-f]{64}  $name$" SHA256SUMS | sha256sum -c -)
    old="$predecessor/$name"
    drop="/etc/systemd/system/${units[i]}.d/$drop_suffix"
    [[ -f "$old" && ! -L "$old" && $(stat -c '%u:%g:%a' "$old") == 0:0:444 ]]
    [[ -f "$drop" && ! -L "$drop" && $(stat -c '%u:%g:%a' "$drop") == 0:0:644 ]]
    printf '%s  %s\n' "${old_hashes[i]}" "$old" | sha256sum -c -
    printf '%s  %s\n' "${old_drop_hashes[i]}" "$drop" | sha256sum -c -
    systemctl show "${units[i]}" -p ExecStart --value | grep -Fq "$old"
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
replace_drop() {
    local input=$1 drop=$2 temp
    temp=$(mktemp "${drop%/*}/.disdex-pinned-audit.XXXXXXXX")
    install -o root -g root -m 0644 "$input" "$temp"
    mv -T -- "$temp" "$drop"
}
rollback() {
    local result=$? i drop
    trap - ERR
    for i in "${created[@]}"; do
        drop="/etc/systemd/system/${units[i]}.d/$drop_suffix"
        cmp -s "$stage/$i.next" "$drop" || fail ROLLBACK_CURRENT_OVERRIDE_CHANGED
        replace_drop "$stage/$i.previous" "$drop"
    done
    systemctl daemon-reload
    exit "$result"
}
for i in "${!units[@]}"; do
    drop="/etc/systemd/system/${units[i]}.d/$drop_suffix"
    printf '%s  %s\n' "${old_drop_hashes[i]}" "$drop" | sha256sum -c -
    install -o root -g root -m 0400 "$drop" "$stage/$i.previous"
    printf '[Service]\nExecStart=\nExecStart=/usr/bin/python3 -I -B %s %s\n' \
        "$artifact/${files[i]}" "${options[i]}" >"$stage/$i.next"
done
trap rollback ERR
install -d -o root -g root -m 0755 "$artifact"
for i in "${!units[@]}"; do
    program="$artifact/${files[i]}"
    drop="/etc/systemd/system/${units[i]}.d/$drop_suffix"
    install -o root -g root -m 0444 "$stage/${files[i]}" "$program"
    if ! cmp -s "$stage/$i.previous" "$drop"; then
        printf 'PINNED_READONLY_AUDITS_REJECTED PREDECESSOR_OVERRIDE_CHANGED\n' >&2
        false
    fi
    replace_drop "$stage/$i.next" "$drop"
    created+=("$i")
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
