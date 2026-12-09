#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
fail() { printf 'V4_EVIDENCE_RETRY_BLOCKED %s\n' "$1" >&2; exit 1; }
stage=$1
digest=$2
mode=$3
[[ $(id -u) == 0 && "$stage" =~ ^/var/lib/disdex/unified-deploy/v4-evidence-budget-retry/[0-9]+$ ]] || fail INVALID_SCOPE
[[ "$digest" =~ ^[a-f0-9]{64}$ && "$mode" =~ ^(preflight|apply)$ ]] || fail INVALID_IDENTITY
[[ -d "$stage" && ! -L "$stage" && $(stat -c '%u:%g:%a' "$stage") == 0:0:700 ]] || fail STAGE_UNTRUSTED
exec 9</var/lib/disdex/unified-deploy/deployment-execution.lock
flock -w 15 9 || fail DEPLOYMENT_LOCK_BUSY
source=feb2a1de035ec3f504049398876c28ccef6136f4
unit="disdex-v4-dynamic-evidence-refresh@$source.service"
timer="disdex-v4-dynamic-evidence-refresh@$source.timer"
base="/etc/systemd/system/$unit"
drop="$base.d/zz-disdex-local-budget-retry.conf"
payload="$stage/retry.py"
release="/home/deploy/disdex-trading/releases/$source"
program="$release/scripts/ops/root/disdex-v4-dynamic-evidence-refresh.ts"
artifact="/etc/disdex/v4-evidence-budget-retry/$digest"

[[ -f "$base" && ! -L "$base" && $(stat -c '%u:%g:%a' "$base") == 0:0:444 ]] || fail UNIT_UNTRUSTED
[[ -f "$payload" && ! -L "$payload" && $(stat -c '%u:%g:%a' "$payload") == 0:0:400 ]] || fail STAGE_UNTRUSTED
[[ $(systemctl show "$unit" -p DropInPaths --value) == "" && ! -e "$drop" && ! -L "$drop" ]] || fail UNRECOGNIZED_SERVICE_OVERRIDE
printf '%s  %s\n' 10a710f46e2c0323023e797ae5938101e146d4646c174f99447963b2e9c1f045 "$base" | sha256sum -c -
printf '%s  %s\n' 969d8621b6d054216dd90c63905e78b1d664b0369e2eb4f3f8d6ba882e4b46f5 "$program" | sha256sum -c -
printf '%s  %s\n' "$digest" "$payload" | sha256sum -c -
systemctl is-active --quiet "$timer"
echo V4_EVIDENCE_RETRY_PREFLIGHT_PASS
[[ "$mode" == apply ]] || exit 0

hold=/var/lib/disdex/shared/kill-switch.json
lease="/var/lib/disdex/unified-deploy/refresh-leases/v4/$source.json"
permit="/etc/disdex/runner-order-enable/V12_V4/$source.order-enable.json"
boot=/var/lib/disdex/unified-deploy/stable4-pinned-boot-restore/plan.json
before=$(sha256sum "$hold" "$lease" "$permit" "$boot")
[[ ! -e "$artifact" && ! -L "$artifact" ]] || fail ARTIFACT_EXISTS
install -d -o root -g root -m 0755 "$artifact" "$base.d"
install -o root -g root -m 0444 "$payload" "$artifact/retry.py"
printf '%s  %s\n' "$digest" "$artifact/retry.py" >"$artifact/sha256sums"
chmod 0444 "$artifact/sha256sums"

tmp=$(mktemp "$base.d/.v4-retry.XXXXXXXX")
published=false
rollback() {
    local result=$?
    trap - ERR
    rm -f -- "$tmp"
    if [[ "$published" == true ]]; then
        rm -f -- "$drop"
        systemctl daemon-reload
    fi
    exit "$result"
}
trap rollback ERR
printf '[Service]\nExecStart=\nExecStart=/usr/bin/flock -n /run/disdex-v4-evidence-refresh/refresh.lock /usr/bin/python3 -I -B %s\nExecStartPre=/usr/bin/sha256sum --strict --check %s\n' \
    "$artifact/retry.py" "$artifact/sha256sums" >"$tmp"
chmod 0644 "$tmp"
ln -- "$tmp" "$drop"
published=true
rm -- "$tmp"
systemctl daemon-reload
systemctl show "$unit" -p ExecStart --value | grep -Fq "$artifact/retry.py"
systemctl is-active --quiet "$timer"
[[ $(sha256sum "$hold" "$lease" "$permit" "$boot") == "$before" ]]
trap - ERR
printf 'V4_EVIDENCE_RETRY_INSTALLED source=%s\n' "$source"
