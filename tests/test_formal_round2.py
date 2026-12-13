"""Second review: isolated fixtures only; no real approvals/formal seeds."""
import copy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import pandas as pd
import test_formal_experiment as fixtures
from src.simulation import formal_experiment as f
from src.simulation.generator import base
from src.authorization.policies import decide

class FormalRound2Tests(unittest.TestCase):
    setUp=fixtures.FormalIntegrationTests.setUp
    approval=fixtures.FormalIntegrationTests.approval
    calibrate=fixtures.FormalIntegrationTests.calibrate

    def test_exact_generator_schema_and_rejected_conflicts(self):
        row=next(x for x in self.exp.rows if x['split']=='calibration')
        pairs=f.generate(int(row['seed']),int(row['n']))
        self.exp._validate_pairs(pairs,row)
        for key,value in [('order_id','wrong'),('tx_id','wrong'),('payee_type','individual')]:
            bad=copy.deepcopy(pairs);bad[0][0][key]=value
            with self.assertRaises(f.GateError):self.exp._validate_pairs(bad,row)
        self.assertEqual(pairs[0][0]['tx_id'],'700001-0')
        self.assertEqual(pairs[0][0]['order_id'],'order-700001-0')
        self.assertIsNot(pairs[0][0]['order'],pairs[0][1]['order'])

    def test_disk_checks_are_stage_specific(self):
        self.assertEqual(self.exp.disk_required_bytes('audit'),0)
        production=copy.copy(self.exp);production.plan=copy.deepcopy(self.plan)
        production.plan['calibration']['total']=30000;production.plan['test']['total']=300000
        self.assertEqual(production.disk_required_bytes('calibrate'),2*1024**3)
        self.assertEqual(production.disk_required_bytes('test'),8*1024**3)
        with patch.object(f.shutil,'disk_usage',return_value=SimpleNamespace(free=0)):
            self.assertTrue(self.exp.preflight('audit')['static_checks_passed'])
            with self.assertRaises(f.GateError):self.exp.preflight('calibrate')
            with self.assertRaises(f.GateError):self.exp.preflight('test')
        self.mock.assert_not_called()

    def test_completed_audit_allowed_on_low_disk(self):
        lock=self.calibrate();self.exp.test('fixture',self.approval('test',lock=lock),lock)
        self.called.clear()
        with patch.object(f.shutil,'disk_usage',return_value=SimpleNamespace(free=1)):
            self.assertTrue(self.exp.audit('fixture')['audit_passed'])
        self.assertEqual(self.called,[])

    def test_quality_failures_stop_calibration_before_lock(self):
        original=f.metrics
        for field in ['LAER','ELP']:
            # Separate temporary roots prevent the first failure's persistent
            # seed claims from masking the second quality-gate failure.
            case=fixtures.FormalIntegrationTests()
            case.setUp()
            try:
                def broken(records,field=field):
                    m=original(records);m[field]+=.1;return m
                run='bad_'+field
                with patch.object(f,'metrics',side_effect=broken) as injected:
                    with self.assertRaisesRegex(f.GateError,'Denominator quality gate failed'):
                        case.exp.calibrate(run,case.approval(run=run))
                    self.assertGreater(injected.call_count,0)
                self.assertGreater(len(case.called),0)
                self.assertFalse((case.root/f'formal_runs/{run}/calibration_complete.json').exists())
            finally:
                case.doCleanups()

    def test_quality_failure_stops_test_and_audit_recomputes(self):
        lock=self.calibrate();original=f.metrics
        def broken(records):
            m=original(records);m['ELP']+=.1;return m
        with patch.object(f,'metrics',side_effect=broken):
            with self.assertRaises(f.GateError):self.exp.test('fixture',self.approval('test',lock=lock),lock)
        self.assertFalse((self.root/'formal_runs/fixture/test_complete.json').exists())

    def test_audit_recomputes_gate_even_with_valid_seals(self):
        lock=self.calibrate();self.exp.test('fixture',self.approval('test',lock=lock),lock)
        original=f.metrics
        def broken(records):
            m=original(records);m['LAER']+=.1;return m
        with patch.object(f,'metrics',side_effect=broken):
            with self.assertRaises(f.GateError):self.exp.audit('fixture')

    def test_false_denominator_file_rejected_after_reseal(self):
        lock=self.calibrate();self.exp.test('fixture',self.approval('test',lock=lock),lock)
        run=self.root/'formal_runs/fixture';path=run/'results/denominator_checks.csv'
        frame=pd.read_csv(path);frame.loc[0,'partition_ok']=False;frame.to_csv(path,index=False)
        # Deliberately bypass the simple file-seal check to test the quality gate.
        seal=run/'test_complete.json';obj=f.read_json(seal);obj['files'][str(path.relative_to(run))]=f.digest(path);seal.write_text(json.dumps(obj))
        with self.assertRaises(f.GateError):self.exp.audit('fixture')

    def test_threshold_mappings_and_or_rule(self):
        self.assertEqual(f.policy_options('M3',.4),{'thresholds':[.2,.4,.7]})
        self.assertEqual(f.policy_options('M2_full',.4),{'fixed':[.4]})
        for key,value in [('amount',40000),('novelty',.4),('consistency',.6),('velocity',.4),('environment',.4)]:
            x=base();x.update(amount=10000);x[key]=value
            self.assertEqual(decide(x,'M2_full',**f.policy_options('M2_full',.4))['decision'],'ESCALATE')
        x=base();x.update(amount=39000,novelty=.39,consistency=.61,velocity=.39,environment=.39)
        self.assertEqual(decide(x,'M2_full',fixed=[.4])['decision'],'AUTO_EXECUTE')

    def test_selection_objective_and_each_tie_break(self):
        def r(t,u,l,e):return dict(threshold=t,UAER=u,LAER=l,LER=e)
        cases=[([r(.2,.01,.6,.4),r(.3,.04,.8,.2),r(.4,.06,.9,.1)],.3),
               ([r(.2,.02,.8,.2),r(.3,.01,.8,.2)],.3),
               ([r(.2,.01,.8,.3),r(.3,.01,.8,.2)],.3),
               ([r(.3,.01,.8,.2),r(.2,.01,.8,.2)],.2)]
        for rows,expected in cases:self.assertEqual(f.choose_threshold(rows,.05)['threshold'],expected)
        self.assertIsNone(f.choose_threshold([r(.2,.06,.9,.1)],.05))

    def test_infeasible_calibration_never_uses_test_fallback(self):
        with patch.object(f,'choose_threshold',return_value=None):lock=self.calibrate()
        self.called.clear()
        with self.assertRaises(f.GateError):self.exp.test('fixture',self.approval('test',lock=lock),lock)
        self.assertEqual(self.called,[])
        self.assertFalse((self.root/'formal_runs/fixture/data/test').exists())

    def test_global_claims_prevent_reuse_under_different_run_id(self):
        self.calibrate();self.called.clear()
        with self.assertRaises(f.GateError):self.exp.calibrate('other_id',self.approval(run='other_id'))
        self.assertEqual(self.called,[])
        claim=f.read_json(self.root/'formal_runs/.seed_usage/700001.json')
        self.assertEqual(claim['run_id'],'fixture')

    def test_failed_start_does_not_release_seed_claims(self):
        with patch.object(f,'generate',side_effect=RuntimeError('fixture interrupted')):
            with self.assertRaises(RuntimeError):self.calibrate()
        self.called.clear()
        with self.assertRaises(f.GateError):self.exp.calibrate('retry_id',self.approval(run='retry_id'))
        self.assertEqual(self.called,[])

    def test_changed_seed_claim_owner_blocks_test(self):
        lock=self.calibrate();self.called.clear()
        path=self.root/'formal_runs/.seed_usage/700001.json'
        claim=f.read_json(path);claim['run_id']='another_run';path.write_text(json.dumps(claim))
        with self.assertRaises(f.GateError):self.exp.test('fixture',self.approval('test',lock=lock),lock)
        self.assertEqual(self.called,[])

    def test_audit_rejects_missing_block_after_reseal(self):
        lock=self.calibrate();self.exp.test('fixture',self.approval('test',lock=lock),lock)
        run=self.root/'formal_runs/fixture';path=run/'results/per_seed.csv'
        frame=pd.read_csv(path,dtype={'seed':str});frame[frame.block!=2].to_csv(path,index=False)
        seal=run/'test_complete.json';obj=f.read_json(seal);obj['files'][str(path.relative_to(run))]=f.digest(path);seal.write_text(json.dumps(obj))
        self.called.clear()
        with self.assertRaises(f.GateError):self.exp.audit('fixture')
        self.assertEqual(self.called,[])

    def test_formal_table_shapes_without_generating_orders(self):
        # Pure metric-row fixtures: 30 fake blocks, no formal seed values or orders.
        exp=copy.copy(self.exp);exp.plan=copy.deepcopy(self.plan)
        for split,start,n in [('calibration',1700001,1000),('test',1800001,10000)]:
            exp.plan[split]=dict(seeds=[str(start+i) for i in range(30)],n_per_seed=n,total=30*n)
        exp.plan['grid']={'M2_full':[round(i*.025,3) for i in range(1,40)],'M3':[round(i*.025,3) for i in range(1,28)]}
        def row(split,i,p):
            n=exp.plan[split]['n_per_seed']
            return dict(block=i,policy=p,seed=exp.plan[split]['seeds'][i],N=n,N_legitimate=n*7//10,N_unauthorized=n*3//10,N_legitimate_escalated=0,
                **{k:(1.0 if k in ['LAER','AC'] else 0.0) for k in f.METRICS})
        cal=[dict(row('calibration',i,p),threshold=t) for i in range(30) for p in ['M2_full','M3'] for t in exp.plan['grid'][p]]
        test=[dict(row('test',i,p),target=t) for t in [.05,.1] for i in range(30) for p in f.POLICIES]
        self.assertEqual(len(cal),1980);self.assertEqual(len(test),360)
        exp.validate_table(cal,'calibration');exp.validate_table(test,'test')
        for rows,split in [(cal,'calibration'),(test,'test')]:
            with self.assertRaises(f.GateError):exp.validate_table(rows[:-1],split)
            with self.assertRaises(f.GateError):exp.validate_table(rows+[rows[0]],split)
            bad=copy.deepcopy(rows);del bad[0]['ELP_denial']
            with self.assertRaises(f.GateError):exp.validate_table(bad,split)
        missing=[x for x in test if x['block']!=29]
        with self.assertRaises(f.GateError):exp.validate_table(missing,'test')
        self.mock.assert_not_called()
