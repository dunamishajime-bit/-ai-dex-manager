"""Check peer output boundaries; no historical replay, allocation, DD or authority."""
import argparse,json,runpy
from pathlib import Path
from fractions import Fraction
from collections import Counter
H=runpy.run_path(str(Path(__file__).with_name('gpt05-h48-mtm-peer-interface-20261205.py')))
read,req,value,nonformal,account_point=(H[k] for k in ('read','req','value','nonformal','account_point'))
MINUTE_PIN='96af95b2841f9f5aa73ab134bf179a6be057161726515862f8125742610c232e'
ENVELOPE_PIN='927230e1b67b6fd58030587538d8e389a5c67768d0b286e49814eb4c364298c9'
ANCHOR_PIN='184406b445e274116abd1b93f33e6c797d9135e81e79082c2e9237f339e198c0'

def compare(one,part,five,env,opening,labels,*,count,start):
    nonformal(one,'officialAccountObservation');nonformal(part,'orderAuthority');nonformal(five,'orderAuthority');nonformal(env,'observedPath')
    req(len(one['points'])==len(part['points'])==count and len(env['intervals'])==count-1,'grid counts')
    req(len(five['points'])==(count+4)//5,'five grid count')
    previous=None;residual_count=changes=0;seen=set();eqs=[]
    for i,(a,b) in enumerate(zip(one['points'],part['points'])):
        t=start+i*60000;req(a['time']==b['time']==t,'minute time');nonformal(b)
        eq=account_point(a)[2];eqs.append(eq);req(value(b['accountConditionalEquityUSDT'])==eq,'account cross-output')
        net=b['candidateAndResidualNetMtmUSDT'];req(isinstance(net,dict) and set(net)<=labels,'unknown labels')
        v={k:value(n) for k,n in net.items()};seen.update(v)
        req(sum(v.values(),Fraction(0))==eq-opening,'partition conservation')
        residual=sum((n for k,n in v.items() if k.startswith('UNASSIGNED:')),Fraction(0));req(residual==value(b['unassignedNetMtmUSDT']),'residual conservation')
        residual_count+=bool(residual);changes+=previous is not None and previous!=residual;previous=residual
        if i%5==0:req(b==five['points'][i//5],'five-minute partition mismatch')
    req(seen==labels,'label coverage')
    counts=Counter()
    for i,x in enumerate(env['intervals']):
        t=start+i*60000;req(x['start']==t and x['endExclusive']==t+60000,'interval boundary')
        lo,hi=value(x['conditionalLowerUSDT']),value(x['conditionalUpperUSDT']);req(lo>0 and lo<=hi and lo<=eqs[i]<=hi and lo<=eqs[i+1]<=hi,'envelope endpoint coverage')
        req(type(x['eventCount']) is int and x['eventCount']>=0 and type(x['hadPosition']) is bool,'interval state')
        counts['positive']+=1;counts['nonzeroWidth']+=lo!=hi;counts['openIntervals']+=x['hadPosition'];counts['eventIntervals']+=x['eventCount']>0
    return {'minutePartitionPoints':count,'fiveMinuteExact':len(five['points']),'envelopeIntervals':len(env['intervals']),'endpointChecks':2*len(env['intervals']),'nonzeroResidualPoints':residual_count,'residualChanges':changes,'envelopeCounts':dict(counts),'formalDdAdmissible':False,'ddCalculated':False,'observedPath':False,'orderAuthority':False}

def audit(root,private):
    one=read(root/'mtm-1m-review-20261205/private-conditional-1m-mtm.json',H['PINS']['one']);five=read(private/'conditional-mtm-partition.json',H['PINS']['partition']);part=read(private/'conditional-mtm-partition-1m.json',MINUTE_PIN);env=read(root/'mtm-intraminute-envelope-20261205/private-envelope.json',ENVELOPE_PIN);cash=read(private/'candidate-income-partition.json',H['PINS']['cash']);anchor=read(root/'anchor-bridge-review-20261204/private-conditional-backward-review.json',H['PINS']['opening']);anchors=read(root/'historical-peer-anchor-join-20261205/private-anchor-reconciliation.json',ANCHOR_PIN)
    nonformal(cash,'formalOwnerVerified','orderAuthority');nonformal(anchor);req(anchor['notOfficialOpeningState'] is True,'opening authority')
    req(part['cashSha256']==H['PINS']['cash'] and part['markPin']=='3a31080519363f21c2c325068ded7f4857e48135','minute source pin')
    labels={x['classification']+':'+x['candidateOrResidual'] for x in cash['rows']}|{'UNASSIGNED:UNASSIGNED_POSITION_MTM'}
    result=compare(one,part,five,env,value(anchor['conditionalOpeningUSDT']),labels,count=109895,start=1789257600000)
    req(result['nonzeroResidualPoints']==109339 and result['residualChanges']==2231,'residual diagnostics')
    req(result['envelopeCounts']=={'positive':109894,'nonzeroWidth':45898,'openIntervals':46244,'eventIntervals':386},'envelope diagnostics')
    req(len(anchors)==2 and all(value(a['reported'])==value(a['fillClock'])==value(a['incomeClock']) and a['positionQuantities']=={} for a in anchors),'normalized peer anchor output')
    result.update({'privateInputsHashVerified':7,'normalizedHistoricalAnchorsExact':2,'historicalOpeningStateVerified':False,'historicalModeVerified':False,'formalOwnerVerified':False,'officialAccountObservation':False,'partialFinalMinuteExcluded':True,'minutePartitionSha256':MINUTE_PIN,'envelopeSha256':ENVELOPE_PIN})
    return result
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,required=True);ap.add_argument('--private-root',type=Path,required=True);a=ap.parse_args();repo=Path(__file__).resolve().parents[2];r=a.root.resolve();p=a.private_root.resolve();req(not r.is_relative_to(repo) and not p.is_relative_to(repo),'private input location');print(json.dumps(audit(r,p),sort_keys=True))
