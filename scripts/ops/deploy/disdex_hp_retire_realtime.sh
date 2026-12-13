#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

readonly service=ai-dex-manager-ui.service
readonly releases=/home/deploy/disdex-trading/ui-releases
readonly selector=/etc/systemd/system/ai-dex-manager-ui.service.d/90-current-ui-release.conf
readonly shared_data=/home/deploy/disdex-ui/shared/data
readonly deployment_lock=/var/lib/disdex/unified-deploy/deployment-execution.lock
readonly hold_path=/var/lib/disdex/shared/kill-switch.json
readonly previous_trading=/home/deploy/disdex-trading/current
readonly stage="${1:?Root-owned staging directory required}"
readonly mode="${2:?exact apply operation required}"
readonly source_sha=9ef501f93ffb4f8907bd8acd8972e74784396e7d
readonly previous_sha=8a5cbb7db2673527f1da44be95b6d3b411d4fcf7
[[ "$mode" == apply && $(id -u) == 0 && "$stage" =~ ^/var/lib/disdex/unified-deploy/hp-data-link/[0-9]+$ ]]
[[ -d "$stage" && ! -L "$stage" && $(stat -c '%u:%a' "$stage") == 0:700 ]]
for name in hp-data-runtime.tgz hp-data-runtime.sha256 inspect.py; do
    [[ -f "$stage/$name" && ! -L "$stage/$name" && $(stat -c '%u' "$stage/$name") == 0 ]]
done
[[ -e "$deployment_lock" && ! -L "$deployment_lock" ]]
exec 9<"$deployment_lock"
flock -n 9 || { echo HP_COMMON_DEPLOYMENT_LOCK_BUSY >&2; exit 1; }
[[ $(df -Pk "$releases" | awk 'NR==2 {print $4}') -ge 2500000 ]]
current=$(systemctl show "$service" -p WorkingDirectory --value)
[[ $(systemctl is-active "$service") == active ]]
[[ "$current" == "$releases/"* && -d "$current" && ! -L "$current" ]]
[[ $(tr -d '[:space:]' < "$current/.disdex-release-sha") == "$previous_sha" ]]
[[ -f "$selector" && ! -L "$selector" && $(stat -c '%u:%a' "$selector") == 0:644 ]]
[[ -d "$shared_data" && ! -L "$shared_data" && -L "$current/data" ]]
[[ $(readlink -f "$current/data") == "$shared_data" ]]
trading_before=$(readlink -f "$previous_trading")
hold_before=$(sha256sum "$hold_path")

[[ "$current" == "$releases/ui-hp-approval-${previous_sha:0:12}" ]]
old_pid=$(systemctl show "$service" -p MainPID --value)
[[ "$old_pid" =~ ^[1-9][0-9]*$ && "$(readlink -f "/proc/$old_pid/cwd")" == "$current" ]]
# Before any mutations: old source, selector, protected endpoints, release pins and archive contents.
old_hash=$(sha256sum "$selector" | cut -d' ' -f1)
nginx_pid=$(systemctl show nginx.service -p MainPID --value)
[[ "$nginx_pid" =~ ^[1-9][0-9]*$ ]]
for f in /etc/systemd/system/ai-dex-manager-ui.service.d/*.conf; do
    [[ "$f" == "$selector" ]] && continue
    if grep -Eq '^WorkingDirectory=|DISDEX_UI_RELEASE_SHA=' "$f"; then echo EXTRA_RELEASE_SELECTOR; exit 1; fi
done
ionice -c3 nice -n15 python3 -I "$stage/inspect.py" live-pre "$stage" "$current" "$selector"
getcode() { curl -sS --max-time 6 -o /dev/null -w '%{http_code}' "http://127.0.0.1:3001$1"; }
[[ $(getcode /realtime) == 200 && $(getcode /login) == 200 && $(getcode /positions) == 200 && $(getcode /bt-verification) == 200 ]]
[[ $(getcode /api/system/owner-session-probe) == 401 && $(getcode /api/system/realtime-ranking) == 401 ]]
printf 'HP_RETIRE_PRECHECK_OK\n'
release="$releases/ui-hp-approval-${source_sha:0:12}"
[[ ! -e "$release" && ! -L "$release" ]]
mkdir -m 0755 -- "$release"
ionice -c3 nice -n15 tar --no-same-owner -xzf "$stage/hp-data-runtime.tgz" -C "$release"
[[ $(tr -d '[:space:]' < "$release/.disdex-release-sha") == "$source_sha" ]]
if [[ -d "$release/data" && ! -L "$release/data" ]]; then
    # Next's trace may package read data. Keep it as artifact evidence and
    # attach the existing shared live data exactly as the old release does.
    mv -- "$release/data" "$stage/artifact-data"
fi
[[ ! -e "$release/data" && ! -L "$release/data" ]]
ln -s "$shared_data" "$release/data"
chown -hRP deploy:deploy "$release"
runuser -u deploy -- node --check "$release/server.js"
[[ "$old_hash" == "$(sha256sum "$selector" | cut -d' ' -f1)" && ! -e "$stage/previous-ui-selector.conf" ]]
[[ $(systemctl is-active "$service") == active && $(systemctl show "$service" -p MainPID --value) == "$old_pid" ]]
[[ "$(readlink -f "/proc/$old_pid/cwd")" == "$current" && $(systemctl show nginx.service -p MainPID --value) == "$nginx_pid" ]]
cp -a "$selector" "$stage/previous-ui-selector.conf"
rollback() {
    trap - ERR HUP INT TERM
    set +e
    if ! cp -a "$stage/previous-ui-selector.conf" "$selector" || ! systemctl daemon-reload || ! systemctl restart "$service"; then
        echo HP_RETIRE_ROLLBACK_NEEDS_OPERATOR >&2; exit 2
    fi
    for _ in $(seq 1 35); do
        if [[ $(getcode /realtime || true) == 200 && $(getcode /login || true) == 200 && $(getcode /api/system/owner-session-probe || true) == 401 && $(systemctl show "$service" -p WorkingDirectory --value) == "$current" ]]; then
            echo HP_RETIRE_PREVIOUS_VERIFIED >&2; exit 1
        fi
        sleep 1
    done
    echo HP_RETIRE_ROLLBACK_NEEDS_OPERATOR >&2; exit 2
}
trap rollback ERR HUP INT TERM
python3 -I - "$selector" "$current" "$release" "$previous_sha" "$source_sha" <<'PY'
from pathlib import Path
import os
import sys

path, current, release, previous, source = sys.argv[1:]
path = Path(path)
before = path.read_text()
after = before.replace("WorkingDirectory=" + current, "WorkingDirectory=" + release)
after = after.replace("DISDEX_UI_RELEASE_SHA=" + previous, "DISDEX_UI_RELEASE_SHA=" + source)
temp = path.with_suffix(".tmp")
with temp.open("x") as stream:
    stream.write(after)
os.chmod(temp, 0o644)
os.replace(temp, path)
PY
systemctl daemon-reload
systemctl restart "$service"
ready=false
for _ in $(seq 1 35); do
    home=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 4 http://127.0.0.1:3001/ || true)
    owner=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 4 http://127.0.0.1:3001/api/system/owner-session-probe || true)
    if [[ "$home" == 200 && "$owner" == 401 ]] && systemctl is-active --quiet "$service"; then
        ready=true
        break
    fi
    sleep 1
done
[[ "$ready" == true && $(systemctl show "$service" -p WorkingDirectory --value) == "$release" ]]
[[ $(getcode /realtime) == 404 && $(getcode /login) == 200 && $(getcode /positions) == 200 && $(getcode /bt-verification) == 200 ]]
[[ $(getcode /decision-status) == 200 && $(getcode /production-approval) == 200 && $(getcode /api/system/realtime-ranking) == 401 ]]
[[ "$(getcode /api/bt-verification/v4)" == 401 && "$(getcode /api/system/owner-session-probe)" == 401 ]]
[[ $(readlink -f "$release/data") == "$shared_data" && $(systemctl show nginx.service -p MainPID --value) == "$nginx_pid" ]]
pid=$(systemctl show "$service" -p MainPID --value)
grep -azFxq "DISDEX_UI_RELEASE_SHA=$source_sha" "/proc/$pid/environ"
[[ $(readlink -f "$previous_trading") == "$trading_before" && $(sha256sum "$hold_path") == "$hold_before" ]]
[[ "$(readlink -f "/proc/$pid/cwd")" == "$release" ]]
trap - ERR HUP INT TERM
echo "HP_RETIRE_DEPLOYED source=$source_sha service=$service home=$home owner_probe=$owner"
