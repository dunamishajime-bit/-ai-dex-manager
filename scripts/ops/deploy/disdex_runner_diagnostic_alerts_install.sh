#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

stage=${1:?}
source=${2:?}
digest=${3:?}
mode=${4:?}
[[ $(id -u) == 0 && "$stage" =~ ^/var/lib/disdex/unified-deploy/runner-diagnostic-alerts/[0-9]+$ ]]
[[ "$source" =~ ^[a-f0-9]{40}$ && "$digest" =~ ^[a-f0-9]{64}$ && "$mode" =~ ^(preflight|apply)$ ]]
[[ -d "$stage" && ! -L "$stage" && $(stat -c '%u:%a' "$stage") == 0:700 ]]
bundle="$stage/runner-health-alert.mjs"
[[ -f "$bundle" && ! -L "$bundle" && $(stat -c '%u' "$bundle") == 0 ]]
printf '%s  %s\n' "$digest" "$bundle" | sha256sum -c -
exec 9</var/lib/disdex/unified-deploy/deployment-execution.lock
flock -w 15 9

unit=disdex-runner-health-alert.service
timer=disdex-runner-health-alert.timer
old=/home/deploy/disdex-trading/releases/53a0be396719f0284af4e11b35c66a4ac7d58f79/scripts/ops/root/disdex-runner-health-alert.ts
dropin="/etc/systemd/system/$unit.d/~~~~~~~disdex-runner-diagnostic-alerts.conf"
state=/var/lib/disdex/runner-health/private/email-alert-state.json
[[ -f "$state" && ! -L "$state" && $(stat -c '%u:%a' "$state") == 0:600 ]]
[[ $(systemctl show "$unit" -p User --value) == root ]]
start=$(systemctl show "$unit" -p ExecStart --value)
prior_dropin="$stage/prior.conf"
if [[ -e "$dropin" || -L "$dropin" ]]; then
  [[ -f "$dropin" && ! -L "$dropin" && $(stat -c '%u:%a' "$dropin") == 0:644 ]]
  # Bind rollback to the installed root-owned alert release, not a superseded SHA.
  prior_root=$(sed -nE 's|^ExecStart=/usr/bin/node (/etc/disdex/runner-diagnostic-alerts/[0-9a-f]{40})/runner-health-alert\.mjs$|\1|p' "$dropin")
  [[ "$prior_root" =~ ^/etc/disdex/runner-diagnostic-alerts/[0-9a-f]{40}$ ]]
  prior_bundle="$prior_root/runner-health-alert.mjs"
  [[ -d "$prior_root" && ! -L "$prior_root" && $(stat -c '%u:%a' "$prior_root") == 0:755 ]]
  [[ -f "$prior_bundle" && ! -L "$prior_bundle" && $(stat -c '%u:%a' "$prior_bundle") == 0:444 ]]
  [[ "$start" == *"$prior_bundle"* ]]
  cmp -s "$dropin" <(printf '[Service]\nExecStart=\nExecStart=/usr/bin/node %s/runner-health-alert.mjs\n' "$prior_root")
  install -o root -g root -m 0600 "$dropin" "$prior_dropin"
else
  [[ "$start" == *"$old"* ]]
fi
systemctl is-active --quiet "$timer"
result=$(/usr/bin/node "$bundle" --inspect-only)
python3 -I -B -c 'import json,sys; x=json.loads(sys.argv[1]); assert x["status"]=="RUNNER_DIAGNOSTIC_ALERT_PREFLIGHT_PASS" and x["runners"]==7 and x["emailsSent"]==0' "$result"
echo "$result"
[[ "$mode" == apply ]] || exit 0

hold=/var/lib/disdex/shared/kill-switch.json
boot=/var/lib/disdex/unified-deploy/stable4-pinned-boot-restore/plan.json
pins=/etc/disdex/runner-pins.json
before=$(sha256sum "$hold" "$boot" "$pins")
root="/etc/disdex/runner-diagnostic-alerts/$source"
[[ ! -e "$root" && ! -L "$root" ]]
install -d -o root -g root -m 0755 "$root"
install -o root -g root -m 0444 "$bundle" "$root/runner-health-alert.mjs"
next_dropin=$(mktemp "$dropin.XXXXXXXX")
rollback() {
    rc=$?
    trap - ERR
    if [[ -f "$prior_dropin" ]]; then
      install -o root -g root -m 0644 "$prior_dropin" "$next_dropin"
      mv -fT -- "$next_dropin" "$dropin"
    else
      rm -f -- "$next_dropin" "$dropin"
    fi
    systemctl daemon-reload
    exit "$rc"
}
trap rollback ERR
printf '[Service]\nExecStart=\nExecStart=/usr/bin/node %s/runner-health-alert.mjs\n' "$root" >"$next_dropin"
chmod 0644 "$next_dropin"
mv -fT -- "$next_dropin" "$dropin"
systemctl daemon-reload
systemctl is-active --quiet "$timer"
start=$(systemctl show "$unit" -p ExecStart --value)
[[ "$start" == *"$root/runner-health-alert.mjs"* ]]
[[ $(sha256sum "$hold" "$boot" "$pins") == "$before" ]]
trap - ERR
printf 'RUNNER_DIAGNOSTIC_ALERTS_APPLIED source=%s\n' "$source"
