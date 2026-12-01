"""T13 research-only fee-aware gross projection, no exchange or signed evidence."""
from decimal import Decimal, InvalidOperation
from dataclasses import dataclass
D=Decimal
CAPS={"crypto":D("3"),"stock":D("4"),"total":D("4.25"),"V4":D("2"),"HYPE":D("1.5"),"Q102":D("3"),"PENGU":D("1"),"FET":D("1")}
RUNNERS=("V4","Q102","PENGU","FET","IDLE","HYPE","V52")
def number(x):
    if isinstance(x,bool):raise ValueError("BOOLEAN_NOT_AMOUNT")
    try: n=D(str(x))
    except (InvalidOperation,ValueError,TypeError):raise ValueError("INVALID_AMOUNT") from None
    if not n.is_finite() or n<0:raise ValueError("INVALID_AMOUNT")
    return n
@dataclass(frozen=True)
class Exposure:
    id:str
    runner:str
    marked_notional:Decimal
    phase:str
    pending_fee:Decimal= D(0)
@dataclass(frozen=True)
class Projection:
    allowed:bool
    reasons:tuple[str,...]
    post_fee_equity:Decimal
    ratios:dict
    order_authority:bool=False
def project(equity,exposure,candidate:Exposure,runner_max_dd,account_max_dd):
    """Explicitly modeled inputs only; current equity includes existing paid fees.
    Reserve pending fees once; do not treat already paid OPEN fees as pending.
    Amounts are absolute, so fixed-initial versus compound sizing stays upstream.
    This is just a gross/DD subgate, not the full runner/priority/ownership gate.
    """
    eq=number(equity);rdd=number(runner_max_dd);add=number(account_max_dd)
    if eq<=0 or rdd>1 or add>1:raise ValueError("INVALID_EQUITY_OR_DD")
    if candidate.phase!="PENDING":raise ValueError("CANDIDATE_NOT_RESERVATION")
    all_rows=[*exposure,candidate]; ids=set(); amounts={k:D(0) for k in RUNNERS}; fees=D(0)
    for x in all_rows:
        if not x.id or x.id in ids or x.runner not in RUNNERS or x.phase not in ("OPEN","PENDING","EXIT_PENDING"):
            raise ValueError("EXPOSURE_ID_OR_PHASE_UNVERIFIED")
        ids.add(x.id); n=number(x.marked_notional); f=number(x.pending_fee)
        if n<=0 or (x.phase!="PENDING" and f!=0):raise ValueError("EXPOSURE_NOTIONAL_OR_FEE_INVALID")
        amounts[x.runner]+=n;fees+=f
    remaining=eq-fees
    if remaining<=0:return Projection(False,("POST_FEE_EQUITY_NONPOSITIVE",),remaining,{})
    ratios={k:v/remaining for k,v in amounts.items()}
    ratios["stock"]=ratios["V52"];ratios["crypto"]=sum(ratios[k] for k in RUNNERS if k!="V52");ratios["total"]=ratios["stock"]+ratios["crypto"]
    reasons=[f"GROSS_{k.upper()}_CAP" for k,cap in CAPS.items() if ratios[k]>cap]
    if rdd>D(".30"):reasons.append("RUNNER_CUMULATIVE_MAX_DD_EXCEEDED")
    if add>D(".30"):reasons.append("PORTFOLIO_CUMULATIVE_MAX_DD_EXCEEDED")
    return Projection(not reasons,tuple(reasons),remaining,ratios)
