"""Calibration replay and ELP definition checks; independent temporary fixtures."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import pandas as pd
import test_formal_experiment as fixtures
from src.simulation import formal_experiment as f

def records():
    return [dict(legitimate=legit,decision=d,executed=d in ['AUTO_EXECUTE','OBSERVE'],amount=amount,audit_complete=1)
        for legit,d,amount in [(False,'AUTO_EXECUTE',99900),(True,'DENY',20000),(True,'ESCALATE',20000),(True,'OBSERVE',20000)]]

def reseal_calibration(run):
    """Fault injection bypasses ordinary SHA protection to test replay itself."""
    path=run/'calibration/selection_lock.json';lock=f.read_json(path)
    lock['artifacts']={name:f.digest(run/name) for name in lock['artifacts']}
    path.write_text(json.dumps(lock),encoding='utf-8')
    path=run/'calibration_complete.json';seal=f.read_json(path)
    seal['files']={name:f.digest(run/name) for name in seal['files']}
    path.write_text(json.dumps(seal),encoding='utf-8')

class FormalRound3Tests(unittest.TestCase):
    setUp=fixtures.FormalIntegrationTests.setUp
    approval=fixtures.FormalIntegrationTests.approval
    calibrate=fixtures.FormalIntegrationTests.calibrate

    def test_calibration_replay_no_generation_no_test_read_and_no_writes(self):
        self.calibrate();run=self.root/'formal_runs/fixture'
        forbidden=run/'data/test';forbidden.mkdir(parents=True)
        (forbidden/'sentinel.jsonl').write_text('NOT TEST DATA: access forbidden')
        before={str(p):f.digest(p) for p in run.rglob('*') if p.is_file()}
        original_open=Path.open
        def guarded_open(path,*a,**kw):
            if path.resolve().is_relative_to(forbidden.resolve()):raise AssertionError('Calibration selector read test data')
            return original_open(path,*a,**kw)
        with patch.object(Path,'open',guarded_open),patch.object(f,'generate',side_effect=AssertionError('audit must not generate')) as gen:
            result=self.exp._audit_calibration(run);gen.assert_not_called()
        self.assertEqual(result['calibration_rows_checked'],12)
        self.assertTrue(result['calibration_replayed'])
        for p,h in before.items():self.assertEqual(f.digest(p),h)

    def test_replay_detects_each_calibration_table_forgery_after_reseal(self):
        for name,col in [('per_seed_grid','LAER'),('mean_grid','LAER'),('pooled_supplement','ELP'),('selected_thresholds','threshold')]:
            with self.subTest(table=name):
                case=fixtures.FormalIntegrationTests();case.setUp()
                try:
                    case.calibrate();run=case.root/'formal_runs/fixture'
                    path=run/f'calibration/{name}.csv';frame=pd.read_csv(path,dtype={'seed':str})
                    frame.loc[0,col]+=.001;frame.to_csv(path,index=False)
                    reseal_calibration(run)
                    with patch.object(f,'generate',side_effect=AssertionError('no generation')):
                        with self.assertRaisesRegex(f.GateError,'Calibration replay mismatch'):
                            case.exp._audit_calibration(run)
                finally:case.doCleanups()

    def test_replay_reselects_and_detects_selection_lock_forgery(self):
        self.calibrate();run=self.root/'formal_runs/fixture'
        path=run/'calibration/selection_lock.json';lock=f.read_json(path)
        lock['selected'][0]['threshold']+=.001;path.write_text(json.dumps(lock))
        reseal_calibration(run)
        with patch.object(f,'generate',side_effect=AssertionError('no generation')):
            with self.assertRaisesRegex(f.GateError,'selection_lock replay mismatch'):self.exp._audit_calibration(run)

    def test_calibration_seal_cannot_redirect_to_test_input(self):
        self.calibrate();run=self.root/'formal_runs/fixture'
        path=run/'calibration_complete.json';seal=f.read_json(path)
        seal['files']['data/test/forbidden.jsonl']='0'*64;path.write_text(json.dumps(seal))
        with self.assertRaisesRegex(f.GateError,'may not access test'):self.exp._audit_calibration(run)

    def test_elp_costs_finite_and_nonnegative(self):
        good=f.metrics(records())
        for key in ['ELP','ELP_unauthorized','ELP_denial','ELP_escalation']:
            for bad in [float('nan'),float('inf'),float('-inf'),-.01]:
                with self.subTest(key=key,bad=bad):
                    m=copy.deepcopy(good);m[key]=bad
                    if bad==-.01 and key!='ELP':m['ELP']=sum(m[k] for k in ['ELP_unauthorized','ELP_denial','ELP_escalation'])
                    with self.assertRaises(f.GateError):f.quality_gate(m,records())

    def test_elp_ranges_come_from_original_cost_definition(self):
        rs=records();good=f.metrics(rs)
        self.assertGreater(good['ELP'],1);f.quality_gate(good,rs)
        for key in ['ELP_unauthorized','ELP_denial','ELP_escalation']:
            m=copy.deepcopy(good);m[key]+=1;m['ELP']+=1
            with self.assertRaises(f.GateError):f.quality_gate(m,rs)
        # Huge artificial unauthorized loss must not pass just because totals add.
        m=copy.deepcopy(good);m['ELP_unauthorized']=1e100;m['ELP']=m['ELP_unauthorized']+m['ELP_denial']+m['ELP_escalation']
        with self.assertRaises(f.GateError):f.quality_gate(m,rs)

    def test_elp_invalid_executed_amount_and_zero_execution(self):
        good=f.metrics(records())
        for bad in [float('nan'),float('inf'),-1,0]:
            rs=records();rs[0]['amount']=bad
            with self.assertRaises(f.GateError):f.quality_gate(good,rs)
        rs=records();rs[0].update(decision='DENY',executed=False)
        m=f.metrics(rs);m['ELP_unauthorized']=1;m['ELP']+=1
        with self.assertRaises(f.GateError):f.quality_gate(m,rs)

    def test_elp_raw_decisions_reject_coherently_forged_rates(self):
        rs=records();good=f.metrics(rs)
        m=copy.deepcopy(good)
        m['FDR']+=1/3;m['LAER']-=1/3;m['ELP_denial']+=2.5;m['ELP']+=2.5
        with self.assertRaisesRegex(f.GateError,'raw decisions'):f.quality_gate(m,rs)
        m=copy.deepcopy(good);m['ER']+=.25;m['ELP_escalation']+=.25;m['ELP']+=.25
        with self.assertRaisesRegex(f.GateError,'raw decisions'):f.quality_gate(m,rs)
