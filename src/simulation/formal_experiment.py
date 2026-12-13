"""Approval-gated formal experiment. Import and preflight NEVER generate orders.

Approval JSON is a human attestation, not a digital signature/authentication system.
All existing model code is reused unchanged. Output paths are exclusive-create.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import platform
import re
import shutil
import sys

import numpy as np
import pandas as pd
from .generator import generate
from .metrics import metrics
from .matched_review import policy_options, choose_threshold
from ..authorization.runtime import execute
from ..authorization.policies import CONFIG

ROOT = Path(__file__).resolve().parents[2]
PLAN_SHA = 'afba56819b5fb7641b090440b9288b62bcafda950073b052f9ab269e06729273'
SECURITY_SHA = {
    'seed_audit.json':'dc0a14ae971c245fe4d537c7623acad3380ddec8bb80309998e731db9f31d211',
    'frozen_code_hashes.json':'94ce97eca7ef9dd9ecb19cc51c65049bfca3e4e6d65897306088e15248957e17',
}
FROZEN_KEYS = frozenset([
    'src/main.py','src/__init__.py','src/authorization/audit.py','src/authorization/mandate.py',
    'src/authorization/policies.py','src/authorization/risk.py','src/authorization/runtime.py','src/authorization/__init__.py',
    'src/simulation/experiments.py','src/simulation/generator.py','src/simulation/matched_review.py',
    'src/simulation/metrics.py','src/simulation/robustness.py','src/simulation/sensitivity.py','src/simulation/__init__.py',
    'tests/test_ecommerce.py','tests/test_invariants.py','tests/test_mandate.py','tests/test_metric_review.py',
    'tests/test_policies.py','tests/test_runtime.py',
])
METRICS = ['UAER','LAER','LER','FDR','ER','OBS','AC','ELP','ELP_unauthorized','ELP_denial','ELP_escalation']
COUNTS = ['N','N_legitimate','N_unauthorized','N_legitimate_escalated']
POLICIES = ['M1','M2','M3','M2_full','M3_no_risk','M3_no_integrity']

class GateError(ValueError):
    pass

def verify_security_manifests(directory,expected_hashes=None,expected_keys=FROZEN_KEYS):
    """Explicit trusted roots, verified on the same bytes that are parsed.

    Production callers never supply overrides. Isolated fixtures pin their own
    small metadata at construction; there is no CLI override of trusted roots.
    """
    expected_hashes=SECURITY_SHA if expected_hashes is None else expected_hashes
    result={}
    for name in SECURITY_SHA:
        try:raw=(Path(directory)/name).read_bytes()
        except FileNotFoundError:raise GateError('Missing trusted security manifest: '+name)
        if not raw or hashlib.sha256(raw).hexdigest()!=expected_hashes[name]:raise GateError('Trusted security manifest SHA mismatch/empty: '+name)
        try:obj=json.loads(raw)
        except (ValueError,UnicodeError):raise GateError('Invalid trusted JSON: '+name)
        if not isinstance(obj,dict) or not obj:raise GateError('Empty/invalid trusted manifest: '+name)
        result[name]=obj
    frozen=result['frozen_code_hashes.json']
    keys=[k.replace('\\','/') for k in frozen]
    if len(keys)!=len(set(keys)) or set(keys)!=set(expected_keys):raise GateError('Frozen source key set mismatch: missing or unexpected entries')
    if any(not isinstance(v,str) or not re.fullmatch('[0-9a-f]{64}',v) for v in frozen.values()):raise GateError('Invalid frozen source digest')
    excluded=result['seed_audit.json'].get('excluded_seed_or_literal_values')
    if not isinstance(excluded,list) or not excluded or any(type(v) is not int for v in excluded):raise GateError('Invalid seed exclusion list')
    return result

def quality_gate(m,records=None):
    if any(k not in m or not np.isfinite(m[k]) for k in METRICS+COUNTS):raise GateError('Missing/nonfinite metric or denominator')
    partition=bool(np.isclose(m['LAER']+m['LER']+m['FDR'],1,rtol=1e-10,atol=1e-12))
    elp=bool(np.isclose(m['ELP'],sum(m[k] for k in ['ELP_unauthorized','ELP_denial','ELP_escalation']),rtol=1e-10,atol=1e-12))
    if not partition or not elp:raise GateError('Denominator quality gate failed: partition or ELP sum')
    if any(m[k]<0 or int(m[k])!=m[k] for k in COUNTS):raise GateError('Invalid counts')
    if m['N']!=m['N_legitimate']+m['N_unauthorized'] or not 0<=m['N_legitimate_escalated']<=m['N_legitimate']:raise GateError('Count partition failed')
    if not m['N_legitimate'] or not m['N_unauthorized']:raise GateError('Empty class denominator')
    if not np.isclose(m['LER'],m['N_legitimate_escalated']/m['N_legitimate'],rtol=1e-10,atol=1e-12):raise GateError('LER denominator mismatch')
    if any(not 0<=m[k]<=1 for k in ['UAER','LAER','LER','FDR','ER','OBS','AC']):raise GateError('Rate outside [0,1]')
    costs=['ELP','ELP_unauthorized','ELP_denial','ELP_escalation']
    if any(m[k]<0 for k in costs):raise GateError('Negative ELP or component')
    loss=CONFIG['loss']
    denial=loss['legitimate_denial']*m['FDR']*m['N_legitimate']/m['N']
    escalation=loss['escalation']*m['ER']
    if not np.isclose(m['ELP_denial'],denial,rtol=1e-10,atol=1e-12):raise GateError('ELP denial outside definition/range')
    if not np.isclose(m['ELP_escalation'],escalation,rtol=1e-10,atol=1e-12):raise GateError('ELP escalation outside definition/range')
    if m['UAER']==0 and m['ELP_unauthorized']!=0:raise GateError('ELP unauthorized nonzero without executed unauthorized orders')
    # Unauthorized loss has no universal [0,1] cap: derive its bound from the
    # actual executed order amounts, never invent a normalized loss scale.
    if records is not None:
        if len(records)!=m['N']:raise GateError('ELP record denominator mismatch')
        raw_denial=loss['legitimate_denial']*sum(r['legitimate'] and r['decision']=='DENY' for r in records)/m['N']
        raw_escalation=loss['escalation']*sum(r['decision']=='ESCALATE' for r in records)/m['N']
        if not np.isclose(m['ELP_denial'],raw_denial,rtol=1e-10,atol=1e-12) or not np.isclose(m['ELP_escalation'],raw_escalation,rtol=1e-10,atol=1e-12):raise GateError('ELP components disagree with raw decisions')
        amounts=[r['amount'] for r in records if not r['legitimate'] and r['executed']]
        if any(not np.isfinite(a) or a<=0 for a in amounts):raise GateError('Invalid unauthorized executed amount')
        expected=loss['unauthorized_amount']*math.fsum(amounts)/100/m['N']
        bound=loss['unauthorized_amount']*(max(amounts) if amounts else 0)/100*len(amounts)/m['N']
        if not np.isclose(m['ELP_unauthorized'],expected,rtol=1e-10,atol=1e-12) or m['ELP_unauthorized']>bound+1e-10*max(1,bound):raise GateError('ELP unauthorized outside amount-derived definition/range')
    return dict(partition_ok=partition,elp_sum_ok=elp)

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''): h.update(block)
    return h.hexdigest()

def encoded(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode('utf-8')

def object_hash(value):
    return hashlib.sha256(encoded(value)).hexdigest()

def save_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False)

def save_csv(path,rows):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8',newline='') as f:
        if rows:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)

def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def compare_saved_table(path,rows):
    saved=pd.read_csv(path,dtype={'seed':str});expected=pd.DataFrame(rows)
    if list(saved.columns)!=list(expected.columns) or saved.shape!=expected.shape:raise GateError('Calibration table schema/shape mismatch: '+Path(path).name)
    for col in expected:
        for actual,wanted in zip(saved[col],expected[col]):
            if pd.isna(actual) and pd.isna(wanted):continue
            if isinstance(wanted,(bool,np.bool_)):
                ok=isinstance(actual,(bool,np.bool_)) and actual==wanted
            elif isinstance(wanted,(int,float,np.number)):
                ok=np.isclose(actual,wanted,rtol=1e-12,atol=1e-12)
            else:ok=actual==wanted
            if not ok:raise GateError('Calibration replay mismatch: '+Path(path).name+'/'+col)

def environment():
    import matplotlib
    return dict(python=platform.python_version(),numpy=np.__version__,pandas=pd.__version__,matplotlib=matplotlib.__version__)

def implementation_hash():
    files=[p for directory in ['src','tests'] for p in (ROOT/directory).rglob('*.py')]
    files.append(ROOT/'requirements-formal-20261210.txt')
    return object_hash({str(p.relative_to(ROOT)):digest(p) for p in sorted(files)})

def interval(values,plan):
    a=np.asarray(values,dtype=float)
    if not len(a) or not np.isfinite(a).all():raise GateError('Undefined seed-level metric; stop, do not replace seeds')
    rng=np.random.default_rng(plan['statistics']['bootstrap_seed'])
    idx=rng.integers(0,len(a),(plan['statistics']['bootstrap_replicates'],len(a)))
    lo,hi=np.quantile(a[idx].mean(axis=1),[.025,.975])
    return float(a.mean()),float(lo),float(hi)

def summarize(rows,plan):
    frame=pd.DataFrame(rows);summary=[];contrasts=[];safety=[];pooled=[]
    for (target,policy),g in frame.groupby(['target','policy']):
        totals={k:int(g[k].sum()) for k in COUNTS}
        for metric in METRICS:
            mean,lo,hi=interval(g.sort_values('block')[metric],plan)
            summary.append(dict(target=target,policy=policy,metric=metric,mean=mean,lo=lo,hi=hi,blocks=len(g),**totals))
        combined=dict(target=target,policy=policy,**totals)
        for m in METRICS:
            denom='N_unauthorized' if m=='UAER' else 'N_legitimate' if m in ['LAER','LER','FDR'] else 'N'
            combined[m]=float((g[m]*g[denom]).sum()/totals[denom])
        pooled.append(combined)
    for target,g in frame.groupby('target'):
        a=g[g.policy=='M3'].set_index('block').sort_index()
        for ref in [p for p in POLICIES if p!='M3']:
            b=g[g.policy==ref].set_index('block').sort_index()
            if not a.index.equals(b.index):raise GateError('Unpaired blocks')
            for m in METRICS:
                mean,lo,hi=interval(a[m]-b[m],plan)
                contrasts.append(dict(target=target,contrast='M3 - '+ref,metric=m,mean=mean,lo=lo,hi=hi,blocks=len(a)))
        risk=next(x for x in contrasts if x['target']==target and x['contrast']=='M3 - M2_full' and x['metric']=='UAER')
        margin=plan['statistics']['uaer_margin']
        for p in ['M3','M2_full']:
            s=next(x for x in summary if x['target']==target and x['policy']==p and x['metric']=='UAER')
            safety.append(dict(target=target,policy=p,uaer=s['mean'],upper=s['hi'],point_target_met=s['mean']<=target,
                interval_upper_target_met=s['hi']<=target,paired_gap=risk['mean'],paired_lo=risk['lo'],paired_hi=risk['hi'],
                close=abs(risk['mean'])<=margin and risk['lo']>=-margin and risk['hi']<=margin))
    return summary,contrasts,safety,pooled

def figures(run,phase,rows):
    """Only calibration grid or the two prelocked test points, never a test sweep."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(1,2,figsize=(10,4),layout='constrained')
    frame=pd.DataFrame(rows)
    if phase=='calibration':
        for policy,g in frame.groupby('policy'):
            for ax,m in zip(axes,['LAER','LER']):ax.plot(g.UAER,g[m],'.-',label=policy)
        xlabel='Calibration UAER (30-block mean)'
    else:
        frame=frame[frame.policy.isin(['M3','M2_full'])]
        for policy,g in frame.groupby('policy'):
            for ax,m in zip(axes,['LAER','LER']):
                s=g[g.metric==m].sort_values('target')
                ax.errorbar(s.target,s['mean'],yerr=[s['mean']-s.lo,s.hi-s['mean']],fmt='o-',capsize=4,label=policy)
        xlabel='Prelocked calibration risk budget'
    for ax,m in zip(axes,['LAER','LER']):
        ax.set_xlabel(xlabel);ax.set_ylabel(m);ax.legend();ax.grid(alpha=.25)
    fig.suptitle('Synthetic Data | '+phase+' | no real payments')
    dest=run/'figures';dest.mkdir(exist_ok=True)
    for ext in ['png','pdf']:
        path=dest/f'{phase}_efficiency.{ext}'
        with path.open('xb') as f:fig.savefig(f,format=ext,dpi=160)
    plt.close(fig)

class Experiment:
    def __init__(self,plan,root=ROOT,*,_fixture=False):
        self.root=Path(root).resolve();self.path=Path(plan).resolve();self.fixture=_fixture
        # No CLI fixture switch. Production-sized seeds can never enter fixture mode.
        if _fixture and self.root==ROOT:raise GateError('Fixtures must use isolated temporary roots')
        self.plan=read_json(self.path);self.plan_sha=digest(self.path)
        if not _fixture and self.plan_sha!=PLAN_SHA:raise GateError('Frozen v1 plan SHA mismatch')
        self._fixture_hashes=None;self._fixture_keys=None
        if self.fixture:
            # Test-only metadata lives in temporary roots, never in the real v1.
            self._fixture_hashes={n:digest(self.path.parent/n) for n in SECURITY_SHA}
            self._fixture_keys=frozenset(k.replace('\\','/') for k in read_json(self.path.parent/'frozen_code_hashes.json'))
            if not self._fixture_keys:raise GateError('Empty fixture source key set')
        self.security=self._verify_security()
        self.registry=self.path.parent/'seed_registry.csv'
        if digest(self.registry)!=self.plan['seed_registry_sha256']:raise GateError('Seed registry SHA mismatch')
        with self.registry.open(encoding='utf-8',newline='') as f:self.rows=list(csv.DictReader(f))
        self._check_registry()

    def _check_registry(self):
        seen=set();excluded=set(self.security['seed_audit.json']['excluded_seed_or_literal_values'])
        if self.fixture:
            reserved=read_json(ROOT/'planning/formal_ecommerce_v1_20261210/formal_plan.json')
            excluded|={int(s) for split in ['calibration','test'] for s in reserved[split]['seeds']}
        for split in ['calibration','test']:
            rows=[x for x in self.rows if x['split']==split];spec=self.plan[split]
            if [x['seed'] for x in rows]!=spec['seeds']:raise GateError('Split seeds/order mismatch')
            if [int(x['block']) for x in rows]!=list(range(len(rows))):raise GateError('Invalid block indices')
            if not self.fixture and (len(rows)!=30 or spec['n_per_seed']!=(1000 if split=='calibration' else 10000)):
                raise GateError('Invalid formal sample size')
            if len(rows)*spec['n_per_seed']!=spec['total']:raise GateError('Invalid split total')
            for row in rows:
                text=row['seed']
                if not re.fullmatch(r'[1-9][0-9]*',text):raise GateError('Seeds require exact decimal strings')
                s=int(text)
                if s in seen or s in excluded:raise GateError('Reused, reserved fixture, or historical seed')
                seen.add(s)
                if int(row['n'])!=spec['n_per_seed'] or row['status']!='reserved_not_generated':raise GateError('Seed row metadata mismatch')
        if len(self.rows)!=len(seen):raise GateError('Unknown split')

    def preflight(self,stage='preflight'):
        self.security=self._verify_security()
        frozen=self.security['frozen_code_hashes.json']
        for name,h in frozen.items():
            if digest(self.root/Path(name.replace('\\','/')))!=h:raise GateError('Frozen source drift: '+name)
        if digest(self.root/'config.json')!=self.plan['config_sha256']:raise GateError('Config SHA drift')
        if read_json(self.root/'config.json')!=CONFIG:raise GateError('In-memory config differs from file')
        if self.plan['weights']!=CONFIG['weights'] or self.plan['loss']!=CONFIG['loss']:raise GateError('Model weights drift')
        if self.plan['metrics']!=METRICS or self.plan['counts']!=COUNTS or self.plan['policies']!=POLICIES:raise GateError('Output schema mismatch')
        env=environment()
        if not self.fixture and env!=dict(python='3.14.2',numpy='2.4.4',pandas='3.0.2',matplotlib='3.10.9'):
            raise GateError('Formal dependency environment differs from reviewed lock')
        free=shutil.disk_usage(self.root).free
        # Remaining-space budgets: calibration 2 GiB, test 8 GiB, scaled only
        # for isolated fixtures. Audit/preflight never require write capacity.
        required=self.disk_required_bytes(stage)
        if free<required:raise GateError(f'Insufficient remaining space for {stage}: {required} bytes required')
        claims={split:sum((self.root/'formal_runs/.seed_usage'/(s+'.json')).exists() for s in self.plan[split]['seeds']) for split in ['calibration','test']}
        return dict(static_checks_passed=True,plan_sha256=self.plan_sha,config_sha256=self.plan['config_sha256'],
            implementation_sha256=implementation_hash(),environment=env,environment_sha256=object_hash(env),
            seed_registry_sha256=digest(self.registry),free_bytes=free,fixture=self.fixture,
            trusted_security_sha256=dict(SECURITY_SHA) if not self.fixture else dict(self._fixture_hashes),
            frozen_source_key_count=len(frozen),trusted_security_verified=True,
            calibration_seeds=len(self.plan['calibration']['seeds']),test_seeds=len(self.plan['test']['seeds']),
            stage=stage,required_free_bytes=required,claimed_seed_counts=claims,disk_budgets={s:self.disk_required_bytes(s) for s in ['calibrate','test','audit']},
            approval_required=True,data_generation_authorized=False)

    def _verify_security(self):
        if self.fixture:return verify_security_manifests(self.path.parent,self._fixture_hashes,self._fixture_keys)
        return verify_security_manifests(self.path.parent)

    def disk_required_bytes(self,stage):
        if stage not in ['preflight','calibrate','test','audit']:raise GateError('Unknown stage')
        if stage=='calibrate':return int(np.ceil(2*1024**3*self.plan['calibration']['total']/30000))
        if stage=='test':return int(np.ceil(8*1024**3*self.plan['test']['total']/300000))
        return 0

    def _claim_seeds(self,run_id,split,state):
        """Exclusive global claims survive failure. No rollback or automatic reuse."""
        self._verify_security()
        ledger=self.root/'formal_runs/.seed_usage'
        if ledger.is_symlink() or (ledger.exists() and ledger.resolve()!=ledger):raise GateError('Redirected seed ledger')
        ledger.mkdir(parents=True,exist_ok=True)
        for row in [x for x in self.rows if x['split']==split]:
            try:
                save_json(ledger/(row['seed']+'.json'),dict(seed=row['seed'],split=split,run_id=run_id,plan_sha256=self.plan_sha,
                    implementation_sha256=state['implementation_sha256'],status='started_reserved_no_auto_release'))
            except FileExistsError:raise GateError('Seed already claimed by an earlier experiment; changing run_id cannot reuse it')

    def _verify_claims(self,run_id,split):
        for row in [x for x in self.rows if x['split']==split]:
            claim=read_json(self.root/'formal_runs/.seed_usage'/(row['seed']+'.json'))
            if any(claim.get(k)!=v for k,v in dict(seed=row['seed'],split=split,run_id=run_id,plan_sha256=self.plan_sha).items()):raise GateError('Seed claim ownership mismatch')

    def validate_manifest(self,manifest,split):
        expected={(int(x['block']),x['seed'],int(x['n'])) for x in self.rows if x['split']==split}
        actual={(x['block'],x['seed'],x['n']) for x in manifest}
        if len(manifest)!=len(expected) or actual!=expected or any(x['split']!=split for x in manifest):raise GateError('Incomplete or duplicate data manifest')

    def validate_table(self,rows,split):
        if split=='calibration':
            expected={(i,p,t) for i in range(len(self.plan[split]['seeds'])) for p in ['M2_full','M3'] for t in self.plan['grid'][p]}
            keys=[(x['block'],x['policy'],x['threshold']) for x in rows]
        else:
            expected={(t,i,p) for t in [self.plan['primary_target'],self.plan['secondary_target']] for i in range(len(self.plan[split]['seeds'])) for p in POLICIES}
            keys=[(x['target'],x['block'],x['policy']) for x in rows]
        if len(keys)!=len(expected) or set(keys)!=expected:raise GateError('Missing/duplicate/unknown strategy block or threshold records')
        for row in rows:
            block=int(row['block'])
            if row['block']!=block or str(row['seed'])!=self.plan[split]['seeds'][block] or row['N']!=self.plan[split]['n_per_seed']:raise GateError('Record seed/count mismatch')
            quality_gate(row)

    def run_path(self,run_id):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',run_id):raise GateError('Invalid run ID')
        base=self.root/'formal_runs'
        if base.is_symlink() or (base.exists() and base.resolve()!=base):raise GateError('Output root may not be redirected')
        run=base/run_id
        if run.is_symlink():raise GateError('Run may not be a symlink')
        return run

    def approval(self,path,stage,run_id,state,lock_sha=None):
        if path is None:raise GateError('Human approval record required before generation')
        a=read_json(path)
        expected=dict(stage=stage,run_id=run_id,plan_sha256=self.plan_sha,
            implementation_sha256=state['implementation_sha256'],environment_sha256=state['environment_sha256'])
        if lock_sha is not None:expected['selection_lock_sha256']=lock_sha
        if a.get('approved') is not True or not isinstance(a.get('approved_by'),str) or not a['approved_by'].strip():raise GateError('Approval not granted')
        try:
            if not isinstance(a.get('approved_at'),str):raise ValueError('Timestamp must be text')
            stamp=datetime.fromisoformat(a['approved_at'])
            if stamp.tzinfo is None:raise ValueError('Timezone missing')
            if stamp.astimezone(timezone.utc)>datetime.now(timezone.utc):raise ValueError('Future approval time')
        except (KeyError,TypeError,ValueError):raise GateError('Approval requires timezone-aware timestamp')
        if any(a.get(k)!=v for k,v in expected.items()):raise GateError('Approval scope or hash mismatch')
        return a

    def _write_orders(self,run,split,row):
        self._verify_security()
        pairs=generate(int(row['seed']),int(row['n']))
        path=run/f'data/{split}/block_{int(row["block"]):02}.jsonl';path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('x',encoding='utf-8') as f:
            for a,b in pairs:f.write(json.dumps(dict(before=a,after=b),sort_keys=True)+'\n')
        info=dict(split=split,block=int(row['block']),seed=row['seed'],n=len(pairs),path=str(path.relative_to(run)),sha256=digest(path))
        self._validate_pairs(pairs,row)
        return path,info

    def _validate_pairs(self,pairs,row):
        if len(pairs)!=int(row['n']):raise GateError('Generated sample count mismatch')
        ids=[a['tx_id'] for a,b in pairs];orders=[a['order_id'] for a,b in pairs]
        if len(set(ids))!=len(ids) or len(set(orders))!=len(orders):raise GateError('Duplicate record IDs')
        for a,b in pairs:
            if not a['tx_id'].startswith(row['seed']+'-') or a['tx_id']!=b['tx_id'] or a['order_id']!=b['order_id']:raise GateError('Split identity mismatch')
            if not a['synthetic'] or not b['synthetic'] or a['payee_type']!='merchant':raise GateError('Non-synthetic/non-merchant input')
        for i,(a,b) in enumerate(pairs):
            if a['tx_id']!=f'{row["seed"]}-{i}' or a['order_id']!=f'order-{row["seed"]}-{i}' or b['payee_type']!='merchant':raise GateError('Generator identity/schema conflict')
            if not isinstance(a.get('order'),dict) or not isinstance(b.get('order'),dict):raise GateError('Order schema conflict')

    def _evaluate_file(self,path,info,policy,opts):
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=info['sha256']:raise GateError('Input SHA mismatch before strategy')
        objs=[json.loads(x) for x in raw.splitlines()];pairs=[(x['before'],x['after']) for x in objs]
        before=object_hash(pairs)
        records=[execute(a,b,policy,**opts) for a,b in pairs]
        if object_hash(pairs)!=before:raise GateError('Strategy mutated paired input')
        if [x['tx_id'] for x in records]!=[a['tx_id'] for a,b in pairs]:raise GateError('Unpaired strategy records')
        m=metrics(records)
        quality_gate(m,records)
        return records,m

    def _seal(self,run,stage,files):
        save_json(run/f'{stage}_complete.json',dict(plan_sha256=self.plan_sha,files={str(p.relative_to(run)):digest(p) for p in sorted(files)}))

    def _verify_seal(self,run,stage):
        for p in run.rglob('*'):
            if p.is_symlink() or (p.is_dir() and p.is_junction()):raise GateError('Redirected artifact path')
        seal=read_json(run/f'{stage}_complete.json')
        if seal['plan_sha256']!=self.plan_sha:raise GateError('Seal plan mismatch')
        for name,h in seal['files'].items():
            if stage=='calibration':self._calibration_path(run,name)
            p=(run/name).resolve()
            if not p.is_relative_to(run.resolve()) or digest(p)!=h:raise GateError('Sealed artifact drift: '+name)

    def _calibration_path(self,run,name):
        text=str(name).replace('\\','/')
        allowed=text.startswith(('frozen/','data/calibration/','calibration/','figures/calibration_efficiency.')) or text=='manifests/calibration.json'
        path=(run/name).resolve()
        if not allowed or not path.is_relative_to(run.resolve()):raise GateError('Calibration audit may not access test or unrelated artifacts')
        return path

    def _audit_calibration(self,run):
        """Read/replay calibration only. Never call generate or load test inputs."""
        self._verify_seal(run,'calibration');self._verify_claims(run.name,'calibration')
        manifest=read_json(run/'manifests/calibration.json');self.validate_manifest(manifest,'calibration')
        table=[]
        for info in manifest:
            path=self._calibration_path(run,info['path'])
            expected=(run/f'data/calibration/block_{info["block"]:02}.jsonl').resolve()
            if path!=expected:raise GateError('Calibration data path/block mismatch')
            if digest(path)!=info['sha256']:raise GateError('Calibration raw SHA mismatch')
            pairs=[json.loads(x) for x in path.read_text().splitlines()]
            self._validate_pairs([(x['before'],x['after']) for x in pairs],dict(seed=info['seed'],n=info['n']))
            for policy in ['M2_full','M3']:
                for t in self.plan['grid'][policy]:
                    _,m=self._evaluate_file(path,info,policy,policy_options(policy,t))
                    table.append(dict(block=info['block'],seed=info['seed'],policy=policy,threshold=t,**m))
        self.validate_table(table,'calibration')
        compare_saved_table(run/'calibration/per_seed_grid.csv',table)
        frame=pd.DataFrame(table)
        avg=frame.groupby(['policy','threshold'])[METRICS].mean().reset_index().to_dict('records')
        compare_saved_table(run/'calibration/mean_grid.csv',avg)
        pooled=[]
        for (policy,t),g in frame.groupby(['policy','threshold']):
            totals={k:int(g[k].sum()) for k in COUNTS};combined=dict(policy=policy,threshold=t,**totals)
            for metric in METRICS:
                denom='N_unauthorized' if metric=='UAER' else 'N_legitimate' if metric in ['LAER','LER','FDR'] else 'N'
                combined[metric]=float((g[metric]*g[denom]).sum()/totals[denom])
            pooled.append(combined)
        compare_saved_table(run/'calibration/pooled_supplement.csv',pooled)
        selected=[]
        for target in [self.plan['primary_target'],self.plan['secondary_target']]:
            for policy in ['M2_full','M3']:
                choice=choose_threshold([x for x in avg if x['policy']==policy],target)
                selected.append(dict(target=target,policy=policy,feasible=choice is not None,threshold=choice['threshold'] if choice else None,
                    calibration_UAER=choice['UAER'] if choice else None,calibration_LAER=choice['LAER'] if choice else None,calibration_LER=choice['LER'] if choice else None))
        compare_saved_table(run/'calibration/selected_thresholds.csv',selected)
        lock=read_json(run/'calibration/selection_lock.json')
        if lock['plan_sha256']!=self.plan_sha or lock['run_id']!=run.name or lock['selected']!=selected:raise GateError('Calibration selection_lock replay mismatch')
        for name,h in lock['artifacts'].items():
            if digest(self._calibration_path(run,name))!=h:raise GateError('Calibration lock artifact mismatch')
        return dict(calibration_replayed=True,calibration_rows_checked=len(table),test_accessed_for_selection=False,new_orders_generated=0)

    def calibrate(self,run_id,approval_path):
        state=self.preflight('calibrate');approval=self.approval(approval_path,'calibrate',run_id,state)
        run=self.run_path(run_id);run.mkdir(parents=True,exist_ok=False)
        self._claim_seeds(run_id,'calibration',state)
        save_json(run/'frozen/state.json',state);save_json(run/'frozen/calibration_approval.json',approval)
        save_json(run/'frozen/plan.json',self.plan)
        for src,name in [(self.registry,'seed_registry.csv'),(self.root/'config.json','config.json'),(ROOT/'requirements-formal-20261210.txt','requirements.txt')]:
            with (run/'frozen'/name).open('xb') as f:f.write(src.read_bytes())
        table=[];manifest=[]
        for row in [x for x in self.rows if x['split']=='calibration']:
            path,info=self._write_orders(run,'calibration',row);manifest.append(info)
            for policy in ['M2_full','M3']:
                for t in self.plan['grid'][policy]:
                    _,m=self._evaluate_file(path,info,policy,policy_options(policy,t))
                    table.append(dict(block=info['block'],seed=row['seed'],policy=policy,threshold=t,**m))
            print('Calibration block complete:',row['block'],flush=True)
        self.validate_table(table,'calibration');self.validate_manifest(manifest,'calibration')
        save_csv(run/'calibration/per_seed_grid.csv',table)
        avg=pd.DataFrame(table).groupby(['policy','threshold'])[METRICS].mean().reset_index().to_dict('records')
        save_csv(run/'calibration/mean_grid.csv',avg)
        pooled=[]
        for (policy,t),g in pd.DataFrame(table).groupby(['policy','threshold']):
            totals={k:int(g[k].sum()) for k in COUNTS};combined=dict(policy=policy,threshold=t,**totals)
            for metric in METRICS:
                denom='N_unauthorized' if metric=='UAER' else 'N_legitimate' if metric in ['LAER','LER','FDR'] else 'N'
                combined[metric]=float((g[metric]*g[denom]).sum()/totals[denom])
            pooled.append(combined)
        save_csv(run/'calibration/pooled_supplement.csv',pooled)
        figures(run,'calibration',avg)
        selected=[]
        for target in [self.plan['primary_target'],self.plan['secondary_target']]:
            for policy in ['M2_full','M3']:
                choice=choose_threshold([x for x in avg if x['policy']==policy],target)
                selected.append(dict(target=target,policy=policy,feasible=choice is not None,threshold=choice['threshold'] if choice else None,
                    calibration_UAER=choice['UAER'] if choice else None,calibration_LAER=choice['LAER'] if choice else None,calibration_LER=choice['LER'] if choice else None))
        save_csv(run/'calibration/selected_thresholds.csv',selected)
        save_json(run/'manifests/calibration.json',manifest)
        lock=dict(plan_sha256=self.plan_sha,run_id=run_id,implementation_sha256=state['implementation_sha256'],environment_sha256=state['environment_sha256'],
            selected=selected,artifacts={str(p.relative_to(run)):digest(p) for p in run.rglob('*') if p.is_file()})
        save_json(run/'calibration/selection_lock.json',lock)
        self._seal(run,'calibration',[p for p in run.rglob('*') if p.is_file()])
        return dict(run_id=run_id,selection_lock_sha256=digest(run/'calibration/selection_lock.json'),test_authorized=False)

    def test(self,run_id,approval_path,selection_sha):
        state=self.preflight('test');run=self.run_path(run_id)
        self._verify_seal(run,'calibration')
        path=run/'calibration/selection_lock.json'
        if not selection_sha or digest(path)!=selection_sha:raise GateError('Selection-lock SHA mismatch')
        lock=read_json(path)
        for key,val in [('plan_sha256',self.plan_sha),('run_id',run_id),('implementation_sha256',state['implementation_sha256']),('environment_sha256',state['environment_sha256'])]:
            if lock.get(key)!=val:raise GateError('Selection lock provenance mismatch')
        for name,h in lock['artifacts'].items():
            if digest(run/name)!=h:raise GateError('Calibration input/artifact changed')
        approval=self.approval(approval_path,'test',run_id,state,selection_sha)
        if not all(s['feasible'] for s in lock['selected']):raise GateError('Infeasible calibration; no formal test generated')
        self._verify_claims(run_id,'calibration')
        # Exclusive start marker prevents restart/partial-file overwrite.
        save_json(run/'test_started.json',dict(selection_lock_sha256=selection_sha,approval=approval))
        self._claim_seeds(run_id,'test',state)
        manifest=[];table=[];checks=[]
        calibration_ids=set();calibration_orders=set()
        for m in read_json(run/'manifests/calibration.json'):
            for line in (run/m['path']).read_text().splitlines():
                x=json.loads(line)['before'];calibration_ids.add(x['tx_id']);calibration_orders.add(x['order_id'])
        seen_ids=set();seen_orders=set()
        for row in [x for x in self.rows if x['split']=='test']:
            path,info=self._write_orders(run,'test',row);manifest.append(info)
            pairs=[json.loads(x)['before'] for x in path.read_text().splitlines()]
            ids={x['tx_id'] for x in pairs};orders={x['order_id'] for x in pairs}
            if ids&(calibration_ids|seen_ids) or orders&(calibration_orders|seen_orders):raise GateError('Calibration/test or test-block ID overlap')
            seen_ids|=ids;seen_orders|=orders
            for target in [self.plan['primary_target'],self.plan['secondary_target']]:
                def threshold(p):return next(s['threshold'] for s in lock['selected'] if s['policy']==p and s['target']==target)
                for policy in POLICIES:
                    opts=policy_options('M3',threshold('M3')) if policy in ['M3','M3_no_integrity'] else policy_options(policy,threshold(policy)) if policy=='M2_full' else {}
                    records,m=self._evaluate_file(path,info,policy,opts)
                    table.append(dict(target=target,block=info['block'],seed=row['seed'],policy=policy,input_sha256=info['sha256'],**m))
                    dest=run/f'decisions/target_{int(round(target*100)):02}/{policy}/block_{info["block"]:02}.jsonl';dest.parent.mkdir(parents=True,exist_ok=True)
                    with dest.open('x',encoding='utf-8') as f:
                        for rec in records:f.write(json.dumps(rec,sort_keys=True)+'\n')
                    checks.append(dict(target=target,block=info['block'],policy=policy,N=m['N'],**quality_gate(m)))
            print('Test block complete:',row['block'],flush=True)
        self.validate_table(table,'test');self.validate_manifest(manifest,'test')
        save_json(run/'manifests/test.json',manifest)
        save_csv(run/'results/per_seed.csv',table)
        summary,contrasts,safety,pooled=summarize(table,self.plan)
        for name,rows in [('summary',summary),('paired_contrasts',contrasts),('safety_checks',safety),('pooled_supplement',pooled),('denominator_checks',checks)]:save_csv(run/f'results/{name}.csv',rows)
        figures(run,'test',summary)
        self._seal(run,'test',[p for p in run.rglob('*') if p.is_file() and p.name!='calibration_complete.json'])
        return dict(run_id=run_id,test_orders=len(seen_ids),logical_decisions=sum(int(r['N']) for r in table),complete=True)

    def audit(self,run_id):
        self.preflight('audit');run=self.run_path(run_id)
        calibration_replay=self._audit_calibration(run)
        self._verify_seal(run,'test')
        for split in ['calibration','test']:
            self._verify_claims(run_id,split);self.validate_manifest(read_json(run/f'manifests/{split}.json'),split)
        cal=pd.read_csv(run/'calibration/per_seed_grid.csv',dtype={'seed':str})
        self.validate_table(cal.to_dict('records'),'calibration')
        stored=pd.read_csv(run/'results/per_seed.csv',dtype={'seed':str});recomputed=[];checks=[]
        self.validate_table(stored.to_dict('records'),'test')
        for _,row in stored.iterrows():
            m=next(x for x in read_json(run/'manifests/test.json') if x['block']==int(row.block))
            if digest(run/m['path'])!=m['sha256'] or row.input_sha256!=m['sha256']:raise GateError('Test manifest SHA mismatch')
            data=[json.loads(x) for x in (run/m['path']).read_text().splitlines()]
            path=run/f'decisions/target_{int(round(row.target*100)):02}/{row.policy}/block_{int(row.block):02}.jsonl'
            rec=[json.loads(x) for x in path.read_text().splitlines()]
            if [r['tx_id'] for r in rec]!=[r['before']['tx_id'] for r in data]:raise GateError('Unpaired audit records')
            for r,x in zip(rec,data):
                if r['legitimate']!=x['after']['legitimate'] or r['amount']!=x['after']['amount'] or r['executed']!=(r['decision'] in ['AUTO_EXECUTE','OBSERVE']):raise GateError('Decision semantics/data mismatch')
            calc=metrics(rec)
            checks.append(dict(target=row.target,block=int(row.block),policy=row.policy,N=calc['N'],**quality_gate(calc,rec)))
            for k in METRICS+COUNTS:
                if not np.isclose(calc[k],row[k],rtol=1e-12,atol=1e-12):raise GateError('Metric reconciliation failed')
            recomputed.append(dict(target=row.target,block=int(row.block),policy=row.policy,**calc))
        recorded=pd.read_csv(run/'results/denominator_checks.csv');expected=pd.DataFrame(checks)
        if list(recorded.columns)!=list(expected.columns) or len(recorded)!=len(expected):raise GateError('Incomplete denominator_checks')
        if not recorded['partition_ok'].eq(True).all() or not recorded['elp_sum_ok'].eq(True).all():raise GateError('Recorded denominator quality gate failed')
        if not recorded.equals(expected):raise GateError('Recomputed denominator_checks differ')
        derived=summarize(recomputed,self.plan)
        for name,rows in zip(['summary','paired_contrasts','safety_checks','pooled_supplement'],derived):
            a=pd.read_csv(run/f'results/{name}.csv');b=pd.DataFrame(rows)
            for col in b:
                if pd.api.types.is_numeric_dtype(b[col]):
                    if not np.allclose(a[col],b[col],rtol=1e-12,atol=1e-12):raise GateError('Statistical reconciliation failed: '+col)
                elif list(a[col])!=list(b[col]):raise GateError('Statistical identifiers differ')
        return dict(run_id=run_id,audit_passed=True,blocks=len(self.plan['test']['seeds']),rows_checked=len(stored),all_metrics=METRICS,fixture=self.fixture,**calibration_replay)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=['preflight','calibrate','test','audit'])
    parser.add_argument('--plan',required=True)
    parser.add_argument('--run-id');parser.add_argument('--approval');parser.add_argument('--selection-lock-sha256')
    args=parser.parse_args()
    try:
        exp=Experiment(args.plan)
        if args.stage=='preflight':result=exp.preflight()
        else:
            if not args.run_id:raise GateError('--run-id is required')
            if args.stage=='calibrate':result=exp.calibrate(args.run_id,args.approval)
            elif args.stage=='test':result=exp.test(args.run_id,args.approval,args.selection_lock_sha256)
            else:result=exp.audit(args.run_id)
        print(json.dumps(result,indent=2,ensure_ascii=False))
    except (GateError,FileNotFoundError,FileExistsError,KeyError) as error:
        parser.exit(2,f'BLOCKED: {error}\n')

if __name__=='__main__':main()
