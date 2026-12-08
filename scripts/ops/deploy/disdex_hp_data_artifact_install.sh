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
readonly mode="${2:?preflight or apply required}"
order_display=false
case "$mode" in
    preflight|apply)
        readonly source_sha=3c9077d20b310eba64f775f56f330d1237f9dfee
        readonly previous_sha=6bd90fcf897b9b5d37b68626624a5a31afc73bb9
        ;;
    order-display-preflight|order-display-apply)
        readonly source_sha=09d330a789bf70619528fad91d41f5041864cfbe
        readonly previous_sha=adb3c36ae9c5ae60604a2ebe3b0f8a29082676d8
        order_display=true
        ;;
    history-detail-preflight|history-detail-apply)
        readonly source_sha=dec568033fdf05122363589f6e774a394bb27811
        readonly previous_sha=09d330a789bf70619528fad91d41f5041864cfbe
        order_display=true
        ;;
    v4-bt-delete-preflight|v4-bt-delete-apply)
        readonly source_sha=573fd6f1c57017217313218b01794a60e8bd270f
        readonly previous_sha=4fd1c0db9d63db6a00f9969688912541da1a47aa
        order_display=true
        ;;
    v4-native-bt-preflight|v4-native-bt-apply)
        readonly source_sha=4fd1c0db9d63db6a00f9969688912541da1a47aa
        readonly previous_sha=88643202d6afabab22111be36efd7783ee9800ce
        order_display=true
        ;;
    v4-bt-preflight|v4-bt-apply)
        readonly source_sha=88643202d6afabab22111be36efd7783ee9800ce
        readonly previous_sha=dec568033fdf05122363589f6e774a394bb27811
        order_display=true
        ;;
    *) exit 1 ;;
esac
[[ $(id -u) == 0 && "$stage" =~ ^/var/lib/disdex/unified-deploy/hp-data-link/[0-9]+$ ]]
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

python3 - "$stage" "$source_sha" "$previous_sha" "$selector" "$current" "$order_display" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

root, source, previous, selector, current, order_display = sys.argv[1:]
root = Path(root)
manifest = json.loads((root / "hp-data-link-manifest.json").read_bytes())
if order_display == "true":
    assert manifest["schema"] == "disdex-hp-order-display-source/v1"
    for field in ("layoutUnchanged", "authenticationSourceUnchanged", "ownerSessionGuardsUnchanged", "tradingSourceUnchanged"):
        assert manifest[field] is True
    probe = root / "hp-order-display-observer.cjs"
    assert hashlib.sha256(probe.read_bytes()).hexdigest() == (root / "hp-order-display-observer.sha256").read_text().strip()
else:
    assert manifest["schema"] == "disdex-hp-data-only-source/v1"
assert manifest["targetSha"] == source and manifest["previousSha"] == previous
digest = (root / "hp-data-runtime.sha256").read_text().split()[0]
assert hashlib.sha256((root / "hp-data-runtime.tgz").read_bytes()).hexdigest() == digest
lines = Path(selector).read_text().splitlines()
assert lines.count("WorkingDirectory=" + current) == 1
assert sum("DISDEX_UI_RELEASE_SHA=" + previous in line for line in lines) == 1
PY
if [[ "$order_display" == true ]]; then
    # The same production UID runs the artifact without writing any runtime state.
    runuser -u deploy -- /usr/bin/node < "$stage/hp-order-display-observer.cjs" > "$stage/order-display-observation.json"
    python3 - "$stage/order-display-observation.json" <<'PY'
import json, re, sys, time
from pathlib import Path
value = json.loads(Path(sys.argv[1]).read_bytes())
assert {r["name"] for r in value["runners"]} == {"V4", "V52", "PENGU", "Q102", "IDLE", "HYPE", "FET"}
assert all(r["process"] == "RUNNING" and re.fullmatch("[a-f0-9]{40}", r["sourceSha"]) for r in value["runners"])
assert value["sharedHold"] is True
count = sum(isinstance(r["permitExpiresAt"], int) and r["permitExpiresAt"] > time.time() * 1000 for r in value["runners"])
assert count > 0 and value["label"] == f"個別許可 {count}/7"
print(f"HP_ORDER_DISPLAY_LIVE_EVIDENCE_PASS running=7 scoped={count}")
PY
fi
echo "HP_EXACT_DATA_ARTIFACT_PREFLIGHT_PASS source=$source_sha previous=$previous_sha"
[[ "$mode" == apply || "$mode" == order-display-apply || "$mode" == history-detail-apply || "$mode" == v4-bt-apply || "$mode" == v4-native-bt-apply || "$mode" == v4-bt-delete-apply ]] || exit 0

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
if [[ "$mode" == v4-bt-apply || "$mode" == v4-native-bt-apply || "$mode" == v4-bt-delete-apply ]]; then
    [[ $(curl -sS -o /dev/null -w '%{http_code}' --max-time 8 http://127.0.0.1:3001/bt-verification) == 200 ]]
    if [[ "$mode" == v4-native-bt-apply || "$mode" == v4-bt-delete-apply ]]; then
        [[ $(curl -sS -o /dev/null -w '%{http_code}' --max-time 8 http://127.0.0.1:3001/api/bt-verification/v4) == 401 ]]
        echo HP_V4_BT_OWNER_API_READY
    fi
    echo HP_V4_BT_ROUTE_READY
fi
if [[ "$order_display" == true ]]; then
    clip_digest=$(curl -fsS --max-time 5 http://127.0.0.1:3001/audio/filter-pass-palace-fanfare.mp3 | sha256sum)
    [[ "${clip_digest%% *}" == 4912af0fc748abc98b6db6959399a4989a1f6562db57cb3bb1285f768a79e706 ]]
    echo HP_PALACE_FANFARE_ASSET_VERIFIED
fi
pid=$(systemctl show "$service" -p MainPID --value)
grep -azFxq "DISDEX_UI_RELEASE_SHA=$source_sha" "/proc/$pid/environ"
[[ $(readlink -f "$previous_trading") == "$trading_before" && $(sha256sum "$hold_path") == "$hold_before" ]]
trap - ERR
echo "HP_DATA_ONLY_DEPLOYED source=$source_sha service=$service home=$home owner_probe=$owner"
