"""Read-only replay of archived test orders. Never generates or selects thresholds."""
import hashlib
import json
import sys
from pathlib import Path

from verify import PLAN, check, f, h, read, match


def replay(run):
    exp = f.Experiment(PLAN)
    state = exp.preflight()
    check(state['implementation_sha256'] == h.IMPLEMENTATION_SHA and
          state['environment_sha256'] == h.ENVIRONMENT_SHA, 'runtime')
    lock = run/'calibration/selection_lock.json'
    check(f.digest(lock) == h.SELECTION_SHA, 'historical selection lock')
    selected = {(s['target'], s['policy']): s['threshold'] for s in f.read_json(lock)['selected']}
    expected = read('results/per_seed')
    exp.validate_table(expected.to_dict('records'), 'test')
    three, four = [], []
    for row in exp.rows:
        if row['split'] != 'test':
            continue
        block = int(row['block'])
        raw = (run/f'data/test/block_{block:02}.jsonl').read_bytes()
        group = expected[expected.block == block]
        check(group.input_sha256.eq(hashlib.sha256(raw).hexdigest()).all(), 'order hash')
        pairs = [(r['before'], r['after']) for r in map(json.loads, raw.splitlines())]
        exp._validate_pairs(pairs, row)
        members = [h.membership(a, b) for a, b in pairs]
        for target in (.05, .10):
            executed = {}
            for policy in f.POLICIES:
                key = 'M3' if policy == 'M3_no_integrity' else policy
                opts = f.policy_options(key, selected[target, key]) if key in ('M3', 'M2_full') else {}
                records = [f.execute(a, b, policy, **opts) for a, b in pairs]
                path = run/f'decisions/target_{round(target*100):02}/{policy}/block_{block:02}.jsonl'
                with path.open(encoding='utf8') as stream:
                    for i, (actual, line) in enumerate(zip(records, stream, strict=True)):
                        check(actual == json.loads(line), (block, target, policy, i))
                metrics = f.metrics(records)
                f.quality_gate(metrics, records)
                saved = group[(group.policy == policy) & (group.target == target)].iloc[0]
                for name, value in metrics.items():
                    check(abs(saved[name] - value) < 1e-12, (block, target, policy, name))
                if policy in ('M3', 'M2', 'M3_no_integrity'):
                    executed[policy] = [r['executed'] for r in records]
            a, b = h.subgroup_rows(members, executed, target, block, row['seed'])
            three.append(a)
            four.extend(b)
        print('PASS block', block, flush=True)
    match('h34/h3_per_seed', three)
    match('h34/h4_per_seed', four)


if __name__ == '__main__':
    replay(Path(sys.argv[1]))
