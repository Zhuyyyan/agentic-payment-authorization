"""Integration fixtures only. No reserved formal seed may reach generate()."""
import copy
import csv
from datetime import datetime,timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.simulation import formal_experiment as f
from src.simulation.generator import generate as real_generate

PLAN=f.ROOT/'planning/formal_ecommerce_v1_20261210/formal_plan.json'
RESERVED={int(s) for split in ['calibration','test'] for s in f.read_json(PLAN)[split]['seeds']}

class FormalIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.path=self.root/'plan/formal_plan.json'
        self.path.parent.mkdir()
        self.plan=copy.deepcopy(f.read_json(PLAN))
        rows=[]
        for split,start in [('calibration',700001),('test',800001)]:
            seeds=[str(start+i) for i in range(3)]
            self.plan[split]=dict(seeds=seeds,n_per_seed=40,total=120)
            rows.extend(dict(split=split,block=i,seed=s,n=40,status='reserved_not_generated') for i,s in enumerate(seeds))
        f.save_csv(self.path.parent/'seed_registry.csv',rows)
        self.plan['seed_registry_sha256']=f.digest(self.path.parent/'seed_registry.csv')
        self.plan['grid']={'M2_full':[.025,.05],'M3':[.025,.05]}
        (self.root/'config.json').write_bytes((f.ROOT/'config.json').read_bytes())
        f.save_json(self.path.parent/'frozen_code_hashes.json',{'config.json':f.digest(self.root/'config.json')})
        f.save_json(self.path.parent/'seed_audit.json',dict(excluded_seed_or_literal_values=list(range(30))+[9000,9100]))
        f.save_json(self.path,self.plan)
        self.exp=f.Experiment(self.path,self.root,_fixture=True)
        self.called=[]
        def guarded(seed,n):
            self.assertNotIn(seed,RESERVED);self.assertIn(seed,range(700001,700004) if seed<800000 else range(800001,800004))
            self.assertEqual(n,40);self.called.append(seed)
            return real_generate(seed,n)
        self.mock=patch.object(f,'generate',side_effect=guarded).start();self.addCleanup(patch.stopall)

    def approval(self,stage='calibrate',run='fixture',lock=None,approved=True):
        state=self.exp.preflight()
        a=dict(stage=stage,run_id=run,plan_sha256=self.exp.plan_sha,implementation_sha256=state['implementation_sha256'],
            environment_sha256=state['environment_sha256'],approved=approved,approved_by='INTEGRATION_FIXTURE_NOT_HUMAN',approved_at=datetime.now(timezone.utc).isoformat())
        if lock:a['selection_lock_sha256']=lock
        path=self.root/f'approval_{len(list(self.root.glob("approval*")))}.json';f.save_json(path,a);return path

    def calibrate(self):
        return self.exp.calibrate('fixture',self.approval())['selection_lock_sha256']

    def test_preflight_never_generates(self):
        self.assertTrue(self.exp.preflight()['static_checks_passed']);self.mock.assert_not_called()
        self.assertFalse((self.root/'formal_runs').exists())

    def test_unapproved_calibration_never_generates(self):
        with self.assertRaises(f.GateError):self.exp.calibrate('fixture',None)
        with self.assertRaises(f.GateError):self.exp.calibrate('fixture',self.approval(approved=False))
        self.mock.assert_not_called();self.assertFalse((self.root/'formal_runs').exists())

    def test_calibration_accesses_only_calibration_split(self):
        self.calibrate();self.assertEqual(self.called,[700001,700002,700003])
        self.assertFalse((self.root/'formal_runs/fixture/data/test').exists())

    def test_test_requires_approval_and_exact_lock_hash(self):
        lock=self.calibrate();self.called.clear()
        with self.assertRaises(f.GateError):self.exp.test('fixture',None,lock)
        with self.assertRaises(f.GateError):self.exp.test('fixture',self.approval('test',lock=lock),'0'*64)
        with self.assertRaises(f.GateError):self.exp.test('fixture',self.approval('test',lock='1'*64),lock)
        self.assertEqual(self.called,[])
        self.assertFalse((self.root/'formal_runs/fixture/data/test').exists())

    def test_registry_tamper_and_reused_seed_rejected(self):
        registry=self.path.parent/'seed_registry.csv'
        registry.write_text(registry.read_text().replace('800001','700001'))
        with self.assertRaises(f.GateError):f.Experiment(self.path,self.root,_fixture=True)
        plan=copy.deepcopy(self.plan);plan['seed_registry_sha256']=f.digest(registry)
        plan['test']['seeds'][0]='700001';self.path.write_text(json.dumps(plan))
        with self.assertRaises(f.GateError):f.Experiment(self.path,self.root,_fixture=True)
        self.mock.assert_not_called()

    def test_reserved_seed_cannot_enter_fixture(self):
        registry=self.path.parent/'seed_registry.csv';s=str(next(iter(RESERVED)))
        registry.write_text(registry.read_text().replace('700001',s))
        plan=copy.deepcopy(self.plan);plan['calibration']['seeds'][0]=s;plan['seed_registry_sha256']=f.digest(registry)
        self.path.write_text(json.dumps(plan))
        with self.assertRaises(f.GateError):f.Experiment(self.path,self.root,_fixture=True)
        self.mock.assert_not_called()

    def test_source_config_drift_and_output_traversal_rejected(self):
        with self.assertRaises(f.GateError):self.exp.run_path('../outputs')
        (self.root/'config.json').write_text('{}')
        with self.assertRaises(f.GateError):self.exp.preflight()
        self.mock.assert_not_called()

    def test_calibration_artifact_tamper_blocks_test(self):
        lock=self.calibrate();self.called.clear()
        p=self.root/'formal_runs/fixture/calibration/per_seed_grid.csv'
        p.write_text(p.read_text()+'tamper')
        with self.assertRaises(f.GateError):self.exp.test('fixture',self.approval('test',lock=lock),lock)
        self.assertEqual(self.called,[])

    def test_end_to_end_metrics_pairing_statistics_and_audit(self):
        lock=self.calibrate()
        result=self.exp.test('fixture',self.approval('test',lock=lock),lock)
        self.assertEqual(result['test_orders'],120)
        self.assertEqual(result['logical_decisions'],120*6*2)
        self.assertEqual(self.called,[700001,700002,700003,800001,800002,800003])
        run=self.root/'formal_runs/fixture'
        import pandas as pd
        per=pd.read_csv(run/'results/per_seed.csv');self.assertEqual(len(per),36)
        self.assertTrue(set(f.METRICS+f.COUNTS)<=set(per.columns))
        for _,g in per.groupby(['target','block']):self.assertEqual(g.input_sha256.nunique(),1)
        summary=pd.read_csv(run/'results/summary.csv');contrasts=pd.read_csv(run/'results/paired_contrasts.csv')
        self.assertEqual(set(summary.metric),set(f.METRICS));self.assertEqual(set(contrasts.metric),set(f.METRICS))
        self.assertTrue(self.exp.audit('fixture')['audit_passed'])
        self.assertEqual(len(self.called),6)
        log=next((run/'decisions').rglob('*.jsonl'));log.write_text(log.read_text()+'tamper')
        with self.assertRaises(f.GateError):self.exp.audit('fixture')

    def test_exclusive_creation_preserves_existing_files(self):
        lock=self.calibrate();run=self.root/'formal_runs/fixture'
        before={str(p):f.digest(p) for p in run.rglob('*') if p.is_file()}
        with self.assertRaises(FileExistsError):self.exp.calibrate('fixture',self.approval())
        for p,h in before.items():self.assertEqual(f.digest(p),h)
        self.exp.test('fixture',self.approval('test',lock=lock),lock)
        self.called.clear()
        with self.assertRaises(FileExistsError):self.exp.test('fixture',self.approval('test',lock=lock),lock)
        self.assertEqual(self.called,[])

    def test_bootstrap_uses_paired_block_differences(self):
        a=f.interval([1,2,3],self.plan);b=f.interval([1,2,3],self.plan)
        self.assertEqual(a,b);self.assertEqual(f.interval([0,0,0],self.plan),(0,0,0))

    def test_thirty_block_bootstrap_matches_direct_calculation(self):
        import numpy as np
        values=np.arange(30,dtype=float)/100
        rng=np.random.default_rng(self.plan['statistics']['bootstrap_seed'])
        boot=values[rng.integers(0,30,(2000,30))].mean(axis=1)
        expected=(values.mean(),*np.quantile(boot,[.025,.975]))
        self.assertTrue(np.allclose(f.interval(values,self.plan),expected))

    def test_approval_bound_to_run_and_implementation(self):
        path=self.approval();a=f.read_json(path);a['implementation_sha256']='0'*64;path.write_text(json.dumps(a))
        with self.assertRaises(f.GateError):self.exp.calibrate('fixture',path)
        with self.assertRaises(f.GateError):self.exp.calibrate('different_run',self.approval())
        self.mock.assert_not_called()
