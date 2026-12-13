"""B1 trust-root and approval validation failures; no formal seeds/orders."""
import copy
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import test_formal_experiment as fixtures
from src.simulation import formal_experiment as f

class TrustedManifestTests(unittest.TestCase):
    def failure_case(self,name,change):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);directory=root/'plan';directory.mkdir()
            source=f.ROOT/'planning/formal_ecommerce_v1_20261210'
            for n in ['formal_plan.json','seed_registry.csv','seed_audit.json','frozen_code_hashes.json']:
                shutil.copy2(source/n,directory/n)
            path=directory/name
            if change=='delete':path.unlink()  # isolated copied fixture, not frozen project file
            elif change=='clear':path.write_bytes(b'')
            else:
                obj=f.read_json(path)
                if change=='missing':obj.pop(next(iter(obj)))
                elif change=='extra':obj['src/unexpected.py']='0'*64
                elif name=='seed_audit.json':obj['excluded_seed_or_literal_values']=[]
                else:obj[next(iter(obj))]='0'*64
                path.write_text(json.dumps(obj),encoding='utf-8')
            with patch.object(f,'generate',side_effect=AssertionError('No orders allowed')) as gen, \
                 patch.object(f.Experiment,'_claim_seeds',side_effect=AssertionError('No seed claims allowed')) as claims:
                with self.assertRaisesRegex(f.GateError,'security manifest'):
                    f.Experiment(directory/'formal_plan.json',root).preflight()
                gen.assert_not_called();claims.assert_not_called()
            self.assertFalse((root/'formal_runs').exists())

    def test_seed_audit_modified(self):self.failure_case('seed_audit.json','modified')
    def test_seed_audit_empty(self):self.failure_case('seed_audit.json','clear')
    def test_seed_audit_missing(self):self.failure_case('seed_audit.json','delete')
    def test_frozen_manifest_modified(self):self.failure_case('frozen_code_hashes.json','modified')
    def test_frozen_manifest_empty(self):self.failure_case('frozen_code_hashes.json','clear')
    def test_frozen_manifest_missing_key(self):self.failure_case('frozen_code_hashes.json','missing')
    def test_frozen_manifest_missing_file(self):self.failure_case('frozen_code_hashes.json','delete')
    def test_frozen_manifest_extra_key(self):self.failure_case('frozen_code_hashes.json','extra')

    def test_key_set_gate_independent_of_sha_gate(self):
        # Only temporary copies and in-memory expected hashes change here.
        # Even a newly trusted digest cannot authorize a wrong key set.
        for change in ['missing','extra','empty_mapping']:
            with self.subTest(change=change),tempfile.TemporaryDirectory() as tmp:
                directory=Path(tmp);source=f.ROOT/'planning/formal_ecommerce_v1_20261210'
                for name in f.SECURITY_SHA:shutil.copy2(source/name,directory/name)
                path=directory/'frozen_code_hashes.json';obj=f.read_json(path)
                if change=='missing':obj.pop(next(iter(obj)))
                elif change=='extra':obj['src/unexpected.py']='0'*64
                else:obj={}
                path.write_text(json.dumps(obj))
                with patch.dict(f.SECURITY_SHA,{'frozen_code_hashes.json':f.digest(path)}),patch.object(f,'generate') as gen:
                    with self.assertRaises(f.GateError):f.verify_security_manifests(directory)
                    gen.assert_not_called()
                self.assertFalse((directory/'formal_runs').exists())

class ApprovalAndRecheckTests(unittest.TestCase):
    setUp=fixtures.FormalIntegrationTests.setUp

    def record(self):
        state=self.exp.preflight()
        return state,dict(approved=True,approved_by='IN_MEMORY_FIXTURE_ONLY',approved_at=datetime.now(timezone.utc).isoformat(),
            stage='calibrate',run_id='fixture',plan_sha256=self.exp.plan_sha,
            implementation_sha256=state['implementation_sha256'],environment_sha256=state['environment_sha256'])

    def reject(self,a,state):
        with patch.object(f,'read_json',return_value=a):
            with self.assertRaises(f.GateError):self.exp.approval('unused_fixture_path','calibrate','fixture',state)
        self.mock.assert_not_called();self.assertFalse((self.root/'formal_runs').exists())

    def test_approved_requires_boolean_true(self):
        state,a=self.record()
        for bad in [False,1,'true',None,{},[]]:
            self.reject(dict(a,approved=bad),state)

    def test_approver_requires_actual_nonempty_string(self):
        state,a=self.record()
        for bad in [None,True,1,{},[], '', ' \t\n']:
            self.reject(dict(a,approved_by=bad),state)

    def test_timestamp_requires_valid_timezone_and_not_future(self):
        state,a=self.record()
        for bad in [None,1,'','invalid','2026-12-10T10:00:00',(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()]:
            self.reject(dict(a,approved_at=bad),state)

    def test_approval_scope_remains_bound(self):
        state,a=self.record()
        for k in ['stage','run_id','plan_sha256','implementation_sha256','environment_sha256']:
            bad=copy.deepcopy(a);bad[k]='wrong';self.reject(bad,state)

    def test_manifest_rechecked_before_claim_and_generate(self):
        for name in ['seed_audit.json','frozen_code_hashes.json']:
            path=self.path.parent/name;original=path.read_bytes();path.write_bytes(b'')
            try:
                for operation in [lambda:self.exp.preflight(),lambda:self.exp._claim_seeds('fixture','calibration',{}),
                    lambda:self.exp._write_orders(self.root/'forbidden','calibration',self.exp.rows[0])]:
                    with self.assertRaises(f.GateError):operation()
                self.mock.assert_not_called();self.assertFalse((self.root/'formal_runs').exists())
            finally:path.write_bytes(original)  # restore only isolated test metadata

    def test_all_frozen_source_hashes_checked(self):
        (self.root/'config.json').write_text('{}')
        with self.assertRaisesRegex(f.GateError,'Frozen source drift'):self.exp.preflight()
        self.mock.assert_not_called();self.assertFalse((self.root/'formal_runs').exists())
