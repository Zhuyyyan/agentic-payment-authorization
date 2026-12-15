"""Read-only statistics replication and isolated synthetic smoke check."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from src.simulation import formal_experiment as f
from supplemental_analysis.h3_h4_v1 import postprocess as h

BASE = Path(__file__).resolve().parent
DATA = BASE / 'published'
PLAN = BASE / 'planning/formal_ecommerce_v1_20261210/formal_plan.json'


def check(ok, field):
    if not ok:
        raise ValueError(field)


def read(name):
    return pd.read_csv(DATA / (name + '.csv'), dtype={'seed': str}, float_precision='round_trip')


def match(name, rows):
    expected = read(name)
    actual = pd.DataFrame(rows)
    pd.testing.assert_frame_equal(expected, actual, check_dtype=False,
                                  rtol=1e-12, atol=1e-12, check_exact=False)
    print(name, len(actual), 'PASS')


def smoke(exp):
    seed = 700001
    check(str(seed) not in [r['seed'] for r in exp.rows], 'reserved seed')
    pairs = f.generate(seed, 128)
    for policy in f.POLICIES:
        opts = (f.policy_options('M3', .325) if policy in ('M3', 'M3_no_integrity')
                else f.policy_options('M2_full', .65) if policy == 'M2_full' else {})
        records = [f.execute(a, b, policy, **opts) for a, b in pairs]
        check([(r['tx_id'], r['order_id']) for r in records] ==
              [(a['tx_id'], a['order_id']) for a, b in pairs], 'pairing')
        f.quality_gate(f.metrics(records), records)
    print('PASS: 128 synthetic orders, six policies, no output files')


def stats(exp):
    cal = read('calibration/per_seed_grid')
    test = read('results/per_seed')
    exp.validate_table(cal.to_dict('records'), 'calibration')
    exp.validate_table(test.to_dict('records'), 'test')
    check(test.groupby('block').input_sha256.nunique().eq(1).all(), 'input pairing')
    locked = read('calibration/selected_thresholds')
    check(locked.threshold.tolist() == [.65, .325, .75, .375], 'threshold drift')
    for name, rows in zip(['summary', 'paired_contrasts', 'safety_checks', 'pooled_supplement'],
                          f.summarize(test.to_dict('records'), exp.plan)):
        match('results/' + name, rows)
    three, four = read('h34/h3_per_seed'), read('h34/h4_per_seed')
    for group in ('single', 'multiple'):
        three['delta_'+group] = (three['M3_executed_'+group] - three['M2_executed_'+group]) / three['U_'+group]
    three['contrast'] = three.delta_multiple - three.delta_single
    four['contrast'] = (four.M3_executed - four.M3_no_integrity_executed) / four.U_scope
    match('h34/h3_per_seed', three)
    match('h34/h4_per_seed', four)
    match('h34/summary', h.supplementary_summary(three.to_dict('records'),
          four.to_dict('records'), exp.plan['test']['seeds']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['smoke', 'stats', 'hashes'])
    mode = parser.parse_args().mode
    if mode == 'hashes':
        for line in (BASE/'SHA256SUMS').read_text('utf8').splitlines():
            sha, path = line.split('  ', 1)
            check(f.digest(BASE/path) == sha, path)
        print('PASS: SHA256SUMS')
    else:
        exp = f.Experiment(PLAN)
        state = exp.preflight()
        check(state['implementation_sha256'] == h.IMPLEMENTATION_SHA and
              state['environment_sha256'] == h.ENVIRONMENT_SHA, 'implementation/environment')
        (smoke if mode == 'smoke' else stats)(exp)
