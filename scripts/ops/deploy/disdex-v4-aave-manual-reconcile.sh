#!/usr/bin/env bash
set -Eeuo pipefail
fail() { printf '%s\n' "AAVE_RECONCILE_BLOCKED:$1" >&2; exit 1; }
stage=$1
mode=$2
digest=$3
[[ $(id -u) == 0 && "$stage" =~ ^/var/lib/disdex/unified-deploy/v4-aave-close/[0-9]+$ && "$mode" =~ ^(preflight|apply|resume)$ && "$digest" =~ ^[a-f0-9]{64}$ ]] || fail INVALID_ARGUMENTS
[[ -d "$stage" && ! -L "$stage" && $(stat -c "%u:%g:%a" "$stage") == 0:0:755 ]] || fail UNTRUSTED_STAGE
tool="$stage/disdex-v4-aave-manual-reconcile.ts"
[[ -f "$tool" && ! -L "$tool" && $(stat -c "%u:%g:%a" "$tool") == 0:0:444 ]] || fail UNTRUSTED_TOOL
printf '%s  %s\n' "$digest" "$tool" | sha256sum --check --status || fail TOOL_DIGEST
exec 9</var/lib/disdex/unified-deploy/deployment-execution.lock
flock -w 15 9 || fail DEPLOYMENT_LOCK
source=feb2a1de035ec3f504049398876c28ccef6136f4
release="/home/deploy/disdex-trading/releases/$source"
unit="disdex-v12-v4@$source.service"
[[ $(systemctl show "$unit" -p WorkingDirectory --value) == "$release" &&
   $(systemctl show "$unit" -p MainPID --value) == 0 &&
   $(systemctl show "$unit" -p ActiveState --value) == failed ]] || fail V4_NOT_QUIESCENT
[[ -z $(systemctl list-units --plain --no-legend --state=active,activating,reloading,deactivating 'disdex-v12-v4@*.service') ]] || fail CONCURRENT_V4
boot=/var/lib/disdex/unified-deploy/stable4-pinned-boot-restore/plan.json
hold=/var/lib/disdex/shared/kill-switch.json
permit="/etc/disdex/runner-order-enable/V12_V4/$source.order-enable.json"
printf '%s\n' \
  "e819f29e75270fea842f9ba6155f95f1c5c449ce4ac35dec2d8d58cf5dc5361b  $boot" \
  "928a1c83b08c6445211639631ed69ccf7ea935741cb21786c41fc63e294322cf  $hold" \
  "8d5ca6c20f54015eede5e3e3e655f05cb8fed6be1971612669e2ad6196012df0  $permit" \
  "f800f5bc591faa7a0a94598fc7b51940a1ba3265aa2653d3437c8ef97ff9d4dd  $release/lib/v12-v4-execution-store.ts" \
  "016cf8356bbd08b53cf7ae1804db256e03daf711bb1b567f32c65da8ace219bd  $release/lib/v12-v4-venue-exit.ts" \
  "008a119adcabdaf49f5bbd828b053b651e3dc40cfe26327e749be6f81eb37ce8  $release/lib/aster-v3-client.ts" \
  "210818dec8806f20770c5047e8205a626a10218b9f158ba206857fe3da169135  $release/lib/disdex-account-order-lock.ts" \
  | sha256sum --check --status || fail SOURCE_OR_AUTHORITY_CHANGED
baseline=$(sha256sum "$boot" "$hold" "$permit")
set -a
for config in /etc/disdex/disdex-v13d-v11eq-v96.env /etc/disdex/disdex-v12-pengu-v2-v52.env /etc/disdex/disdex-v12-v4.env; do
    # shellcheck disable=SC1090
    . "$config"
done
set +a
export HOME=/home/deploy NODE_ENV=production
export DISDEX_ACCOUNT_LOCK_PATH=/var/lib/disdex/shared/account-order.lock
export DISDEX_ASTER_GLOBAL_RATE_BUDGET_PATH=/var/lib/disdex/shared/aster-rate-budget.json
cd "$release"
# The durable staging directory is root-only. Let deploy read only the
# reviewed helper through a private, per-invocation runtime directory.
[[ $(id -u deploy) == 1000 && $(id -g deploy) == 1000 ]] || fail DEPLOY_IDENTITY_CHANGED
runtime_dir=$(mktemp -d /run/disdex-v4-aave-reconcile.XXXXXXXX)
runtime_tool="$runtime_dir/disdex-v4-aave-manual-reconcile.ts"
trap 'rm -f -- "$runtime_tool"; rmdir -- "$runtime_dir"' EXIT
chown root:deploy "$runtime_dir"
chmod 0750 "$runtime_dir"
install -o root -g deploy -m 0440 "$tool" "$runtime_tool"
printf '%s  %s\n' "$digest" "$runtime_tool" | sha256sum --check --status || fail RUNTIME_TOOL_DIGEST
runuser -u deploy -- test -r "$runtime_tool" || fail RUNTIME_TOOL_UNREADABLE
runuser -u deploy --preserve-environment -- /usr/bin/node "$release/node_modules/tsx/dist/cli.mjs" "$runtime_tool" "$mode"
[[ $(sha256sum "$boot" "$hold" "$permit") == "$baseline" &&
   $(systemctl show "$unit" -p MainPID --value) == 0 ]] || fail POST_MUTATION_SNAPSHOT
if [[ "$mode" == resume ]]; then
    python3 - "$source" "$permit" <<'PY'
import datetime, json, sys, time
from pathlib import Path
sha, permit = sys.argv[1:]
evidence = json.loads(Path("/etc/disdex/v12-v4-evidence/refresh-commit.json").read_bytes())
grant = json.loads(Path(permit).read_bytes())
now = time.time()
captured = datetime.datetime.fromisoformat(evidence["capturedAt"].replace("Z", "+00:00")).timestamp()
assert evidence["sha"] == sha and evidence["scope"] == "V4_EVIDENCE_REFRESH_ONLY"
assert 0 <= now - captured <= 900 and grant["ordersEnabled"] is True and grant["expiresAt"] > now * 1000
PY
    systemctl start "$unit"
    systemctl is-active --quiet "$unit"
    [[ $(systemctl show "$unit" -p MainPID --value) =~ ^[1-9][0-9]*$ &&
       $(sha256sum "$boot" "$hold" "$permit") == "$baseline" ]] || fail V4_RESUME_READBACK
    echo V4_AAVE_OWNER_CLOSE_SERVICE_RESUMED
fi
