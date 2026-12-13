"""Small exploratory reanalysis only: reuse the 3000 pilot test orders unchanged."""
from pathlib import Path
from datetime import datetime
from uuid import uuid4
import hashlib,json,sys
import numpy as np
import pandas as pd
from .generator import generate
from .experiments import evaluate
from .metrics import metrics,paired_ci
from ..authorization.policies import CONFIG

ROOT=Path(__file__).resolve().parents[2]
PILOT=ROOT/'outputs/runs/20261209_232500_ecommerce_4398c428'
TARGETS=[.01,.025,.05,.10]
TOLERANCE=.01  # one percentage point, specified before reading held-out outcomes
GRID=[round(i*.025,3) for i in range(1,40)]

def policy_options(policy,t):
    if policy=='M2_full' and 0<t<=1:return dict(fixed=[t])
    if policy=='M3' and 0<t<.7:return dict(thresholds=[t/2,t,.7])
    raise ValueError('Invalid policy/threshold; M3 denial cutoff stays at 0.70')

def choose_threshold(calibration_rows,target):
    eligible=[r for r in calibration_rows if r['UAER']<=target]
    if not eligible:return None
    # Maximize legitimate execution subject to calibration risk budget.
    # Ties: smaller risk, smaller legitimate escalation, then smaller threshold.
    return sorted(eligible,key=lambda r:(-r['LAER'],r['UAER'],r['LER'],r['threshold']))[0]

def run():
    out=ROOT/'outputs/reviews'/('matched_uaer_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:8])
    out.mkdir(parents=True,exist_ok=False)
    settings=dict(synthetic=True,exploratory=True,targets=TARGETS,uaer_gap_tolerance=TOLERANCE,
        calibration_seed=9000,calibration_n=1000,test_seeds=[0,1,2],test_n_per_seed=1000,
        threshold_grid=GRID,m3_denial_cutoff=.7,selection='max LAER under calibration UAER budget; ties smaller UAER, LER, threshold',
        weights=CONFIG['weights'],loss=CONFIG['loss'],python=sys.version,numpy=np.__version__,pandas=pd.__version__)
    (out/'settings.json').write_text(json.dumps(settings,indent=2),encoding='utf-8')
    calibration=generate(9000,1000)
    with (out/'calibration_synthetic.jsonl').open('w',encoding='utf-8') as f:
        for a,b in calibration:f.write(json.dumps(dict(before=a,after=b),sort_keys=True)+'\n')
    cal=[]
    for p in ['M2_full','M3']:
        for t in GRID:
            if p=='M3' and t>=.7:continue
            cal.append(dict(policy=p,threshold=t,**metrics(evaluate(calibration,p,**policy_options(p,t)))))
    pd.DataFrame(cal).to_csv(out/'calibration_curve.csv',index=False)
    selected=[]
    for target in TARGETS:
        for p in ['M2_full','M3']:
            choice=choose_threshold([r for r in cal if r['policy']==p],target)
            selected.append({**(choice or {}),'target':target,'policy':p,'feasible':choice is not None})
    # Persist choices BEFORE loading/evaluating held-out data.
    pd.DataFrame(selected).to_csv(out/'selected_from_calibration.csv',index=False)
    meta=json.loads((PILOT/'run_metadata.json').read_text(encoding='utf-8'))
    per_seed=[];provenance=[];decisions=[]
    for seed in [0,1,2]:
        path=ROOT/meta['data_directory']/f'seed_{seed:02}.jsonl'
        raw=path.read_bytes();pairs=[json.loads(line) for line in raw.decode('utf-8').splitlines()]
        assert len(pairs)==1000
        assert all(pair['before']['synthetic'] and pair['after']['synthetic'] for pair in pairs)
        batch=[(pair['before'],pair['after']) for pair in pairs]
        provenance.append(dict(seed=seed,n=len(batch),path=str(path.relative_to(ROOT)),sha256=hashlib.sha256(raw).hexdigest()))
        for p in ['M2_full','M3']:
            for t in GRID:
                if p=='M3' and t>=.7:continue
                rs=evaluate(batch,p,**policy_options(p,t))
                per_seed.append(dict(seed=seed,policy=p,threshold=t,**metrics(rs)))
                targets=[r['target'] for r in selected if r['feasible'] and r['policy']==p and r['threshold']==t]
                for target in targets:
                    decisions.extend(dict(target=target,seed=seed,threshold=t,**r) for r in rs)
    df=pd.DataFrame(per_seed);df.to_csv(out/'heldout_thresholds_per_seed.csv',index=False)
    pd.DataFrame(decisions).to_csv(out/'selected_decisions.csv',index=False)
    curve=df.groupby(['policy','threshold']).mean(numeric_only=True).reset_index()
    curve.to_csv(out/'heldout_efficiency_curve.csv',index=False)
    chosen=[];contrasts=[];checks=[]
    for target in TARGETS:
        pair={}
        for p in ['M2_full','M3']:
            choice=next(r for r in selected if r['target']==target and r['policy']==p)
            if not choice['feasible']:continue
            g=df[(df.policy==p)&(df.threshold==choice['threshold'])].set_index('seed').sort_index()
            pair[p]=g
            for s,row in g.iterrows():chosen.append(dict(target=target,seed=s,policy=p,threshold=choice['threshold'],**row.drop(['policy','threshold']).to_dict()))
        if len(pair)!=2:
            checks.append(dict(target=target,status='infeasible_on_calibration'));continue
        gap=float(abs(pair['M3'].UAER.mean()-pair['M2_full'].UAER.mean()))
        calgap=abs(next(r['UAER'] for r in selected if r['target']==target and r['policy']=='M3')-next(r['UAER'] for r in selected if r['target']==target and r['policy']=='M2_full'))
        checks.append(dict(target=target,heldout_uaer_gap=gap,calibration_uaer_gap=calgap,
                           comparable_at_tolerance=gap<=TOLERANCE,status='descriptive_only'))
        for m in ['UAER','LAER','LER','ER','ELP']:
            a=pair['M3'][m]-pair['M2_full'][m]
            mean,lo,hi=paired_ci(a)
            contrasts.append(dict(target=target,metric=m,contrast='M3 - M2_full',mean=mean,lo=lo,hi=hi,heldout_uaer_gap=gap,comparable_at_tolerance=gap<=TOLERANCE))
    pd.DataFrame(chosen).to_csv(out/'selected_heldout_per_seed.csv',index=False)
    pd.DataFrame(checks).to_csv(out/'safety_match_checks.csv',index=False)
    pd.DataFrame(contrasts).to_csv(out/'paired_contrasts.csv',index=False)
    provenance.append(dict(seed=9000,n=1000,path='calibration_synthetic.jsonl',sha256=hashlib.sha256((out/'calibration_synthetic.jsonl').read_bytes()).hexdigest()))
    (out/'data_manifest.json').write_text(json.dumps(provenance,indent=2),encoding='utf-8')
    (out/'source_hashes.json').write_text(json.dumps({str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'src').rglob('*.py')},indent=2),encoding='utf-8')
    plot(curve,pd.DataFrame(chosen),out)
    print('Review output:',out)
    print(pd.DataFrame(checks).to_string(index=False))
    return out

def plot(curve,selected,out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(1,2,figsize=(11,4),layout='constrained')
    for p,g in curve.groupby('policy'):
        axes[0].plot(g.UAER,g.LAER,'.-',label=p)
        axes[1].plot(g.UAER,g.LER,'.-',label=p)
    for ax in axes:
        ax.set_xlabel('Held-out unauthorized auto-execution rate');ax.grid(alpha=.25);ax.legend()
    axes[0].set_ylabel('Legitimate auto-execution rate')
    axes[1].set_ylabel('Legitimate escalation rate')
    fig.suptitle('Synthetic Data | existing pilot samples | descriptive threshold sweep')
    fig.savefig(out/'efficiency_curves.png',dpi=180);fig.savefig(out/'efficiency_curves.pdf');plt.close(fig)
    if selected.empty:return
    fig,axes=plt.subplots(1,3,figsize=(13,4),layout='constrained')
    for p,g in selected.groupby('policy'):
        g=g.groupby('target').mean(numeric_only=True).reset_index()
        for ax,m in zip(axes,['UAER','LAER','LER']):ax.plot(g.target,g[m],'o-',label=p);ax.set_ylabel(m)
    for ax in axes:ax.set_xlabel('Calibration UAER budget');ax.grid(alpha=.25);ax.legend()
    fig.suptitle('Synthetic Data | calibration-selected thresholds, held-out performance')
    fig.savefig(out/'safety_target_curves.png',dpi=180);fig.savefig(out/'safety_target_curves.pdf');plt.close(fig)

if __name__=='__main__':run()
