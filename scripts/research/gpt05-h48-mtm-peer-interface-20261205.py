"""Offline acceptance of serialized peer MTM outputs; never a formal DD input.
Does not replay trades, download marks, assign owners, allocate fees or calculate DD.
"""
import argparse, hashlib, json, subprocess
from collections import Counter
from fractions import Fraction
from pathlib import Path

PINS = {
    'one': 'f29f065a001b66eef45a14317cc7ed30adfde3478c349b4f3681acc21cc579a7',
    'five': '3f55fcd151b48791514952ca88dd9cb89642f4d9c6784af28fea31aa23a80f9f',
    'cash': '6bccda6df40690ea6b7905d4ccafb860dd3f95e911fbd19f868b3a7445974cbf',
    'partition': '0b4f8fe9251704c7c8648eeff349f3d4e8f10fe5175c5cae38f96983a532ed65',
    'opening': '540a37096aa40f6c7818fb7b67c697a070eae4762f9013239878e68cc04f0cb0',
}
MARK_PIN = '049e7e8f6f6e92c7423c648fd367d137112309e3'

def req(ok, message):
    if not ok: raise ValueError(message)

def nonformal(doc, *extra):
    req(all(doc.get(k) is False for k in ('formalDdAdmissible', *extra)), 'nonformal authority fields missing or contradictory')

def read(path, pin):
    b=path.read_bytes();req(hashlib.sha256(b).hexdigest()==pin,'SHA mismatch: '+path.name)
    return json.loads(b)

def value(v):
    req(isinstance(v,str) and 0<len(v)<=256,'expected exact numeric string')
    return Fraction(v)

def account_point(x):
    req(type(x.get('time')) is int and x['time']>=0 and type(x.get('positionCount')) is int and x['positionCount']>=0,'account point identity')
    wallet,up,eq=(value(x[k]) for k in ('walletUSDT','unrealizedUSDT','conditionalEquityUSDT'))
    req(wallet+up==eq and eq>0,'account identity')
    return wallet,up,eq,x['positionCount']

def join(one,five,part,opening,labels,*,one_count,five_count,start):
    nonformal(one,'officialAccountObservation');nonformal(five,'officialAccountObservation');nonformal(part,'orderAuthority')
    req(len(one['points'])==one_count and len(five['points'])==len(part['points'])==five_count,'grid counts')
    minute={}
    for i,x in enumerate(one['points']):
        req(x['time']==start+i*60000,'minute grid')
        minute[x['time']]=account_point(x)
    req(minute[start]==(opening,Fraction(0),opening,0),'opening point')
    residual_points=0;residual_changes=0;prior=None;used=set();residual_labels=set()
    for i,(x,y) in enumerate(zip(five['points'],part['points'])):
        t=start+i*300000;req(x['time']==y['time']==t and t in minute,'cross grid time')
        nonformal(y);eq=account_point(x);req(eq==minute[t],'cross grid account mismatch')
        req(value(y['accountConditionalEquityUSDT'])==eq[2],'partition account mismatch')
        net=y['candidateAndResidualNetMtmUSDT'];req(isinstance(net,dict) and set(net)<=labels,'unknown partition label')
        vals={k:value(v) for k,v in net.items()};used.update(vals)
        req(sum(vals.values(),Fraction(0))==eq[2]-opening,'partition conservation')
        residual=sum((v for k,v in vals.items() if k.startswith('UNASSIGNED:')),Fraction(0))
        req(residual==value(y['unassignedNetMtmUSDT']),'residual conservation')
        residual_labels.update(k for k in vals if k.startswith('UNASSIGNED:'))
        residual_points+=bool(residual)
        residual_changes+=prior is not None and prior!=residual;prior=residual
    req(used==labels,'label coverage')
    return {'minutePointsChecked':one_count,'commonFiveMinutePointsChecked':five_count,'partitionPointsChecked':five_count,'nonzeroResidualPoints':residual_points,'residualChangeIntervals':residual_changes,'residualLabels':len(residual_labels)}

def audit(root,private):
    one=read(root/'mtm-1m-review-20261205/private-conditional-1m-mtm.json',PINS['one'])
    five=read(root/'mtm-5m-review-20261205/private-conditional-5m-mtm.json',PINS['five'])
    cash=read(private/'candidate-income-partition.json',PINS['cash'])
    part=read(private/'conditional-mtm-partition.json',PINS['partition'])
    anchor=read(root/'anchor-bridge-review-20261204/private-conditional-backward-review.json',PINS['opening'])
    nonformal(cash,'formalOwnerVerified','orderAuthority');nonformal(anchor)
    req(anchor.get('notOfficialOpeningState') is True,'conditional opening boundary')
    req(part['cashSha256']==PINS['cash'] and part['markPin']==MARK_PIN,'partition source binding')
    req(len(cash['rows'])==560 and all(r.get('formalOwnerVerified') is False for r in cash['rows']),'cash row scope')
    req(len({(r['incomeType'],r['transactionId']) for r in cash['rows']})==560,'cash identity')
    classes=Counter(r['classification'] for r in cash['rows']);req(classes=={'CANDIDATE':411,'UNASSIGNED':149},'cash classes')
    req(sum(r['incomeType']=='APOLLOX_DEX_REBATE_RECOMMENDED' and r['classification']=='UNASSIGNED' for r in cash['rows'])==132,'rebate preserved')
    labels={r['classification']+':'+r['candidateOrResidual'] for r in cash['rows']}|{'UNASSIGNED:UNASSIGNED_POSITION_MTM'}
    req(len(labels)==12,'bucket inventory')
    summary=join(one,five,part,value(anchor['conditionalOpeningUSDT']),labels,one_count=109895,five_count=21979,start=1789257600000)
    req(summary['nonzeroResidualPoints']==21867 and summary['residualChangeIntervals']==554,'peer residual diagnostics')
    # String identity checks only: historical labels must not become certified current mappings.
    repo=Path(__file__).resolve().parents[2]
    manifest=json.loads((repo/'config/stable4-dd30-runner-bundle-manifest.json').read_bytes())
    current={r['runner'] for r in manifest['runners']};historic={k.split(':',1)[1] for k in labels if k.startswith('CANDIDATE:')}
    req(len(current)==6 and len(historic)==7 and manifest['safety']['h48']=='separate_exact_scope','runner scope')
    summary.update({'candidateCashRows':411,'unassignedCashRows':149,'historicalCandidateLabels':len(historic),'scopedCurrentRunnerLabels':len(current),'sameSpellingLabels':sorted(current&historic),'historicalLabelsWithoutSameSpelling':sorted(historic-current),'scopedLabelsWithoutSameSpelling':sorted(current-historic),'h48SeparateScope':True,'certifiedHistoricalToCurrentMapping':False,'formalOwnerVerified':False,'historicalOpeningStateVerified':False,'officialAccountObservation':False,'formalDdAdmissible':False,'ddCalculated':False,'orderAuthority':False,'releaseDecision':'NO_GO','sourcePins':PINS})
    return summary

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,required=True);ap.add_argument('--private-root',type=Path,required=True);args=ap.parse_args()
    repo=Path(__file__).resolve().parents[2];root=args.root.resolve();private=args.private_root.resolve();req(not root.is_relative_to(repo) and not private.is_relative_to(repo),'private roots inside repo')
    print(json.dumps(audit(root,private),sort_keys=True))
