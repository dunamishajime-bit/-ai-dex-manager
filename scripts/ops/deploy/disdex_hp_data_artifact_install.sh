#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

readonly source_sha=3c9077d20b310eba64f775f56f330d1237f9dfee
readonly previous_sha=6bd90fcf897b9b5d37b68626624a5a31afc73bb9
readonly service=ai-dex-manager-ui.service
readonly releases=/home/deploy/disdex-trading/ui-releases
readonly selector=/etc/systemd/system/ai-dex-manager-ui.service.d/90-current-ui-release.conf
readonly shared_data=/home/deploy/disdex-ui/shared/data
readonly deployment_lock=/var/lib/disdex/unified-deploy/deployment-execution.lock
readonly hold_path=/var/lib/disdex/shared/kill-switch.json
readonly previous_trading=/home/deploy/disdex-trading/current
readonly stage="${1:?Root-owned staging directory required}"
readonly mode="${2:?preflight or apply required}"
[[ $(id -u) == 0 && "$stage" =~ ^/var/lib/disdex/unified-deploy/hp-data-link/[0-9]+$ ]]
[[ "$mode" == preflight || "$mode" == apply ]]
[[ -d "$stage" && ! -L "$stage" && $(stat -c '%u:%a' "$stage") == 0:700 ]]
exec 9<"$deployment_lock"
flock -n 9 || { echo HP_COMMON_DEPLOYMENT_LOCK_BUSY >&2; exit 1; }
current=$(systemctl show "$service" -p WorkingDirectory --value)
[[ $(systemctl is-active "$service") == active ]]
[[ "$current" == "$releases/"* && -d "$current" && ! -L "$current" ]]
[[ $(tr -d '[:space:]' < "$current/.disdex-release-sha") == "$previous_sha" ]]
[[ -f "$selector" && ! -L "$selector" && $(stat -c '%u:%a' "$selector") == 0:644 ]]
[[ -d "$shared_data" && ! -L "$shared_data" && -L "$current/data" ]]
[[ $(readlink -f "$current/data") == "$shared_data" ]]
trading_before=$(readlink -f "$previous_trading")
hold_before=$(sha256sum "$hold_path")

python3 - "$stage" "$source_sha" "$previous_sha" "$selector" "$current" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

root, source, previous, selector, current = sys.argv[1:]
root = Path(root)
manifest = json.loads((root / "hp-data-link-manifest.json").read_bytes())
assert manifest["schema"] == "disdex-hp-data-only-source/v1"
assert manifest["targetSha"] == source and manifest["previousSha"] == previous
digest = (root / "hp-data-runtime.sha256").read_text().split()[0]
assert hashlib.sha256((root / "hp-data-runtime.tgz").read_bytes()).hexdigest() == digest
lines = Path(selector).read_text().splitlines()
assert lines.count("WorkingDirectory=" + current) == 1
assert sum("DISDEX_UI_RELEASE_SHA=" + previous in line for line in lines) == 1
PY
echo "HP_EXACT_DATA_ARTIFACT_PREFLIGHT_PASS source=$source_sha previous=$previous_sha"
[[ "$mode" == apply ]] || exit 0

release="$releases/ui-hp-data-${source_sha:0:12}-${stage##*/}"
[[ ! -e "$release" && ! -L "$release" ]]
install -d -o deploy -g deploy -m 0755 "$release"
tar --no-same-owner -xzf "$stage/hp-data-runtime.tgz" -C "$release"
[[ $(tr -d '[:space:]' < "$release/.disdex-release-sha") == "$source_sha" ]]
if [[ -d "$release/data" && ! -L "$release/data" ]]; then
    # Next's trace may package read data. Keep it as artifact evidence and
    # attach the existing shared live data exactly as the old release does.
    mv -- "$release/data" "$stage/artifact-data"
fi
[[ ! -e "$release/data" && ! -L "$release/data" ]]
ln -s "$shared_data" "$release/data"
chown -R deploy:deploy "$release"
runuser -u deploy -- node --check "$release/server.js"
cp -a "$selector" "$stage/previous-ui-selector.conf"
rollback() {
    local rc=$?
    trap - ERR
    cp -a "$stage/previous-ui-selector.conf" "$selector"
    systemctl daemon-reload
    systemctl restart "$service"
    echo HP_DATA_UI_SELECTOR_ROLLBACK >&2
    exit "$rc"
}
trap rollback ERR
python3 - "$selector" "$current" "$release" "$previous_sha" "$source_sha" <<'PY'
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
pid=$(systemctl show "$service" -p MainPID --value)
grep -azFxq "DISDEX_UI_RELEASE_SHA=$source_sha" "/proc/$pid/environ"
[[ $(readlink -f "$previous_trading") == "$trading_before" && $(sha256sum "$hold_path") == "$hold_before" ]]
trap - ERR
echo "HP_DATA_ONLY_DEPLOYED source=$source_sha service=$service home=$home owner_probe=$owner"
