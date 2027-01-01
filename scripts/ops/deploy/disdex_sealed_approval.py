"""Relay a purpose-bound approval. Private inputs and receipts stay on the host."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

import hashlib
import urllib.request

BUNDLE_GOAL = "5b5c4f17-c6ea-4d3d-9c66-69c4986b6a89"
DEPLOYMENT_TARGET = "professional-dismanager.net"
REPO = "dunamishajime-bit/-ai-dex-manager"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def bridge(action, *, goal_id=BUNDLE_GOAL, **fields):
    body = json.dumps(dict(action=action, goal_id=goal_id, **fields)).encode()
    req = urllib.request.Request("https://" + DEPLOYMENT_TARGET + "/api/system/deploy-approval",
                                 data=body, headers={"Content-Type": "application/json",
                                                     "Authorization": "Bearer " + os.environ["BRIDGE"]})
    with urllib.request.build_opener(NoRedirect).open(req, timeout=45) as response:
        result = json.load(response)
    check(result.get("ok") is True)
    return result


def github_ci(run, candidate, path):
    data = json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/actions/runs/{run}"], timeout=25))
    check(data["repository"]["full_name"] == REPO and data["head_sha"] == candidate
          and data["head_branch"] == "master" and data["event"] == "workflow_dispatch"
          and data["path"] == path and data["status"] == "completed" and data["conclusion"] == "success")


WORKFLOW = ".github/workflows/disdex-owner-goal-candidate-ci.yml"
# Pin the CI-verified entry point and transition together. Revisions require
# a reviewed update of this pair, never a digest supplied by the caller.
JOINT_EXECUTOR = {
    "controller.py": "e4558eea65f473aca04bc5da9e31babee112407ce482f4cb1384e8c7658aad3e",
    "private_transition.py": "afe6845edd373d21c1ead2ca651137810ef1e479f0779faa3c80858ce42c24b4",
}
def recovery_process_policy(d):
    if d.get("operation")=="SEALED_V4_SINGLE_SETTLEMENT":
        if type(d.get("settlementCount")) is not int or d["settlementCount"]!=1 or not all(
                d.get(k) is True for k in ("requireFlat","terminalStopVerifiedZero","preserveStops",
                                         "noCancellation","singleUse","requireStoppedOwner")):
            return False
    if d.get("operation") in ("SEALED_DD_REPAIR","SEALED_V4_SINGLE_SETTLEMENT"):
        return ("noRestart" not in d and d.get("ordersEnabled") is False and
                all(d.get(k) is True for k in ("exclusiveWriterReplacement","writerRollbackRequired",
                    "preserveWriterHistory","noOrderAuthority","noRunnerRestart")))
    return d.get("noRestart") is True and "exclusiveWriterReplacement" not in d

BOOT = "required = " + repr(JOINT_EXECUTOR) + "\n" + r"""
import hashlib, json, os, pathlib, re, stat, sys
mode, plan, run, ci, candidate, campaign, *pair = sys.argv[1:]
base = pathlib.Path("/var/lib/disdex/unified-deploy/sealed-releases")
folder = base / plan
def check(ok):
    if not ok:
        sys.exit(1)
for path in (base, folder):
    s = path.lstat()
    check(path.resolve() == path and stat.S_ISDIR(s.st_mode) and s.st_uid == 0 and stat.S_IMODE(s.st_mode) == 0o700)
def read(name):
    with os.fdopen(os.open(folder/name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        s = os.fstat(f.fileno())
        check(stat.S_ISREG(s.st_mode) and s.st_uid == s.st_gid == 0 and s.st_nlink == 1
              and stat.S_IMODE(s.st_mode) == 0o400 and 0 < s.st_size <= 4000000)
        return f.read()
raw = read("plan.json")
check(hashlib.sha256(raw).hexdigest() == plan)
packet = json.loads(raw)
check("boundedPair" not in packet)
check("isolatedRestore" not in packet)
check("independentPreparation" not in packet)
check("scopeOnly" not in packet)
if mode.startswith("return-"):
    kind,old,stage=mode.split("-")
    check(stage in ("preflight","apply") and len(pair)==2 and packet.get("recoveryOfRun")==old and re.fullmatch("[1-9][0-9]{0,19}",old))
    sys.argv[1]=stage
else:
    check("recoveryOfRun" not in packet)
if not pair or pair[0] != "maintenance":
    check("maintenanceOnly" not in packet)
if not pair or pair[0] != "recovery":
    check("recoveryOnly" not in packet)
def recovery_process_policy(d):
    if d.get("operation")=="SEALED_V4_SINGLE_SETTLEMENT":
        if type(d.get("settlementCount")) is not int or d["settlementCount"]!=1 or not all(
                d.get(k) is True for k in ("requireFlat","terminalStopVerifiedZero","preserveStops",
                                         "noCancellation","singleUse","requireStoppedOwner")):
            return False
    if d.get("operation") in ("SEALED_DD_REPAIR","SEALED_V4_SINGLE_SETTLEMENT"):
        return ("noRestart" not in d and d.get("ordersEnabled") is False and
                all(d.get(k) is True for k in ("exclusiveWriterReplacement","writerRollbackRequired",
                    "preserveWriterHistory","noOrderAuthority","noRunnerRestart")))
    return d.get("noRestart") is True and "exclusiveWriterReplacement" not in d
if not pair or pair[0]!="restore":
    check("restoreOnly" not in packet)
if not pair or pair[0]!="single":
    check("singleOnly" not in packet)
if pair and pair[0]=="single":
    check(len(pair)==6 and mode in ("preflight","apply") and pair[2]=="1"
          and packet.get("operation")==pair[3]=="V12_V4_SCOPED_ORDER_ENABLE" and packet.get("goalId")==pair[4]
          and packet.get("strategyId")==pair[5] and packet.get("scope")=="V12_V4"
          and packet.get("kind")=="SWITCH_STRATEGY_LOGIC"
          and packet.get("files",{}).get("controller.py")==pair[1]
          and not any(k in packet for k in ("requireBothScopes","pairedPlanSha256","preparationOnly","restorePhase"))
          and all(packet.get(k) is True for k in ("singleOnly","ordersEnabled","independentCertification",
          "signedBeforeAfter","preserveCumulativeDd","preserveGlobalHold","preservePositions",
          "noRiskReset","preserveOtherProcesses","futureEntriesOnly","preserveStops","checkRollback")))
elif pair and pair[0]=="restore":
    check(len(pair)==5 and mode in ("preflight","apply") and pair[2] in ("0","1")
          and packet.get("operation")==pair[3]=="V12_V4_LIVE" and packet.get("goalId")==pair[4]
          and packet.get("ordersEnabled") is (pair[2]=="1")
          and packet.get("restorePhase")==("activate" if pair[2]=="1" else "prepare")
          and packet.get("noRestart") is (pair[2]=="0")
          and packet.get("files",{}).get("controller.py")==pair[1]
          and not packet.get("requireBothScopes") and "pairedPlanSha256" not in packet
          and "preparationOnly" not in packet and all(packet.get(k) is True for k in
          ("restoreOnly","independentCertification","signedBeforeAfter","preserveCumulativeDd",
           "preserveGlobalHold","preservePositions","noRiskReset","preserveOtherProcesses")))
elif pair and pair[0] == "recovery":
    check(len(pair)==5 and mode in ("preflight","apply") and pair[2] in ("0","1")
          and packet.get("operation")==pair[3] and packet.get("goalId")==pair[4]
          and packet.get("ordersEnabled") is (pair[2]=="1")
          and packet.get("reissueOnlyAfterExpiry") is (pair[3] not in ("SEALED_DD_REPAIR","SEALED_V4_SINGLE_SETTLEMENT"))
          and recovery_process_policy(packet) and all(packet.get(k) is True for k in ("recoveryOnly","preserveCumulativeDd",
              "preservePositions","preserveGlobalHold","signedBeforeAfter","noRiskReset","independentCertification"))
          and packet.get("files",{}).get("controller.py")==pair[1]
          and not packet.get("requireBothScopes") and "pairedPlanSha256" not in packet
          and "preparationOnly" not in packet)
elif pair and pair[0] == "maintenance":
    check(len(pair) == 3 and mode in ("preflight", "apply") and pair[2] in ("0", "1")
          and packet.get("maintenanceOnly") is True and packet.get("noRestart") is True
          and packet.get("independentCertification") is True
          and packet.get("ordersEnabled") is (pair[2] == "1")
          and packet.get("files", {}).get("controller.py") == pair[1]
          and not packet.get("requireBothScopes") and "pairedPlanSha256" not in packet
          and "preparationOnly" not in packet)
elif pair and pair[0]=="evidence":
    check(len(pair)==2 and packet.get("ordersEnabled") is False and packet.get("preparationOnly") is True
          and packet.get("files",{}).get("evidence.json")==pair[1] and not packet.get("requireBothScopes")
          and "pairedPlanSha256" not in packet)
elif pair:
    if mode in ("inspect-joint", "preflight", "apply"):
        check(all(packet["files"].get(k) == v for k,v in required.items()))
    check(len(pair)==2 and packet.get("pairedPlanSha256")==pair[0] and packet.get("requireBothScopes") is True)
else:
    check("pairedPlanSha256" not in packet and not packet.get("requireBothScopes"))
files = packet["files"]
check(packet["schema"] == "disdex-sealed-release/v1" and packet["preserveAuthority"] is True
      and type(files) is dict and 1 <= len(files) <= 64 and "controller.py" in files
      and "plan.json" not in files and {p.name for p in folder.iterdir()} == set(files) | {"plan.json"})
for name, digest in files.items():
    check(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}", name)
          and hashlib.sha256(read(name)).hexdigest() == digest)
if mode == "inspect-joint":
    check(len(pair) == 2 and pair[0] != "evidence")
    print("JOINT_EXECUTOR_VERIFIED")
    sys.exit(0)
os.execve("/usr/bin/python3", ["/usr/bin/python3","-E","-s","-B",str(folder/"controller.py"),*sys.argv[1:]],
          {"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"})
"""
GUARDS = {"failClosed", "signedVenueReconciliation", "protectExistingStops",
          "noTestOrders", "enforceSharedRisk", "rollbackOnFailure"}


def check(ok):
    if not ok:
        raise ValueError("rejected")


def validate(doc, plan, goal):
    check(doc.get("schema") == "disdex-owner-purpose-release/v1"
          and doc.get("sourceBinding") == "GITHUB_RUN_HEAD_SHA"
          and doc.get("sealedRelease") is True
          and doc.get("kind") == "RESTORE_RUNNER_LIVE"
          and doc.get("scope") == "STABLE4_SCOPED_RUNNERS"
          and doc.get("operation") == "STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE"
          and doc.get("subject") == doc["scope"]
          and doc.get("target") == DEPLOYMENT_TARGET
          and doc.get("ordersEnabled") is True
          and doc.get("executionPlanSha256") == plan
          and all(doc["safeguards"].get(k) is True for k in GUARDS)
          and goal.get("status") == "APPROVED" and not goal.get("goalActiveClaim")
          and goal["goal"]["fingerprint"] == doc["goalFingerprint"])


def receipt(raw, mode, plan, run):
    r = json.loads(raw)
    check(r.get("status") == {"preflight": "PREFLIGHT_PASS", "apply": "APPLY_PASS"}[mode]
          and r.get("planSha256") == plan and r.get("runId") == run
          and r.get("authorityUnchanged") is True and r.get("protectionsVerified") is True
          and all(type(r.get(k)) is int and r[k] == 0
                  for k in ("ordersSent", "cancelsSent", "positionChangesSent")))


def dispatch(ssh, mode, plan, run, ci, candidate, campaign):
    claimed = passed = False
    try:
        token = b""
        if mode == "apply":
            try:
                grant = bridge("claim_goal_release", ci_run_id=ci, run_id=run, target_sha=candidate,
                               plan_sha256=campaign, execution_plan_sha256=plan, orders_enabled=True)
                claimed = True
            except Exception:
                claim = bridge("get_goal_status")["approval"].get("goalActiveClaim") or {}
                claimed = claim.get("runId") == run
                raise
            check(grant.get("candidateSha") == candidate and grant.get("runId") == run
                  and grant.get("ordersEnabled") is True and grant.get("signedPlanSha256") == plan)
            token = grant["token"].encode("ascii") + b"\n"
        cmd = shlex.join(["/usr/bin/python3", "-I", "-B", "-c", BOOT, mode, plan, run, ci, candidate, campaign])
        result = subprocess.run([*ssh, cmd], input=token, capture_output=True, timeout=800, check=True)
        receipt(result.stdout, mode, plan, run)
        passed = True
    finally:
        if claimed:
            bridge("finish_goal_release", run_id=run, outcome="success" if passed else "failure", final=False)


from contextlib import ExitStack, contextmanager

# One limited purpose. The exact execution digest must also be in the
# candidate's campaign document. Never treat this grant as a full bundle.
COMPLETED_SUBSET = "9c4d0bd4-c7fd-4f2b-874e-d38491c3dcc0"
PREP_FP = "36bf22bb486c2652f5ee33e897af45295a99d0fbd1782d922f86f6c86006e02b"
PREP_POLICY = "8a4cd3a405e097a85c64dfd70e4c0ea2db04d80165bd539303c0a82320ce7cc7"
SUBSET_ID = "726041b0-1a39-432a-8d7f-ce63ef8f587a"
SUBSET_FP = "89c52a60fe181fe79dd42818217e93e4333b29d04e46cf8f5bf67ae941c94ab8"
SUBSET_POLICY = "759a0c7bb50e368f32da680d1a28b5b3dc74bc1181110075fffeff3373c36af2"
SUBSET_END = 1812855600000
SUBSET_SCOPE = "STABLE4_SCOPED_RUNNERS"
SUBSET_OP = "STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE"


# A single purpose and immutable packet. No order, permit, or restart authority.
ISOLATED_ID = "2b652822-230f-40f8-8b67-7bdbb8d72370"
ISOLATED_MANIFEST = "c948fb2fb54a35bc3d427fb7a60f1c1bc1b9ada633e4b440b0e0e43c11e19641"


def isolated_document(plan, request):
    check(request == "isolated," + ISOLATED_ID)
    raw = Path("docs/implementation/goal-campaigns", ISOLATED_ID + ".json").read_bytes()
    check(sha(raw) == ISOLATED_MANIFEST)
    doc = json.loads(raw)
    check(doc["executionPlanSha256"] == plan and doc["ordersEnabled"] is False
          and doc["isolatedRestore"] is True and doc["noRestart"] is True
          and doc["noPermitChange"] is True and doc["preserveAuthority"] is True
          and all(doc["safeguards"][k] is True for k in GUARDS))
    row = bridge("get_goal_status", goal_id=ISOLATED_ID)["approval"]
    g = row["goal"]
    check(row["id"] == ISOLATED_ID and row["status"] == "APPROVED" and row.get("approvedAt") and row["planSha256"] == doc["goalFingerprint"] and not row.get("goalActiveClaim")
          and g["fingerprint"] == doc["goalFingerprint"] and g["kind"] == doc["kind"] == "RESTORE_RUNNER_LIVE"
          and g["scope"] == g["subject"] == doc["scope"] == doc["subject"]
          and g["operation"] == doc["operation"] and g["target"] == doc["target"] == DEPLOYMENT_TARGET)
    return doc


def isolated_boot(doc):
    anchor = 'check("isolatedRestore" not in packet)\n'
    check(BOOT.count(anchor) == 1)
    constraints = {key: doc[key] for key in (
        "scope", "operation", "goalFingerprint", "ordersEnabled", "noRestart", "isolatedRestore",
        "preserveAuthority", "noPermitChange", "preserveGlobalHold", "preserveStops",
        "preserveCumulativeDd", "preservePositions", "noRiskReset", "checkRollback",
        "otherScopesUnchanged", "signedBeforeAfter", "independentCertification")}
    gate = "expected = " + repr(dict(constraints, goalId=ISOLATED_ID)) + "\n"
    gate += "controller = " + repr(doc["executorSha256"]) + "\n"
    gate += """check(not pair and mode in ("preflight", "apply"))
check(all(type(packet[k]) is type(v) and packet[k] == v for k, v in expected.items()))
check(packet["files"]["controller.py"] == controller)
check(not any(k in packet for k in ("preparationOnly", "maintenanceOnly", "singleOnly", "pairedPlanSha256", "requireBothScopes", "recoveryOnly", "restoreOnly")))
"""
    return BOOT.replace(anchor, gate)


def isolated_release(ssh, mode, plan, run, ci, candidate, request):
    check(mode in ("preflight", "apply") and run != ci)
    doc = isolated_document(plan, request)
    item = (ISOLATED_ID, ISOLATED_MANIFEST, plan, doc["goalFingerprint"])
    def invoke(stage, data):
        command = shlex.join(["/usr/bin/python3", "-I", "-B", "-c", isolated_boot(doc),
                              stage, plan, run, ci, candidate, ISOLATED_MANIFEST])
        raw = subprocess.run([*ssh, command], input=data, capture_output=True, check=True, timeout=670).stdout
        receipt(raw, stage, plan, run)
        r = json.loads(raw)
        check(r["goalId"] == ISOLATED_ID and r["candidateSha"] == candidate and r["ciRunId"] == ci
              and r["ordersEnabled"] is False and type(r["reviewCount"]) is int
              and r["reviewCount"] == int(stage == "apply") and r["readbackVerified"] is (stage == "apply")
              and all(r[k] is True for k in ("ddContinuous", "holdPreserved", "privateCiVerified",
                                            "scopeVerified", "otherScopesUnchanged")))
    invoke("preflight", b"")
    if mode == "apply":
        tx = {"state": "pending"}
        with grant_for(item, run, ci, candidate, tx, enabled=False, complete=True) as token:
            tx["state"] = "indeterminate"
            invoke("apply", token.encode("ascii") + b"\n")
            tx["state"] = "verified"
    print("ISOLATED_" + mode.upper() + "_VERIFIED")


# Non-final subordinate preparation: immutable plan, no service or permit changes.
PREP_MANIFEST = "4b0c25d6a60bc92280401a2b5d210745a1827ce280cd1736557314ab5e91e04e"


def independent_document(plan, request):
    check(request == "independent," + COMPLETED_SUBSET)
    raw = Path("docs/implementation/goal-campaigns", COMPLETED_SUBSET + ".json").read_bytes()
    check(sha(raw) == PREP_MANIFEST)
    doc = json.loads(raw)
    check(doc["executionPlanSha256"] == plan and doc["ordersEnabled"] is False
          and doc["independentPreparation"] is True and doc["noRestart"] is True
          and doc["noPermitChange"] is True and doc["preserveAuthority"] is True
          and all(doc["safeguards"][k] is True for k in GUARDS))
    row = bridge("get_goal_status", goal_id=COMPLETED_SUBSET)["approval"]
    g = row["goal"]
    check(row["id"] == COMPLETED_SUBSET and row["status"] == "APPROVED" and row.get("approvedAt") and row["planSha256"] == doc["goalFingerprint"] and not row.get("goalActiveClaim")
          and g["fingerprint"] == doc["goalFingerprint"] and g["kind"] == doc["kind"] == "SWITCH_STRATEGY_LOGIC"
          and g["scope"] == g["subject"] == doc["scope"] == doc["subject"]
          and g["operation"] == doc["operation"] and g["target"] == doc["target"] == DEPLOYMENT_TARGET)
    check(g["strategyId"] == doc["strategyId"] == "sealed-"+PREP_POLICY and g["fingerprint"] == PREP_FP
          and row["requestActor"] == REPO.split("/")[0] and row["ordersEnabled"] is True
          and row["scope"] == SUBSET_SCOPE and row["operation"] == SUBSET_OP
          and g["safeguardProfile"] == "FAIL_CLOSED_SIGNED_ROOT_V1")
    return doc


def independent_boot(doc):
    anchor = 'check("independentPreparation" not in packet)\n'
    check(BOOT.count(anchor) == 1)
    constraints = {key: doc[key] for key in (
        "scope", "operation", "strategyId", "goalFingerprint", "ordersEnabled", "noRestart", "independentPreparation",
        "preserveAuthority", "noPermitChange", "preserveGlobalHold", "preserveStops",
        "preserveCumulativeDd", "preservePositions", "noRiskReset", "checkRollback",
        "otherScopesUnchanged", "signedBeforeAfter", "independentCertification")}
    gate = "expected = " + repr(dict(constraints, goalId=COMPLETED_SUBSET)) + "\n"
    gate += "controller = " + repr(doc["executorSha256"]) + "\n"
    gate += """check(not pair and mode in ("preflight", "apply"))
check(all(type(packet[k]) is type(v) and packet[k] == v for k, v in expected.items()))
check(packet["files"]["controller.py"] == controller)
check(not any(k in packet for k in ("preparationOnly", "maintenanceOnly", "singleOnly", "pairedPlanSha256", "requireBothScopes", "recoveryOnly", "restoreOnly")))
"""
    return BOOT.replace(anchor, gate)


def independent_release(ssh, mode, plan, run, ci, candidate, request):
    check(mode in ("preflight", "apply") and run != ci)
    doc = independent_document(plan, request)
    item = (COMPLETED_SUBSET, PREP_MANIFEST, plan, doc["goalFingerprint"])
    def invoke(stage, data):
        command = shlex.join(["/usr/bin/python3", "-I", "-B", "-c", independent_boot(doc),
                              stage, plan, run, ci, candidate, PREP_MANIFEST])
        raw = subprocess.run([*ssh, command], input=data, capture_output=True, check=True, timeout=670).stdout
        receipt(raw, stage, plan, run)
        r = json.loads(raw)
        check(r["goalId"] == COMPLETED_SUBSET and r["candidateSha"] == candidate and r["ciRunId"] == ci
              and r["ordersEnabled"] is False and type(r["reviewCount"]) is int
              and r["reviewCount"] == int(stage == "apply") and r["readbackVerified"] is (stage == "apply")
              and all(r[k] is True for k in ("ddContinuous", "holdPreserved", "privateCiVerified",
                                            "scopeVerified", "otherScopesUnchanged")))
    invoke("preflight", b"")
    if mode == "apply":
        tx = {"state": "pending"}
        with grant_for(item, run, ci, candidate, tx, enabled=False, complete=False) as token:
            tx["state"] = "indeterminate"
            invoke("apply", token.encode("ascii") + b"\n")
            tx["state"] = "verified"
    print("INDEPENDENT_" + mode.upper() + "_VERIFIED")



def subset_manifest(plan):
    check(re.fullmatch("[a-f0-9]{64}", plan) and plan != "0"*64)
    doc = dict(schema="disdex-owner-purpose-release/v1", goalFingerprint=SUBSET_FP,
               kind="SWITCH_STRATEGY_LOGIC", scope=SUBSET_SCOPE, subject=SUBSET_SCOPE,
               target=DEPLOYMENT_TARGET, operation=SUBSET_OP, strategyId="sealed-"+SUBSET_POLICY,
               sourceBinding="GITHUB_RUN_HEAD_SHA", executionPlanSha256=plan,
               sealedRelease=True, preserveAuthority=True, independentCertification=True,
               ordersEnabled=True, safeguards=dict.fromkeys(GUARDS, True))
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


SUBSET_CHECK = r"""
check(not pair and mode in ("preflight","apply"))
check(packet.get("goalId")==only_id and packet.get("goalFingerprint")==only_fp
      and packet.get("strategyId")=="sealed-"+only_policy
      and packet.get("target")==only_target and packet.get("scope")==only_scope
      and packet.get("operation")==only_op and packet.get("kind")=="SWITCH_STRATEGY_LOGIC"
      and type(packet.get("until")) is int and packet["until"]==only_end
      and type(packet.get("memberCount")) is int and packet["memberCount"]==5
      and all(packet.get(k) is True for k in ("scopeOnly","ordersEnabled","independentCertification",
          "signedBeforeAfter","preserveCumulativeDd","preserveGlobalHold","preservePositions",
          "preserveOtherProcesses","preserveStops","noRiskReset","checkRollback","noScopeIncrease"))
      and not any(k in packet for k in ("requireBothScopes","pairedPlanSha256","preparationOnly",
          "restorePhase","recoveryOfRun","maintenanceOnly","restoreOnly","singleOnly","boundedPair","recoveryOnly"))
      and all(re.fullmatch("[a-f0-9]{64}",packet[k]) for k in ("previousBoot","termPlan","privateCiDigest")))
"""


def subset_boot():
    anchor = 'check("scopeOnly" not in packet)\n'
    check(BOOT.count(anchor) == 1)
    prefix = "only_id,only_fp,only_policy,only_target,only_scope,only_op,only_end = " + repr(
        (SUBSET_ID, SUBSET_FP, SUBSET_POLICY, DEPLOYMENT_TARGET, SUBSET_SCOPE, SUBSET_OP, SUBSET_END))
    return BOOT.replace(anchor, prefix + "\n" + SUBSET_CHECK + "\n")


def check_unpublished_subset(receipt_data, prior, active, run):
    c = receipt_data.get("unissuedClaim")
    check(type(c) is dict and set(c) == {"runId","ciRunId","candidateSha","planSha256","ordersEnabled"})
    check(receipt_data.get("unusedVerified") is True and c["ordersEnabled"] is True
          and c["runId"] != run and re.fullmatch("[1-9][0-9]{0,19}",c["runId"])
          and re.fullmatch("[1-9][0-9]{0,19}",c["ciRunId"]) and c["runId"] != c["ciRunId"]
          and re.fullmatch("[a-f0-9]{40}",c["candidateSha"]) and re.fullmatch("[a-f0-9]{64}",c["planSha256"])
          and all(active[k] == v for k,v in c.items()) and active["ordersEnabled"] is True)
    check(prior["repository"]["full_name"] == REPO and str(prior["id"]) == c["runId"]
          and prior["status"] == "completed" and prior["conclusion"] == "failure"
          and prior["head_branch"] == "master" and prior["head_sha"] == c["candidateSha"]
          and prior["path"] == ".github/workflows/disdex-sealed-approval.yml"
          and prior["actor"]["login"] == REPO.split("/")[0] and prior["run_attempt"] == 1
          and prior["event"] == "workflow_dispatch")


def subset_release(ssh, mode, plan, run, ci, candidate, request):
    check(request == "subset,"+SUBSET_ID and mode in ("preflight", "apply") and ci != run)
    record = bridge("get_goal_status",goal_id=SUBSET_ID)["approval"]
    pending = record.get("goalActiveClaim")
    if pending:
        check(mode == "apply" and record.get("status") == "DISPATCHED"
              and record.get("id") == SUBSET_ID and record["goal"]["fingerprint"] == SUBSET_FP
              and record["goal"]["scope"] == SUBSET_SCOPE and record["goal"]["operation"] == SUBSET_OP
              and record["ordersEnabled"] is True and record["requestActor"] == REPO.split("/")[0]
              and record["planSha256"] == SUBSET_FP and record["approvedAt"])
        old = pending["runId"]
        check(old != run and re.fullmatch("[1-9][0-9]{0,19}",old))
        raw = Path("docs/implementation/goal-campaigns", SUBSET_ID+".json").read_bytes()
        check(raw == subset_manifest(plan))
        item = (SUBSET_ID,sha(raw),plan,SUBSET_FP)
    else:
        item = paired_document(SUBSET_ID, 0, plan, subset=True)
    evidence = {}
    def invoke(stage, body):
        command = shlex.join(["/usr/bin/python3", "-I", "-B", "-c", subset_boot(),
                              stage, plan, run, ci, candidate, item[1]])
        if stage == "preflight":
            raw = subprocess.run([*ssh, command], input=body, capture_output=True, timeout=800, check=True).stdout
        else:
            check(stage == "apply")
            expected = dict(phase="READY_FOR_SCOPED_SIGNATURE", memberCount=5, goalId=SUBSET_ID,
                            ordersEnabled=True, planSha256=plan, runId=run, ciRunId=ci, candidateSha=candidate)
            def renew():
                gid, campaign, release, fp = item
                current = bridge("get_goal_status", goal_id=gid)["approval"]
                active = current.get("goalActiveClaim")
                check(current.get("status") == "DISPATCHED" and active and current.get("id") == gid
                      and active.get("runId") == run and active.get("candidateSha") == candidate
                      and active.get("ciRunId") == ci and active.get("planSha256") == campaign
                      and active.get("ordersEnabled") is True and current.get("goal", {}).get("fingerprint") == fp)
                fresh = bridge("claim_goal_release", goal_id=gid, run_id=run, ci_run_id=ci,
                               target_sha=candidate, plan_sha256=campaign, execution_plan_sha256=release,
                               orders_enabled=True)
                check(fresh["goalId"] == gid and fresh["goalFingerprint"] == fp
                      and fresh["planSha256"] == campaign and fresh["signedPlanSha256"] == release
                      and fresh["candidateSha"] == candidate and fresh["ciRunId"] == ci
                      and fresh["runId"] == run and fresh["ordersEnabled"] is True
                      and re.fullmatch("[!-~]+", fresh["token"]) and fresh["token"] != body)
                return [fresh["token"]]
            raw = phase_exchange([*ssh, command], [body], expected, renew)
        receipt(raw, stage, plan, run)
        data = json.loads(raw)
        check(data.get("goalId") == SUBSET_ID and data.get("candidateSha") == candidate
              and data.get("ciRunId") == ci and data.get("goalFingerprint") == SUBSET_FP
              and type(data.get("memberCount")) is int and data["memberCount"] == 5
              and type(data.get("until")) is int and data["until"] == SUBSET_END
              and all(data.get(k) is True for k in ("otherScopesUnchanged", "ddContinuous",
                    "holdPreserved", "rollbackVerified", "privateCiVerified", "scopeVerified"))
              and (stage != "apply" or data.get("readbackVerified") is True))
        if stage == "preflight":
            evidence.update(data)
        return tuple(data[k] for k in ("termPlan", "previousBoot", "privateCiDigest"))
    before = invoke("preflight", b"")
    check(all(re.fullmatch("[0-9a-f]{64}", x) for x in before))
    if pending:
        # Root returned a plan-bound signed preflight proving that no marker,
        # service transition or authority was written for this prior grant.
        previous = json.loads(subprocess.check_output(
            ["gh","api",f"repos/{REPO}/actions/runs/{old}"],timeout=25))
        check_unpublished_subset(evidence,previous,pending,run)
        github_ci(pending["ciRunId"],pending["candidateSha"],WORKFLOW)
        current = bridge("get_goal_status",goal_id=SUBSET_ID)["approval"]
        check(current["id"] == SUBSET_ID and current["status"] == "DISPATCHED"
              and current["goalActiveClaim"] == pending and current["goal"] == record["goal"])
        bridge("finish_goal_release",goal_id=SUBSET_ID,run_id=old,outcome="failure",final=False)
        check(item == paired_document(SUBSET_ID,0,plan,subset=True))
    else:
        check("unissuedClaim" not in evidence and "unusedVerified" not in evidence)
    if mode == "apply":
        tx = {"state": "pending"}
        with grant_for(item, run, ci, candidate, tx, complete=True) as token:
            tx["state"] = "indeterminate"
            check(invoke("apply", token) == before)
            tx["state"] = "verified"
    print("SUBSET_" + mode.upper() + "_VERIFIED")


def paired_document(gid, index, plan, *, evidence_packet=None, failed_run=None, bounded=None, subset=False):
    check(gid != COMPLETED_SUBSET)
    check(re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", gid))
    raw = Path("docs/implementation/goal-campaigns", gid + ".json").read_bytes()
    doc = json.loads(raw)
    record = bridge("get_goal_status", goal_id=gid)["approval"]
    purpose = record["goal"]
    check((gid == SUBSET_ID) == subset and (purpose.get("fingerprint") == SUBSET_FP) == subset
          and (purpose.get("strategyId") == "sealed-"+SUBSET_POLICY) == subset)
    if subset:
        check(index == 0 and bounded is None and evidence_packet is None and failed_run is None
              and record.get("requestActor") == REPO.split("/")[0]
              and record.get("operation") == SUBSET_OP and record.get("scope") == SUBSET_SCOPE
              and purpose.get("safeguardProfile") == "FAIL_CLOSED_SIGNED_ROOT_V1"
              and raw == subset_manifest(plan))
    if bounded is not None:
        check(index in (0,1) and failed_run is None and evidence_packet is None)
        check_bounded_document(doc, bounded)
        check(doc.get("strategyId")==bounded_strategy(doc.get("scope"),doc.get("policySha256"))
              and purpose.get("safeguardProfile")=="FAIL_CLOSED_SIGNED_ROOT_V1")
    else:
        check("boundedPair" not in doc)
    operation, scope = [
        ("V12_V4_SCOPED_ORDER_ENABLE", "V12_V4") if bounded is not None else
        ("STABLE4_RUNNERS_SCOPED_ORDER_ENABLE_BUNDLE", "STABLE4_SCOPED_RUNNERS"),
        ("SEALED_HYPE_STRATEGY_SWITCH", "HYPE_TREND_LONG")
    ][index]
    check(record["id"] == gid and record.get("approvedAt") and ((failed_run is None and record["status"]=="APPROVED" and not record.get("goalActiveClaim"))
          or (failed_run is not None and record["status"]=="DISPATCHED" and record["goalActiveClaim"]["runId"]==failed_run))
          and record["ordersEnabled"] is True
          and purpose["fingerprint"] == doc["goalFingerprint"] == record["planSha256"]
          and purpose["ordersEnabled"] is True and purpose["kind"] == "SWITCH_STRATEGY_LOGIC"
          and purpose["target"] == DEPLOYMENT_TARGET and purpose["operation"] == operation
          and purpose["scope"] == purpose["subject"] == scope
          and re.fullmatch("sealed-[0-9a-f]{64}", purpose["strategyId"])
          and all(doc[k] == purpose[k] for k in ("scope","operation","subject","kind","strategyId","target"))
          and doc["schema"] == "disdex-owner-purpose-release/v1"
          and doc["sourceBinding"] == "GITHUB_RUN_HEAD_SHA"
          and doc["executionPlanSha256"] == plan
          and all(doc[k] is True for k in ("sealedRelease","preserveAuthority","independentCertification"))
          and ((evidence_packet is None and doc["ordersEnabled"] is True and "evidencePacketSha256" not in doc)
               or (index==0 and evidence_packet is not None and doc["ordersEnabled"] is False
                   and doc.get("evidencePacketSha256")==evidence_packet and doc.get("preparationOnly") is True))
          and all(doc["safeguards"][k] is True for k in GUARDS))
    return gid, sha(raw), plan, purpose["fingerprint"]


@contextmanager
def grant_for(item, run, ci, candidate, transaction, *, enabled=True, complete=False):
    gid, campaign, plan, fp = item
    common = dict(goal_id=gid, run_id=run)
    claimed = False
    try:
        try:
            grant = bridge("claim_goal_release", **common, ci_run_id=ci, target_sha=candidate,
                           plan_sha256=campaign, execution_plan_sha256=plan, orders_enabled=enabled)
            claimed = True
        except Exception:
            active = bridge("get_goal_status", goal_id=gid)["approval"].get("goalActiveClaim") or {}
            claimed = active.get("runId") == run and active.get("planSha256") == campaign
            raise
        check(grant["goalId"] == gid and grant["goalFingerprint"] == fp and grant["planSha256"] == campaign
              and grant["signedPlanSha256"] == plan and grant["candidateSha"] == candidate
              and grant["ciRunId"] == ci and grant["runId"] == run and grant["ordersEnabled"] is enabled
              and re.fullmatch("[!-~]+",grant["token"]))
        yield grant["token"]
    finally:
        if claimed and transaction["state"] != "indeterminate":
            bridge("finish_goal_release", **common,
                   outcome="success" if transaction["state"]=="verified" else "failure", final=complete and transaction["state"]=="verified")


def phase_exchange(argv, payload, expected, renew):
    from queue import Queue
    from threading import Thread
    child = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, bufsize=0)
    try:
        data = memoryview(json.dumps(payload).encode("ascii") + b"\n")
        while data:
            sent = child.stdin.write(data)
            check(sent)
            data = data[sent:]
        replies=Queue(maxsize=1)
        def receive():
            replies.put(child.stdout.readline(8193))
        Thread(target=receive,daemon=True).start()
        # Wait for the protected warmup before requesting fresh grants.
        # This is a transport deadline only. Never extend a grant or claim.
        joint = expected.get("phase") == "READY_FOR_FRESH_JOINT_SIGNATURES"
        # Keep time inside the job for post-start observation, rollback and
        # receipts. Only a reviewed three-party handshake has this budget.
        bounded = joint and expected.get("preparationOrdersEnabled") is False
        scoped = expected.get("phase") == "READY_FOR_SCOPED_SIGNATURE"
        if scoped:
            check(expected.get("memberCount") == 5 and expected.get("goalId") == SUBSET_ID
                  and expected.get("ordersEnabled") is True and len(payload) == 1)
        record=replies.get(timeout=3000 if bounded else 4800 if joint or scoped else 800)
        check(len(record)<=8192 and record.endswith(b"\n"))
        check(json.loads(record) == expected)
        fresh = renew()
        size=1 if scoped or expected.get("ordersEnabled") is False else 2
        if bounded:
            check(re.fullmatch("[0-9a-f]{64}",expected["preparationPlanSha256"]))
            size=3
        check(len(payload)==len(fresh)==size and len(set(payload+fresh))==2*size)
        # The remote verifier still checks expiry before each mutation.
        # After signature use, wait for the single terminal receipt, never resend.
        raw, _ = child.communicate(json.dumps(fresh).encode("ascii")+b"\n",
                                   timeout=1050 if bounded else 300 if scoped else 120)
        check(child.returncode == 0 and len(raw) <= 8192)
        return raw
    finally:
        if child.poll() is None:
            child.stdin.close()
            child.wait(timeout=120)
        child.stdout.close()


def renew_pair(items,run,ci,candidate,*,enabled=True):
    fresh = []
    for gid, campaign, plan, fp in items:
        row = bridge("get_goal_status",goal_id=gid)["approval"]
        active = row.get("goalActiveClaim") or {}
        check(row["id"] == gid and row["status"]=="DISPATCHED" and row["goal"]["fingerprint"]==fp
              and active.get("runId")==run and active.get("ciRunId")==ci and active.get("candidateSha")==candidate
              and active.get("planSha256")==campaign and active.get("ordersEnabled") is enabled)
        grant = bridge("claim_goal_release",goal_id=gid,run_id=run,ci_run_id=ci,target_sha=candidate,
                       plan_sha256=campaign,execution_plan_sha256=plan,orders_enabled=enabled)
        check(grant["goalId"]==gid and grant["goalFingerprint"]==fp and grant["planSha256"]==campaign
              and grant["signedPlanSha256"]==plan and grant["candidateSha"]==candidate
              and grant["ciRunId"]==ci and grant["runId"]==run and grant["ordersEnabled"] is enabled
              and re.fullmatch("[!-~]{1,16384}",grant["token"]))
        fresh.append(grant["token"])
    return fresh


def prepare_evidence(ssh,mode,packet,run,ci,candidate,request):
    kind,gid,proof=request.split(",")
    check(kind=="evidence" and re.fullmatch("[0-9a-f]{64}",proof) and packet!=proof)
    item=paired_document(gid,0,proof,evidence_packet=packet)
    campaign=item[1]
    transaction={"state":"before_dispatch"}
    with ExitStack() as stack:
        initial = [stack.enter_context(grant_for(item,run,ci,candidate,transaction,enabled=False))] if mode=="apply" else []
        cmd=shlex.join(["/usr/bin/python3","-I","-B","-c",BOOT,mode,packet,run,ci,candidate,
                        campaign,"evidence",proof])
        transaction["state"]="indeterminate"
        if mode=="apply":
            expected=dict(phase="READY_FOR_FRESH_EVIDENCE_SIGNATURE",runId=run,candidateSha=candidate,
                          planSha256=packet,evidencePlanSha256=proof,ordersEnabled=False)
            raw=phase_exchange([*ssh,cmd],initial,expected,lambda:renew_pair([item],run,ci,candidate,enabled=False))
        else:
            raw=subprocess.run([*ssh,cmd],input=b"[]",capture_output=True,timeout=800,check=True).stdout
        receipt(raw,mode,packet,run)
        result=json.loads(raw)
        check(result.get("ordersEnabled") is False and result.get("liveCertificatePublished") is False and
              result.get("candidateSha")==candidate and result.get("evidencePlanSha256")==proof)
        transaction["state"]="verified"


def bounded_strategy(scope, policy_hash):
    check(scope in ("V12_V4","HYPE_TREND_LONG") and isinstance(policy_hash,str)
          and re.fullmatch("[a-f0-9]{64}",policy_hash))
    return "sealed-"+sha(("bounded-pair-v1|"+scope+"|6|2027-06-13T03:00:00Z|"+policy_hash).encode("ascii"))


def check_bounded_document(d, peer):
    check(d.get("boundedPair") is True and d.get("pairedPlanSha256")==peer
          and re.fullmatch("[0-9a-f]{64}",peer)
          and isinstance(d.get("executionPlanSha256"),str) and re.fullmatch("[0-9a-f]{64}",d["executionPlanSha256"]) and d["executionPlanSha256"]!=peer
          and d.get("notAfter")=="2027-06-13T03:00:00Z"
          and type(d.get("maxCalendarMonths")) is int and d["maxCalendarMonths"]==6
          and all(d.get(k) is True for k in ("preserveGlobalHold","preserveStops","preservePositions",
              "preserveCumulativeDd","noRiskReset","preserveOtherProcesses","checkRollback",
              "signedBeforeAfter","independentCertification","preserveAuthority","ordersEnabled"))
          and not any(k in d for k in ("restoreOnly","maintenanceOnly","recoveryOnly","preparationOnly")))


def verify_bounded_stage(data,phase,mode,run):
    check(phase in ("certificate","activate") and data.get("boundedPhase")==phase)
    check(mode in ("preflight","apply"))
    if phase=="certificate" or mode=="preflight":
        check(data.get("ordersEnabled") is False and data.get("orderPermitIssued") is False
              and data.get("runnerSwitchPerformed") is False)
    if phase=="activate" or mode=="apply":
        source=data.get("certificateRun")
        check(isinstance(source,str) and re.fullmatch("[1-9][0-9]{0,19}",source)
              and (source==run)==(phase=="certificate") and data.get("certificateVerified") is True
              and re.fullmatch("[0-9a-f]{64}",data.get("certificateSha256","")))


def bounded_boot(items, preparation, executor):
    # Both reviewed manifests must independently bind the same complete executor.
    check(len(items)==2 and len({x[0] for x in [*items,preparation]})==3)
    check(len({x[2] for x in [*items,preparation]})==3)
    for gid,h,plan,_ in [*items,preparation]:
        check(re.fullmatch("[0-9a-f]{64}",plan) and re.fullmatch("[0-9a-f-]{36}",gid))
        raw=Path("docs/implementation/goal-campaigns",gid+".json").read_bytes()
        check(sha(raw)==h)
        d=json.loads(raw)
        check(d["executionPlanSha256"]==plan)
        stage=d["boundedPhase"]
        check(stage in ("certificate","activate"))
        if gid==items[0][0]:phase=stage
        else:check(stage==phase)
        if gid==preparation[0]:
            check(d["preparationOnly"] is True and d["ordersEnabled"] is False)
            continue
        pins={"controller.py":d["executorSha256"],"private_transition.py":d["transitionSha256"],
              "semiannual_grants.py":d["grantVerifierSha256"]}
        check(d["boundedPair"] is True and pins["controller.py"]==executor)
        check(len(set(pins.values()))==3 and all(re.fullmatch("[a-f0-9]{64}",v) and
              v not in JOINT_EXECUTOR.values() for v in pins.values()))
        if gid==items[0][0]:required=pins
        else:check(required==pins)
    guard="""check(packet.get("boundedPair") is True and mode in ("inspect-joint","preflight","apply"))
check(packet.get("boundedPhase")==phase)
check(packet.get("preparationPlanSha256")==bounded and packet.get("preparationOrdersEnabled") is False)
check(pair==[peer,peer_doc] and campaign==primary_doc)
check(packet.get("requireBothScopes") is True and packet.get("pairedPlanSha256")==peer)
"""
    head="phase = "+repr(phase)+"\nrequired = "+repr(required)+"\nbounded,peer,peer_doc,primary_doc = "+repr((preparation[2],items[1][2],items[1][1],items[0][1]))+"\n"
    body=BOOT.split("\n",1)[1]
    anchor='check("boundedPair" not in packet)\n'
    check(body.count(anchor)==1)
    return head+body.replace(anchor,guard),phase


# The HP service verifies five independent GitHub resources per claim.
# Check on its egress before the first claim. Never retry a partial set,
# cache a trust decision or log credentials. The readiness hint grants nothing.
CAPACITY_PROBE=r"""
from urllib.request import Request,build_opener,HTTPRedirectHandler,ProxyHandler
import json,time
class Direct(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
u="https://api.github.com/rate_limit"
req=Request(u,headers={"User-Agent":"DisDex-Goal-Candidate-Attestation/1.0","Cache-Control":"no-cache"})
with build_opener(ProxyHandler({}),Direct).open(req,timeout=12) as res:
    if res.status!=200 or res.geturl()!=u:raise ValueError()
    d=json.loads(res.read(32768))['resources']['core']
    print(json.dumps([d['remaining'],d['reset']]))
"""

def check_joint_capacity(data,now):
    remaining,reset=json.loads(data)
    check(type(remaining) is type(reset) is int and now<reset and remaining>=3*2*5+2)

def require_joint_capacity(ssh):
    import time
    cmd=shlex.join(['/usr/bin/python3','-IB','-c',CAPACITY_PROBE])
    out=subprocess.run([*ssh,cmd],input=b'',capture_output=True,check=True,timeout=28).stdout
    check_joint_capacity(out,int(time.time()))

def paired(ssh, mode, plan, run, ci, candidate, pair):
    prior=None
    if pair.startswith("return,"):
        request=pair.split(",",1)[1]
        _,_,_,prior,_,_,claims=failed_pair(request,plan)
        if mode=="apply":
            import time
            check_expired(claims,int(time.time()*1000))
        pair=request.rsplit(",",1)[0]
    bounded=pair.startswith("bounded,")
    if bounded:
        import time
        check(prior is None and mode in ("preflight","apply") and time.time()<1812855600)
        pair=pair.split(",",1)[1]
    first, second, other = pair.split(",")
    check(first != second and re.fullmatch("[0-9a-f]{64}", other) and plan != other)
    if bounded:
        activation,_,executor,_,_,preparation=single_document(first,plan,bounded_peer=other)
        items=[paired_document(first,0,plan,bounded=other),paired_document(second,1,other,bounded=plan)]
        check(activation==items[0] and preparation[0] not in (first,second))
    else:
        items = [paired_document(first,0,plan,failed_run=prior), paired_document(second,1,other,failed_run=prior)]
    boot,phase=bounded_boot(items,preparation,executor) if bounded else (BOOT,None)
    final=phase=="activate"
    # Validate the actual sealed files before consuming either approval.
    # BOOT repeats verification immediately before exec under the same plan hash.
    if not prior and mode == "apply":
        probe = shlex.join(["/usr/bin/python3","-I","-B","-c",boot,"inspect-joint",plan,run,ci,candidate,
                            items[0][1],other,items[1][1]])
        result = subprocess.run([*ssh,probe],input=b"",capture_output=True,timeout=60,check=True)
        check(result.stdout == b"JOINT_EXECUTOR_VERIFIED\n")
        if bounded:require_joint_capacity(ssh)
    transaction = {"state":"before_dispatch"}
    with ExitStack() as stack:
        tokens = [stack.enter_context(grant_for(i,run,ci,candidate,transaction,complete=final) if bounded else grant_for(i,run,ci,candidate,transaction)) for i in items] if mode == "apply" else []
        if bounded and mode=="apply":
            tokens.append(stack.enter_context(grant_for(preparation,run,ci,candidate,transaction,enabled=False,complete=final)))
        stage="return-"+prior+"-"+mode if prior else mode
        cmd = shlex.join(["/usr/bin/python3","-I","-B","-c",boot,stage,plan,run,ci,candidate,
                          items[0][1],other,items[1][1]])
        # Once submitted, retain both claims for receipt reconciliation on a lost response.
        transaction["state"] = "indeterminate"
        if mode=="apply":
            expected=dict(phase="READY_FOR_FRESH_JOINT_SIGNATURES",runId=run,candidateSha=candidate,
                          planSha256=plan,pairedPlanSha256=other)
            if bounded:
                expected.update(preparationPlanSha256=preparation[2],preparationOrdersEnabled=False)
            def refresh():
                grants=renew_pair(items,run,ci,candidate)
                if bounded:
                    grants+=renew_pair([preparation],run,ci,candidate,enabled=False)
                return grants
            raw=phase_exchange([*ssh,cmd],tokens,expected,refresh)
        else:
            raw=subprocess.run([*ssh,cmd],input=b"[]",capture_output=True,timeout=800,check=True).stdout
        receipt(raw,mode,plan,run)
        data=json.loads(raw)
        if bounded:
            verify_bounded_stage(data,phase,mode,run)
            check(data.get("preparationPlanSha256")==preparation[2] and data.get("preparationOrdersEnabled") is False)
            check(data.get("boundedPair") is True and data.get("notAfter")=="2027-06-13T03:00:00Z"
                  and all(data.get(k) is True for k in ("preserveOtherProcesses","termBindingsVerified",
                  "signedBeforeAfter","rollbackVerified","holdUnchanged","residentStopsVerified")))
        check(data["pairedPlanSha256"] == other and data["candidateSha"] == candidate and
              data["bothScopesVerified"] is True and data["ddContinuityVerified"] is True)
        transaction["state"] = "verified"


def verify_failed_restore(old,current,goal,plan):
    # Only record failure on a terminal, orderless preparation. No authorization or launch.
    check(old["executionPlanSha256"]==plan and re.fullmatch("[a-f0-9]{64}",plan)
          and old.get("kind")==goal.get("kind")=="RESTORE_RUNNER_LIVE"
          and old.get("scope")==old.get("subject")==goal.get("subject")==goal.get("scope")=="V12_V4"
          and old["target"]==goal["target"]==DEPLOYMENT_TARGET and goal["ordersEnabled"] is True
          and old["operation"]==goal["operation"]=="V12_V4_LIVE"
          and old["restorePhase"]=="prepare" and old["ordersEnabled"] is False
          and old["schema"]=="disdex-owner-purpose-release/v1" and old["sourceBinding"]=="GITHUB_RUN_HEAD_SHA"
          and not any(k in old for k in ("recoveryOnly","maintenanceOnly","pairedPlanSha256","preparationOnly"))
          and all(old[k] is True for k in ("noRestart","restoreOnly","preserveOtherProcesses",
              "preservePositions","noRiskReset","signedBeforeAfter","preserveCumulativeDd","preserveGlobalHold")))
    for d in (old,current):
        check(all(re.fullmatch("[a-f0-9]{64}",d[k]) for k in ("executionPlanSha256","restoreExecutorSha256")))
    check(json.dumps(dict(old,executionPlanSha256=current["executionPlanSha256"],
          restoreExecutorSha256=current["restoreExecutorSha256"]),sort_keys=True)==json.dumps(current,sort_keys=True))


UNUSED_RESTORE = ("1a98bb6267c1a38b1b87640a3ba82b42085bf27ead2373d5f92e951c3956559d",
    "aeb0b114f4acb8a47424f4848ddf7d4d072c23475f7cc6fdc3689907af4e725e",
    "723efcc5a02b70282d30a29144924d1507b044220c4a88e4282624f18ccef3cf",
    "15b1f21ae5e190ab78df0139251b51385f1207d5ccd5e7eef65aa89cd4e2b174")

def verify_restore_interruption(row, raw, packet, *, post=False):
    d=json.loads(raw)
    if post:check(sha(raw)==post_binding(packet)[0])
    else:check((packet,sha(raw),d["restoreExecutorSha256"])==UNUSED_RESTORE[:3])
    g=row["goal"]
    check(d["goalFingerprint"]==row["planSha256"]==g["fingerprint"] and d["executionPlanSha256"]==packet
        and g["kind"]==d["kind"]=="RESTORE_RUNNER_LIVE" and g["operation"]==d["operation"]=="V12_V4_LIVE"
        and all(g[k]==d[k] for k in ("target","scope","subject"))
        and d["ordersEnabled"] is g["ordersEnabled"] is True and d["restoreOnly"] is True
        and d["preserveAuthority"] is True and all(d["safeguards"][k] is True for k in GUARDS))

RESTORE_FAILURE_CHECK = r"""
import sys,os,hashlib,json,stat,fcntl
from pathlib import Path
def need(ok):
    if not ok:raise SystemExit(1)
def read(p):
    with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        s=os.fstat(f.fileno())
        need(p.resolve()==p and s.st_uid==s.st_gid==0 and stat.S_ISREG(s.st_mode) and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o400 and 0<s.st_size<=4000000)
        return f.read()
h=lambda b:hashlib.sha256(b).hexdigest()
old,plan,exe,gid,receipt=sys.argv[1:]
root=Path('/var/lib/disdex/unified-deploy')
with (root/'deployment-execution.lock').open('rb') as lock:
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    d=root/'sealed-releases'/plan
    raw=read(d/'plan.json')
    packet=json.loads(raw)
    need(h(raw)==plan and packet['goalId']==gid and packet['restoreOnly'] is True)
    need(h(read(d/'controller.py'))==packet['files']['controller.py']==exe)
    for name,digest in packet['files'].items():need(h(read(d/name))==digest)
    # Pinned local receipt verifies rejection during validation before token consumption or durable changes.
    need(h(read(root/('rollback-failure-'+old+'.json')))==receipt)
    print('NO_TRANSACTION')
"""
HYPE_ROLLBACK_REQUEST = (
    "6477fc7b-5435-4934-bbf2-7fb4a2c7f205",
    "52539703022",
    "284c160e4b7526202c7b55ba1799fef7b841039e35e8f69f3017ffd98e631b0d",
    "9a145b4fbd7bb7fbd628428c8a36606db289fb1124c756b0f14fb2a019b1bc29",
    "6516325a3fa258f0e86196af7225ef53f90ab42cc8bcfbf3b2c04c53b5de8556",
    "1adb111552c6085ca81a8843ce409807475dfb1c896af53827f44ec16c73d71a",
)


def verify_rolled_back_hype(gid,old,packet,document,executor):
    check((gid,old,packet,document,executor)==HYPE_ROLLBACK_REQUEST[:5])
    return HYPE_ROLLBACK_REQUEST[5]


def verify_unused_attempt(row,prior,raw,gid,old,packet,now,*,rolled_back=False):
    c=row["goalActiveClaim"]
    d=json.loads(raw)
    goal=row["goal"]
    check(row["id"]==gid and row["status"]=="DISPATCHED" and row["approvedAt"] and
          c["runId"]==old and c["ordersEnabled"] is True and c["planSha256"]==sha(raw)
          and 0<c["claimedAt"]<=now-360000 and now<row["requestExpiresAt"])
    check(prior["repository"]["full_name"]==REPO and str(prior["id"])==old
          and prior["head_branch"]=="master" and prior["head_sha"]==c["candidateSha"]
          and prior["path"]==".github/workflows/disdex-sealed-approval.yml"
          and prior["event"]=="workflow_dispatch" and prior["actor"]["login"]==REPO.split("/")[0]
          and prior["run_attempt"]==1 and prior["status"]=="completed" and prior["conclusion"]=="failure")
    if packet==UNUSED_RESTORE[0] and not rolled_back:
        return verify_restore_interruption(row,raw,packet)
    check(d["goalFingerprint"]==goal["fingerprint"]==row["planSha256"]
          and d["kind"]=="RECOVER_SEALED_STATE" and d["operation"]=="SEALED_HYPE_REAUTH"
          and all(d[k]==goal[k] for k in ("operation","kind","subject","target","scope","strategyId"))
          and d["executionPlanSha256"]==packet and all(d[k] is True for k in
          ("ordersEnabled","recoveryOnly","reissueOnlyAfterExpiry","preserveAuthority","noRestart"))
          and all(d["safeguards"][k] is True for k in GUARDS))
    if rolled_back:
        return verify_rolled_back_hype(gid,old,packet,sha(raw),d["recoveryExecutorSha256"])
    # Only the audited executor that creates the exclusive transaction directory
    # before every write. Other binaries require independent proof.
    check(packet=="77daa0b48a9e2e7d1df12ca9ef6f4d24b44fc9320dfea111be9459cee0014007" and sha(raw)=="2ba494e8096fb16ddf103b922a81cf3e1568fc12a5d85f856150b1503194b099")


UNUSED_CHECK = r"""
import sys,os,hashlib,json,stat,fcntl
from pathlib import Path
def need(ok):
    if not ok:raise SystemExit(1)
def read(path):
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f:
        s=os.fstat(f.fileno())
        need(s.st_uid==0 and stat.S_ISREG(s.st_mode) and not s.st_mode&0o022)
        return f.read()
def h(x):return hashlib.sha256(x).hexdigest()
root=Path("/var/lib/disdex/unified-deploy")
run,packet,exe,gid=sys.argv[1:]
with os.fdopen(os.open(root/"deployment-execution.lock",os.O_RDONLY|os.O_NOFOLLOW),"rb") as lock:
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    folder=root/"sealed-releases"/packet
    raw=read(folder/"plan.json")
    need(h(raw)==packet and json.loads(raw)["goalId"]==gid)
    need(h(read(folder/"controller.py"))==exe==json.loads(raw)["files"]["controller.py"])
    try:os.lstat(root/("h48-reauth-"+run))
    except FileNotFoundError:pass
    else:raise SystemExit(1)
    boot=read(root/"stable4-pinned-boot-restore"/"plan.json")
    need(h(boot)=="7d3285c4cf8740ef9306c5a64252ba24531dfbe817a976b238852e7ce3c6bdd2")
    row,=[r for r in json.loads(boot)["runners"] if r["scope"]=="HYPE_TREND_LONG"]
    path="/etc/disdex/stable4/h48-stop8/"+row["sha"]+".order-enable.json"
    pin,=[v for k,v in row["artifacts"] if k==path]
    need(h(read(path))==pin=="604b8162e28573dde7d2d1a5fd1283c6020dfc38f053f078eba0eadb9c8284d1")
    print("NO_TRANSACTION")
"""



DD_RETURNED_PROOF = r"""
import os,sys,fcntl,json,hashlib,stat,subprocess
from pathlib import Path
def h(b):return hashlib.sha256(b).hexdigest()
def require(x):
 if not x:raise ValueError('verification failed')
root=Path('/var/lib/disdex/unified-deploy')
unit='disdex-stable4-live-dd-writer.service'
plan,run,executor=sys.argv[1:]
def read(p):
 st=p.lstat()
 require(p.resolve()==p and stat.S_ISREG(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022)
 return p.read_bytes()
with open(root/'deployment-execution.lock','rb') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 d=root/'sealed-releases'/plan
 require(h(read(d/'plan.json'))==plan and h(read(d/'controller.py'))==executor)
 tx=root/('dd-admission-'+run)
 require(tx.resolve()==tx and tx.lstat().st_uid==0 and stat.S_IMODE(tx.lstat().st_mode)==0o700)
 require(read(tx/'unit')==read(Path('/etc/systemd/system')/unit))
 require(set(p.name for p in tx.iterdir())=={'unit','ledger','book'})
 require(not os.path.lexists(Path('/run/systemd/system')/(unit+'.d')))
 s=dict(line.split('=',1) for line in subprocess.check_output(['/usr/bin/systemctl','show',unit,'-p','MainPID,ActiveState,SubState,NeedDaemonReload,ExecMainStartTimestampMonotonic,NRestarts,DropInPaths,RuntimeDirectoryPreserve'],text=True).splitlines())
 require(s['ActiveState']=='active' and s['SubState']=='running' and s['NeedDaemonReload']=='no' and s['RuntimeDirectoryPreserve']=='no' and not s['DropInPaths'])
 proof=[plan,run,executor,h(read(Path('/etc/systemd/system')/unit)),h(read(tx/'unit')),s]
 pins=json.loads(read(d/'plan.json'))['files']
 require(set(p.name for p in d.iterdir())==set(pins)|{'plan.json'})
 for k,v in pins.items():require(Path(k).name==k and h(read(d/k))==v)
 sys.path.insert(0,str(d))
 import controller as c
 r=c.dependencies()
 require(c.pidof(r,False,c.BASE)==int(s['MainPID']) and len(c.snapshot(r)[0])==7)
 _,data=c.Pair(r.ROOT/'shared/stable4-live',lambda:None).freeze()
 r.verify_mark(*data,int(s['MainPID']),r.tick())
 c.continuity([c.parse(read(tx/k)) for k in ('ledger','book')],data)
 print(h(json.dumps(proof,sort_keys=True,separators=(',',':')).encode()))
"""

def dd_returned(row, prior, raw, gid, old, plan, now):
    # Only a terminal failure with this reviewed writer and its independent host proof.
    doc = json.loads(raw)
    goal = row["goal"]
    claim = row["goalActiveClaim"]
    check(sha(raw) == "fe08df8e476801c880830afe4360848db1aa5a64484b762ce97053d68236a975"
          and claim["planSha256"] == sha(raw) and doc["executionPlanSha256"] == plan
          and row["id"] == gid and row["status"] == "DISPATCHED"
          and row["planSha256"] == goal["fingerprint"] == doc["goalFingerprint"]
          and goal["operation"] == doc["operation"] == "SEALED_DD_REPAIR"
          and goal["scope"] == doc["scope"] == "DD_STATE_ONLY"
          and all(goal[k] == doc[k] for k in ("subject","target","kind","strategyId"))
          and claim["ordersEnabled"] is doc["ordersEnabled"] is goal["ordersEnabled"] is False
          and recovery_process_policy(doc) and all(doc["safeguards"][k] is True for k in GUARDS))
    check(prior["repository"]["full_name"] == REPO and prior["head_branch"] == "master"
          and prior["event"] == "workflow_dispatch" and prior["actor"]["login"] == REPO.split("/")[0]
          and prior["path"] == ".github/workflows/disdex-sealed-approval.yml"
          and prior["run_attempt"] == 1 and prior["status"] == "completed" and prior["conclusion"] == "failure"
          and str(prior["id"]) == old == claim["runId"] and prior["head_sha"] == claim["candidateSha"]
          and 0 < row["approvedAt"] <= claim["claimedAt"] <= now - 360000 and now < row["requestExpiresAt"])
    return doc["recoveryExecutorSha256"]

def close_dd_returned(ssh, request, plan):
    import time
    _,gid,old=request.split(",")
    check(re.fullmatch("[a-f0-9-]{36}",gid) and re.fullmatch("[1-9][0-9]{5,19}",old))
    def status():return bridge("get_goal_status",goal_id=gid)["approval"]
    row=status()
    prior=json.loads(subprocess.check_output(["gh","api",f"repos/{REPO}/actions/runs/{old}"],timeout=25))
    raw=subprocess.check_output(["gh","api","-H","Accept: application/vnd.github.raw+json",
        f"repos/{REPO}/contents/docs/implementation/goal-campaigns/{gid}.json?ref={prior['head_sha']}"],timeout=25)
    executor=dd_returned(row,prior,raw,gid,old,plan,int(time.time()*1000))
    claim=row["goalActiveClaim"]
    github_ci(claim["ciRunId"],claim["candidateSha"],WORKFLOW)
    command=shlex.join(["/usr/bin/python3","-I","-B","-c",DD_RETURNED_PROOF,plan,old,executor])
    proof=subprocess.run([*ssh,command],capture_output=True,timeout=30,check=True).stdout
    check(proof==b"368414cfbec51e543a71c9c9cf164459c0d8b5f2e3f8011e5e74732afbbd8f9a\n" and status()==row)
    bridge("finish_goal_release",goal_id=gid,run_id=old,outcome="failure",final=False)
    after=status()
    check(after["status"]=="APPROVED" and not after.get("goalActiveClaim") and
          all(after[k]==row[k] for k in ("goal","approvedAt","requestExpiresAt","ordersEnabled")))


EVIDENCE_RETURNED_PROOF = r"""
import fcntl, hashlib, json, os, re, stat, sys, time
from pathlib import Path
def need(ok):
    if not ok: raise ValueError('INVALID_RESTORATION')
def digest(data):return hashlib.sha256(data).hexdigest()
def trusted(p):
    s=p.lstat()
    need(p.resolve(strict=True)==p and s.st_uid==0 and not s.st_mode&0o022)
    return s
def read(p,mode=None):
    s=trusted(p)
    need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and 0<s.st_size<16777216)
    if mode is not None:need(stat.S_IMODE(s.st_mode)==mode)
    with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
        data=f.read(16777216)
        need(os.path.samestat(s,os.fstat(f.fileno())) and len(data)==s.st_size)
        return data
root=Path('/var/lib/disdex/unified-deploy')
plan,old,executor,gid,manifest,head,ci,pin=sys.argv[1:]
need(re.fullmatch('[a-f0-9]{64}',plan) and re.fullmatch('[1-9][0-9]{5,19}',old))
trusted(root)
lock=root/'deployment-execution.lock'
need(stat.S_ISREG(trusted(lock).st_mode))
with os.fdopen(os.open(lock,os.O_RDONLY|os.O_NOFOLLOW),'rb') as f:
    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
    d=root/'sealed-releases'/plan
    trusted(d)
    need(digest(read(d/'plan.json'))==plan and digest(read(d/'controller.py'))==executor)
    tx=root/('renewal-'+old)
    need(stat.S_IMODE(trusted(tx).st_mode)==0o700)
    names=('binding.json','0.before','0.next')
    need(set(x.name for x in tx.iterdir())==set(names))
    data=[read(tx/k,0o400) for k in names]
    need(digest(''.join(map(digest,data)).encode())==pin)
    binding,before,after=map(json.loads,data)
    need([binding[k] for k in ('plan','run','goal','manifest','candidate','ci')]==[plan,old,gid,manifest,head,ci])
    target=before['approvedSha']
    need(re.fullmatch('[a-f0-9]{40}',target) and target==after['approvedSha'])
    need(all(x['ordersEnabled'] is False and x['signatureVerified'] is True for x in (before,after)))
    need(before['expiresAt']<=time.time() and after['expiresAt']>before['expiresAt'])
    need(read(root/'refresh-leases'/'v4'/(target+'.json'),0o600)==data[1])
    need(set(x.name for x in tx.iterdir())==set(names))
    print('RESTORATION_CONFIRMED')
"""

# Only reconcile a failed, reverted evidence attempt. This cannot sign or activate.
EVIDENCE_RETURNS = {
    "192fa37c7604b6adfcc4f06ad4979d0fa551a1516878f818b7390d05269433d2":
        "2d6fd0a63c3198b519b1f2af5b3aff4889e43c2fb63bd7080bfc862247061025",
}

def close_returned_evidence(ssh,request,plan,run):
    import time
    _,gid,old=request.split(",")
    check(re.fullmatch("[a-f0-9-]{36}",gid) and re.fullmatch("[1-9][0-9]{5,19}",old) and old!=run)
    def status():return bridge("get_goal_status",goal_id=gid)["approval"]
    row=status()
    c=row["goalActiveClaim"]
    prior=json.loads(subprocess.check_output(["gh","api",f"repos/{REPO}/actions/runs/{old}"],timeout=25))
    check(prior["repository"]["full_name"]==REPO and prior["head_branch"]=="master"
          and prior["event"]=="workflow_dispatch" and prior["actor"]["login"]==REPO.split("/")[0]
          and prior["path"]==".github/workflows/disdex-sealed-approval.yml" and prior["run_attempt"]==1
          and prior["status"]=="completed" and prior["conclusion"]=="failure"
          and str(prior["id"])==old==c["runId"] and prior["head_sha"]==c["candidateSha"]
          and re.fullmatch("[a-f0-9]{40}",prior["head_sha"]))
    raw=subprocess.check_output(["gh","api","-H","Accept: application/vnd.github.raw+json",
        f"repos/{REPO}/contents/docs/implementation/goal-campaigns/{gid}.json?ref={prior['head_sha']}"],timeout=25)
    d=json.loads(raw)
    goal=row["goal"]
    now=int(time.time()*1000)
    check(sha(raw) in EVIDENCE_RETURNS and c["planSha256"]==sha(raw) and d["executionPlanSha256"]==plan
          and row["id"]==gid and row["status"]=="DISPATCHED" and row["goalClaimHistory"][-1]==c
          and "outcome" not in c and "finishedAt" not in c
          and row["planSha256"]==goal["fingerprint"]==d["goalFingerprint"]
          and all(goal[k]==d[k] for k in ("operation","scope","subject","target","kind","strategyId"))
          and goal["operation"]=="SEALED_TIME37_REISSUE" and goal["scope"]=="V12_V4"
          and row["ordersEnabled"] is c["ordersEnabled"] is d["ordersEnabled"] is goal["ordersEnabled"] is False
          and d["noRestart"] is True and recovery_process_policy(d) and all(d["safeguards"][k] is True for k in GUARDS)
          and 0<row["approvedAt"]<=c["claimedAt"]<=now-360000 and now<row["requestExpiresAt"])
    github_ci(c["ciRunId"],c["candidateSha"],WORKFLOW)
    cmd=shlex.join(["/usr/bin/python3","-I","-B","-c",EVIDENCE_RETURNED_PROOF,
                    plan,old,d["recoveryExecutorSha256"],gid,sha(raw),c["candidateSha"],c["ciRunId"],EVIDENCE_RETURNS[sha(raw)]])
    proof=subprocess.run([*ssh,cmd],input=b"",capture_output=True,timeout=30,check=True).stdout
    check(proof==b"RESTORATION_CONFIRMED\n" and status()==row and int(time.time()*1000)<row["requestExpiresAt"])
    bridge("finish_goal_release",goal_id=gid,run_id=old,outcome="failure",final=False)
    after=status()
    check(after["status"]=="APPROVED" and not after.get("goalActiveClaim")
          and all(after[k]==row[k] for k in ("goal","approvedAt","requestExpiresAt","ordersEnabled"))
          and after["goalClaimHistory"][-1]["outcome"]=="failure")


def close_unused(ssh,request,packet,run):
    if request.startswith("evidence-returned,"):
        return close_returned_evidence(ssh,request,packet,run)
    if request.startswith("dd-returned,"):
        return close_dd_returned(ssh,request,packet)
    import time
    prefix,gid,old=request.split(",")
    check(prefix in ("unused","rolled-back") and re.fullmatch("[a-f0-9-]{36}",gid) and re.fullmatch("[1-9][0-9]{0,19}",old))
    row=bridge("get_goal_status",goal_id=gid)["approval"]
    prior=json.loads(subprocess.check_output(["gh","api",f"repos/{REPO}/actions/runs/{old}"],timeout=25))
    raw=Path("docs/implementation/goal-campaigns",gid+".json").read_bytes()
    rolled_back=prefix=="rolled-back"
    verifier=verify_unused_attempt(row,prior,raw,gid,old,packet,int(time.time()*1000),rolled_back=rolled_back)
    c=row["goalActiveClaim"]
    github_ci(c["ciRunId"],c["candidateSha"],WORKFLOW)
    if rolled_back:
        cmd=shlex.join(["/usr/bin/python3","-I","-B","-c",POST_BOOT,verifier,"verify",old,packet,gid,sha(raw),run])
        output=subprocess.run([*ssh,cmd],input=b"",capture_output=True,timeout=180,check=True).stdout
        check(output==b"HYPE_ROLLBACK_VERIFIED\n")
    elif packet==UNUSED_RESTORE[0]:
        cmd=shlex.join(["/usr/bin/python3","-I","-B","-c",RESTORE_FAILURE_CHECK,old,packet,UNUSED_RESTORE[2],gid,UNUSED_RESTORE[3]])
    else:
        cmd=shlex.join(["/usr/bin/python3","-I","-B","-c",UNUSED_CHECK,old,packet,json.loads(raw)["recoveryExecutorSha256"],gid])
    if not rolled_back:
        check(subprocess.run([*ssh,cmd],capture_output=True,timeout=30,check=True).stdout==b"NO_TRANSACTION\n")
    current=bridge("get_goal_status",goal_id=gid)["approval"]
    check(current["status"]=="DISPATCHED" and current["goalActiveClaim"]==c and current["goal"]==row["goal"])
    check(int(time.time()*1000)<current["requestExpiresAt"])
    result=bridge("finish_goal_release",goal_id=gid,run_id=old,outcome="failure",final=False)
    check(result["goalId"]==gid and result["status"]=="APPROVED")
    after=bridge("get_goal_status",goal_id=gid)["approval"]
    check(after["status"]=="APPROVED" and not after.get("goalActiveClaim"))


def finish_failed_preparation(pair, packet):
    """Only close a terminal failed orderless attempt. Never sign or dispatch."""
    kind,gid,old=pair.split(",")
    check(kind in ("close-evidence","close-restore") and re.fullmatch("[1-9][0-9]{0,19}",old)
          and re.fullmatch("[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",gid))
    row=bridge("get_goal_status",goal_id=gid)["approval"]
    a=row.get("goalActiveClaim") or {}
    check(row["id"]==gid and row["status"]=="DISPATCHED" and a.get("runId")==old
          and a.get("ordersEnabled") is False and row["approvedAt"] and
          re.fullmatch("[a-f0-9]{40}",a["candidateSha"]) and re.fullmatch("[1-9][0-9]{0,19}",a["ciRunId"]))
    prior=json.loads(subprocess.check_output(["gh","api",f"repos/{REPO}/actions/runs/{old}"],timeout=25))
    check(prior["repository"]["full_name"]==REPO and str(prior["id"])==old
          and prior["head_branch"]=="master" and prior["head_sha"]==a["candidateSha"]
          and prior["path"]==".github/workflows/disdex-sealed-approval.yml"
          and prior["event"]=="workflow_dispatch" and prior["actor"]["login"]==REPO.split("/")[0]
          and prior["run_attempt"]==1 and prior["status"]=="completed" and prior["conclusion"]=="failure")
    github_ci(a["ciRunId"],a["candidateSha"],WORKFLOW)
    path="docs/implementation/goal-campaigns/"+gid+".json"
    current=Path(path).read_bytes()
    raw=current
    if kind=="close-restore":
        raw=subprocess.check_output(["gh","api","-H","Accept: application/vnd.github.raw+json",
              f"repos/{REPO}/contents/{path}?ref={a['candidateSha']}"],timeout=25)
        verify_failed_restore(json.loads(raw),json.loads(current),row["goal"],packet)
    doc=json.loads(raw)
    check(sha(raw)==a["planSha256"] and doc["goalFingerprint"]==row["goal"]["fingerprint"]==row["planSha256"]
          and doc["ordersEnabled"] is False
          and doc["sealedRelease"] is True and doc["preserveAuthority"] is True and doc["independentCertification"] is True
          and all(doc["safeguards"][k] is True for k in GUARDS))
    if kind=="close-evidence":
        check(doc["preparationOnly"] is True and doc["evidencePacketSha256"]==packet)
    result=bridge("finish_goal_release",goal_id=gid,run_id=old,outcome="failure",final=False)
    check(result["goalId"]==gid and result["status"]=="APPROVED")
    after=bridge("get_goal_status",goal_id=gid)["approval"]
    check(after["id"]==gid and after["status"]=="APPROVED" and not after.get("goalActiveClaim"))


def check_expired(claims,now):
    check(len(claims)==2 and all(type(a.get("claimedAt")) is int and 0<a["claimedAt"]<=now-1800000 for a in claims))

def failed_pair(request,packet):
    first,second,other,old=request.split(",")
    check(first!=second and re.fullmatch("[1-9][0-9]{0,19}",old) and re.fullmatch("[a-f0-9]{64}",other))
    prior=json.loads(subprocess.check_output(["gh","api",f"repos/{REPO}/actions/runs/{old}"],timeout=25))
    candidate=prior["head_sha"]
    check(re.fullmatch("[a-f0-9]{40}",candidate) and prior["repository"]["full_name"]==REPO
          and str(prior["id"])==old and prior["head_branch"]=="master" and prior["run_attempt"]==1
          and prior["path"]==".github/workflows/disdex-sealed-approval.yml" and prior["event"]=="workflow_dispatch"
          and prior["actor"]["login"]==REPO.split("/")[0] and prior["status"]=="completed" and prior["conclusion"]=="failure")
    claims=[]
    for index,(gid,plan) in enumerate(((first,packet),(second,other))):
        paired_document(gid,index,plan,failed_run=old)
        a=bridge("get_goal_status",goal_id=gid)["approval"]["goalActiveClaim"]
        path=f"docs/implementation/goal-campaigns/{gid}.json"
        before=subprocess.check_output(["gh","api","-H","Accept: application/vnd.github.raw+json",
             f"repos/{REPO}/contents/{path}?ref={candidate}"],timeout=25)
        b=json.loads(before)
        now=json.loads(Path(path).read_bytes())
        check(a["candidateSha"]==candidate and a["runId"]==old and a["ordersEnabled"] is True
              and a["planSha256"]==sha(before) and re.fullmatch("[1-9][0-9]{0,19}",a["ciRunId"])
              and re.fullmatch("[a-f0-9]{64}",b["executionPlanSha256"])
              and dict(b,executionPlanSha256=now["executionPlanSha256"])==now)
        claims.append(a)
    ci=claims[0]["ciRunId"]
    check(ci==claims[1]["ciRunId"])
    github_ci(ci,candidate,WORKFLOW)
    return first,second,other,old,ci,candidate,claims

# Only an independently reviewed, terminal preparation with one initial
# claim per scope and no second signature can use this receipt check.
UNISSUED_BOUND_PROOF = "4ff34996a1d65a93eb48ad8f197b962ead36517ef781b3d414e3f125e74a3e54"
# Same failure-only readback, separate exact tuple for a renewed claim.
RETURNED_BOUND_PROOF = "24219be5d4c6cdc685c82a14e868bff31166cb62b0c3bef9e3f97d54af690fb7"
UNSTARTED_PROOF = "c2211598f972dac80dc2b98045931d38e9ebd6f021db9f9f9a1f17f05147d76f"
PREISSUE_PROOF = "d95f486eb9a25d3592670ec6d123bba35833614867213ca6b3da5658bdd08144"
# A predecessor receipt is legal only for this exact expired, refreshed attempt.
PRESERVED_RECEIPTS = {
    "08745ce56c594a5051cbcfe62b2291fe2389cd912dcde5e7f7627e01c855e9d0":
        "f4c6cf57c25c18ff91feb517fa2b0b18c9ff399bc73a62a38ca312ac45264dc5",
}

def unissued_probe(proof):
    if proof not in PRESERVED_RECEIPTS:
        return CHECK_UNISSUED_BOUND
    receipt=PRESERVED_RECEIPTS[proof]
    check(re.fullmatch("[a-f0-9]{64}",receipt))
    return "previous_receipt="+repr(receipt)+"\n"+CHECK_UNISSUED_BOUND

CHECK_UNISSUED_BOUND = r"""
import os,fcntl,hashlib,json,stat,sys,re
from pathlib import Path
def need(ok):
    if not ok:raise ValueError("INDETERMINATE")
def trusted(path,mode):
    need(path.resolve(strict=True)==path)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NONBLOCK|os.O_NOFOLLOW),"rb") as f:
        st=os.fstat(f.fileno())
        need(st.st_nlink==1 and st.st_uid==st.st_gid==0 and stat.S_ISREG(st.st_mode)
            and stat.S_IMODE(st.st_mode)==mode and 0<st.st_size<=4000000)
        data=f.read(4000000)
        need(len(data)==st.st_size and os.path.samestat(st,path.lstat()))
        return data
def digest(b):return hashlib.sha256(b).hexdigest()
base=Path("/var/lib/disdex/unified-deploy")
plan=sys.argv[1]
need(re.fullmatch("[a-f0-9]{64}",plan))
with os.fdopen(os.open(base/"deployment-execution.lock",os.O_RDONLY|os.O_NOFOLLOW),"rb") as f:
    st=os.fstat(f.fileno())
    need(st.st_uid==0 and st.st_nlink==1 and stat.S_ISREG(st.st_mode) and not st.st_mode & 0o022)
    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
    folder=base/"sealed-releases"/plan
    raw=trusted(folder/"plan.json",0o400)
    need(digest(raw)==plan)
    d=json.loads(raw)
    early=len(sys.argv)==5 and sys.argv[4]=="before-backup"
    activation=len(sys.argv)==4 or early
    need((len(sys.argv) in (2,4) or early) and d["boundedPair"] is True and d["preparationOrdersEnabled"] is False
         and d["preserveAuthority"] is True)
    if activation:
        need(d["boundedPhase"]=="activate" and d["requireBothScopes"] is True and
             set(d["certificate"])=={"run","sha256"} and re.fullmatch("[1-9][0-9]{0,19}",sys.argv[2]))
    else:need(d["boundedPhase"]=="certificate" and d["certificate"] is None)
    need(set(d["files"])|{"plan.json"}=={p.name for p in folder.iterdir()})
    for key,h in d["files"].items():
        need(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}",key) and digest(trusted(folder/key,0o400))==h)
    need(digest(trusted(base/"stable4-pinned-boot-restore/plan.json",0o444))==d["previousBootSha256"])
    ref=d["native"]["source"]["HYPE_TREND_LONG"]
    need(re.fullmatch("[a-f0-9]{40}",ref) and ref!=d["native"]["previous"]["HYPE_TREND_LONG"])
    out=Path("/etc/disdex/stable4/h48-stop8")
    if activation:
        import subprocess,time
        old=sys.argv[2]
        claim=int(sys.argv[3])
        need(0<claim<int(time.time()*1000)-305000)
        backup=base/("term-restore-"+old)
        if early:
            need(not os.path.lexists(backup) and backup.resolve()==backup)
        else:
            need(backup.resolve(strict=True)==backup and backup.stat().st_uid==0 and
                 stat.S_IMODE(backup.stat().st_mode)==0o700 and
                 {p.name for p in backup.iterdir()}=={"prior-0","prior-1","prior-2"})
        sources=[(base/"stable4-pinned-boot-restore/plan.json",0o444),
                 (Path("/etc/disdex/runner-pins.json"),0o444),(base/"current-plan.json",0o600)]
        if early:
            need(digest(",".join(digest(trusted(src,mode)) for src,mode in sources).encode())==
                 "a5b6c74757802c8faceb015e0f91ca456ad1266b50baaaf01e9dd64ff269f7a0")
        else:
            for i,(src,mode) in enumerate(sources):
                need(trusted(src,mode)==trusted(backup/("prior-"+str(i)),0o400))
        boot=json.loads(trusted(sources[0][0],0o444))
        proof=trusted(base/"h48-stop8-issuance"/(ref+".json"),0o444)
        need(proof==trusted(out/"runtime-public-evidence/h48-stop8-issuance"/(ref+".json"),0o444))
        cert=json.loads(proof)
        need(cert["runId"]==d["certificate"]["run"]!=old and cert["approvedSha"]==ref
             and cert["orderPermitIssued"] is cert["ordersEnabled"] is False
             and cert["certificateSha256"]==digest(trusted(out/(ref+".json"),0o444))==d["certificate"]["sha256"]
             and digest(trusted(out/(ref+".plan.json"),0o444))==d["pairedPlanSha256"])
        absent=[Path("/etc/disdex/semiannual-v2.json"),out/(ref+".order-enable.json")]
        for key in ("V12_V4","HYPE_TREND_LONG"):
            row,=[r for r in boot["runners"] if r["scope"]==key]
            before,after=row["sha"],d["native"]["source"][key]
            need(before==d["native"]["previous"][key]!=after and
                 all(re.fullmatch("[a-f0-9]{40}",value) for value in (before,after)))
            name=row["unit"]
            need(name.endswith("@"+before+".service") and re.fullmatch("disdex-[a-z0-9-]+@[0-9a-f]{40}[.]service",name))
            active=subprocess.check_output(["systemctl","list-units","--no-pager","--no-legend","--plain",
                "--state=active,activating,deactivating,reloading",name.split("@")[0]+"@*.service"],text=True,timeout=5)
            need([line.split()[0] for line in active.splitlines() if line.strip()]==[name])
            props=subprocess.check_output(["systemctl","show",name,"-p",
                "MainPID,ActiveState,SubState,ExecMainStartTimestampMonotonic"],text=True,timeout=5)
            live=dict(line.split("=",1) for line in props.splitlines())
            since=int(live["ExecMainStartTimestampMonotonic"])
            need(live["ActiveState"]=="active" and live["SubState"]=="running" and int(live["MainPID"])>0
                 and 0<since<time.monotonic_ns()//1000-(int(time.time()*1000)-claim)*1000)
            grant=Path(row["artifacts"][1][0])
            need(str(grant).count(before)==1 and grant.is_absolute() and grant.resolve(strict=True)==grant
                 and digest(trusted(grant,0o444))==row["artifacts"][1][1])
            absent.append(Path(str(grant).replace(before,after)))
            if key=="V12_V4":absent.append(base/"refresh-leases/v4"/(after+".json"))
        need(all(p.resolve()==p and not os.path.lexists(p) for p in absent))
        print("NO_ACTIVATION_PUBLISHED")
        sys.exit(0)
    marker=Path("/etc/disdex/semiannual-v2.json")
    prior=globals().get("previous_receipt")
    if prior is not None:
        need(digest(trusted(marker,0o444))==prior)
        need(not os.path.lexists(marker.with_name("peer-readiness-v1.json")))
    for p in [out/(ref+ext) for ext in (".json",".plan.json",".order-enable.json")]+[
        base/"h48-stop8-issuance"/(ref+".json"),out/"runtime-public-evidence/h48-stop8-issuance"/(ref+".json"),
        *([marker] if prior is None else [])]:
        s=p.parent.lstat()
        need(p.parent.resolve(strict=True)==p.parent and s.st_uid==0 and stat.S_ISDIR(s.st_mode)
             and not s.st_mode & 0o022 and not os.path.lexists(p))
    print("NO_BOUNDED_OUTPUTS")
"""

def unissued_claim(row,doc,*,gid,old,ci,candidate,pin,enabled,now,renewed=False,unstarted=False,early=False):
    a=row.get("goalActiveClaim")
    check(row["status"]=="DISPATCHED" and row["id"]==gid and row["ordersEnabled"] is True
          and not row.get("completedAt") and doc["goalFingerprint"]==row["goal"]["fingerprint"]==row["planSha256"]
          and type(unstarted) is type(early) is bool and (not early or (unstarted and not renewed))
          and (not unstarted or renewed or early)
          and doc["boundedPhase"]==("activate" if unstarted else "certificate") and doc["boundedPair"] is True
          and doc["ordersEnabled"] is enabled and row["requestActor"]==REPO.split("/")[0]
          and all(row["goal"][k]==doc[k] for k in ("kind","strategyId","operation","target","scope","subject")))
    history=row["goalClaimHistory"]
    attempts=[r for r in history if r["runId"]==old]
    count=2 if renewed else 1
    check(type(renewed) is bool and len(attempts)==count and history[-count:]==attempts)
    if renewed:
        first,last=attempts
        check(type(first["claimedAt"]) is int and type(last["claimedAt"]) is int
              and row["approvedAt"]<=first["claimedAt"]<last["claimedAt"]<=now-305000
              and set(last)=={"runId","ciRunId","candidateSha","planSha256","ordersEnabled","claimedAt"}
              and first["ordersEnabled"] is enabled and dict(first,claimedAt=last["claimedAt"])==last)
    check(a and a==attempts[-1]
          and a["runId"]==old and a["candidateSha"]==candidate and a["ciRunId"]==ci
          and a["ordersEnabled"] is enabled and a["planSha256"]==pin and type(a["claimedAt"]) is int
          and 0<row["approvedAt"]<=a["claimedAt"]<=now-305000 and "outcome" not in a and "finishedAt" not in a)

INTERRUPTED_PROOF = "b7ebe9305c9d8b899bbdc4ac55f6982fcc8121a357aef201660992bcf5ac9e93"
INTERRUPTED_PINS = [
    "166c715ae424f455cd793b136c8ba2cb3891e98bdeb8136ebc1ee091aff5cc92",
    "23278036d3ebe186e0cd05d15d9e18303c8399cf8253a96c24385fe6ea4bc7eb",
    "f70f892a39d648480e19780542e3220d9418665cb8426a660f24436af5e77757",
    "667eedcdc8329a8a2bda3fd14a4639710e5ce1bf8f5eaf98fd8d5beb369c6668",
    "f4c6cf57c25c18ff91feb517fa2b0b18c9ff399bc73a62a38ca312ac45264dc5",
]

def interruption_check(proof):
    check(proof==INTERRUPTED_PROOF and len(INTERRUPTED_PINS)==5 and
          all(re.fullmatch("[a-f0-9]{64}",h) for h in INTERRUPTED_PINS))
    before,sep,_=CHECK_UNISSUED_BOUND.partition('    need(digest(trusted(base/"stable4-pinned-boot-restore/plan.json"')
    check(sep)
    return "expected="+repr(INTERRUPTED_PINS)+"\n"+before+r"""
    import time
    need(activation and not early and 0<int(sys.argv[3])<int(time.time()*1000)-305000)
    backup=base/("term-restore-"+sys.argv[2])
    need(backup.resolve(strict=True)==backup and backup.stat().st_uid==0 and
         stat.S_IMODE(backup.stat().st_mode)==0o700 and not os.path.lexists(backup/"verified.json"))
    need(digest(trusted(backup/"prior-0",0o400))==d["previousBootSha256"])
    paths=[(base/"stable4-pinned-boot-restore/plan.json",0o444),
           (Path("/etc/disdex/runner-pins.json"),0o444),(base/"current-plan.json",0o600),
           (Path("/etc/disdex/peer-readiness-v1.json"),0o444),(Path("/etc/disdex/semiannual-v2.json"),0o444)]
    raw=[trusted(p,m) for p,m in paths]
    need([digest(x) for x in raw]==expected)
    receipt=json.loads(raw[3])
    need(receipt["activationRun"]==sys.argv[2] and receipt["certificateRun"]==d["certificate"]["run"]
         and receipt["sources"]==d["native"]["source"] and raw[3]!=raw[4])
    for k,v in receipt["sources"].items():
        need([r["sha"] for r in json.loads(raw[0])["runners"] if r["scope"]==k]==[v])
    print("PUBLISHED_INCOMPLETE")
"""

PREDISPATCH_PROOF = "6bc1bd34dc8b37046b233e6199c2f4707c0fa4b93983d259e8e366242cdbed93"

def predispatch_check(proof):
    check(proof==PREDISPATCH_PROOF)
    # A single expired claim per scope. No second signature, no new
    # publication. Match the interrupted parent and all five existing pins.
    root=interruption_check(INTERRUPTED_PROOF)
    mark='    backup=base/("term-restore-"+sys.argv[2])'
    check(root.count(mark)==1)
    return root.replace(mark,'''    attempt=base/("receipt-resumption-"+sys.argv[2])
    need(attempt.resolve()==attempt and not os.path.lexists(attempt))
    source=json.loads(trusted(Path("/etc/disdex/peer-readiness-v1.json"),0o444))
    parent=source["activationRun"]
    need(parent!=sys.argv[2] and re.fullmatch("[1-9][0-9]{0,19}",parent))
    backup=base/("term-restore-"+parent)''').replace('receipt["activationRun"]==sys.argv[2]',
        'receipt["activationRun"]==parent').replace('PUBLISHED_INCOMPLETE','RENEWAL_NOT_DISPATCHED')

def close_unissued_bound(ssh,request,plan):
    import time
    kind,old,*ids=request.split(",")
    interrupted=kind=="bounded-interrupted"
    stopped=kind=="bounded-predispatch"
    check((interrupted or stopped or kind=="bounded-unissued") and len(set(ids))==len(ids)==3
          and all(re.fullmatch("[0-9a-f-]{36}",g) for g in ids) and re.fullmatch("[1-9][0-9]{0,19}",old))
    prior=json.loads(subprocess.check_output(["gh","api",f"repos/{REPO}/actions/runs/{old}"],timeout=25))
    candidate=prior["head_sha"]
    check(str(prior["id"])==old and prior["head_branch"]=="master" and prior["run_attempt"]==1
          and prior["path"]==".github/workflows/disdex-sealed-approval.yml" and prior["event"]=="workflow_dispatch"
          and prior["repository"]["full_name"]==REPO and prior["actor"]["login"]==REPO.split("/")[0]
          and prior["status"]=="completed" and prior["conclusion"]=="failure")
    def status(g):return bridge("get_goal_status",goal_id=g)["approval"]
    rows=list(map(status,ids))
    ci=rows[0]["goalActiveClaim"]["ciRunId"]
    docs=[Path("docs/implementation/goal-campaigns",g+".json").read_bytes() for g in ids]
    proof=sha(",".join([old,candidate,ci,plan,*map(sha,docs)]).encode())
    check(interrupted==(proof==INTERRUPTED_PROOF))
    check(stopped==(proof==PREDISPATCH_PROOF))
    check(interrupted or stopped or proof in PRESERVED_RECEIPTS or proof in (UNISSUED_BOUND_PROOF,RETURNED_BOUND_PROOF,UNSTARTED_PROOF,PREISSUE_PROOF))
    early=stopped or proof==PREISSUE_PROOF
    unstarted=interrupted or proof==UNSTARTED_PROOF or early
    renewed=interrupted or proof in PRESERVED_RECEIPTS or proof in (RETURNED_BOUND_PROOF,UNSTARTED_PROOF)
    github_ci(ci,candidate,WORKFLOW)
    for i,g in enumerate(ids):
        doc=json.loads(docs[i])
        if i==0:check(doc["executionPlanSha256"]==plan and doc["liveGoalId"]==ids[2])
        unissued_claim(rows[i],doc,gid=g,old=old,ci=ci,candidate=candidate,pin=sha(docs[i]),enabled=i<2,now=int(time.time()*1000),renewed=renewed,unstarted=unstarted,early=early)
    index=-1 if early else -2
    extra=[old,str(min(row["goalClaimHistory"][index]["claimedAt"] for row in rows))] if unstarted else []
    if early and not stopped:extra.append("before-backup")
    cmd=shlex.join(["/usr/bin/python3","-I","-B","-c",predispatch_check(proof) if stopped else interruption_check(proof) if interrupted else unissued_probe(proof),plan,*extra])
    required=b"NO_ACTIVATION_PUBLISHED\n" if unstarted else b"NO_BOUNDED_OUTPUTS\n"
    if interrupted:required=b"PUBLISHED_INCOMPLETE\n"
    if stopped:required=b"RENEWAL_NOT_DISPATCHED\n"
    check(subprocess.run([*ssh,cmd],input=b"",check=True,capture_output=True,timeout=45).stdout==required)
    check(list(map(status,ids))==rows)
    for gid,row in zip(ids,rows):
        check(status(gid)==row)
        result=bridge("finish_goal_release",goal_id=gid,run_id=old,outcome="failure",final=False)
        check(result["goalId"]==gid and result["status"]=="APPROVED")
        after=status(gid)
        check(after["status"]=="APPROVED" and not after.get("goalActiveClaim") and
              all(after[k]==row[k] for k in ("goal","approvedAt","requestExpiresAt","ordersEnabled","goalClaimCount"))
              and after["goalClaimHistory"][-1]["runId"]==old and after["goalClaimHistory"][-1]["outcome"]=="failure")

def close_pair(ssh, request, packet):
    if request.startswith(('bounded-unissued,','bounded-interrupted,','bounded-predispatch,')):
        return close_unissued_bound(ssh,request,packet)
    first,second,other,old,ci,candidate,claims=failed_pair(request,packet)
    cmd=shlex.join(["/usr/bin/python3","-I","-B","-c",BOOT,"rollback-check",packet,old,ci,candidate,
                    claims[0]["planSha256"],other,claims[1]["planSha256"]])
    result=json.loads(subprocess.run([*ssh,cmd],input=b"[]",capture_output=True,timeout=800,check=True).stdout)
    check(result["status"]=="ROLLBACK-CHECK_PASS" and result["planSha256"]==packet and result["runId"]==old
          and result["candidateSha"]==candidate and result["pairedPlanSha256"]==other
          and all(result[k] is True for k in ("authorityUnchanged","protectionsVerified","bothScopesVerified","ddContinuityVerified"))
          and all(type(result[k]) is int and result[k]==0 for k in ("ordersSent","cancelsSent","positionChangesSent")))
    for gid,a in zip((first,second),claims):
        row=bridge("get_goal_status",goal_id=gid)["approval"]
        check(row["status"]=="DISPATCHED" and row["goalActiveClaim"]==a)
    for gid in (first,second):
        result=bridge("finish_goal_release",goal_id=gid,run_id=old,outcome="failure",final=False)
        check(result["goalId"]==gid and result["status"]=="APPROVED")
        after=bridge("get_goal_status",goal_id=gid)["approval"]
        check(after["id"]==gid and after["status"]=="APPROVED" and not after.get("goalActiveClaim"))


RECOVERY_SCOPES = {"SEALED_V4_SINGLE_SETTLEMENT":"V12_V4","SEALED_DD_REPAIR":"DD_STATE_ONLY","SEALED_HYPE_REAUTH":"HYPE_TREND_LONG",
                   "SEALED_TIME37_REISSUE":"V12_V4"}


def maintenance_document(gid, plan, recovery=False):
    check(re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", gid))
    raw = Path("docs/implementation/goal-campaigns", gid + ".json").read_bytes()
    doc = json.loads(raw)
    executor = "recoveryExecutorSha256" if recovery else "maintenanceExecutorSha256"
    if recovery:
        op = doc.get("operation")
        check(doc.get("kind")=="RECOVER_SEALED_STATE" and op in RECOVERY_SCOPES
              and doc.get("scope")==doc.get("subject")==RECOVERY_SCOPES[op]
              and doc.get("ordersEnabled") is (op=="SEALED_HYPE_REAUTH")
              and doc.get("reissueOnlyAfterExpiry") is (op not in ("SEALED_DD_REPAIR","SEALED_V4_SINGLE_SETTLEMENT"))
              and "maintenanceOnly" not in doc and "onlyBeforeExpiry" not in doc
              and recovery_process_policy(doc) and all(doc.get(k) is True for k in ("recoveryOnly","preserveCumulativeDd",
                  "preserveGlobalHold","preservePositions","signedBeforeAfter","noRiskReset"))
              and doc.get("maintenanceUntil")=="2027-06-13T03:00:00Z"
              and re.fullmatch("sealed-[a-f0-9]{64}",doc.get("strategyId","")))
    else:
        check("recoveryOnly" not in doc and doc.get("maintenanceOnly") is True)
        check(doc.get("kind") == "RENEW_EXISTING_AUTHORITY"
              and doc.get("operation") in ("HYPE_EXISTING_PERMIT_RENEWAL", "V4_TIME37_LEASE_RENEWAL")
              and doc.get("ordersEnabled") is (doc["operation"] == "HYPE_EXISTING_PERMIT_RENEWAL")
              and doc.get("scope") == doc.get("subject") == ("HYPE_TREND_LONG" if doc["ordersEnabled"] else "V12_V4")
              and doc.get("maintenanceUntil") == "2027-06-13T03:00:00Z"
              and all(doc.get(k) is True for k in ("noRestart","preserveCumulativeDd","preserveGlobalHold","onlyBeforeExpiry"))
              and re.fullmatch("sealed-[a-f0-9]{64}", doc.get("strategyId","")))
    check(doc["schema"] == "disdex-owner-purpose-release/v1"
          and doc.get("preserveAuthority") is True
          and doc.get("sealedRelease") is True and doc.get("independentCertification") is True
          and doc.get("sourceBinding") == "GITHUB_RUN_HEAD_SHA"
          and doc.get("target") == DEPLOYMENT_TARGET
          and doc.get("executionPlanSha256") == plan and re.fullmatch("[a-f0-9]{64}", plan)
          and re.fullmatch("[a-f0-9]{64}", doc[executor])
          and type(doc["ordersEnabled"]) is bool
          and all(doc["safeguards"].get(k) is True for k in GUARDS))
    row = bridge("get_goal_status", goal_id=gid)["approval"]
    goal = row["goal"]
    check(row["id"] == gid and row["status"] == "APPROVED" and row.get("approvedAt")
          and not row.get("goalActiveClaim") and goal["fingerprint"] == row["planSha256"] == doc["goalFingerprint"]
          and all(doc[k] == goal[k] for k in ("kind","operation","scope","subject","target"))
          and doc.get("strategyId") == goal.get("strategyId")
          and (not doc["ordersEnabled"] or goal["ordersEnabled"] is True))
    if recovery:
        check(goal["ordersEnabled"] is doc["ordersEnabled"])
        return (gid, sha(raw), plan, goal["fingerprint"]),doc["ordersEnabled"],doc[executor],op
    return (gid, sha(raw), plan, goal["fingerprint"]), doc["ordersEnabled"], doc[executor]


def restoration_document(gid,plan):
    check(re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}",gid))
    raw=Path("docs/implementation/goal-campaigns",gid+".json").read_bytes()
    doc=json.loads(raw)
    enabled=doc["ordersEnabled"]
    check(type(enabled) is bool and doc["kind"]=="RESTORE_RUNNER_LIVE"
          and doc["schema"]=="disdex-owner-purpose-release/v1" and doc["operation"]=="V12_V4_LIVE"
          and doc["scope"]==doc["subject"]=="V12_V4" and doc["target"]==DEPLOYMENT_TARGET
          and doc.get("strategyId") is None and doc["sourceBinding"]=="GITHUB_RUN_HEAD_SHA"
          and doc["restorePhase"]==("activate" if enabled else "prepare")
          and doc["noRestart"] is (not enabled) and doc["executionPlanSha256"]==plan
          and re.fullmatch("[a-f0-9]{64}",plan) and re.fullmatch("[a-f0-9]{64}",doc["restoreExecutorSha256"])
          and all(doc["safeguards"].get(k) is True for k in GUARDS)
          and all(doc.get(k) is True for k in ("restoreOnly","sealedRelease","preserveOtherProcesses",
              "signedBeforeAfter","preservePositions","preserveCumulativeDd","preserveAuthority",
              "independentCertification","noRiskReset","preserveGlobalHold"))
          and not any(k in doc for k in ("recoveryOnly","maintenanceOnly","pairedPlanSha256")))
    row=bridge("get_goal_status",goal_id=gid)["approval"]
    g=row["goal"]
    check(row["id"]==gid and row["status"]=="APPROVED" and row.get("approvedAt")
          and not row.get("goalActiveClaim") and g["fingerprint"]==row["planSha256"]==doc["goalFingerprint"]
          and g["ordersEnabled"] is True and not g.get("strategyId")
          and all(g[k]==doc[k] for k in ("kind","operation","scope","subject","target")))
    return (gid,sha(raw),plan,g["fingerprint"]),enabled,doc["restoreExecutorSha256"],doc["operation"]


def single_document(gid,plan,*,bounded_peer=None):
    check(re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",gid))
    raw=Path("docs/implementation/goal-campaigns",gid+".json").read_bytes()
    d=json.loads(raw)
    if bounded_peer is None:
        check("boundedPair" not in d and "pairedPlanSha256" not in d and d.get("singleOnly") is True)
    else:
        check_bounded_document(d,bounded_peer)
        check("singleOnly" not in d and d.get("startContract")==SPLIT_START)
    check(d["schema"]=="disdex-owner-purpose-release/v1" and d["executionPlanSha256"]==plan
          and d["kind"]=="SWITCH_STRATEGY_LOGIC" and d["operation"]=="V12_V4_SCOPED_ORDER_ENABLE"
          and d["scope"]==d["subject"]=="V12_V4" and d["target"]==DEPLOYMENT_TARGET
          and d["sourceBinding"]=="GITHUB_RUN_HEAD_SHA" and re.fullmatch("sealed-[a-f0-9]{64}",d["strategyId"])
          and all(re.fullmatch("[a-f0-9]{64}",k) for k in (d["executorSha256"],plan,d["goalFingerprint"]))
          and all(d["safeguards"].get(k) is True for k in GUARDS)
          and all(d.get(k) is True for k in ("ordersEnabled","independentCertification",
              "sealedRelease","preserveAuthority","signedBeforeAfter","preserveCumulativeDd","preserveGlobalHold",
              "preservePositions","noRiskReset","preserveOtherProcesses","futureEntriesOnly","preserveStops","checkRollback"))
          and not any(k in d for k in ("restoreOnly","maintenanceOnly","recoveryOnly","preparationOnly")))
    a=bridge("get_goal_status",goal_id=gid)["approval"]
    g=a["goal"]
    check(a["id"]==gid and a["status"]=="APPROVED" and a.get("approvedAt") and not a.get("goalActiveClaim")
          and a["ordersEnabled"] is True and g["ordersEnabled"] is True
          and g["fingerprint"]==a["planSha256"]==d["goalFingerprint"]
          and g["safeguardProfile"]=="FAIL_CLOSED_SIGNED_ROOT_V1"
          and all(g[k]==d[k] for k in ("scope","subject","operation","target","strategyId","kind")))
    parent=d["liveGoalId"]
    check(parent!=gid and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}",parent))
    live=bridge("get_goal_status",goal_id=parent)["approval"]
    lg=live["goal"]
    check(live["id"]==parent and live["status"]=="APPROVED" and live.get("approvedAt")
          and not live.get("goalActiveClaim") and live["ordersEnabled"] is True and lg["ordersEnabled"] is True
          and lg["operation"]=="V12_V4_LIVE" and lg["fingerprint"]==live["planSha256"]==d["liveGoalFingerprint"]
          and re.fullmatch("[a-f0-9]{64}",lg["fingerprint"]) and lg["fingerprint"]!=g["fingerprint"]
          and all(lg[k]==g[k] for k in ("scope","subject","target","strategyId","kind","safeguardProfile")))
    proof_raw=Path("docs/implementation/goal-campaigns",parent+".json").read_bytes()
    proof=json.loads(proof_raw)
    check(sha(proof_raw)==d["preparationCampaignSha256"]
          and proof["goalFingerprint"]==lg["fingerprint"] and proof["operation"]==lg["operation"]
          and proof["ordersEnabled"] is False and proof["preparationOnly"] is True
          and proof["activationGoalId"]==gid and proof["activationPlanSha256"]==plan
          and proof["executionPlanSha256"]!=plan and re.fullmatch("[a-f0-9]{64}",proof["executionPlanSha256"])
          and all(proof[k]==d[k] for k in ("schema","scope","subject","kind","sourceBinding","strategyId","target","executorSha256","safeguards"))
          and all(proof.get(k) is True for k in ("independentCertification","preserveAuthority","sealedRelease",
                "signedBeforeAfter","preserveCumulativeDd","preserveGlobalHold","preservePositions",
                "noRiskReset","preserveOtherProcesses","futureEntriesOnly","preserveStops","checkRollback")))
    check(("startContract" not in d and "startContract" not in proof) or
          d.get("startContract")==proof.get("startContract")==SPLIT_START)
    if bounded_peer is not None:
        check(proof["executionPlanSha256"]!=bounded_peer
              and all(proof[k]==d[k] for k in ("boundedPair","policySha256","notAfter","maxCalendarMonths","pairedPlanSha256")))
    preparation=(parent,sha(proof_raw),proof["executionPlanSha256"],lg["fingerprint"])
    return (gid,sha(raw),plan,g["fingerprint"]),True,d["executorSha256"],d["operation"],d["strategyId"],preparation


SPLIT_START="READ_ONLY_THEN_CERTIFIED_V1"

def single_result(r,stage,contract=None):
    check(stage in ("apply","preflight") and contract in (None,SPLIT_START))
    split=contract==SPLIT_START
    check(type(r.get("starts")) is int and r["starts"]==(1+int(split))*int(stage=="apply"))
    if split:
        check(r.get("startContract")==contract and r.get("preparationOrdersEnabled") is False
              and all(type(r.get(k)) is int and r[k]==int(stage=="apply")
                      for k in ("preparationStarts","certifiedStarts")))
        if stage=="apply":
            check(all(r.get(k) is True for k in ("monitorOnlyVerified","preparationStoppedBeforeActivation",
                  "independentProofVerified","noOverlap","sameReleaseVerified","noDuplicate"))
                  and all(type(r.get(k)) is int and r[k]>0 for k in ("monitorPid","certifiedPid"))
                  and r["monitorPid"]!=r["certifiedPid"])
    else:
        check(not any(k in r for k in ("startContract","preparationStarts","certifiedStarts")))
    check(all(r.get(k) is True for k in ("signedChecksPassed","otherProcessesUnchanged","cumulativeDdPreserved",
          "positionsUnchanged","globalHoldUnchanged","stopsUnchanged","rollbackVerified","futureEntriesOnly")))
    if stage=="apply":
        check(all(r.get(k) is True for k in ("samePid","time37Verified","permitVerified","bootVerified","noDuplicate"))
              and type(r.get("cycles")) is int and r["cycles"]>=3)


# Only exact executors verified to implement the root-ready protocol.
READY_EXECUTORS=frozenset({
    "3181e4cf1320d6e0957c312911659af7ba853339ce90703ae9a53bad57c4fd2b",
    "c6bc0d559e26d9ec1fae9dfdec2e474cc9c0bda932b1519e391123b95db45ea3",
    "93c0393eb4aef677f7848ad845c1c8086d388fde7cac29397dfa560b953de0c8",
    "edfdd195eb68acec7ad29d986967ba54ee44490e5b718e4aff6726b617b1bc9d",
    "36863ce218e0178449f9696ec4132b09ee23c92f822316cd11189fc94792462f",
})


def waits_for_root(executor, contract):
    return contract==SPLIT_START and executor in READY_EXECUTORS

def ready_exchange(argv,expected,issue,timeout):
    from queue import Queue
    from threading import Thread
    child=subprocess.Popen(argv,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
    try:
        replies=Queue(maxsize=1)
        def receive():
            replies.put(child.stdout.readline(8193))
        Thread(target=receive,daemon=True).start()
        line=replies.get(timeout=260)
        check(len(line)<=8192 and line.endswith(b"\n") and line==json.dumps(expected,sort_keys=True,separators=(",",":")).encode("ascii")+b"\n")
        body=issue()
        check(0<len(body)<36000)
        out,_=child.communicate(input=body,timeout=timeout)
        check(child.returncode==0 and len(out)<=8192)
        return out
    finally:
        if child.poll() is None:
            if not child.stdin.closed:child.stdin.close()
            child.wait(timeout=120)
        child.stdout.close()


def relay_timeout(prefix, stage, enabled, operation=None):
    if prefix=="recovery" and operation=="SEALED_DD_REPAIR" and enabled is False and stage in ("preflight","apply"):
        return 540
    # Only extend transport observation time. Token validity is independently checked.
    return 960 if prefix=="single" or (prefix=="restore" and stage=="apply" and enabled is True) else 210

def maintenance(ssh, mode, plan, run, ci, candidate, request):
    prefix, gid = request.split(",")
    check(prefix in ("maintenance","recovery","restore","single") and mode in ("preflight", "apply"))
    recovery = prefix == "recovery"
    restore = prefix == "restore"
    single = prefix == "single"
    if single:
        item,enabled,executor,op,strategy,preparation=single_document(gid,plan)
        campaign_raw=Path("docs/implementation/goal-campaigns",gid+".json").read_bytes()
        check(sha(campaign_raw)==item[1])
        start_contract=json.loads(campaign_raw).get("startContract")
    elif restore:
        item,enabled,executor,op = restoration_document(gid,plan)
    elif recovery:
        item, enabled, executor, op = maintenance_document(gid, plan, True)
    else:
        item, enabled, executor = maintenance_document(gid, plan)
    def invoke(stage, token=b""):
        cmd = shlex.join(["/usr/bin/python3", "-I", "-B", "-c", BOOT, stage, plan, run, ci,
                          candidate, item[1], prefix, executor, str(int(enabled)), *([op,gid,strategy] if single else [op,gid] if recovery or restore else [])])
        if single and stage=="apply" and waits_for_root(executor,start_contract):
            check(callable(token))
            expected=dict(phase="READY_FOR_PAIRED_GRANTS",planSha256=plan,runId=run,candidateSha=candidate,
                          ciRunId=ci,preparationPlanSha256=preparation[2])
            raw=ready_exchange([*ssh,cmd],expected,token,relay_timeout(prefix,stage,enabled))
        else:
            raw=subprocess.run([*ssh,cmd],input=token,capture_output=True,timeout=relay_timeout(prefix,stage,enabled,op if recovery else None),check=True).stdout
        receipt(raw,stage,plan,run)
        r=json.loads(raw)
        if recovery:
            check(r["operation"]==op and r["goalId"]==gid and r["signedChecksPassed"] is True
                  and r["cumulativeDdPreserved"] is True and r["positionsUnchanged"] is True
                  and r["globalHoldUnchanged"] is True and r["stopsUnchanged"] is True
                  and (op in ("SEALED_DD_REPAIR","SEALED_V4_SINGLE_SETTLEMENT") or r["expiredBeforeReissue"] is True))
        if single:
            check(r["operation"]==op and r["goalId"]==gid and r["strategyId"]==strategy)
            check(r["preparationPlanSha256"]==preparation[2] and r["preparationCampaignSha256"]==preparation[1]
                  and r["preparationOrdersEnabled"] is False and r["preparationGoalId"]==preparation[0]
                  and (stage!="apply" or r["initialCertificateVerified"] is True))
            single_result(r,stage,start_contract)
        elif restore:
            check(r["operation"]==op and r["goalId"]==gid and r["signedChecksPassed"] is True
                  and r["restorePhase"]==("activate" if enabled else "prepare")
                  and all(r.get(k) is True for k in ("otherProcessesUnchanged","cumulativeDdPreserved",
                      "positionsUnchanged","globalHoldUnchanged","stopsUnchanged"))
                  and type(r["starts"]) is int and r["starts"]==int(enabled and stage=="apply"))
        elif recovery and op in ("SEALED_DD_REPAIR","SEALED_V4_SINGLE_SETTLEMENT"):
            if op=="SEALED_V4_SINGLE_SETTLEMENT":
                check(type(r.get("settledCount")) is int and r["settledCount"]==int(stage=="apply")
                      and all(r.get(k) is True for k in ("verifiedSingleExit","flatVerified",
                          "terminalStopVerifiedZero","ownerStopped","ddReplayVerified","noCancellation")))
            check(r["runnerProcessesUnchanged"] is True and type(r["runnerRestartCount"]) is int
                  and r["runnerRestartCount"]==0 and r["writerRollbackVerified"] is True
                  and r["writerHistoryPreserved"] is True and r["exclusiveWriter"] is True
                  and type(r["writerReplacementCount"]) is int and r["writerReplacementCount"]==int(stage=="apply"))
        else:
            check(r["processesUnchanged"] is True and r["restartCount"]==0 and type(r["restartCount"]) is int)
        check(r[prefix+"Only"] is True and r["privateCiVerified"] is True and r["ordersEnabled"] is enabled
              and r["candidateSha"] == candidate and r["ciRunId"] == ci
              and r["executorSha256"] == executor and r["campaignSha256"] == item[1])
        if stage == "apply":
            check(r["readbackVerified"] is True and (r["singleVerified"] if single else r["restoreVerified"] if restore else r["recoveryVerified"] if recovery else r["beforeExpiry"]) is True
                  and r["locksReleased"] is True)
    invoke("preflight")
    if mode == "apply":
        state = {"state": "unclaimed"}
        if single:
            with ExitStack() as stack:
                def issue():
                    proof=stack.enter_context(grant_for(preparation,run,ci,candidate,state,enabled=False,complete=True))
                    activation=stack.enter_context(grant_for(item,run,ci,candidate,state,enabled=True,complete=True))
                    check(proof!=activation)
                    body=json.dumps({"preparation":proof,"activation":activation},separators=(",",":")).encode("ascii")
                    state["state"]="indeterminate"
                    return body+b"\n"
                invoke("apply",issue if waits_for_root(executor,start_contract) else issue())
                state["state"]="verified"
            return
        with grant_for(item, run, ci, candidate, state, enabled=enabled, complete=recovery or (restore and enabled)) as token:
            state["state"] = "indeterminate"
            invoke("apply", token.encode("ascii") + b"\n")
            state["state"] = "verified"



POST_PLAN="e798422f60bc26643c3515a986c7bfe9dd2acd846ecd4c122bc7fec02d67670e"
POST_DOC="0b46754ff5f65550314214d4880bba19dbb56865b30d34320a6428f73b52f49a"
POST_CODE="8ea283147e31b6ff7da38e55ca91861b9ee4347fb37d2762fac1e362e2dfb3f2"
POST_BOOT=r"""
import hashlib,os,sys,stat
from pathlib import Path
h=sys.argv.pop(1)
d=Path('/var/lib/disdex/unified-deploy/sealed-releases')/h
p=d/'post.py'
for f,mode in [(d,0o700),(p,0o400)]:
    s=f.lstat()
    if f.resolve()!=f or s.st_uid or s.st_gid or stat.S_IMODE(s.st_mode)!=mode:raise SystemExit(1)
if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:raise SystemExit(1)
b=p.read_bytes()
if hashlib.sha256(b).hexdigest()!=h:raise SystemExit(1)
exec(compile(b,str(p),'exec'),{'__name__':'__main__'})
"""
def post_binding(plan):
    if plan=="ed5a54e5c145e2ca1ed9165fb7e7b946ddd3568432de1c8e4eaec09431526075":
        return ("a7716b47424c90a9d26519981c5d21e2784afad04ca7812b425f1abf3f446f8f",
                "2d88340a5a30028984c16e4f809412a84806e24babee71c3b528a680a04fc79d")
    if plan==POST_PLAN:return POST_DOC,POST_CODE
    check(plan=="5888d569d6a94382bf39246b47d197425d3c87388b1dd816e3e77a8996579550")
    return ("320970c12f128f6b0e823a815c1ef0c7364414a024baa12d84bff3ba147afab5",
            "be959932c04638c5468965c1edff6437106e03b5228ed861372aef464d103c37")

def post_result(data,run,plan,old,gid,*,document=POST_DOC):
    expected=dict(run=run,plan=plan,prior=old,goal=gid,campaign=document,verified=True,cycles=3,
       protectionsVerified=True,authorityUnchanged=True,ddContinuityVerified=True,starts=0,ordersSent=0,cancelsSent=0,positionChangesSent=0)
    check(data==expected and all(type(data[k])==type(v) for k,v in expected.items()))

SCOPED_PREVIOUS = "53110366817"
SCOPED_PARENT = "e7e4862ade55267027abed0458bee0cf350dcbd2fe93ae462befa3ea381b954c"
SCOPED_PARENT_DOC = "8a19181a345b2575196c5a2df078596f857b3477c6ee67413346fac547a26084"
SCOPED_SOURCE = "090a1628aa5d18bb3c2c0abcc1a7fea5489973fb"
SCOPED_PREVIOUS_CI = "53110055573"
SCOPED_RECONCILIATION = "5a4ca72610433b984f8a57bc8610b0e32b53e4d8febe47efdf6b1decfe408336"
SCOPED_RECONCILIATION_DOC = "16932cce5792c80b5d59aef3d0fa80741919bec8309356131ac1fc49c5ee0898"


def reconciliation_manifest(plan):
    check(plan == SCOPED_RECONCILIATION)
    doc = json.loads(subset_manifest(plan))
    doc.update(ordersEnabled=False, reconcileOnly=True, priorRun=SCOPED_PREVIOUS,
               priorPlan=SCOPED_PARENT, noRestart=True, noPermitChange=True)
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


def reconciliation_boot():
    anchor = 'check("scopeOnly" not in packet)\n'
    check(BOOT.count(anchor) == 1)
    only = 'check(plan == ' + repr(SCOPED_RECONCILIATION) + ' and packet["goalId"] == ' + repr(SUBSET_ID) + ')\n'
    return BOOT.replace(anchor, only + """
check(not pair and mode in ("preflight","apply") and packet["ordersEnabled"] is False
      and all(packet.get(k) is True for k in ("scopeOnly","reconcileOnly","noRestart","noPermitChange"))
      and set(packet["files"])=={"controller.py","verified-ci.json"})
""")


def prior_subset(row, run, now):
    g, claim = row["goal"], row["goalActiveClaim"]
    check(row["id"] == SUBSET_ID and row["status"] == "DISPATCHED" and row["approvedAt"]
          and row["requestActor"] == REPO.split("/")[0] and row["ordersEnabled"] is True
          and row["operation"] == SUBSET_OP and row["scope"] == SUBSET_SCOPE
          and row["planSha256"] == g["fingerprint"] == SUBSET_FP
          and g["strategyId"] == "sealed-" + SUBSET_POLICY
          and g["safeguardProfile"] == "FAIL_CLOSED_SIGNED_ROOT_V1"
          and claim["runId"] == SCOPED_PREVIOUS != run and claim["candidateSha"] == SCOPED_SOURCE
          and claim["ciRunId"] == SCOPED_PREVIOUS_CI and claim["ordersEnabled"] is True
          and claim["planSha256"] == SCOPED_PARENT_DOC
          and row["approvedAt"] <= claim["claimedAt"] <= now-360000 < now < row["requestExpiresAt"])
    return claim


def reconcile_subset(ssh, request, plan, run, ci, candidate):
    """Close a verified failed relay and sign only its one non-trading recovery."""
    import time
    check(request == "reconcile," + SUBSET_ID + "," + SCOPED_PREVIOUS and plan == SCOPED_RECONCILIATION
          and len({run, ci, SCOPED_PREVIOUS, SCOPED_PREVIOUS_CI}) == 4 and candidate != SCOPED_SOURCE)
    path = "docs/implementation/goal-campaigns/" + SUBSET_ID + ".json"
    raw = Path(path).read_bytes()
    check(raw == reconciliation_manifest(plan) and sha(raw) == SCOPED_RECONCILIATION_DOC)
    old = json.loads(subprocess.check_output(["gh", "api", f"repos/{REPO}/actions/runs/{SCOPED_PREVIOUS}"], timeout=25))
    check(old["repository"]["full_name"] == REPO and str(old["id"]) == SCOPED_PREVIOUS
          and old["head_sha"] == SCOPED_SOURCE and old["head_branch"] == "master"
          and old["path"] == ".github/workflows/disdex-sealed-approval.yml"
          and old["actor"]["login"] == REPO.split("/")[0] and old["run_attempt"] == 1
          and old["event"] == "workflow_dispatch" and old["status"] == "completed" and old["conclusion"] == "failure")
    github_ci(SCOPED_PREVIOUS_CI, SCOPED_SOURCE, WORKFLOW)
    def pending():
        row = bridge("get_goal_status", goal_id=SUBSET_ID)["approval"]
        return prior_subset(row, run, int(time.time()*1000))
    def invoke(stage, data):
        command = shlex.join(["/usr/bin/python3", "-I", "-B", "-c", reconciliation_boot(),
                              stage, plan, run, ci, candidate, sha(raw)])
        response = subprocess.run([*ssh, command], input=data, capture_output=True, timeout=240, check=True).stdout
        receipt(response, stage, plan, run)
        detail = json.loads(response)
        expected = dict(ciRunId=ci, candidateSha=candidate, goalId=SUBSET_ID, priorRun=SCOPED_PREVIOUS,
                        priorPlan=SCOPED_PARENT, starts=0, archived=stage=="apply", flatReads=3 if stage=="apply" else 0,
                        receiptVerified=True, certificatesVerified=True, actorsVerified=7, ddContinuous=True)
        check(all(type(detail[k]) is type(v) and detail[k]==v for k,v in expected.items()))
    original = pending()
    invoke("preflight", b"")
    check(pending()==original)
    closed = bridge("finish_goal_release", goal_id=SUBSET_ID, run_id=SCOPED_PREVIOUS, outcome="failure", final=False)
    check(closed["status"]=="APPROVED" and closed["goalId"]==SUBSET_ID)
    item = (SUBSET_ID, sha(raw), plan, SUBSET_FP)
    tx = {"state":"pending"}
    with grant_for(item, run, ci, candidate, tx, enabled=False, complete=True) as token:
        tx["state"]="indeterminate"
        invoke("apply", token.encode("ascii")+b"\n")
        tx["state"]="verified"
    final = bridge("get_goal_status",goal_id=SUBSET_ID)["approval"]
    check(final["id"]==SUBSET_ID and final["status"]=="COMPLETED" and not final.get("goalActiveClaim"))
    print("SCOPED_RECONCILIATION_VERIFIED")


def post_restore(ssh,request,plan,run):
    import time
    gid,old=request.split(',')
    check(re.fullmatch('[a-f0-9-]{36}',gid) and re.fullmatch('[1-9][0-9]{0,19}',old) and old!=run)
    document,verifier=post_binding(plan)
    raw=Path('docs/implementation/goal-campaigns',gid+'.json').read_bytes()
    check(sha(raw)==document)
    row=bridge('get_goal_status',goal_id=gid)['approval']
    verify_restore_interruption(row,raw,plan,post=True)
    a=row['goalActiveClaim']
    now=int(time.time()*1000)
    check(row['id']==gid and row['status']=='DISPATCHED' and a['runId']==old and a['ordersEnabled'] is True
          and a['planSha256']==document and 0<row['approvedAt']<=a['claimedAt']<=now-360000 and now<row['requestExpiresAt'])
    prior=json.loads(subprocess.check_output(['gh','api',f'repos/{REPO}/actions/runs/{old}'],timeout=25))
    check(prior['repository']['full_name']==REPO and str(prior['id'])==old and prior['head_sha']==a['candidateSha']
          and prior['head_branch']=='master' and prior['run_attempt']==1 and prior['event']=='workflow_dispatch'
          and prior['path']=='.github/workflows/disdex-sealed-approval.yml' and prior['actor']['login']==REPO.split('/')[0]
          and prior['status']=='completed' and prior['conclusion']=='failure')
    github_ci(a['ciRunId'],a['candidateSha'],WORKFLOW)
    cmd=shlex.join(['/usr/bin/python3','-I','-B','-c',POST_BOOT,verifier,run,plan,old,gid,document,'verify'])
    data=json.loads(subprocess.run([*ssh,cmd],input=b'',capture_output=True,timeout=240,check=True).stdout)
    post_result(data,run,plan,old,gid,document=document)
    current=bridge('get_goal_status',goal_id=gid)['approval']
    check(current['status']=='DISPATCHED' and current['goalActiveClaim']==a and current['goal']==row['goal']
          and int(time.time()*1000)<current['requestExpiresAt'])
    bridge('finish_goal_release',goal_id=gid,run_id=old,outcome='success',final=True)
    after=bridge('get_goal_status',goal_id=gid)['approval']
    check(after['id']==gid and after['status']=='COMPLETED' and not after.get('goalActiveClaim'))
    print('POST_RESTORE_RECONCILED')

INTERRUPTED_CODE="dd0f0c305bf318470a7f9be29e12fb4be1b4d47988ab189ebdeaf0df49b457f0"
INTERRUPTED_DOCS=("47a388079df8979dab4522d5be6d732369685b41f04d52f149cc8bf4067063b8",
                  "dfa9569eb8997c60f2b23a8afe178fb12a1893dec1e15d4051a324161cd54909")

def read_switch_claim(gid,index,prior,raw,row,now):
    check(sha(raw)==INTERRUPTED_DOCS[index])
    doc=json.loads(raw)
    check(row['id']==gid and row['planSha256']==doc['goalFingerprint']==row['goal']['fingerprint']
          and row['goal']['operation']==doc['operation'] and row['goal']['kind']==doc['kind']=='SWITCH_STRATEGY_LOGIC'
          and doc['ordersEnabled'] is bool(index) and row['approvedAt'] and now<row['requestExpiresAt'])
    a=row['goalActiveClaim']
    check(row['status']=='DISPATCHED' and a['runId']==str(prior['id']) and a['candidateSha']==prior['head_sha']
          and a['planSha256']==sha(raw) and a['ordersEnabled'] is bool(index)
          and row['approvedAt']<=a['claimedAt']<=now-1800000)
    return a

UNSTARTED_SWITCH = (
    "e2346748-c3a1-450f-90cd-d75bef422c6f",
    "ec21fff5-5a1f-481b-a50d-6f6d04c4878b",
    "52562711138",
    "3fd22b00a33d2bff7aa3fd48f57ba4c8e6a1ba53dbf810a1f952a7d3b7fb71d5",
    "17a21c8481022ff5aeb76c6884c81529259297bbc8f47ed377b0f66ad18f8520",
)

ROLLED_BACK_SINGLE = (
    *UNSTARTED_SWITCH[:2],
    "52607258393",
    "a66c6786d55a34f62ac235e6f1b4defe2a93ee8d665593dc95fdb63918bae55e",
    "b690888980c2c6ef606cae29f8d91e89bdc8fc4f4dd24f8804b81dcb2fe0c508",
)


def interrupted_binding(request,plan,run):
    for kind,binding in (('unstarted',UNSTARTED_SWITCH),('rolled-back-single',ROLLED_BACK_SINGLE)):
        if request==','.join((kind,*binding[:3])):
            check(plan==binding[3] and run!=binding[2])
            return kind,binding
    raise ValueError('interrupted switch binding')


UNSTARTED_SWITCH_PROOF = r"""
import fcntl,hashlib,json,os,re,stat,subprocess,sys
from pathlib import Path
def need(ok):
    if not ok:raise ValueError('UNSTARTED_SWITCH_EVIDENCE')
def digest(data):return hashlib.sha256(data).hexdigest()
def read(path,mode=None):
    need(path.resolve(strict=True)==path)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
        s=os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o022
             and (mode is None or stat.S_IMODE(s.st_mode)==mode) and 0<s.st_size<4_000_000)
        data=f.read(4_000_000)
        need(len(data)==s.st_size and os.path.samestat(s,path.lstat()))
        return data
old,plan,goal,executor,pin,kind=sys.argv[1:]
need(kind in ('unstarted','rolled-back-single'))
root=Path('/var/lib/disdex/unified-deploy')
with os.fdopen(os.open(root/'deployment-execution.lock',os.O_RDONLY|os.O_NOFOLLOW),'rb') as lock:
    s=os.fstat(lock.fileno())
    need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022)
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    folder=root/'sealed-releases'/plan
    need(folder.resolve()==folder and folder.stat().st_uid==0 and stat.S_IMODE(folder.stat().st_mode)==0o700)
    raw=read(folder/'plan.json',0o400)
    p=json.loads(raw)
    need(digest(raw)==plan and p['goalId']==goal and p['scope']=='V12_V4' and p['singleOnly'] is True)
    need(p['startContract']=='READ_ONLY_THEN_CERTIFIED_V1' and p['ordersEnabled'] is True)
    need(digest(read(folder/'controller.py',0o400))==p['files']['controller.py']==executor)
    need(digest(read(root/('protected-failure-'+old+'.json'),0o400))==pin)
    boot=read(root/'stable4-pinned-boot-restore'/'plan.json')
    need(digest(boot)==p['boot'])
    row,=[r for r in json.loads(boot)['runners'] if r['scope']=='V12_V4']
    previous,target=p['fromSha'],p['runtime']
    need(all(re.fullmatch('[a-f0-9]{40}',v) for v in (previous,target)) and previous!=target)
    need(row['sha']==previous and row['unit']=='disdex-v12-v4@'+previous+'.service')
    if kind=='unstarted':
        need(not os.path.lexists(Path('/home/deploy/disdex-trading/releases')/target))
    else:
        need(executor=='3181e4cf1320d6e0957c312911659af7ba853339ce90703ae9a53bad57c4fd2b' and p['boot']=='346b4d1440df069b9e2a813d3d2e99c2a71c4242a10a7d1137ccc9bfc4b7c0a5')
        need(len(row['artifacts'])==15)
        for index,prefix,suffix in ((1,'/etc/disdex/runner-order-enable/V12_V4/','.order-enable.json'),
                                    (3,'/etc/disdex/v12-v4-time-stop-approvals/','.json')):
            need(row['artifacts'][index][0]==prefix+previous+suffix)
            need(not os.path.lexists(prefix+target+suffix))
        need(not os.path.lexists(root/'refresh-leases/v4'/(target+'.json')))
        refresh='disdex-v4-dynamic-evidence-refresh@'
        def unit_props(name,expected):
            result=subprocess.check_output(['/usr/bin/systemctl','show',name,'-p',','.join(expected)],text=True,timeout=10)
            need(dict(line.split('=',1) for line in result.splitlines())==expected)
        dead=dict(ActiveState='inactive',SubState='dead')
        for u in ('disdex-v12-v4@'+target+'.service',refresh+target+'.service'):
            unit_props(u,dict(dead,MainPID='0',ControlPID='0'))
        unit_props(refresh+target+'.timer',dead)
        unit_props(refresh+previous+'.timer',dict(ActiveState='active',SubState='waiting'))
    need(all(digest(read(Path(path)))==expected for path,expected in row['artifacts']))
    active=subprocess.check_output(['/usr/bin/systemctl','list-units','--type=service','--state=active,activating,reloading,deactivating',
        '--plain','--no-legend','disdex-v12-v4@*.service'],text=True,timeout=12).splitlines()
    need(len(active)==1 and active[0].split()[0]==row['unit'])
    props=dict(line.split('=',1) for line in subprocess.check_output(['/usr/bin/systemctl','show',row['unit'],
        '-p','ActiveState,SubState,MainPID,NRestarts'],text=True,timeout=12).splitlines())
    need(props['ActiveState']=='active' and props['SubState']=='running' and int(props['MainPID'])>0 and props['NRestarts']=='0')
    print('UNSTARTED_SWITCH_VERIFIED' if kind=='unstarted' else 'SINGLE_ROLLBACK_VERIFIED')
"""


def unstarted_claim(row,raw,gid,old,candidate,enabled,now):
    doc=json.loads(raw)
    goal=row['goal']
    history=row['goalClaimHistory']
    check(bool(history))
    closed=row['status']=='APPROVED' and not row.get('goalActiveClaim')
    claim=history[-1]
    if closed:
        check(claim.get('outcome')=='failure' and type(claim.get('finishedAt')) is int
              and claim['claimedAt']<=claim['finishedAt']<=now)
    else:
        check(row['status']=='DISPATCHED' and row['goalActiveClaim']==claim and 'outcome' not in claim)
    check(row['id']==gid and row['requestActor']==REPO.split('/')[0]
          and row['ordersEnabled'] is goal['ordersEnabled'] is True and bool(row['approvedAt'])
          and all(row.get(k) is None for k in ('completedAt','revokedAt','cancelledAt','expiredAt','supersededAt'))
          and goal['fingerprint']==row['planSha256']==doc['goalFingerprint']
          and all(goal[k]==doc[k] for k in ('kind','operation','scope','subject','strategyId','target'))
          and doc['kind']=='SWITCH_STRATEGY_LOGIC' and doc['scope']==doc['subject']=='V12_V4'
          and doc['target']==DEPLOYMENT_TARGET and doc['ordersEnabled'] is enabled
          and doc['startContract']==SPLIT_START and all(doc['safeguards'][k] is True for k in GUARDS))
    check(claim['runId']==old and claim['candidateSha']==candidate and claim['ordersEnabled'] is enabled
          and claim['planSha256']==sha(raw) and re.fullmatch('[1-9][0-9]{0,19}',claim['ciRunId'])
          and type(claim['claimedAt']) is int and row['approvedAt']<=claim['claimedAt']<=now-360000)
    return claim,closed


def finish_unstarted_switch(ssh,request,plan,run):
    import time
    kind,binding=interrupted_binding(request,plan,run)
    first,second,old=binding[:3]
    prior=json.loads(subprocess.check_output(['gh','api',f'repos/{REPO}/actions/runs/{old}'],timeout=25))
    candidate=prior['head_sha']
    check(re.fullmatch('[a-f0-9]{40}',candidate) and prior['repository']['full_name']==REPO and str(prior['id'])==old
          and prior['head_branch']=='master' and prior['run_attempt']==1 and prior['event']=='workflow_dispatch'
          and prior['actor']['login']==REPO.split('/')[0] and prior['path']=='.github/workflows/disdex-sealed-approval.yml'
          and prior['status']=='completed' and prior['conclusion']=='failure')
    def status(gid):return bridge('get_goal_status',goal_id=gid)['approval']
    goals=(first,second)
    raws=[Path('docs/implementation/goal-campaigns',gid+'.json').read_bytes() for gid in goals]
    p,d=map(json.loads,raws)
    executor=d['executorSha256']
    check(waits_for_root(executor,d['startContract']) and p['executorSha256']==executor
          and p.get('preparationOnly') is True and d.get('singleOnly') is True
          and p['activationGoalId']==second and p['activationPlanSha256']==d['executionPlanSha256']==plan
          and d['liveGoalId']==first and d['preparationCampaignSha256']==sha(raws[0]))
    def inspect_claims():
        now=int(time.time()*1000)
        return [unstarted_claim(status(gid),raw,gid,old,candidate,enabled,now)
                for enabled,gid,raw in zip((False,True),goals,raws)]
    claims=inspect_claims()
    ci=claims[0][0]['ciRunId']
    check(ci==claims[1][0]['ciRunId'])
    github_ci(ci,candidate,WORKFLOW)
    cmd=shlex.join(['/usr/bin/python3','-I','-B','-c',UNSTARTED_SWITCH_PROOF,old,plan,second,executor,binding[4],kind])
    output=subprocess.run([*ssh,cmd],input=b'',capture_output=True,timeout=40,check=True).stdout
    check(output==(b'UNSTARTED_SWITCH_VERIFIED\n' if kind=='unstarted' else b'SINGLE_ROLLBACK_VERIFIED\n'))
    check(inspect_claims()==claims)
    for gid,(claim,closed) in zip(goals,claims):
        if closed:
            continue
        check(status(gid)['goalActiveClaim']==claim)
        result=bridge('finish_goal_release',goal_id=gid,run_id=old,outcome='failure',final=False)
        updated=status(gid)
        check(result['goalId']==gid and result['status']=='APPROVED'
              and updated['status']=='APPROVED' and not updated.get('goalActiveClaim'))
    print('UNSTARTED_SWITCH_CLOSED' if kind=='unstarted' else 'SINGLE_ROLLBACK_CLOSED')


def finish_interrupted(ssh,request,plan,run):
    import time
    first,second,old,restore,previous=request.split(',')
    check(len({first,second,restore})==3 and all(re.fullmatch('[a-f0-9-]{36}',k) for k in (first,second,restore))
          and all(re.fullmatch('[1-9][0-9]{0,19}',k) for k in (old,previous)) and len({run,old,previous})==3)
    prior=json.loads(subprocess.check_output(['gh','api',f'repos/{REPO}/actions/runs/{old}'],timeout=25))
    check(prior['repository']['full_name']==REPO and str(prior['id'])==old and prior['head_branch']=='master'
          and prior['run_attempt']==1 and prior['event']=='workflow_dispatch' and prior['status']=='completed'
          and prior['actor']['login']==REPO.split('/')[0] and prior['conclusion']=='failure'
          and prior['path']=='.github/workflows/disdex-sealed-approval.yml')
    def status(k):return bridge('get_goal_status',goal_id=k)['approval']
    claims=[]
    for i,k in enumerate((first,second)):
        raw=Path('docs/implementation/goal-campaigns',k+'.json').read_bytes()
        if i:check(json.loads(raw)['executionPlanSha256']==plan)
        claims.append(read_switch_claim(k,i,prior,raw,status(k),int(time.time()*1000)))
    check(claims[0]['ciRunId']==claims[1]['ciRunId'])
    github_ci(claims[0]['ciRunId'],prior['head_sha'],WORKFLOW)
    cmd=shlex.join(['/usr/bin/python3','-I','-B','-c',POST_BOOT,INTERRUPTED_CODE,run,POST_PLAN,previous,restore,POST_DOC,'verify'])
    proof=json.loads(subprocess.run([*ssh,cmd],input=b'',capture_output=True,timeout=745,check=True).stdout)
    check(proof.pop('priorRelease')==old)
    post_result(proof,run,POST_PLAN,previous,restore)
    for k,a in zip((first,second),claims):
        row=status(k)
        check(row['status']=='DISPATCHED' and row['goalActiveClaim']==a and int(time.time()*1000)<row['requestExpiresAt'])
    for k,a in zip((first,second),claims):
        check(status(k)['goalActiveClaim']==a)
        bridge('finish_goal_release',goal_id=k,run_id=old,outcome='failure',final=False)
        row=status(k)
        check(row['status']=='APPROVED' and not row.get('goalActiveClaim'))
    print('INTERRUPTED_SWITCH_CLOSED')

# Finalize terminal failures only. No candidate claim, token, activation, or expiry update.
FAILURE_BINDINGS = {
    "0f7c8b9146e519aedb319a257b2087a44062945bf191bb3d528d65ce6b46fde2":
        ("rollback", "36040b6e3124aebafd536f092950954f580f812b0021ac1b5e84abe7b48f2420", True),
    "0fb9b80eb82021887d1066e4d288e8c2bf7b2978d261ab9a28926b4e6dc64002":
        ("protected", "5f18b0bd1b229a4ae681db2cc162c5c1dd6d7d9541471ef3ff7c204ef2b18914", False),
    "062a2b87e49ac291d1200b3297363343623e7da1c0fecf5f4c9921c252ddc119":
        ("protected", "5f18b0bd1b229a4ae681db2cc162c5c1dd6d7d9541471ef3ff7c204ef2b18914", True),
}
FAILURE_PROOF = r"""
import os,sys,stat,fcntl,hashlib,subprocess,re
from pathlib import Path
def need(value):
    if not value: raise ValueError('BAD_RECEIPT')
base=Path('/var/lib/disdex/unified-deploy')
need(base.resolve(strict=True)==base and base.stat().st_uid==0 and not base.stat().st_mode&0o022)
def checked(p,mode):
    need(p.resolve(strict=True)==p)
    with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),'rb') as f:
        st=os.fstat(f.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_uid==0 and stat.S_IMODE(st.st_mode)==mode and 0<st.st_size<65536)
        data=f.read(65536)
        need(os.path.samestat(st,p.lstat()) and len(data)==st.st_size)
        return hashlib.sha256(data).hexdigest()
with os.fdopen(os.open(base/'deployment-execution.lock',os.O_RDONLY|os.O_NOFOLLOW),'rb') as f:
    st=os.fstat(f.fileno())
    need(stat.S_ISREG(st.st_mode) and st.st_uid==0 and not st.st_mode&0o022)
    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
    need(not subprocess.check_output(['/usr/bin/systemctl','list-units','--type=service','--state=active,activating,reloading,deactivating','--plain','--no-legend','disdex-v12-v4*.service'],timeout=12).strip())
    for arg in sys.argv[1:]:
        prefix,rid,pin=arg.split(',')
        need(prefix in ('protected','rollback') and re.fullmatch('[1-9][0-9]{5,19}',rid))
        need(checked(base/(prefix+'-failure-'+rid+'.json'),0o400)==pin)
    print('TERMINAL_FAILURE_PROVED')
"""

def terminal_claim(raw,gid,row,prior,now):
    pin=sha(raw)
    check(pin in FAILURE_BINDINGS)
    prefix,receipt,enabled=FAILURE_BINDINGS[pin]
    doc=json.loads(raw)
    claim=row['goalActiveClaim']
    h=row['goalClaimHistory']
    check(prior['repository']['full_name']==REPO and prior['head_branch']=='master'
          and prior['status']=='completed' and prior['conclusion']=='failure' and prior['run_attempt']==1
          and prior['actor']['login']==REPO.split('/')[0] and prior['event']=='workflow_dispatch'
          and prior['path']=='.github/workflows/disdex-sealed-approval.yml')
    check(row['id']==gid and row['status']=='DISPATCHED' and row['requestActor']==prior['actor']['login']
          and row['planSha256']==row['goal']['fingerprint']==doc['goalFingerprint']
          and row['goal']['operation']==doc['operation']==row['operation'] and row['goal']['kind']==doc['kind']
          and row['goal']['scope']==doc['scope']=='V12_V4' and doc['target']==DEPLOYMENT_TARGET)
    # The request cutoff is checked against the original submission. This
    # action cannot grant authority for a subsequent submission.
    check(row['createdAt']<=row['approvedAt']<=claim['claimedAt']<row['requestExpiresAt']
          and claim['claimedAt']<=now-1800000 and claim['candidateSha']==prior['head_sha']
          and claim['runId']==str(prior['id']) and claim['planSha256']==pin
          and claim['ordersEnabled'] is doc['ordersEnabled'] is enabled
          and re.fullmatch('[1-9][0-9]{5,19}',claim['ciRunId']))
    check(h[-1]==claim and 'outcome' not in claim and 'finishedAt' not in claim
          and len({x['runId'] for x in h})==len(h) and all(x.get('outcome')=='failure' for x in h[:-1]))
    return claim,prefix+','+claim['runId']+','+receipt

def record_failures(ssh,request,plan,run):
    import time
    ids=request.split(',')
    check(len(ids)==len(set(ids))==len(FAILURE_BINDINGS) and all(re.fullmatch('[a-f0-9-]{36}',gid) for gid in ids))
    docs={gid:Path('docs/implementation/goal-campaigns',gid+'.json').read_bytes() for gid in ids}
    check({sha(raw) for raw in docs.values()}==set(FAILURE_BINDINGS) and plan==sha(','.join(sha(docs[g]) for g in ids).encode()))
    def status(g):return bridge('get_goal_status',goal_id=g)['approval']
    claims={}
    proofs=set()
    checked={}
    for gid,raw in docs.items():
        row=status(gid)
        old=row['goalActiveClaim']['runId']
        check(re.fullmatch('[1-9][0-9]{5,19}',old) and old!=run)
        if old not in checked:
            checked[old]=json.loads(subprocess.check_output(['gh','api',f'repos/{REPO}/actions/runs/{old}'],timeout=25))
        prior=checked[old]
        claim,binding=terminal_claim(raw,gid,row,prior,int(time.time()*1000))
        github_ci(claim['ciRunId'],claim['candidateSha'],WORKFLOW)
        claims[gid]=(claim,row)
        proofs.add(binding)
    check(len(proofs)==len(checked)==2)
    cmd=shlex.join(['/usr/bin/python3','-I','-B','-c',FAILURE_PROOF,*sorted(proofs)])
    check(subprocess.run([*ssh,cmd],input=b'',capture_output=True,check=True,timeout=35).stdout==b'TERMINAL_FAILURE_PROVED\n')
    for gid,(claim,row) in claims.items():check(status(gid)==row)
    for gid,(claim,row) in claims.items():
        check(status(gid)==row)
        bridge('finish_goal_release',goal_id=gid,run_id=claim['runId'],outcome='failure',final=False)
        after=status(gid)
        check(after['status']=='APPROVED' and not after.get('goalActiveClaim')
              and all(after[k]==row[k] for k in ('goal','approvedAt','requestExpiresAt','ordersEnabled','goalClaimCount'))
              and after['goalClaimHistory'][-1]['runId']==claim['runId'] and after['goalClaimHistory'][-1]['outcome']=='failure')
    print('TERMINAL_FAILURES_RECORDED')


def credential_recovery(ssh, mode, plan, run, ci, candidate, request):
    # One offline proof run, then a separate one-use recovery. Neither child
    # can be admitted under a different branch, service or owner envelope.
    prefix,stage,gid,previous=request.split(",")
    check(prefix=="linked-recovery" and mode in ("apply","preflight")
          and stage in ("certificate","permit"))
    issuing=stage=="permit"
    if issuing:
        check(re.fullmatch("[1-9][0-9]{0,19}",previous) and previous not in (run,ci))
        github_ci(previous,candidate,".github/workflows/disdex-sealed-approval.yml")
    else:
        check(not previous)
    item,enabled,executor,op=maintenance_document(gid,plan,True)
    check(enabled is True and op=="SEALED_HYPE_REAUTH")
    raw=Path("docs/implementation/goal-campaigns",gid+".json").read_bytes()
    d=json.loads(raw)
    check(sha(raw)==item[1] and d["independentCertificateRun"] is True)
    other=d["linkedNativeGoalId"]
    check(other!=gid)
    base=paired_document(other,1,d["linkedNativePlanSha256"])
    proof=Path("docs/implementation/goal-campaigns",other+".json").read_bytes()
    native=json.loads(proof)
    check(sha(proof)==base[1]==d["linkedNativeCampaignSha256"] and native["linkedRecoveryGoalId"]==gid
          and plan!=base[2] and d["scope"]==native["scope"] and native["target"]==d["target"]
          and all(x.get(k) is True for x in (native,d)
                  for k in ("noRestart","preserveStops","checkRollback","preserveGlobalHold",
                            "preserveCumulativeDd","noRiskReset","preservePositions","signedBeforeAfter")))
    def invoke(action,tokens):
        argv=["/usr/bin/python3","-I","-B","-c",BOOT,action,plan,run,ci,candidate,item[1],
              "recovery",executor,"1",op,gid]
        payload=json.dumps(dict(stage=stage,tokens=tokens,previous=previous),separators=(",",":")).encode("ascii")
        raw_result=subprocess.run([*ssh,shlex.join(argv)],capture_output=True,check=True,
                                  timeout=280,input=payload).stdout
        receipt(raw_result,action,plan,run)
        result=json.loads(raw_result)
        check(result["stage"]==stage and result["previous"]==previous
              and result["orderPermitIssued"] is (issuing and action=="apply")
              and result["certificateOnly"] is (not issuing)
              and result["operation"]==op and result["goalId"]==gid
              and result["candidateSha"]==candidate and result["ciRunId"]==ci
              and result["executorSha256"]==executor and result["campaignSha256"]==item[1]
              and result["readbackVerified"] is (action=="apply")
              and type(result["restartCount"]) is int and result["restartCount"]==0
              and all(result[k] is True for k in ("recoveryOnly","signedChecksPassed","cumulativeDdPreserved",
                  "positionsUnchanged","processesUnchanged","globalHoldUnchanged","stopsUnchanged","expiredBeforeReissue")))
    invoke("preflight",[])
    if mode=="preflight":return
    state={"state":"unclaimed"}
    with ExitStack() as stack:
        tokens=[stack.enter_context(grant_for(base,run,ci,candidate,state))]
        if issuing:
            tokens.append(stack.enter_context(grant_for(item,run,ci,candidate,state,complete=True)))
            check(tokens[0]!=tokens[1])
        state["state"]="indeterminate"
        invoke("apply",tokens)
        state["state"]="verified"


def main():
    e = os.environ
    mode, plan, ci, candidate, run = (e[k] for k in ("MODE", "PLAN", "CI_RUN", "GITHUB_SHA", "GITHUB_RUN_ID"))
    port = e.get("PORT") or "22"
    check(mode in ("preflight", "apply", "close-failed-preparation", "close-failed-pair", "close-unused-recovery", "post-restore","close-interrupted-switch","record-failed-runs") and e["HOST"] == DEPLOYMENT_TARGET
          and re.fullmatch("[0-9a-f]{64}", plan) and re.fullmatch("[0-9a-f]{40}", candidate)
          and all(re.fullmatch("[1-9][0-9]{0,19}", x) for x in (ci, run, port)) and int(port) <= 65535)
    check(subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == candidate)
    check(subprocess.check_output(["gh", "api", f"repos/{REPO}/commits/master", "--jq", ".sha"],
                                  text=True, timeout=25).strip() == candidate)
    github_ci(ci, candidate, WORKFLOW)
    pair = e.get("PAIRED_REQUEST", "")
    if mode == 'close-failed-preparation':
        finish_failed_preparation(pair,plan)
        print('FAILED_PREPARATION_CLOSED')
        return
    if not pair:
        raw = Path("docs/implementation/goal-campaigns", BUNDLE_GOAL + ".json").read_bytes()
        validate(json.loads(raw), plan, bridge("get_goal_status")["approval"])
    with tempfile.TemporaryDirectory() as folder:
        for name in ("ROOT_KEY", "HOST_KEYS"):
            value = e[name].strip().replace("\r", "")
            check(value)
            file = Path(folder, name)
            file.write_text(value + "\n", encoding="utf8")
            file.chmod(0o600)
        ssh = ["ssh", "-T", "-i", folder + "/ROOT_KEY", "-p", port, "-o", "BatchMode=yes",
               "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes",
               "-o", "UserKnownHostsFile=" + folder + "/HOST_KEYS", "-o", "ConnectTimeout=12",
               "root@" + DEPLOYMENT_TARGET]
        if mode=="record-failed-runs":
            record_failures(ssh,pair,plan,run)
            return
        if mode=="close-interrupted-switch":
            if pair.startswith(("unstarted,","rolled-back-single,")):
                finish_unstarted_switch(ssh,pair,plan,run)
            else:
                finish_interrupted(ssh,pair,plan,run)
            return
        if mode=="post-restore":
            if pair.startswith("reconcile,"):
                reconcile_subset(ssh,pair,plan,run,ci,candidate)
                return
            post_restore(ssh,pair,plan,run)
            return
        if mode=="close-unused-recovery":
            close_unused(ssh,pair,plan,run)
            print("ROLLED_BACK_ATTEMPT_CLOSED" if pair.startswith(("rolled-back,","evidence-returned,")) else "UNUSED_ATTEMPT_CLOSED")
            return
        if mode=="close-failed-pair":
            close_pair(ssh,pair,plan)
            return
        if pair.startswith('isolated,'):
            isolated_release(ssh,mode,plan,run,ci,candidate,pair)
        elif pair.startswith('independent,'):
            independent_release(ssh,mode,plan,run,ci,candidate,pair)
        elif pair.startswith('subset,'):
            subset_release(ssh,mode,plan,run,ci,candidate,pair)
        elif pair.startswith('linked-recovery,'):
            credential_recovery(ssh,mode,plan,run,ci,candidate,pair)
        elif pair.startswith(('maintenance,','recovery,','restore,','single,')):
            maintenance(ssh,mode,plan,run,ci,candidate,pair)
        elif pair.startswith('evidence,'):
            prepare_evidence(ssh,mode,plan,run,ci,candidate,pair)
        elif pair:
            paired(ssh, mode, plan, run, ci, candidate, pair)
        else:
            dispatch(ssh, mode, plan, run, ci, candidate, sha(raw))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("SEALED_RELEASE_NOT_CONFIRMED") from None
    if os.environ["MODE"] not in ("close-failed-preparation","close-unused-recovery"):print("SEALED_RELEASE_RECEIPT_VERIFIED")
