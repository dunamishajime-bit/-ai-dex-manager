#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
readonly candidate=3c9077d20b310eba64f775f56f330d1237f9dfee
readonly transport=7688ed7c93a1918d8b44837339b7da5584a868f5
readonly release="/home/deploy/disdex-trading/releases/$transport"
readonly service=aster-trade-history-git-sync.service
readonly timer=aster-trade-history-git-sync.timer
readonly control=/etc/systemd/system
readonly snapshot=/home/deploy/ai-dex-manager/data/trade-history-git.json
readonly stage="${1:?Root-owned staging directory required}"
readonly mode="${2:?history-preflight or history-apply required}"
readonly hold=/var/lib/disdex/shared/kill-switch.json
readonly arm="/etc/disdex/hp-data-link/$candidate/${stage##*/}"
readonly service_dropin="$control/$service.d/~~~~hp-data-link-worker.conf"
readonly timer_dropin="$control/$timer.d/~~~~hp-data-link-interval.conf"
[[ $(id -u) == 0 && "$stage" =~ ^/var/lib/disdex/unified-deploy/hp-data-link/[0-9]+$ ]]
[[ "$mode" == history-preflight || "$mode" == history-apply ]]
[[ -d "$stage" && ! -L "$stage" && $(stat -c '%u:%a' "$stage") == 0:700 ]]
exec 9</var/lib/disdex/unified-deploy/deployment-execution.lock
flock -n 9 || { echo HP_COMMON_DEPLOYMENT_LOCK_BUSY >&2; exit 1; }
[[ $(systemctl show "$service" -p WorkingDirectory --value) == "$release" ]]
[[ $(systemctl show "$service" -p User --value) == deploy ]]
[[ $(systemctl show "$service" -p Group --value) == deploy ]]
[[ $(cat "$release/.disdex-release-sha") == "$transport" ]]
systemctl show "$service" -p ExecStart --value | grep -Fq "$release/node_modules/.bin/tsx scripts/disdex-aster-trade-history-git-sync.ts"
systemctl is-active --quiet "$timer"
[[ ! -e "$arm" && ! -L "$arm" && ! -e "$service_dropin" && ! -L "$service_dropin" && ! -e "$timer_dropin" && ! -L "$timer_dropin" ]]
python3 - "$stage" "$candidate" "$transport" <<'PY'
import hashlib, json, sys
from pathlib import Path

stage, candidate, transport = sys.argv[1:]
root = Path(stage)
manifest = json.loads((root / "history-worker-manifest.json").read_bytes())
assert manifest["schema"] == "disdex-hp-history-worker/v1"
assert manifest["candidateSha"] == candidate and manifest["transportBaseSha"] == transport
assert manifest["transportSourceUnchanged"] and manifest["dependencyManifestsUnchanged"]
assert {row["path"] for row in manifest["overlays"]} == {
    "lib/disdex-aster-trade-history-sync.ts", "lib/aster-official-history-snapshot.ts"}
assert hashlib.sha256((root / "history-sync.cjs").read_bytes()).hexdigest() == manifest["bundleSha256"]
PY
node --check "$stage/history-sync.cjs"
echo "HP_HISTORY_ARTIFACT_PREFLIGHT_PASS candidate=$candidate transport=$transport"
[[ "$mode" == history-apply ]] || exit 0

hold_before=$(sha256sum "$hold")
trading_before=$(readlink -f /home/deploy/disdex-trading/current)
rollback() {
    local rc=$?
    trap - ERR
    rm -f -- "$service_dropin" "$timer_dropin"
    systemctl daemon-reload
    systemctl restart "$timer"
    echo HP_HISTORY_WORKER_CONFIG_ROLLED_BACK >&2
    exit "$rc"
}
trap rollback ERR
systemctl stop "$timer"
[[ $(systemctl show "$service" -p ActiveState --value) == inactive ]]
install -d -o root -g root -m 0755 "$arm" "$control/$service.d" "$control/$timer.d"
install -o root -g root -m 0444 "$stage/history-sync.cjs" "$arm/history-sync.cjs"
printf '[Service]\nExecStart=\nExecStart=/usr/bin/node %s/history-sync.cjs\n' "$arm" > "$service_dropin"
printf '[Timer]\nOnUnitActiveSec=\nOnBootSec=3min\nOnUnitActiveSec=5min\nRandomizedDelaySec=30s\n' > "$timer_dropin"
chmod 0644 "$service_dropin" "$timer_dropin"
systemctl daemon-reload
systemctl show "$service" -p ExecStart --value | grep -Fq "/usr/bin/node $arm/history-sync.cjs"
started=$(date +%s)
systemctl start "$service"
[[ $(systemctl show "$service" -p Result --value) == success ]]
python3 - "$snapshot" "$started" <<'PY'
from datetime import datetime
import json, sys
from pathlib import Path
row = json.loads(Path(sys.argv[1]).read_bytes())
stamp = datetime.fromisoformat(row["generatedAt"].replace("Z", "+00:00")).timestamp()
assert stamp >= int(sys.argv[2]) and isinstance(row["entries"], list)
print(json.dumps({"status": "HP_OFFICIAL_HISTORY_FRESH", "generatedAt": row["generatedAt"], "rows": len(row["entries"])}))
PY
systemctl start "$timer"
systemctl is-active --quiet "$timer"
systemctl show "$timer" -p TimersMonotonic --value | grep -Fq 'OnUnitActiveUSec=5min'
[[ $(systemctl show "$timer" -p RandomizedDelayUSec --value) == 30s ]]
[[ $(sha256sum "$hold") == "$hold_before" && $(readlink -f /home/deploy/disdex-trading/current) == "$trading_before" ]]
trap - ERR
echo "HP_HISTORY_WORKER_APPLIED candidate=$candidate transport=$transport"
