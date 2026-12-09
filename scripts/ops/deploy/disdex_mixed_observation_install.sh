#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
stage=${1:?}
source_sha=${2:?}
digest=${3:?}
mode=${4:?}
[[ $(id -u) == 0 && "$stage" =~ ^/var/lib/disdex/unified-deploy/mixed-observation/[0-9]+$ ]]
[[ "$source_sha" =~ ^[0-9a-f]{40}$ && "$digest" =~ ^[0-9a-f]{64}$ ]]
[[ "$mode" == preflight || "$mode" == apply ]]
[[ -d "$stage" && ! -L "$stage" && $(stat -c '%u:%a' "$stage") == 0:700 ]]
program="$stage/disdex-mixed-runner-observation.py"
[[ -f "$program" && ! -L "$program" && $(stat -c '%u' "$program") == 0 ]]
printf '%s  %s\n' "$digest" "$program" | sha256sum -c -
exec 9</var/lib/disdex/unified-deploy/deployment-execution.lock
flock -n 9

watchdog=disdex-runner-watchdog.service
audit=disdex-seven-runner-readonly-audit.service
watchdog_timer=disdex-runner-watchdog.timer
audit_timer=disdex-seven-runner-readonly-audit.timer
watchdog_dropin="/etc/systemd/system/$watchdog.d/~~~~~disdex-mixed-observation.conf"
audit_dropin="/etc/systemd/system/$audit.d/~~~~~disdex-mixed-observation.conf"
artifact="/etc/disdex/mixed-observation/$source_sha"
health=/var/lib/disdex/runner-health/private
hold=/var/lib/disdex/shared/kill-switch.json
pins=/etc/disdex/runner-pins.json
trading=/home/deploy/disdex-trading/current
boot=/var/lib/disdex/unified-deploy/stable4-pinned-boot-restore/plan.json
[[ ! -L "$watchdog_dropin" && ! -L "$audit_dropin" ]]
watchdog_start=$(systemctl show "$watchdog" -p ExecStart --value)
if [[ -e "$watchdog_dropin" || -e "$audit_dropin" ]]; then
    [[ -f "$watchdog_dropin" && -f "$audit_dropin" ]]
    [[ $(stat -c '%u:%a' "$watchdog_dropin") == 0:644 && $(stat -c '%u:%a' "$audit_dropin") == 0:644 ]]
    prior=$(grep -Eo '/etc/disdex/mixed-observation/[0-9a-f]{40}/observe\.py' "$watchdog_dropin")
    [[ -n "$prior" && -f "$prior" && ! -L "$prior" && $(stat -c '%u:%a' "$prior") == 0:444 ]]
    grep -Fq "$prior --publish" <<< "$watchdog_start"
    grep -Fq "$prior" "$audit_dropin"
    systemctl show "$audit" -p ExecStartPost --value | grep -Fq "$prior"
else
    grep -Fq '/disdex-runner-watchdog-current.mjs' <<< "$watchdog_start"
fi
systemctl is-active --quiet "$watchdog_timer"
systemctl is-active --quiet "$audit_timer"
[[ $(stat -c '%u:%a' "$health") == 0:700 ]]
python3 -I -B "$program" > "$stage/preflight.json"
python3 - "$stage/preflight.json" <<'PY'
import json, sys
from pathlib import Path
report = json.loads(Path(sys.argv[1]).read_bytes())
assert len(report["runners"]) == 7 and len(report["guards"]) == 2
assert report["readOnly"] and report["globalHold"]["active"] is True
assert report["globalHold"]["scope"] == "GLOBAL"
# An alert can be correctly monitored. An incomplete process inventory
# cannot establish this particular switch's unaffected-service baseline.
for entry in (*report["runners"].values(), *report["guards"].values()):
    assert entry.get("mainPid", 0) > 0 and entry.get("eligibleUnitCount") == 1
    assert entry.get("activeState") == "active"
    assert entry["status"] not in ("COMPETING_RUNNER_PROCESS", "PROCESS_RELEASE_MISMATCH", "PROCESS_CGROUP_MISMATCH")
print(f"MIXED_OBSERVATION_PREFLIGHT_PASS alerts={report['alertCount']}")
PY
[[ "$mode" == apply ]] || exit 0

hold_before=$(sha256sum "$hold")
pins_before=$(sha256sum "$pins")
boot_before=$(sha256sum "$boot")
trading_before=$(readlink -f "$trading")
if [[ -n ${prior:-} ]]; then
    install -m 0600 "$watchdog_dropin" "$stage/watchdog.before"
    install -m 0600 "$audit_dropin" "$stage/audit.before"
fi
rollback() {
    local rc=$?
    trap - ERR
    if [[ -n ${prior:-} ]]; then
        install -m 0644 "$stage/watchdog.before" "$watchdog_dropin"
        install -m 0644 "$stage/audit.before" "$audit_dropin"
    else
        rm -f -- "$watchdog_dropin" "$audit_dropin"
    fi
    systemctl daemon-reload
    echo MIXED_OBSERVATION_CONFIG_ROLLED_BACK >&2
    exit "$rc"
}
trap rollback ERR
install -d -o root -g root -m 0755 "$artifact" "${watchdog_dropin%/*}" "${audit_dropin%/*}"
install -o root -g root -m 0444 "$program" "$artifact/observe.py"
cat > "$watchdog_dropin" <<EOF
[Service]
EnvironmentFile=
WorkingDirectory=/
ExecStartPre=
ExecStart=
ExecStart=/usr/bin/python3 -I -B $artifact/observe.py --publish
UMask=0077
RestrictAddressFamilies=AF_UNIX
ReadWritePaths=
ReadWritePaths=$health
EOF
cat > "$audit_dropin" <<EOF
[Service]
ExecStartPost=/usr/bin/python3 -I -B $artifact/observe.py
EOF
chmod 0644 "$watchdog_dropin" "$audit_dropin"
systemctl daemon-reload
systemctl show "$watchdog" -p ExecStart --value | grep -Fq "$artifact/observe.py --publish"
systemctl show "$audit" -p ExecStartPost --value | grep -Fq "$artifact/observe.py"
started=$(date +%s%3N)
systemctl start "$watchdog"
systemctl start "$audit"
[[ $(systemctl show "$watchdog" -p Result --value) == success ]]
[[ $(systemctl show "$audit" -p Result --value) == success ]]
systemctl is-active --quiet "$watchdog_timer"
systemctl is-active --quiet "$audit_timer"
python3 - "$stage/preflight.json" "$health/mixed-runtime-observation.json" "$started" <<'PY'
import json, sys
from pathlib import Path
before, after = (json.loads(Path(p).read_bytes()) for p in sys.argv[1:3])
assert after["observedAt"] >= int(sys.argv[3])
for section in ("runners", "guards"):
    for key, entry in before[section].items():
        result = after[section][key]
        for attr in ("serviceUnit", "mainPid", "nRestarts", "sourceSha"):
            assert result[attr] == entry[attr], f"{section}:{key}:{attr}"
assert all(v == 0 for v in after["tradingEffects"].values())
print(f"MIXED_OBSERVATION_SERVICES_VERIFIED runners=7 guards=2 alerts={after['alertCount']}")
PY
[[ $(sha256sum "$hold") == "$hold_before" && $(sha256sum "$pins") == "$pins_before" && $(sha256sum "$boot") == "$boot_before" ]]
[[ $(readlink -f "$trading") == "$trading_before" ]]
trap - ERR
echo "MIXED_OBSERVATION_DEPLOYED source=$source_sha"
