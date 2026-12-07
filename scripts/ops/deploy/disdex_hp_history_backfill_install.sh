#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

readonly stage="${1:?Root-owned staging directory required}"
readonly mode="${2:?history-detail-preflight or history-detail-apply required}"
readonly transport=/home/deploy/disdex-trading/releases/7688ed7c93a1918d8b44837339b7da5584a868f5
readonly worker=aster-trade-history-git-sync.service
readonly timer=aster-trade-history-git-sync.timer
readonly snapshot=/home/deploy/ai-dex-manager/data/trade-history-git.json
readonly sync_status=/home/deploy/ai-dex-manager/data/trade-history-git-sync-status.json
readonly hold=/var/lib/disdex/shared/kill-switch.json
readonly budget=/var/lib/disdex/shared/aster-rate-budget.json

[[ $(id -u) == 0 && "$stage" =~ ^/var/lib/disdex/unified-deploy/hp-data-link/[0-9]+$ ]]
[[ -d "$stage" && ! -L "$stage" && $(stat -c '%u:%a' "$stage") == 0:700 ]]
[[ "$mode" == history-detail-preflight || "$mode" == history-detail-apply ]]
exec 9</var/lib/disdex/unified-deploy/deployment-execution.lock
flock -n 9 || { echo HP_COMMON_DEPLOYMENT_LOCK_BUSY >&2; exit 1; }
[[ $(systemctl show "$worker" -p WorkingDirectory --value) == "$transport" ]]
[[ $(systemctl show "$worker" -p User --value) == deploy && $(systemctl show "$worker" -p Group --value) == deploy ]]
for path in "$snapshot" "$sync_status"; do
    [[ -f "$path" && ! -L "$path" && $(stat -c '%U' "$path") == deploy ]]
done
systemctl is-active --quiet "$timer"
readonly env_ui=/etc/disdex/ai-dex-manager-ui.env
readonly env_aster=/etc/disdex/disdex-v12-aster-credentials.env
readonly env_q102=/etc/disdex/disdex-quality102-causal-v1.env
for path in "$env_ui" "$env_aster" "$env_q102"; do
    [[ -f "$path" && ! -L "$path" ]]
    systemctl show "$worker" -p EnvironmentFiles --value | grep -Fq "$path (ignore_errors=no)"
done
expected=$(cat "$stage/history-backfill.sha256")
[[ "$expected" =~ ^[a-f0-9]{64}$ ]]
actual=$(sha256sum "$stage/history-backfill.cjs")
[[ "${actual%% *}" == "$expected" ]]
/usr/bin/node --check "$stage/history-backfill.cjs"
echo HP_OFFICIAL_HISTORY_BACKFILL_PREFLIGHT_PASS
[[ "$mode" == history-detail-apply ]] || exit 0

hold_before=$(sha256sum "$hold")
trading_before=$(readlink -f /home/deploy/disdex-trading/current)
archived=false
published=false
finish() {
    local rc=$?
    trap - EXIT
    if [[ "$archived" == true && "$published" == false ]]; then
        for path in "$snapshot" "$sync_status"; do
            local temporary
            temporary=$(mktemp "${path}.backfill-rollback.XXXXXX")
            cp -a -- "$stage/before-${path##*/}" "$temporary"
            mv -fT -- "$temporary" "$path"
        done
        echo HP_OFFICIAL_HISTORY_BACKFILL_RESTORED >&2
    fi
    systemctl start "$timer" || rc=1
    exit "$rc"
}
trap finish EXIT
systemctl stop "$timer"
for _ in $(seq 1 40); do
    state=$(systemctl show "$worker" -p ActiveState --value)
    [[ "$state" == inactive || "$state" == failed ]] && break
    sleep 1
done
[[ "$state" == inactive || "$state" == failed ]]
cp -a -- "$snapshot" "$stage/before-${snapshot##*/}"
cp -a -- "$sync_status" "$stage/before-${sync_status##*/}"
archived=true
unit="disdex-hp-history-backfill-${stage##*/}.service"
if ! systemd-run --quiet --wait --pipe --collect --unit="$unit" \
    --property=Type=oneshot --property=TimeoutStartSec=10min \
    --property=User=deploy --property=Group=deploy --property=UMask=0022 \
    --property="WorkingDirectory=$transport" \
    --property="EnvironmentFile=$env_ui" --property="EnvironmentFile=$env_aster" --property="EnvironmentFile=$env_q102" \
    --property="LoadCredential=history-worker:$stage/history-backfill.cjs" \
    /usr/bin/env "DISDEX_GIT_HISTORY_SNAPSHOT_PATH=$snapshot" "DISDEX_GIT_HISTORY_SYNC_STATUS_PATH=$sync_status" \
      "DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=$budget" /usr/bin/node "/run/credentials/$unit/history-worker" \
      --backfill-from 2026-04-05 > "$stage/backfill-worker.log" 2>&1; then
    python3 - "$stage/backfill-worker.log" <<'PY'
import re, sys
from pathlib import Path
value = Path(sys.argv[1]).read_text(errors="replace")[-16384:]
codes = sorted(set(re.findall(r"\bASTER_[A-Z0-9_]{4,90}(?::[-0-9]{1,10})?", value)))
print("HP_HISTORY_BACKFILL_WORKER_FAILED " + " ".join(codes))
PY
    exit 1
fi
python3 - "$stage/before-${snapshot##*/}" "$snapshot" <<'PY'
import json, sys
from pathlib import Path
before, after = (json.loads(Path(path).read_bytes()) for path in sys.argv[1:])
assert after["source"] == "aster-official-userTrades" and after["readOnly"] is True and after["tradingMutation"] == 0
assert after["backfill"]["startTime"] == 1775347200000 and after["backfill"]["endTime"] > after["backfill"]["startTime"]
old = {(r["symbol"],r["id"]): r for r in before["entries"]}
new = {(r["symbol"],r["id"]): r for r in after["entries"]}
assert len(new) == len(after["entries"]) and len(new) > 0
assert all(key in new and all(new[key].get(field) == value for field, value in row.items()) for key, row in old.items())
assert len(after["backfill"]["symbols"]) >= 38
assert any(row["realizedPnl"] != 0 for row in new.values())
print(json.dumps({"status": "HP_OFFICIAL_HISTORY_BACKFILL_VERIFIED", "fills": len(new),
                  "symbols": len(after["backfill"]["symbols"]), "earliest": min(row["executedAt"] for row in new.values()),
                  "latest": max(row["executedAt"] for row in new.values())}))
PY
[[ $(sha256sum "$hold") == "$hold_before" && $(readlink -f /home/deploy/disdex-trading/current) == "$trading_before" ]]
published=true
systemctl start "$timer"
systemctl is-active --quiet "$timer"
trap - EXIT
