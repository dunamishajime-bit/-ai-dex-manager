"""Read-only HYPE renewal admission before claiming an Owner token."""
import json
import os
from pathlib import Path
import re
import sys

from disdex_aster_capacity_recovery_files import read_known_file
from disdex_h48_stop8_permit_renewal import (
    V4_LEDGER, ZERO_MUTATIONS, boot, gate, inspect_capacity_sources,
    require_running_renewal_pair, verify_flat_state, verify_precommit_units,
)


def preflight_current_pair(source, v4_proof, *, recertify):
    inspect_capacity_sources(source, v4_proof, renewing=True)
    plan = boot.load_plan(boot.INSTALL / "plan.json")
    boot.verify_shared(plan)
    states = verify_precommit_units(plan, recertify=recertify)
    require_running_renewal_pair(plan, states, source, v4_proof["sourceSha"])
    verify_flat_state(source)

    # The V4 ledger retains history and uses the bounded runtime-file reader.
    _, raw = read_known_file(V4_LEDGER, 1000)
    gate.require(raw is not None, "H48_RENEWAL_V4_LEDGER_UNVERIFIED")
    v4 = json.loads(raw)
    state = v4.get("state") if isinstance(v4, dict) else None
    gate.require(isinstance(state, dict) and v4.get("schema") == 2
                 and v4.get("releaseSha") == v4_proof["sourceSha"],
                 "H48_RENEWAL_V4_LEDGER_UNVERIFIED")
    legs, intents = state.get("legs"), v4.get("intents")
    gate.require(isinstance(legs, dict) and isinstance(intents, dict),
                 "H48_RENEWAL_V4_LEDGER_UNVERIFIED")
    gate.require(all(isinstance(leg, dict) and type(leg.get("qty")) in (int, float)
                     and leg["qty"] == 0 for leg in legs.values())
                 and all(isinstance(intent, dict) and intent.get("stage") == "TERMINAL" for intent in intents.values()),
                 "H48_RENEWAL_V4_LOCAL_EXPOSURE_NOT_FLAT")
    return {"status": "H48_RENEWAL_LOCAL_PREFLIGHT_PASS", "sourceSha": source,
            "companionV4Sha": v4_proof["sourceSha"], **ZERO_MUTATIONS}


def main(args):
    recertify = args[:1] == ["--reauthorize-expired"]
    source, run, proof = args[1:] if recertify else args
    gate.require(os.geteuid() == 0 and re.fullmatch(r"[0-9]{1,20}", run)
                 and Path(__file__).parent == boot.OPS / "h48-stop8-certificate-staging" / run,
                 "H48_RENEWAL_INVOCATION_INVALID")
    print(json.dumps(preflight_current_pair(source, json.loads(proof), recertify=recertify)), flush=True)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as exc:
        reason = str(exc)
        sys.exit(reason if re.fullmatch(r"[A-Z][A-Z_0-9:]{3,130}", reason) else "H48_RENEWAL_TRANSACTION_BLOCKED")
