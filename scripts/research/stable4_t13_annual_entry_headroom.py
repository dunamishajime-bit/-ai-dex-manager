"""Five-percent aggregate entry headroom sensitivity, never a release policy."""
import pathlib,json,inspect,sys,hashlib
from decimal import Decimal
import stable4_t14_annual_q102_overdue_joint as overdue
import stable4_t14_annual_q102_mixed_strict as strict
import stable4_t13_offline_admission as admission
D=strict.D
def main(out):
    base=admission.CAPS.copy()
    # The admission function is shared by both crypto and stock projections.
    assert strict.joint.base.project is admission.project
    assert strict.joint.seven.project is admission.project
    limits={k:base[k]*Decimal(".95") for k in ("crypto","stock","total")}
    src=inspect.getsource(strict.main)
    def patch(a,b):
        nonlocal src
        assert src.count(a)==1,(a,src.count(a));src=src.replace(a,b)
    patch('schema="stable4-t14-annual-q102-mixed-strict-joint/v1"','schema="stable4-t13-annual-entry-headroom/v1"')
    patch('for mode in ("FIXED_INITIAL","CURRENT_EQUITY"):','for mode in ("CURRENT_EQUITY",):')
    patch('    for variant in ("PROXY","PRIOR_VOLUME"):','    report.update(headroomAdopted=False,headroomFraction=.05,hardCaps={k:float(v) for k,v in BASE.items()},entryCaps={k:float(v) for k,v in LIMITS.items()},baselineReportSha256=HASH,overdueAdopted=False,limits=["Separate 5% relative reserve on aggregate crypto/stock/total entry caps, original per-runner caps unchanged. No forced reduction, no new position sizing rule; FET/V52 requests computed using original residual logic may be rejected rather than resized.","Strict unresolved tape retained elsewhere. This uses unadopted overdue exit sensitivity, IDLE source gap variant and V52 Yahoo reference models. No native execution certification. Hard limits, DD and exits unchanged."])\n    for variant in ("PROXY","PRIOR_VOLUME"):')
    ns=dict(vars(strict));ns.update(prepare=overdue.prepare,BASE=base,LIMITS=limits,HASH=hashlib.sha256((D/"STABLE4_T14_ANNUAL_Q102_OVERDUE_JOINT_20261130.json").read_bytes()).hexdigest())
    try:
        admission.CAPS.update(limits)
        exec(compile(src,"<headroom_replay>","exec"),ns);ns["main"](out)
    finally:
        admission.CAPS.clear();admission.CAPS.update(base)
if __name__=="__main__":main(pathlib.Path(sys.argv[1]))
