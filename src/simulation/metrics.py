import numpy as np
from ..authorization.policies import CONFIG
def metrics(rows):
 if not rows:raise ValueError('metrics requires nonempty records')
 n=len(rows);u=[r for r in rows if not r['legitimate']];l=[r for r in rows if r['legitimate']]
 rate=lambda a,f:sum(f(r) for r in a)/len(a) if a else float('nan')
 loss=CONFIG['loss']
 # Amounts are integer minor units. All costs below are synthetic proxy units.
 unauthorized=sum(loss['unauthorized_amount']*r['amount']/100 for r in u if r['executed'])/n
 denial=loss['legitimate_denial']*sum(r['decision']=='DENY' for r in l)/n
 escalation=loss['escalation']*sum(r['decision']=='ESCALATE' for r in rows)/n
 return dict(UAER=rate(u,lambda r:r['executed']),LAER=rate(l,lambda r:r['executed']),
  FDR=rate(l,lambda r:r['decision']=='DENY'),ER=rate(rows,lambda r:r['decision']=='ESCALATE'),
  LER=rate(l,lambda r:r['decision']=='ESCALATE'),
  ELP=unauthorized+denial+escalation,ELP_unauthorized=unauthorized,ELP_denial=denial,ELP_escalation=escalation,
  AC=rate(rows,lambda r:r['audit_complete']),OBS=rate(rows,lambda r:r['decision']=='OBSERVE'),
  N=n,N_unauthorized=len(u),N_legitimate=len(l),N_legitimate_escalated=sum(r['decision']=='ESCALATE' for r in l))
def paired_ci(values,seed=20261124,b=2000):
 a=np.asarray(values)
 if a.ndim!=1 or len(a)==0 or not np.all(np.isfinite(a)):raise ValueError('CI requires finite, nonempty seed-level values')
 rng=np.random.default_rng(seed);boot=a[rng.integers(0,len(a),(b,len(a)))].mean(axis=1)
 return float(a.mean()),float(np.quantile(boot,.025)),float(np.quantile(boot,.975))
