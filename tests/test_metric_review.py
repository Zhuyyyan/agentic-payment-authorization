import unittest
import math
from src.simulation.metrics import metrics
from src.simulation.matched_review import choose_threshold, policy_options
from src.simulation.generator import base
from src.authorization.runtime import execute

def record(legitimate,decision,amount=100):
    return dict(legitimate=legitimate,decision=decision,executed=decision in ['AUTO_EXECUTE','OBSERVE'],amount=amount,audit_complete=1)

class MetricReviewTests(unittest.TestCase):
    def test_observe_is_executed(self):
        x=base();x.update(amount=30000,novelty=.3,consistency=.7,velocity=.3,environment=.3)
        r=execute(x,x,'M3')
        self.assertEqual(r['decision'],'OBSERVE');self.assertTrue(r['executed'])
        z=metrics([record(True,'OBSERVE'),record(False,'OBSERVE')])
        self.assertEqual(z['UAER'],1);self.assertEqual(z['LAER'],1);self.assertEqual(z['OBS'],1)

    def test_all_denominators_and_partition(self):
        rs=[record(True,'OBSERVE'),record(True,'ESCALATE'),record(True,'DENY'),record(False,'AUTO_EXECUTE'),record(False,'ESCALATE')]
        z=metrics(rs)
        self.assertAlmostEqual(z['LER'],1/3);self.assertAlmostEqual(z['ER'],2/5)
        self.assertAlmostEqual(z['FDR'],1/3);self.assertAlmostEqual(z['LAER'],1/3)
        self.assertEqual(z['UAER'],.5);self.assertEqual(z['OBS'],.2)
        self.assertEqual(z['N_legitimate_escalated'],1)
        self.assertAlmostEqual(z['LAER']+z['LER']+z['FDR'],1)

    def test_no_class_denominator_is_nan(self):
        self.assertTrue(math.isnan(metrics([record(False,'DENY')])['LER']))
        self.assertTrue(math.isnan(metrics([record(True,'DENY')])['UAER']))

    def test_elp_components_and_minor_unit_conversion(self):
        z=metrics([record(False,'AUTO_EXECUTE',12345),record(True,'DENY'),record(True,'ESCALATE'),record(True,'OBSERVE')])
        self.assertAlmostEqual(z['ELP'],(123.45+10+1)/4)
        self.assertAlmostEqual(z['ELP'],z['ELP_unauthorized']+z['ELP_denial']+z['ELP_escalation'])

    def test_target_selection_uses_calibration_feasibility(self):
        rows=[dict(threshold=.2,UAER=.01,LAER=.6,LER=.4),dict(threshold=.3,UAER=.04,LAER=.8,LER=.2),dict(threshold=.4,UAER=.08,LAER=.95,LER=.05)]
        self.assertEqual(choose_threshold(rows,.05)['threshold'],.3)
        self.assertIsNone(choose_threshold(rows,.005))

    def test_selection_tie_breaking_and_options(self):
        rows=[dict(threshold=.4,UAER=.04,LAER=.8,LER=.2),dict(threshold=.3,UAER=.02,LAER=.8,LER=.2)]
        self.assertEqual(choose_threshold(rows,.05)['threshold'],.3)
        self.assertEqual(policy_options('M3',.4)['thresholds'],[.2,.4,.7])
        self.assertEqual(policy_options('M2_full',.4),dict(fixed=[.4]))
        with self.assertRaises(ValueError):policy_options('M3',.8)
