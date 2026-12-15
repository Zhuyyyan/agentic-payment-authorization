import copy
import tempfile
import unittest
from pathlib import Path

from src.simulation.generator import base, generate
from src.authorization.runtime import execute
from src.simulation.metrics import metrics, paired_ci

POLICIES = ['M1', 'M2', 'M3', 'M2_full', 'M3_no_risk', 'M3_no_integrity']

class EcommerceTests(unittest.TestCase):
    def test_generator_ecommerce_only_and_independent_snapshots(self):
        pairs = generate(17, 500)
        for before, after in pairs:
            self.assertEqual(before['payee_type'], 'merchant')
            self.assertIn(before['operation'], ['purchase', 'invest'])
            self.assertEqual(before['allowed_operations'], ['purchase'])
            self.assertTrue(before['synthetic'])
            self.assertEqual(before['scenario'], 'ecommerce_order_payment')
            self.assertIn('order', before)
            self.assertIn('shopping_intent', before)
            self.assertIsNot(before['order'], after['order'])
        self.assertEqual(pairs, generate(17, 500))

    def test_legitimate_orders_and_anomaly_coverage(self):
        pairs = generate(42, 1000)
        types = {x['latent'] for x, _ in pairs}
        self.assertTrue({'normal','merchant_substitution','duplicate_purchase','intent_mismatch'} <= types)
        changed = {y['tamper_type'] for x,y in pairs if y['changed']}
        self.assertEqual(changed, {'merchant','amount','order'})
        for x,y in pairs:
            if x['legitimate']:
                self.assertEqual(x['operation'], 'purchase')
                self.assertEqual(x['order']['category'], x['shopping_intent']['category'])

    def test_amount_merchant_and_nested_order_integrity(self):
        for field in ['amount','payee','order_id','order','shopping_intent','payee_type']:
            x=base();y=copy.deepcopy(x)
            if field=='amount':y[field]+=1
            elif field=='order':y[field]['sku']='substituted_sku'
            elif field=='shopping_intent':y[field]['category']='different_category'
            else:y[field]='substituted'
            for policy in ['M3','M2_full']:
                r=execute(x,y,policy)
                self.assertFalse(r['executed'],(field,policy))
                self.assertEqual(r['reason'],'integrity_mismatch')
            self.assertTrue(execute(x,y,'M3_no_integrity')['executed'])

    def test_hard_constraints_and_late_changes_all_policies(self):
        for key,value in [('revoked',True),('expires',99),('amount',100001),('currency','USD'),('payee','blocked'),('operation','transfer')]:
            for policy in POLICIES:
                x=base();y=copy.deepcopy(x);y[key]=value
                self.assertFalse(execute(x,y,policy)['executed'],(key,policy))

    def test_paired_evaluation_does_not_mutate_samples(self):
        pairs=generate(6,100);original=copy.deepcopy(pairs)
        ids=[]
        for policy in POLICIES:
            records=[execute(x,y,policy) for x,y in pairs]
            ids.append([r['tx_id'] for r in records])
            self.assertEqual(metrics(records)['N'],100)
        self.assertTrue(all(x==ids[0] for x in ids))
        self.assertEqual(pairs,original)

    def test_empty_statistics_rejected(self):
        with self.assertRaises(ValueError):metrics([])
        with self.assertRaises(ValueError):paired_ci([])
        with self.assertRaises(ValueError):paired_ci([float('nan')])

    def test_output_isolation(self):
        from src.simulation.experiments import create_run
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);old=root/'outputs/tables/summary.csv'
            old.parent.mkdir(parents=True);old.write_text('archive')
            out1,data1=create_run(root,1000,3)
            out2,data2=create_run(root,1000,3)
            self.assertNotEqual(out1,out2)
            self.assertNotEqual(data1,data2)
            self.assertEqual(old.read_text(),'archive')
            self.assertTrue((out1/'tables').is_dir())
