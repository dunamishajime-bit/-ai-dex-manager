"""Join peer origin receipts to the eight residual fills without assigning ownership.
Private inputs and output remain on the authorized owner PC; no network or trading.
"""
import argparse, hashlib, json, subprocess
from collections import Counter
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path

PIN03 = '33e86dc7dfdd170805d91f0c273ce70115bae975'
PIN04 = 'bf47dc6f1df24d311615de5554306f097ef41680'
P03 = 'docs/implementation/H48_GPT03_OPERATOR_ORIGIN_REVIEW_20261205.json'
P04 = 'docs/research/H48_GPT04_OPERATOR_ORIGIN_AUDIT_20261205.json'
DOSSIER = 'e02e81a08b342cb8b2e30513e7e0f64870469b97fdf4cda735b3800605cef019'
PARTITION = 'fc29b40b79fb62dc2cde6d7d3e08816f060739203525e43a834b73335837f1b9'
ORDER_MANIFEST = '765304b04902e17eddf098f98f03dc5dc2b2ebea6cd4515067b61f9c90441732'
STOP_DIGEST = 'ddb2912988eb06985fcd9879376753359ee2412827ba0da2b366c0ad0138f80c'

def req(ok, message):
    if not ok: raise ValueError(message)

def read(path, digest):
    b = path.read_bytes(); req(hashlib.sha256(b).hexdigest() == digest, 'hash: '+path.name)
    return json.loads(b)

def receipt(pin, path):
    a = json.loads(subprocess.check_output(['git','show',pin+':'+path]))
    req(all(a[k] is False for k in ('ownerCertified','formalDdAdmissible','orderAuthority')), 'peer authority')
    return a

def audit(root, support):
    a, b = receipt(PIN03,P03), receipt(PIN04,P04)
    dossier = read(support/'owner-review-required.json', DOSSIER)
    base = root/'aster-orders-recapture-20261204'
    part = read(base/'reverse-entry-manual-review/private-review.json', PARTITION)
    req(dossier['formalDdAdmissible'] is False and dossier['ownerCertified'] is False and part['formalDdAdmissible'] is False, 'input authority')
    rows = {(x['symbol'],str(x['tradeId'])):dict(x) for x in dossier['rows']}
    req(len(rows)==8 and len(dossier['rows'])==8 and all(x['formalOwner'] is None and x['ownerEvidenceRef'] is None for x in rows.values()), 'residual dossier')
    req(dict(Counter(s for s,t in rows))==b['symbolCounts'], 'peer coverage')
    groups = []
    for p in part['unassignedRoundTrips']:
        groups.append(('ROUND_TRIP',p['symbol'],[(p['symbol'],str(t)) for t in p['entryTradeIds']+p['exitTradeIds']],p))
    for p in part['mixedReversalCloses']:
        groups.append(('MIXED_REVERSAL',p['symbol'],[(p['symbol'],str(p[k])) for k in ('mixedTradeId','closeTradeId')],p))
    allkeys=[k for kind,s,keys,p in groups for k in keys]
    req(len(groups)==4 and len(allkeys)==len(set(allkeys))==8 and set(allkeys)==set(rows),'disjoint structures')
    req(a['matchedUnassignedRoundTripExits']==1 and a['matchedSymbol']=='TSLAUSDT' and a['receiptExecutionIdentityQuantityPriceExact'] is True and a['entryOriginVerified'] is False and a['positionOwnerCertified'] is False, 'operator receipt scope')
    tsla = next(g for g in groups if g[1]=='TSLAUSDT'); req(tsla[0]=='ROUND_TRIP' and len(tsla[2])==2,'TSLA structure')
    exit_key=(tsla[1],str(tsla[3]['exitTradeIds'][0])); tm=datetime.fromisoformat(a['officialFillTimeUtc']); req(tm.tzinfo is not None and round(tm.timestamp()*1000)==rows[exit_key]['time'],'operator receipt time')
    req(rows[exit_key]['reduceOnly'] is True and rows[exit_key]['side']=='BUY','operator receipt direction')
    # Use the exact stop digest only to locate the peer's protected-pair annotation.
    # Do not rerun the peer's filesystem or Git search and do not infer a filled exit.
    m=read(base/'recapture-manifest.json',ORDER_MANIFEST); stops=[]
    for page in m['pages']:
        for o in read(base/page['file'],page['sha256']):
            if hashlib.sha256(str(o.get('clientOrderId','')).encode()).hexdigest()==STOP_DIGEST:stops.append(o)
    req(len(stops)==1 and b['historicalReportStopExactMatches']==1 and b['reportedStopExecuted'] is False and b['reportedStopExpired'] is True,'protected stop receipt')
    stop=stops[0]; req(stop['status']=='EXPIRED' and Fraction(str(stop['executedQty']))==0,'unexecuted stop')
    fet=[g for g in groups if g[1]=='FETUSDT']; req(len(fet)==2,'FET structures')
    protected=[g for g in fet if g[3]['start']<=stop['time']<=g[3]['end'] and all(Fraction(str(rows[k]['quantity']))==Fraction(str(stop['origQty'])) for k in g[2])]
    req(len(protected)==1 and b['protectedRoundTripCandidateRows']==2,'protected group')
    protected=protected[0]; statement_fet=next(g for g in fet if g!=protected)
    mixed=next(g for g in groups if g[0]=='MIXED_REVERSAL'); req(mixed[1]=='ETHUSDT','mixed group')
    req(b['pastOperatorStatementCompatibleRoundTripRows']==2 and b['pastOperatorStatementCompatibleMixedRows']==2,'statement scope')
    for k,x in rows.items():
        x.update({'executionOriginEvidence':'UNRESOLVED','positionOwnerEvidence':'UNRESOLVED','peerEvidenceRefs':[],'formalOwner':None,'ownerEvidenceRef':None})
        if k==exit_key:
            x.update(executionOriginEvidence='ARCHIVED_OPERATOR_CLOSE_PEER_VERIFIED',peerEvidenceRefs=[{'pin':PIN03,'receiptSha256':a['receiptSha256']}])
        if k in protected[2]:
            x.update(positionOwnerEvidence='HISTORICAL_PROTECTION_CORROBORATED_OWNER_UNVERIFIED',peerEvidenceRefs=[{'pin':PIN04,'kind':'EXPIRED_STOP_NOT_EXIT'}])
        if k in statement_fet[2] or k in mixed[2]:
            x.update(executionOriginEvidence='PAST_STATEMENT_COMPATIBLE_NOT_ATTESTED',peerEvidenceRefs=[{'pin':PIN04,'kind':'STATEMENT_WINDOW_ONLY'}])
        if k in mixed[2]:x['allocationBoundary']='MIXED_CLOSE_AND_OPEN_MUST_REMAIN_SEPARATE'
    summary={'schema':'h48-gpt05-peer-origin-boundary/v1','residualFills':8,'runnerCandidateFillsUnchanged':185,'formalOwnerAttested':0,'executionOriginDirectPeerReceiptRows':1,'executionOriginNotDirectlyVerifiedRows':7,'protectedPositionCorroborationRows':2,'statementCompatibleOnlyRows':4,'noNewCorroborationRows':1,'mixedRowsRemainUnallocated':2,'ownerUnresolvedRows':8,'sourcePins':{'GPT03':PIN03,'GPT04':PIN04},'peerReceiptRawIndependentlyRetrieved':False,'formalDdAdmissible':False,'orderAuthority':False,'feeAllocationOwner':'GPT02'}
    req(sum(bool(x['peerEvidenceRefs']) for x in rows.values())==7,'nonoverlap coverage')
    return summary, {'schema':'gpt05-residual-origin-joined-private/v1','summary':summary,'rows':list(rows.values()),'formalOwnerCertified':False,'formalDdAdmissible':False,'orderAuthority':False}

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,required=True);ap.add_argument('--support',type=Path,required=True);ap.add_argument('--private-output',type=Path);args=ap.parse_args()
    repo=Path(__file__).resolve().parents[2]; root=args.root.resolve(); support=args.support.resolve();req(not root.is_relative_to(repo) and not support.is_relative_to(repo),'private sources in repo')
    summary, data=audit(root,support)
    if args.private_output:
        p=args.private_output.resolve();req(p.is_relative_to(support) and not p.is_relative_to(repo),'private output location')
        raw=(json.dumps(data,sort_keys=True,indent=2)+'\n').encode()
        with p.open('xb') as f:f.write(raw)
        summary['privateEvidenceSha256']=hashlib.sha256(raw).hexdigest()
    print(json.dumps(summary,sort_keys=True))
