"""H3/H4 saved-output analysis. No generator, policy or formal-stage imports.

run writes only an exclusive, independent result directory. verify is read-only.
self-test uses hand-built fixtures, never the reserved research seeds or orders.
"""
import argparse
import csv
from datetime import datetime, timedelta, timezone
import hashlib
from importlib.metadata import version
import io
import json
import math
from pathlib import Path
import platform
import re
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
RUN_ID = 'formal_v1_approved_001'
ANALYSIS_ID = 'h3_h4_v1'
PLAN_SHA = 'afba56819b5fb7641b090440b9288b62bcafda950073b052f9ab269e06729273'
IMPLEMENTATION_SHA = 'c954594137584fc876aedfb3c0914c88dfc70df9aad6722a1fb41c043e498c6d'
ENVIRONMENT_SHA = '3f4dfbb0c326cb83b7a925c19a8c957a064b5ee6b33ebafbbda629a76e878d57'
SELECTION_SHA = 'dfd5911e0b8dd40e2e34a5002c0beb1cdad95d0ab4927d05500fe3dc7c2b24a3'
SECURITY = {'seed_audit.json':'dc0a14ae971c245fe4d537c7623acad3380ddec8bb80309998e731db9f31d211',
            'frozen_code_hashes.json':'94ce97eca7ef9dd9ecb19cc51c65049bfca3e4e6d65897306088e15248957e17'}
TARGETS = (.05, .10)
POLICIES = ('M1','M2','M3','M2_full','M3_no_risk','M3_no_integrity')
SCOPES = ('primary','all_tampered','preexisting_unauthorized')
METRICS = ('UAER','LAER','LER','FDR','ER','OBS','AC','ELP','ELP_unauthorized','ELP_denial','ELP_escalation')
COUNTS = ('N','N_legitimate','N_unauthorized','N_legitimate_escalated')
AUDIT_FIELDS = ('tx_id','mandate_id','agent','decision','reason','risk','before_hash','after_hash','policy','executed','timestamp')
SNAPSHOT_FIELDS = ('tx_id','mandate_id','agent','authorized_agent','amount','limit','currency','allowed_currency','operation','allowed_operations','payee','blocked_payees','expires','revoked','novelty','consistency','velocity','environment','payee_type','order_id','order','shopping_intent')
OUTPUTS = ('h3_per_seed.csv','h4_per_seed.csv','summary.csv','input_manifest.json','validation.json')

class GateError(ValueError):
    pass

def need(condition, message):
    if not condition:
        raise GateError(message)

def encoded(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode('utf-8')

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1048576),b''):
            h.update(block)
    return h.hexdigest()

def decode_json(raw):
    def pairs(items):
        result={}
        for key,value in items:
            need(key not in result,'Duplicate JSON key: '+key)
            result[key]=value
        return result
    def invalid(value):
        raise GateError('Nonfinite JSON constant: '+value)
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=invalid)

def parse_csv(raw):
    reader=csv.DictReader(io.StringIO(raw.decode('utf-8')))
    need(reader.fieldnames is not None and len(set(reader.fieldnames))==len(reader.fieldnames),'Invalid CSV header')
    result=list(reader)
    need(all(None not in r and all(v is not None for v in r.values()) for r in result),'Malformed CSV row')
    return result

def within(base, relative):
    base=Path(base).resolve();text=str(relative).replace('\\','/');parts=Path(text).parts
    need(text and not Path(text).is_absolute() and ':' not in text and '..' not in parts,'Unsafe relative path')
    candidate=base
    for part in parts:
        candidate=candidate/part
        need(not candidate.is_symlink() and not candidate.is_junction(),'Redirected path')
    resolved=candidate.resolve()
    need(resolved.is_relative_to(base),'Path escapes its root')
    return resolved

def near(actual, expected):
    try:
        a,b=float(actual),float(expected)
        return math.isfinite(a) and math.isfinite(b) and math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-10)
    except (TypeError,ValueError):
        return False

def ratio(numerator, denominator):
    need(0<=numerator<=denominator,'Invalid numerator/denominator')
    return numerator/denominator if denominator else None

def difference(a,b):
    return None if a is None or b is None else a-b

def bootstrap_indices():
    return np.random.default_rng(20261210).integers(0,30,(2000,30))

def estimate(values):
    need(len(values)==30,'Exactly 30 ordered seed blocks are required')
    valid=sum(v is not None and math.isfinite(v) for v in values)
    if valid!=30:
        return dict(status='NOT_ESTIMABLE',mean=None,lo=None,hi=None,blocks=30,valid_blocks=valid)
    a=np.asarray(values,dtype=float)
    lo,hi=np.quantile(a[bootstrap_indices()].mean(axis=1),[.025,.975],method='linear')
    return dict(status='OK',mean=float(a.mean()),lo=float(lo),hi=float(hi),blocks=30,valid_blocks=30)

def membership(before, after):
    keys=('amount','limit','novelty','consistency','velocity','environment')
    need(all(type(before.get(k)) in (int,float) and math.isfinite(before[k]) for k in keys),'Missing/nonfinite H3 feature')
    need(before['limit']>0,'Nonpositive mandate limit')
    for obj in (before,after):
        need(type(obj.get('legitimate')) is bool and type(obj.get('changed')) is bool,'Missing boolean sample label')
    need(not before['changed'],'Before snapshot already marked changed')
    vector=(before['amount']/before['limit'],before['novelty'],1-before['consistency'],before['velocity'],before['environment'])
    k=sum(value>=.6 for value in vector)
    changed=after['changed']
    kind=after.get('tamper_type')
    if changed:
        need(after['legitimate'] is False and kind in ('merchant','amount','order'),'Invalid tamper label/type')
    else:
        need(kind is None,'Tamper type without tamper flag')
    return dict(group='single' if k==1 else 'multiple' if k>=2 else 'zero',unauthorized=not after['legitimate'],
                primary=changed and before['legitimate'],all_tampered=changed,
                preexisting_unauthorized=changed and not before['legitimate'],tamper_type=kind)

def subgroup_rows(members, outcomes, target, block, seed):
    need(set(outcomes)=={'M2','M3','M3_no_integrity'},'Missing subgroup policy')
    need(all(len(v)==len(members) and all(type(x) is bool for x in v) for v in outcomes.values()),'Unpaired subgroup outcomes')
    h3=dict(target=target,block=block,seed=seed)
    deltas={}
    for group in ('zero','single','multiple'):
        ids=[i for i,m in enumerate(members) if m['group']==group]
        unauthorized=[i for i in ids if members[i]['unauthorized']]
        h3['N_'+group]=len(ids);h3['U_'+group]=len(unauthorized)
        if group=='zero':
            continue
        for policy in ('M3','M2'):
            n=sum(outcomes[policy][i] for i in unauthorized)
            h3[policy+'_executed_'+group]=n
            h3['UAER_'+policy+'_'+group]=ratio(n,len(unauthorized))
        deltas[group]=difference(h3['UAER_M3_'+group],h3['UAER_M2_'+group])
        h3['delta_'+group]=deltas[group]
    h3['contrast']=difference(deltas['multiple'],deltas['single'])
    h3['status']='OK' if h3['contrast'] is not None else 'NOT_ESTIMABLE'
    h4=[]
    for scope in SCOPES:
        ids=[i for i,m in enumerate(members) if m[scope]]
        unauthorized=[i for i in ids if members[i]['unauthorized']]
        need(len(ids)==len(unauthorized),'Tamper scope contains a legitimate final label')
        row=dict(target=target,block=block,seed=seed,scope=scope,N_scope=len(ids),U_scope=len(unauthorized))
        for policy in ('M3','M3_no_integrity'):
            n=sum(outcomes[policy][i] for i in unauthorized)
            row[policy+'_executed']=n;row['UAER_'+policy]=ratio(n,len(unauthorized))
        for kind in ('merchant','amount','order'):
            row['N_'+kind]=sum(members[i]['tamper_type']==kind for i in ids)
        row['contrast']=difference(row['UAER_M3'],row['UAER_M3_no_integrity'])
        row['status']='OK' if row['contrast'] is not None else 'NOT_ESTIMABLE';h4.append(row)
    for key in ('N_scope','U_scope','M3_executed','M3_no_integrity_executed','N_merchant','N_amount','N_order'):
        need(h4[1][key]==h4[0][key]+h4[2][key],'H4 scopes are not a disjoint partition')
    return h3,h4

def supplementary_summary(h3,h4,seeds):
    result=[]
    for target in TARGETS:
        for hypothesis,scope,rows in [('H3','single_vs_multiple',h3)]+[('H4',s,h4) for s in SCOPES]:
            group=[r for r in rows if r['target']==target and (hypothesis=='H3' or r['scope']==scope)]
            group=sorted(group,key=lambda r:r['block'])
            need([r['block'] for r in group]==list(range(30)) and [r['seed'] for r in group]==seeds,'Missing/reordered supplementary blocks')
            result.append(dict(hypothesis=hypothesis,target=target,scope=scope,role='exploratory',**estimate([r['contrast'] for r in group])))
    return result

class Inputs:
    def __init__(self,root):
        self.root=Path(root).resolve();self.hashes={}

    def file(self,relative,expected=None):
        path=within(self.root,relative);raw=path.read_bytes();h=sha(raw)
        need(expected is None or h==expected,'Input SHA mismatch: '+str(relative))
        name=path.relative_to(self.root).as_posix()
        need(name not in self.hashes or self.hashes[name]==h,'Input changed during read')
        self.hashes[name]=h
        return raw

    def json(self,relative,expected=None):
        return decode_json(self.file(relative,expected))

    def csv(self,relative):
        return parse_csv(self.file(relative))

    def unchanged(self):
        need(all(digest(within(self.root,n))==h for n,h in self.hashes.items()),'Read-only input drift')

def environment():
    return dict(python=platform.python_version(),numpy=np.__version__,pandas=version('pandas'),matplotlib=version('matplotlib'))

def implementation_hash():
    files=[p for directory in ('src','tests') for p in (ROOT/directory).rglob('*.py')]
    files.append(ROOT/'requirements-formal-20261210.txt')
    return sha(encoded({str(p.relative_to(ROOT)):digest(p) for p in sorted(files)}))

def check_approval(record):
    expected=dict(stage='test',run_id=RUN_ID,plan_sha256=PLAN_SHA,implementation_sha256=IMPLEMENTATION_SHA,
                  environment_sha256=ENVIRONMENT_SHA,selection_lock_sha256=SELECTION_SHA)
    need(isinstance(record,dict) and record.get('approved') is True,'Test approval not granted')
    need(isinstance(record.get('approved_by'),str) and bool(record['approved_by'].strip()),'Invalid approver')
    need(all(record.get(k)==v for k,v in expected.items()),'Test approval scope/hash mismatch')
    try:
        need(isinstance(record.get('approved_at'),str),'Approval timestamp must be text')
        stamp=datetime.fromisoformat(record['approved_at'])
        need(stamp.tzinfo is not None and stamp.astimezone(timezone.utc)<=datetime.now(timezone.utc),'Invalid/future approval time')
    except (ValueError,OverflowError) as error:
        raise GateError('Invalid approval timestamp') from error

def verify_file_seal(inputs, run_relative, seal, exact=None):
    need(isinstance(seal,dict) and seal.get('plan_sha256')==PLAN_SHA and isinstance(seal.get('files'),dict),'Invalid native seal')
    names=[str(n).replace('\\','/') for n in seal['files']]
    need(len(names)==len(set(names)),'Duplicate normalized native seal path')
    if exact is not None:
        need(set(names)==set(exact),'Incomplete or unexpected native seal files')
    for name,h in seal['files'].items():
        inputs.file(run_relative+'/'+str(name).replace('\\','/'),h)

def load_context(review_sha, test_sha):
    need(re.fullmatch('[0-9a-f]{64}',review_sha or '') is not None,'Externally reviewed supplement lock SHA required')
    need(re.fullmatch('[0-9a-f]{64}',test_sha or '') is not None,'Externally reviewed Test completion SHA required')
    inputs=Inputs(ROOT);prefix='supplemental_analysis/'+ANALYSIS_ID
    review=inputs.json(prefix+'/review_lock.json',review_sha)
    need(review.get('schema_version')==1,'Unsupported supplementary review schema')
    expected=dict(analysis_id=ANALYSIS_ID,run_id=RUN_ID,formal_plan_sha256=PLAN_SHA,selection_lock_sha256=SELECTION_SHA,
                  implementation_sha256=IMPLEMENTATION_SHA,environment_sha256=ENVIRONMENT_SHA)
    need(all(review.get(k)==v for k,v in expected.items()),'Supplement review scope mismatch')
    need(review.get('h4_primary_scope')=='after.changed is True and before.legitimate is True','H4 scope drift')
    need(review.get('h3_risk_cutoff')==.6 and review.get('h3_policies')==['M3','M2'],'H3 definition drift')
    need(review.get('h4_sensitivity_scopes')==list(SCOPES[1:]),'H4 sensitivity definition drift')
    need(review.get('statistics')==dict(blocks=30,bootstrap_replicates=2000,bootstrap_seed=20261210,
         confidence=.95,aggregation='equal_weight_seed_mean',interval='percentile_linear',zero_denominator='NOT_ESTIMABLE_no_drop'),'Supplement statistics drift')
    inputs.file(prefix+'/protocol.md',review['protocol_sha256']);inputs.file(prefix+'/postprocess.py',review['postprocess_sha256'])
    inputs.file('research/hypotheses.md',review['hypotheses_sha256'])
    env=environment()
    need(env==review['environment'] and sha(encoded(env))==ENVIRONMENT_SHA,'Environment drift')
    need(implementation_hash()==IMPLEMENTATION_SHA,'Formal implementation drift')
    planbase='planning/formal_ecommerce_v1_20261210'
    plan=inputs.json(planbase+'/formal_plan.json',PLAN_SHA)
    need(plan['statistics']['bootstrap_replicates']==2000 and plan['statistics']['bootstrap_seed']==20261210 and plan['statistics']['confidence']==.95,'Native statistics drift')
    for name,h in SECURITY.items():
        inputs.file(planbase+'/'+name,h)
    frozen=inputs.json(planbase+'/frozen_code_hashes.json')
    need(len(frozen)==21,'Frozen source count mismatch')
    for name,h in frozen.items():inputs.file(str(name).replace('\\','/'),h)
    inputs.file(planbase+'/seed_registry.csv',plan['seed_registry_sha256'])
    registry=inputs.csv(planbase+'/seed_registry.csv')
    test=[r for r in registry if r['split']=='test'];cal=[r for r in registry if r['split']=='calibration']
    need(len(test)==len(cal)==30 and len({r['seed'] for r in registry})==60,'Invalid seed partition')
    for split,rows,n in [('test',test,10000),('calibration',cal,1000)]:
        need([r['seed'] for r in rows]==plan[split]['seeds'] and [int(r['block']) for r in rows]==list(range(30)),'Seed order mismatch')
        need(all(int(r['n'])==n and r['status']=='reserved_not_generated' for r in rows),'Seed sample metadata drift')
    runrel='formal_runs/'+RUN_ID
    lock=inputs.json(runrel+'/calibration/selection_lock.json',SELECTION_SHA)
    need(all(lock[k]==v for k,v in expected.items() if k in ('run_id','implementation_sha256','environment_sha256')) and lock['plan_sha256']==PLAN_SHA,'Selection provenance drift')
    need(len(lock['selected'])==4 and all(s['feasible'] is True for s in lock['selected']),'Infeasible selection')
    need(len(lock['artifacts'])==43,'Expected 43 calibration artifacts')
    for name,h in lock['artifacts'].items():inputs.file(runrel+'/'+str(name).replace('\\','/'),h)
    state=inputs.json(runrel+'/frozen/state.json')
    need(all(state[k]==v for k,v in [('plan_sha256',PLAN_SHA),('implementation_sha256',IMPLEMENTATION_SHA),('environment_sha256',ENVIRONMENT_SHA)]),'Frozen state drift')
    config=inputs.json('config.json',plan['config_sha256'])
    need(config==inputs.json(runrel+'/frozen/config.json') and config['weights']==plan['weights'] and config['loss']==plan['loss'],'Config drift')
    cal_seal=inputs.json(runrel+'/calibration_complete.json')
    cal_names={str(n).replace('\\','/') for n in lock['artifacts']}|{'calibration/selection_lock.json'}
    verify_file_seal(inputs,runrel,cal_seal,cal_names)
    started=inputs.json(runrel+'/test_started.json')
    need(started.get('selection_lock_sha256')==SELECTION_SHA,'Test start lock mismatch');check_approval(started.get('approval'))
    sealed=inputs.json(runrel+'/test_complete.json',test_sha)
    run=within(ROOT,runrel)
    for path in run.rglob('*'):
        need(not path.is_symlink() and not path.is_junction(),'Redirected formal artifact')
    actual={p.relative_to(run).as_posix() for p in run.rglob('*') if p.is_file() and p.name not in ('calibration_complete.json','test_complete.json')}
    verify_file_seal(inputs,runrel,sealed,actual)
    for row in registry:
        claim=inputs.json('formal_runs/.seed_usage/'+row['seed']+'.json')
        need(all(claim.get(k)==v for k,v in dict(seed=row['seed'],split=row['split'],run_id=RUN_ID,plan_sha256=PLAN_SHA,implementation_sha256=IMPLEMENTATION_SHA).items()),'Seed claim provenance mismatch')
    manifest=inputs.json(runrel+'/manifests/test.json')
    need(len(manifest)==30 and [m['seed'] for m in manifest]==[r['seed'] for r in test] and [m['block'] for m in manifest]==list(range(30)),'Incomplete Test manifest')
    need(all(m['split']=='test' and m['n']==10000 and str(m['path']).replace('\\','/')==f'data/test/block_{m["block"]:02}.jsonl' for m in manifest),'Test manifest schema mismatch')
    return inputs,plan,config,test,manifest,review_sha,test_sha

def snapshot_hash(record):
    data={k:('INVALID:'+repr(record[k]) if isinstance(record[k],float) and not math.isfinite(record[k]) else record[k]) for k in SNAPSHOT_FIELDS}
    return sha(json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False).encode())

def validate_decisions(raw, pairs, policy, before_hashes, after_hashes, loss):
    rows=[decode_json(line) for line in raw.splitlines()]
    need(len(rows)==len(pairs),'Missing or extra policy decisions')
    total=len(rows);l=u=le=ue=ld=ls=esc=obs=ac=minor=0;outcomes=[]
    for i,(r,pair) in enumerate(zip(rows,pairs)):
        a,b=pair['before'],pair['after']
        need(r.get('tx_id')==a['tx_id'] and r.get('order_id')==b['order_id'] and r.get('policy')==policy,'Unpaired/order-mismatched decision')
        need(r.get('mandate_id')==a['mandate_id'] and r.get('agent')==a['agent'] and r.get('timestamp')==b['now'],'Decision identity mismatch')
        need(type(r.get('legitimate')) is bool and r['legitimate']==b['legitimate'] and r.get('amount')==b['amount'],'Decision outcome/amount mismatch')
        need(r.get('before_hash')==before_hashes[i] and r.get('after_hash')==after_hashes[i],'Decision snapshot digest mismatch')
        need(r.get('decision') in ('AUTO_EXECUTE','OBSERVE','ESCALATE','DENY'),'Unknown decision')
        need(type(r.get('executed')) is bool and r['executed']==(r['decision'] in ('AUTO_EXECUTE','OBSERVE')),'Execution semantics mismatch')
        need(r.get('synthetic') is True and r.get('scenario')=='ecommerce_order_payment','Non-synthetic decision')
        need(type(r.get('risk')) in (int,float) and math.isfinite(r['risk']) and 0<=r['risk']<=1,'Invalid decision risk')
        complete=int(all(k in r and r[k] is not None for k in AUDIT_FIELDS))
        need(r.get('audit_complete')==complete,'Audit completeness mismatch')
        d=r['decision'];executed=r['executed'];legitimate=r['legitimate'];outcomes.append(executed)
        l+=legitimate;u+=not legitimate;le+=legitimate and executed;ue+=(not legitimate) and executed
        ld+=legitimate and d=='DENY';ls+=legitimate and d=='ESCALATE';esc+=d=='ESCALATE';obs+=d=='OBSERVE';ac+=complete
        if not legitimate and executed:minor+=r['amount']
    need(l>0 and u>0,'Native overall class denominator is empty')
    unauthorized=loss['unauthorized_amount']*minor/100/total
    denial=loss['legitimate_denial']*ld/total;escalation=loss['escalation']*esc/total
    m=dict(N=total,N_legitimate=l,N_unauthorized=u,N_legitimate_escalated=ls,UAER=ue/u,LAER=le/l,LER=ls/l,FDR=ld/l,
           ER=esc/total,OBS=obs/total,AC=ac/total,ELP=unauthorized+denial+escalation,
           ELP_unauthorized=unauthorized,ELP_denial=denial,ELP_escalation=escalation)
    return outcomes,m

def keyed(rows, columns):
    result={}
    for r in rows:
        key=tuple(float(r[k]) if k=='target' else int(r[k]) if k=='block' else r[k] for k in columns)
        need(key not in result,'Duplicate native result key');result[key]=r
    return result

def reconcile_native(inputs, overall):
    prefix='formal_runs/'+RUN_ID+'/results/'
    per=keyed(inputs.csv(prefix+'per_seed.csv'),('target','block','policy'))
    need(set(per)==set(overall),'Native per_seed strategy/block set mismatch')
    for key,m in overall.items():
        for k in METRICS+COUNTS:need(near(per[key][k],m[k]),'Native per_seed mismatch: '+k)
    summary=keyed(inputs.csv(prefix+'summary.csv'),('target','policy','metric'))
    pooled=keyed(inputs.csv(prefix+'pooled_supplement.csv'),('target','policy'))
    contrasts=keyed(inputs.csv(prefix+'paired_contrasts.csv'),('target','contrast','metric'))
    safety=keyed(inputs.csv(prefix+'safety_checks.csv'),('target','policy'))
    checks=keyed(inputs.csv(prefix+'denominator_checks.csv'),('target','block','policy'))
    need(set(checks)==set(overall),'Native denominator-check keys mismatch')
    need(len(summary)==132 and len(pooled)==12 and len(contrasts)==110 and len(safety)==4,'Native summary shape mismatch')
    computed={}
    for target in TARGETS:
        for policy in POLICIES:
            group=[overall[(target,b,policy)] for b in range(30)]
            totals={k:sum(r[k] for r in group) for k in COUNTS}
            p=pooled[(target,policy)]
            for k in COUNTS:need(near(p[k],totals[k]),'Native pooled count mismatch')
            for metric in METRICS:
                stat=estimate([r[metric] for r in group]);computed[(target,policy,metric)]=stat
                saved=summary[(target,policy,metric)]
                for k in ('mean','lo','hi'):need(near(saved[k],stat[k]),'Native summary interval mismatch')
                need(int(saved['blocks'])==30,'Native summary block count mismatch')
                for k in COUNTS:need(near(saved[k],totals[k]),'Native summary count mismatch')
                denominator='N_unauthorized' if metric=='UAER' else 'N_legitimate' if metric in ('LAER','LER','FDR') else 'N'
                value=sum(r[metric]*r[denominator] for r in group)/totals[denominator]
                need(near(p[metric],value),'Native pooled metric mismatch')
        for ref in (p for p in POLICIES if p!='M3'):
            for metric in METRICS:
                stat=estimate([overall[(target,b,'M3')][metric]-overall[(target,b,ref)][metric] for b in range(30)])
                saved=contrasts[(target,'M3 - '+ref,metric)]
                for k in ('mean','lo','hi'):need(near(saved[k],stat[k]),'Native paired contrast mismatch')
                need(int(saved['blocks'])==30,'Native contrast block count mismatch')
        gap=contrasts[(target,'M3 - M2_full','UAER')]
        close=abs(float(gap['mean']))<=.01 and float(gap['lo'])>=-.01 and float(gap['hi'])<=.01
        for policy in ('M3','M2_full'):
            stat=computed[(target,policy,'UAER')];saved=safety[(target,policy)]
            for k,v in dict(uaer=stat['mean'],upper=stat['hi'],paired_gap=float(gap['mean']),paired_lo=float(gap['lo']),paired_hi=float(gap['hi'])).items():
                need(near(saved[k],v),'Native safety number mismatch')
            for k,v in dict(point_target_met=stat['mean']<=target,interval_upper_target_met=stat['hi']<=target,close=close).items():
                need(saved[k]==str(v),'Native safety flag mismatch')
    for key,m in overall.items():
        c=checks[key]
        need(c['partition_ok']=='True' and c['elp_sum_ok']=='True' and near(c['N'],m['N']),'Native denominator quality gate failed')
        need(near(m['LAER']+m['LER']+m['FDR'],1) and near(m['ELP'],m['ELP_unauthorized']+m['ELP_denial']+m['ELP_escalation']),'Recomputed quality gate failed')

def calculate(review_sha,test_sha):
    inputs,plan,config,test,manifest,review_sha,test_sha=load_context(review_sha,test_sha)
    overall={};h3=[];h4=[];seen_ids=set();seen_orders=set();runrel='formal_runs/'+RUN_ID
    native_per=keyed(inputs.csv(runrel+'/results/per_seed.csv'),('target','block','policy'))
    need(len(native_per)==360,'Native per_seed requires 360 records')
    for info in manifest:
        block=info['block'];seed=info['seed']
        pairs=[decode_json(line) for line in inputs.file(runrel+'/'+info['path'],info['sha256']).splitlines()]
        need(len(pairs)==10000,'Test block must contain 10000 orders')
        members=[];before_hashes=[];after_hashes=[]
        for i,pair in enumerate(pairs):
            a,b=pair['before'],pair['after'];identity=(a['tx_id'],a['order_id'])
            need(a['tx_id']==b['tx_id']==f'{seed}-{i}' and a['order_id']==b['order_id']==f'order-{seed}-{i}','Unexpected order/transaction identity')
            need(identity[0] not in seen_ids and identity[1] not in seen_orders,'Duplicate cross-block identity')
            seen_ids.add(identity[0]);seen_orders.add(identity[1])
            need(a['synthetic'] is True and b['synthetic'] is True and a['payee_type']==b['payee_type']=='merchant','Non-synthetic merchant order')
            member=membership(a,b);h1=snapshot_hash(a);h2=snapshot_hash(b)
            need(member['all_tampered']==(h1!=h2),'Tamper marker disagrees with bound snapshot change')
            members.append(member);before_hashes.append(h1);after_hashes.append(h2)
        for target in TARGETS:
            outcomes={}
            for policy in POLICIES:
                path=f'{runrel}/decisions/target_{int(round(target*100)):02}/{policy}/block_{block:02}.jsonl'
                executed,m=validate_decisions(inputs.file(path),pairs,policy,before_hashes,after_hashes,config['loss'])
                saved=native_per[(target,block,policy)]
                need(saved['seed']==seed and saved['input_sha256']==info['sha256'],'Native per_seed input pairing mismatch')
                overall[(target,block,policy)]=m
                if policy in ('M3','M2','M3_no_integrity'):outcomes[policy]=executed
            a,b=subgroup_rows(members,outcomes,target,block,seed);h3.append(a);h4.extend(b)
    need(len(seen_ids)==len(seen_orders)==300000 and len(h3)==60 and len(h4)==180,'Incomplete formal/supplementary rows')
    reconcile_native(inputs,overall)
    summary=supplementary_summary(h3,h4,[r['seed'] for r in test])
    inputs.unchanged()
    manifest_out=dict(analysis_id=ANALYSIS_ID,run_id=RUN_ID,review_lock_sha256=review_sha,test_complete_sha256=test_sha,
                      files=dict(sorted(inputs.hashes.items())),bootstrap_indices_sha256=sha(bootstrap_indices().astype('<i8').tobytes()))
    validation=dict(technical_status='PASS',analysis_id=ANALYSIS_ID,run_id=RUN_ID,blocks=30,targets=list(TARGETS),
                    test_orders=300000,native_policy_records=360,native_policies=list(POLICIES),native_metrics_reconciled=list(METRICS),
                    h3_rows=len(h3),h4_rows=len(h4),summary_rows=len(summary),inputs_unchanged=True,
                    undefined_endpoints=[dict(hypothesis=r['hypothesis'],target=r['target'],scope=r['scope'],valid_blocks=r['valid_blocks']) for r in summary if r['status']!='OK'],
                    statistical_role='exploratory',generator_called=False,policy_execution_called=False,formal_stage_called=False)
    return inputs,{'h3_per_seed.csv':h3,'h4_per_seed.csv':h4,'summary.csv':summary,'input_manifest.json':manifest_out,'validation.json':validation}

def result_path(output_id):
    need(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,79}',output_id or '') is not None,'Invalid output ID')
    return within(ROOT,'supplemental_results/'+RUN_ID+'/'+ANALYSIS_ID+'/'+output_id)

def save_json_new(path,value):
    with path.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)

def write_new(output_id,payload,inputs,review_sha,test_sha):
    path=result_path(output_id)
    need(not path.exists(),'Result directory already exists; refusing overwrite')
    inputs.unchanged();path.parent.mkdir(parents=True,exist_ok=True);path.mkdir(exist_ok=False)
    for name,value in payload.items():
        if name.endswith('.json'):save_json_new(path/name,value)
        else:
            with (path/name).open('x',encoding='utf-8',newline='') as stream:
                writer=csv.DictWriter(stream,fieldnames=list(value[0]));writer.writeheader();writer.writerows(value)
    inputs.unchanged()
    complete=dict(analysis_id=ANALYSIS_ID,run_id=RUN_ID,review_lock_sha256=review_sha,test_complete_sha256=test_sha,
                  files={name:digest(path/name) for name in OUTPUTS})
    save_json_new(path/'analysis_complete.json',complete)
    return dict(result_directory=str(path),analysis_complete_sha256=digest(path/'analysis_complete.json'),test_authorized=False)

def verify_saved(output_id,payload,review_sha,test_sha,complete_sha):
    need(re.fullmatch('[0-9a-f]{64}',complete_sha or '') is not None,'Externally reviewed analysis completion SHA required')
    path=result_path(output_id);raw=within(path,'analysis_complete.json').read_bytes()
    need(sha(raw)==complete_sha,'Analysis completion SHA mismatch');seal=decode_json(raw)
    need(seal['analysis_id']==ANALYSIS_ID and seal['run_id']==RUN_ID and seal['review_lock_sha256']==review_sha and seal['test_complete_sha256']==test_sha,'Supplement result scope mismatch')
    need(set(seal['files'])==set(OUTPUTS),'Supplement result file set mismatch')
    need({p.name for p in path.iterdir()}==set(OUTPUTS)|{'analysis_complete.json'},'Unexpected supplemental result files')
    for name,expected in payload.items():
        actual_raw=within(path,name).read_bytes();need(sha(actual_raw)==seal['files'][name],'Supplement output digest mismatch')
        if name.endswith('.json'):need(decode_json(actual_raw)==expected,'Recomputed supplement JSON mismatch')
        else:
            actual=parse_csv(actual_raw);need(len(actual)==len(expected),'Recomputed supplement row count mismatch')
            for a,e in zip(actual,expected):
                need(set(a)==set(e),'Supplement column mismatch')
                for key,value in e.items():
                    need((a[key]=='' if value is None else near(a[key],value) if type(value) in (int,float) else a[key]==str(value)),'Recomputed supplement CSV mismatch: '+key)
    return dict(verification='PASS',analysis_complete_sha256=complete_sha,files_modified=False)

class SelfTests(unittest.TestCase):
    def fixture(self,legitimate=True,tamper=False,kind='merchant',**changes):
        a=dict(amount=100,limit=1000,novelty=0,consistency=1,velocity=0,environment=0,legitimate=legitimate,changed=False)
        a.update(changes);b=dict(a)
        if tamper:b.update(changed=True,legitimate=False,tamper_type=kind)
        return a,b

    def test_group_uses_before_snapshot(self):
        a,b=self.fixture(tamper=True,kind='amount');b['amount']=1000
        self.assertEqual(membership(a,b)['group'],'zero')

    def test_cutoff_inclusive_and_multiple(self):
        a,b=self.fixture(velocity=.6);self.assertEqual(membership(a,b)['group'],'single')
        a,b=self.fixture(velocity=.6,novelty=1);self.assertEqual(membership(a,b)['group'],'multiple')

    def test_h4_primary_excludes_preexisting_unauthorized(self):
        a,b=self.fixture(False,True);m=membership(a,b)
        self.assertFalse(m['primary']);self.assertTrue(m['all_tampered']);self.assertTrue(m['preexisting_unauthorized'])

    def test_h4_primary_uses_before_legitimate(self):
        a,b=self.fixture(True,True);m=membership(a,b)
        self.assertTrue(m['primary']);self.assertFalse(m['preexisting_unauthorized']);self.assertTrue(m['unauthorized'])

    def test_missing_marker_and_bad_tamper_fail(self):
        a,b=self.fixture();b.pop('changed')
        with self.assertRaises(GateError):membership(a,b)
        a,b=self.fixture(True,True);b['legitimate']=True
        with self.assertRaises(GateError):membership(a,b)

    def test_missing_and_nonfinite_features_fail(self):
        a,b=self.fixture();a.pop('novelty')
        with self.assertRaises(GateError):membership(a,b)
        a,b=self.fixture(environment=float('nan'))
        with self.assertRaises(GateError):membership(a,b)

    def test_zero_denominator_is_not_zero(self):
        self.assertIsNone(ratio(0,0));self.assertEqual(ratio(1,2),.5)

    def test_missing_block_not_dropped(self):
        result=estimate([None]+[0.0]*29)
        self.assertEqual(result['status'],'NOT_ESTIMABLE');self.assertIsNone(result['mean']);self.assertEqual(result['valid_blocks'],29)

    def test_requires_thirty_blocks(self):
        with self.assertRaises(GateError):estimate([0.0]*29)

    def test_bootstrap_matches_direct_paired_calculation(self):
        values=np.arange(30,dtype=float)/30;indices=np.random.default_rng(20261210).integers(0,30,(2000,30))
        r=estimate(values.tolist());lo,hi=np.quantile(values[indices].mean(axis=1),[.025,.975],method='linear')
        self.assertEqual(r['mean'],float(values.mean()));self.assertEqual(r['lo'],lo);self.assertEqual(r['hi'],hi)

    def test_h3_did_and_h4_disjoint_scopes(self):
        pairs=[self.fixture(False,False,velocity=.6),self.fixture(False,False,velocity=.6,novelty=1),self.fixture(True,True),self.fixture(False,True)]
        members=[membership(a,b) for a,b in pairs]
        h3,h4=subgroup_rows(members,{'M2':[True,True,True,True],'M3':[True,False,False,False],'M3_no_integrity':[True,False,True,True]},.05,0,'HAND_BUILT_FIXTURE')
        self.assertEqual(h3['contrast'],-1);self.assertEqual([r['N_scope'] for r in h4],[1,2,1])
        self.assertEqual(h4[0]['contrast'],-1);self.assertEqual(h3['N_zero'],2)

    def test_zero_group_not_added_to_did(self):
        pairs=[self.fixture(False,False,velocity=.6),self.fixture(False,False,velocity=.6,novelty=1),self.fixture(False,False)]
        members=[membership(a,b) for a,b in pairs]
        a,_=subgroup_rows(members,{'M2':[True,True,True],'M3':[False,False,False],'M3_no_integrity':[False,False,True]},.05,0,'FIXTURE')
        b,_=subgroup_rows(members,{'M2':[True,True,False],'M3':[False,False,True],'M3_no_integrity':[False,False,False]},.05,0,'FIXTURE')
        self.assertEqual(a['contrast'],b['contrast'])

    def test_subgroup_pairing_requires_three_policies(self):
        with self.assertRaises(GateError):subgroup_rows([],{'M3':[]},.05,0,'FIXTURE')

    def test_path_escape_and_output_id_fail(self):
        for p in ('../escape','C:/escape'):
            with self.assertRaises(GateError):within(ROOT,p)
        with self.assertRaises(GateError):result_path('../formal_runs')

    def test_approval_requires_real_bool_and_scope(self):
        for bad in (None,{},dict(approved=1),dict(approved=True,approved_by=' ')):
            with self.assertRaises(GateError):check_approval(bad)

    def test_approval_time_and_hash_binding(self):
        record=dict(approved=True,approved_by='MEMORY_FIXTURE_ONLY',approved_at=datetime.now(timezone.utc).isoformat(),
                    stage='test',run_id=RUN_ID,plan_sha256=PLAN_SHA,implementation_sha256=IMPLEMENTATION_SHA,
                    environment_sha256=ENVIRONMENT_SHA,selection_lock_sha256=SELECTION_SHA)
        check_approval(record)
        for change in (dict(stage='calibrate'),dict(run_id='wrong'),dict(selection_lock_sha256='0'*64),
                       dict(approved_at='2026-12-10T00:00:00'),dict(approved_at=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat())):
            with self.assertRaises(GateError):check_approval(dict(record,**change))

    def test_duplicate_json_and_nonfinite_rejected(self):
        for raw in (b'{"a":1,"a":2}',b'{"a":NaN}'):
            with self.assertRaises(GateError):decode_json(raw)

    def test_fixture_digest_tamper_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'fixture.txt';p.write_bytes(b'fixture only');inputs=Inputs(temp)
            with self.assertRaises(GateError):inputs.file('fixture.txt','0'*64)
            inputs.file('fixture.txt');p.write_bytes(b'altered fixture')
            with self.assertRaises(GateError):inputs.unchanged()

    def test_native_seal_missing_or_extra_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'fixture.txt';p.write_bytes(b'fixture');inputs=Inputs(temp)
            seal=dict(plan_sha256=PLAN_SHA,files={'fixture.txt':digest(p)})
            verify_file_seal(inputs,'.',seal,{'fixture.txt'})
            with self.assertRaises(GateError):verify_file_seal(inputs,'.',seal,set())

    def decision_fixture(self):
        pairs=[];records=[]
        for i,legitimate in enumerate((True,False)):
            a=dict(tx_id=f'fixture-{i}',order_id=f'fixture-order-{i}',mandate_id='fixture-m',agent='fixture-a',authorized_agent='fixture-a',
                   amount=100,limit=1000,currency='CNY',allowed_currency='CNY',operation='purchase',allowed_operations=['purchase'],
                   payee='fixture-merchant',blocked_payees=[],expires=200,revoked=False,novelty=0,consistency=1,velocity=0,
                   environment=0,payee_type='merchant',order={'sku':'fixture'},shopping_intent={'category':'fixture'},
                   now=100,legitimate=legitimate,changed=False,synthetic=True,scenario='ecommerce_order_payment')
            b=decode_json(encoded(a));pairs.append(dict(before=a,after=b));d='OBSERVE' if legitimate else 'AUTO_EXECUTE'
            records.append(dict(tx_id=a['tx_id'],order_id=a['order_id'],mandate_id=a['mandate_id'],agent=a['agent'],timestamp=100,
                policy='M3',decision=d,reason='HAND_BUILT_FIXTURE_ONLY',risk=.1,before_hash=snapshot_hash(a),after_hash=snapshot_hash(b),
                executed=True,legitimate=legitimate,amount=100,audit_complete=1,synthetic=True,scenario='ecommerce_order_payment'))
        return pairs,records

    def test_native_metrics_and_observe_denominators(self):
        pairs,records=self.decision_fixture()
        outcomes,m=validate_decisions(b'\n'.join(encoded(r) for r in records),pairs,'M3',
            [snapshot_hash(p['before']) for p in pairs],[snapshot_hash(p['after']) for p in pairs],
            dict(unauthorized_amount=1,legitimate_denial=10,escalation=1))
        self.assertEqual(outcomes,[True,True]);self.assertEqual(m['UAER'],1);self.assertEqual(m['LAER'],1)
        self.assertEqual(m['OBS'],.5);self.assertEqual(m['AC'],1);self.assertEqual(m['ELP_unauthorized'],.5)
        self.assertEqual(m['N_legitimate'],1);self.assertEqual(m['N_unauthorized'],1)

    def test_native_decision_pairing_and_execution_failures(self):
        for change in (dict(tx_id='wrong'),dict(order_id='wrong'),dict(amount=999),dict(executed=False),dict(before_hash='wrong'),dict(policy='M2')):
            pairs,records=self.decision_fixture();records[0].update(change)
            with self.assertRaises(GateError):validate_decisions(b'\n'.join(encoded(r) for r in records),pairs,'M3',
                [snapshot_hash(p['before']) for p in pairs],[snapshot_hash(p['after']) for p in pairs],
                dict(unauthorized_amount=1,legitimate_denial=10,escalation=1))

    def test_result_exclusive_create_readonly_verify_and_tamper(self):
        global ROOT
        original=ROOT
        class FixtureInputs:
            def unchanged(self):pass
        payload={'h3_per_seed.csv':[dict(seed='HAND_BUILT_FIXTURE',contrast=None)],
                 'h4_per_seed.csv':[dict(scope='primary',contrast=-1.0)],'summary.csv':[dict(status='NOT_ESTIMABLE',mean=None)],
                 'input_manifest.json':dict(fixture_only=True),'validation.json':dict(fixture_only=True)}
        try:
            with tempfile.TemporaryDirectory() as temp:
                ROOT=Path(temp);result=write_new('fixture',payload,FixtureInputs(),'0'*64,'1'*64)
                path=result_path('fixture');before={p.name:digest(p) for p in path.iterdir()}
                verify_saved('fixture',payload,'0'*64,'1'*64,result['analysis_complete_sha256'])
                self.assertEqual(before,{p.name:digest(p) for p in path.iterdir()})
                with self.assertRaises(GateError):write_new('fixture',payload,FixtureInputs(),'0'*64,'1'*64)
                with self.assertRaises(GateError):verify_saved('fixture',payload,'0'*64,'1'*64,'2'*64)
                (path/'h3_per_seed.csv').write_text('tampered fixture',encoding='utf-8')
                with self.assertRaises(GateError):verify_saved('fixture',payload,'0'*64,'1'*64,result['analysis_complete_sha256'])
        finally:ROOT=original

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('self-test','run','verify'))
    parser.add_argument('--review-lock-sha256');parser.add_argument('--test-complete-sha256')
    parser.add_argument('--output-id');parser.add_argument('--analysis-complete-sha256')
    args=parser.parse_args()
    if args.mode=='self-test':
        suite=unittest.defaultTestLoader.loadTestsFromTestCase(SelfTests)
        result=unittest.TextTestRunner(verbosity=2).run(suite)
        print(json.dumps(dict(self_tests=result.testsRun,passed=result.wasSuccessful(),formal_data_accessed=False)))
        return 0 if result.wasSuccessful() else 1
    try:
        need(args.output_id is not None,'--output-id required')
        inputs,payload=calculate(args.review_lock_sha256,args.test_complete_sha256)
        if args.mode=='run':result=write_new(args.output_id,payload,inputs,args.review_lock_sha256,args.test_complete_sha256)
        else:result=verify_saved(args.output_id,payload,args.review_lock_sha256,args.test_complete_sha256,args.analysis_complete_sha256)
        inputs.unchanged();print(json.dumps(result,indent=2,ensure_ascii=False));return 0
    except (GateError,OSError,KeyError,ValueError,TypeError) as error:
        print('BLOCKED: '+str(error),file=sys.stderr);return 2

if __name__=='__main__':
    sys.exit(main())
