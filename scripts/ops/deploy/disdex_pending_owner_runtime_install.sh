#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
fail() { printf 'PENDING_OWNER_RUNTIME_BLOCKED %s\n' "$1" >&2; exit 1; }

stage=$1
patch=$2
digest=$3
mode=$4
[[ $(id -u) == 0 && "$stage" =~ ^/var/lib/disdex/unified-deploy/pending-owner-runtime/[0-9]+$ ]] || fail INVALID_SCOPE
[[ "$patch" =~ ^[a-f0-9]{40}$ && "$digest" =~ ^[a-f0-9]{64}$ && "$mode" =~ ^(preflight|apply)$ ]] || fail INVALID_IDENTITY
[[ -d "$stage" && ! -L "$stage" && $(stat -c '%u:%g:%a' "$stage") == 0:0:700 ]] || fail STAGE_UNTRUSTED
exec 9</var/lib/disdex/unified-deploy/deployment-execution.lock
flock -w 15 9 || fail DEPLOYMENT_LOCK_BUSY

release=/home/deploy/disdex-trading/releases/e6afd90883544bbe9d3a6bf9e13614fa9737c65a
module="$release/lib/disdex-pending-owner-evidence.ts"
base="/etc/systemd/system/disdex-pending-exposure-reconcile.service"
retry="$base.d/zz-failure-retry.conf"
drop="$base.d/zzzz-pinned-v4-ownership-attestation.conf"
payload="$stage/disdex-pending-owner-evidence.ts"
artifact="/etc/disdex/pending-owner-runtime/$patch"
unit=disdex-pending-exposure-reconcile.service

verify_file() {
    local path=$1 metadata=$2 sha=$3
    [[ -f "$path" && ! -L "$path" && $(stat -c '%u:%g:%a' "$path") == "$metadata" ]] || fail FILE_UNTRUSTED
    printf '%s  %s\n' "$sha" "$path" | sha256sum -c -
}
verify_file "$base" 0:0:644 fb13b5ee80faa84ec36e4a658324d7046a8f9a097520a97a3849d4dba3032a26
verify_file "$retry" 0:0:644 04f64462241459b36ce809e28984efaa67ff0cd4d19f3124a5fa9e3c89b8d282
verify_file "$module" 0:1000:444 3546ee6c54cfa015d775ee010188be9be09c907c7885b9f471b8c0677929a188
verify_file "$release/lib/disdex-pending-owned-venue.ts" 0:1000:444 a07e5e5460b39310193ec07c5dd7418003d0e8c570a2e4b5d4725092ed7d65cb
verify_file "$payload" 0:0:400 "$digest"
[[ ! -e "$drop" && ! -L "$drop" && ! -e "$artifact" && ! -L "$artifact" ]] || fail TARGET_ALREADY_EXISTS
systemctl is-active --quiet disdex-pending-exposure-reconcile.timer || fail TIMER_INACTIVE
systemctl show "$unit" -p ExecStart --value | grep -Fq "$release/scripts/ops/deploy/disdex_pending_maintenance.py"
[[ $(systemctl show "$unit" -p User --value) == root ]] || fail SERVICE_SCOPE_CHANGED
echo PENDING_OWNER_RUNTIME_PREFLIGHT_PASS
[[ "$mode" == apply ]] || exit 0

hold=/var/lib/disdex/shared/kill-switch.json
pins=/etc/disdex/runner-pins.json
boot=/var/lib/disdex/unified-deploy/stable4-pinned-boot-restore/plan.json
authority=/var/lib/disdex/unified-deploy/pending-maintenance/committed/e6afd90883544bbe9d3a6bf9e13614fa9737c65a.json
before=$(sha256sum "$hold" "$pins" "$boot" "$authority")
install -d -o root -g root -m 0755 "$artifact"
install -o root -g root -m 0444 "$payload" "$artifact/owner-evidence.ts"
printf '%s  %s\n' "$digest" "$artifact/owner-evidence.ts" >"$artifact/sha256sums"
chmod 0444 "$artifact/sha256sums"

temporary=$(mktemp "${drop%/*}/.pending-owner-runtime.XXXXXXXX")
published=false
rollback() {
    local result=$?
    trap - ERR
    rm -f -- "$temporary"
    if [[ "$published" == true ]]; then
        rm -f -- "$drop"
        systemctl daemon-reload
    fi
    exit "$result"
}
trap rollback ERR
printf '[Service]\nBindReadOnlyPaths=%s:%s\nExecStartPre=/usr/bin/sha256sum --strict --check %s\n' \
    "$artifact/owner-evidence.ts" "$module" "$artifact/sha256sums" >"$temporary"
chmod 0644 "$temporary"
ln -- "$temporary" "$drop"
published=true
rm -- "$temporary"
systemctl daemon-reload
systemctl show "$unit" -p BindReadOnlyPaths --value | grep -Fq "$artifact/owner-evidence.ts"
systemctl is-active --quiet disdex-pending-exposure-reconcile.timer
[[ $(sha256sum "$hold" "$pins" "$boot" "$authority") == "$before" ]]
trap - ERR
printf 'PENDING_OWNER_RUNTIME_INSTALLED patch=%s\n' "$patch"
