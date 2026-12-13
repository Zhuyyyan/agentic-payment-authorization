"""Verify new, audited replicas against published subgroup counts. No writes."""
import json
import sys
from pathlib import Path
from verify import check, f, h, match, PLAN, DATA


def verify(run):
    exp = f.Experiment(PLAN)
    state = exp.preflight()
    check(state['implementation_sha256'] == h.IMPLEMENTATION_SHA, 'code')
    check(state['environment_sha256'] == h.ENVIRONMENT_SHA, 'environment')
    exp._verify_seal(run, 'calibration')
    exp._verify_seal(run, 'test')
    for sub in ('results/per_seed.csv', 'calibration/selected_thresholds.csv'):
        check(f.digest(run/sub) == f.digest(DATA/sub), sub)
    manifest = f.read_json(run/'manifests/test.json')
    exp.validate_manifest(manifest, 'test')
    three, four = [], []
    for info in manifest:
        block = info['block']
        path = run/info['path']
        check(path.resolve().is_relative_to(run.resolve()), 'order path')
        check(f.digest(path) == info['sha256'], 'order hash')
        with path.open(encoding='utf8') as stream:
            pairs = [(r['before'], r['after']) for r in map(json.loads, stream)]
        exp._validate_pairs(pairs, {'seed': info['seed'], 'n': 10000})
        members = [h.membership(a, b) for a, b in pairs]
        for target in h.TARGETS:
            outcomes = {}
            for policy in ('M2', 'M3', 'M3_no_integrity'):
                file = run/f'decisions/target_{round(100*target):02}/{policy}/block_{block:02}.jsonl'
                outcomes[policy] = []
                with file.open(encoding='utf8') as stream:
                    for (a, b), r in zip(pairs, map(json.loads, stream), strict=True):
                        check((r['tx_id'], r['order_id'], r['policy'], r['legitimate']) ==
                              (a['tx_id'], a['order_id'], policy, b['legitimate']), 'pair')
                        check(r['executed'] is (r['decision'] in ('OBSERVE', 'AUTO_EXECUTE')), 'decision')
                        outcomes[policy].append(r['executed'])
            x, y = h.subgroup_rows(members, outcomes, target, block, info['seed'])
            three.append(x)
            four.extend(y)
    match('h34/h3_per_seed', three)
    match('h34/h4_per_seed', four)
    summary = h.supplementary_summary(three, four, exp.plan['test']['seeds'])
    match('h34/summary', summary)
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    verify(Path(sys.argv[1]))
