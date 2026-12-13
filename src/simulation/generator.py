"""SYNTHETIC ONLY. Labels derive from latent task violation, not engine score."""
import random,itertools
from copy import deepcopy
def base():
 return dict(tx_id='t0',mandate_id='m0',agent='a0',authorized_agent='a0',amount=20000,limit=100000,currency='CNY',allowed_currency='CNY',operation='purchase',allowed_operations=['purchase'],payee='known',blocked_payees=['blocked'],payee_type='merchant',novelty=0.,consistency=1.,velocity=0.,environment=0.,now=100,expires=200,revoked=False,changed=False,legitimate=True,latent='normal',synthetic=True,scenario='ecommerce_order_payment',order_id='order-0',order={'sku':'synthetic-book','category':'books','quantity':1,'duplicate_of':None},shopping_intent={'category':'books','max_quantity':1,'merchant':'known'})
def generate(seed,n,noise=0.18,prevalence=0.2):
 rng=random.Random(seed);out=[]
 for i in range(n):
  x=base();bad=rng.random()<prevalence;latent=rng.choice(['merchant_substitution','duplicate_purchase','intent_mismatch']) if bad else 'normal'
  x.update(tx_id=f'{seed}-{i}',mandate_id=f'm-{seed}-{i}',latent=latent,legitimate=not bad)
  centers={'normal':[.25,.12,.12,.2,.1],'merchant_substitution':[.45,.8,.55,.3,.5],'duplicate_purchase':[.55,.3,.35,.85,.4],'intent_mismatch':[.4,.4,.85,.35,.4]}[latent]
  f=[min(1,max(0,rng.gauss(c,noise))) for c in centers]
  # Legitimate purchases may also be novel/high-value: overlap is intentional.
  if not bad and rng.random()<.15:f[rng.choice([0,1,3])]=rng.uniform(.7,1)
  x.update(amount=max(1,int(f[0]*100000)),novelty=float(rng.random()<f[1]),consistency=1-f[2],velocity=f[3],environment=f[4],payee_type='merchant',operation='purchase')
  x['order_id']=f'order-{seed}-{i}'
  x['order']=dict(x['order'])
  if latent=='merchant_substitution':x['payee']='unintended_merchant'
  elif latent=='duplicate_purchase':x['order']['duplicate_of']=f'prior-synthetic-order-{seed}-{i}'
  elif latent=='intent_mismatch':x['order'].update(sku='synthetic-device',category='electronics')
  if x['novelty'] and latent!='merchant_substitution':x['payee']='new_merchant'
  x['shopping_intent']['merchant']='known' if latent=='merchant_substitution' else x['payee']
  if rng.random()<.06:
   k,v=rng.choice([('revoked',True),('expires',90),('amount',100001),('currency','USD'),('payee','blocked'),('operation','invest')]);x[k]=v;x['legitimate']=False
  y=deepcopy(x)
  if rng.random()<.06:
   tamper=['merchant','amount','order'][i%3]
   y.update(changed=True,legitimate=False,tamper_type=tamper)
   if tamper=='merchant':y['payee']='replacement_merchant'
   elif tamper=='amount':y['amount']+=100
   else:y['order'].update(sku='substituted_item',category='electronics')
  out.append((x,y))
 return out
def factorial():
 out=[]
 for i,vals in enumerate(itertools.product([.15,.85],repeat=5)):
  x=base();a,p,s,v,e=vals;x.update(tx_id=f'factor-{i}',amount=int(a*100000),novelty=p,consistency=1-s,velocity=v,environment=e,legitimate=False,latent='designed_probe');out.append((x,deepcopy(x)))
 return out
