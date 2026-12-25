"""Replay 2x2 grading choices without rerunning any solver or scoring new boards."""
from argparse import ArgumentParser
import json
from math import isfinite
from pathlib import Path
from statistics import mean, median

from extend_pair import WARM
from screen import checksum


# Index order: training seed first, continuation bank second. In each split,
# the two samples on the other side are not used to choose the direction.
SPLITS = {'one_seed': (0, 1), 'one_bank': (0, 2), 'diagonal': (0, 3)}


def compare(samples):
    if len(samples) != 4 or not all(isfinite(v) for v in samples):
        raise ValueError('expected four finite differences')
    out = {}
    for name, indices in SPLITS.items():
        a = mean(samples[i] for i in indices)
        b = mean(samples[i] for i in range(4) if i not in indices)
        out[name] = [a, b]
    return out


def score(pairs):
    errors = [abs(a-b) for a, b in pairs]
    opposite = [(a < 0) != (b < 0) for a, b in pairs]
    return dict(n=len(errors), disagree=sum(opposite), mean_abs=mean(errors),
                median_abs=median(errors), max_abs=max(errors),
                false_savings=sum(max(a,b) for (a,b), wrong in zip(pairs, opposite, strict=True) if wrong) / (2*len(pairs)))


def collect(paths, label):
    fixed = None
    samples = {}
    for path in paths:
        record = json.loads(path.read_bytes())
        banks = record['banks']
        if (len(banks) != 2 or record['boards'] != 64 or banks[0]['checkpoint'] == banks[1]['checkpoint']
                or any(b['replay_error'] != 0 for b in banks)):
            raise ValueError('need two verified 64-board panels')
        matrix = {}
        for bank, item in enumerate(banks):
            for r in item['rows']:
                if r['fraction'] != 1 or label not in r['labels']:
                    continue
                key = r['arm'], r['seed'], bank
                if key in matrix or (label == 'completed' and r['seconds'] > r['limit']):
                    raise ValueError('duplicate or invalid selection')
                matrix[key] = r
        seeds = sorted({s for _, s, _ in matrix})
        arms = sorted({a for a, _, _ in matrix})
        if len(seeds) != 2 or WARM not in arms or len(matrix) != len(arms)*4:
            raise ValueError('incomplete pairing')
        def rows(arm):
            result = [matrix[arm, s, b] for s in seeds for b in range(2)]
            for i in (0, 2):
                if any(result[i][k] != result[i+1][k] for k in ('t', 'profile', 'seconds', 'limit', 'config', 'native')):
                    raise ValueError('inconsistent continuation inputs')
            return result
        ref = rows(WARM)
        if any(r['t'] != 96 or r['seconds'] != r['limit'] for r in ref):
            raise ValueError('need the measured 96-step budget')
        identity = dict(binary=record['binary'], checkpoints=[b['checkpoint'] for b in banks],
                        control=[[r[k] for k in ('seed', 'profile', 'config', 'seconds')] for r in ref[::2]])
        if fixed is None:
            fixed = identity
        elif fixed != identity:
            raise ValueError('different paired reference')
        for arm in arms:
            if arm == WARM:
                continue
            trial = rows(arm)
            if any(x['config'] != y['config'] or x['limit'] != y['limit'] or
                   (label == 'horizon' and x['t'] != 96) for x, y in zip(trial, ref, strict=True)):
                raise ValueError('different game, time budget, or endpoint')
            key = tuple(r['profile'] for r in trial[::2])
            sample = samples.setdefault(key, dict(arms=set(), steps=[r['t'] for r in trial[::2]], draws={}))
            sample['arms'].add(arm)
            diff = {k:[v[k]-w[k] for v,w in zip(trial, ref, strict=True)] for k in ('conv', 'held', 'worst')}
            if sample['draws'].setdefault(record['seed'], diff) != diff:
                raise ValueError('nonreproducible repeated evaluation')
    result = []
    for pair, entry in sorted(samples.items()):
        draws = entry['draws']
        effect = {k:[mean(col) for col in zip(*(s[k] for s in draws.values()), strict=True)] for k in ('conv', 'held', 'worst')}
        result.append(dict(profiles=pair, arms=sorted(entry['arms']), steps=entry['steps'], panels=sorted(draws), effect=effect))
    if not result:
        raise ValueError('no paired candidates')
    summary = {}
    for k in result[0]['effect']:
        pieces = [compare(r['effect'][k]) for r in result]
        summary[k] = {name:score([p[name] for p in pieces]) for name in SPLITS}
    return dict(identity=fixed, summary=summary, cases=result)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('records',nargs='+',type=Path)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    sources={q.name:checksum(q) for q in args.records}
    if len(sources)!=len(args.records):
        raise ValueError('duplicate inputs')
    evidence=dict(sources=sources)
    for label in ('horizon','completed'):
        study=collect(args.records,label)
        evidence[label]=study
        for field, stats in study['summary'].items():
            print(label,field,len(study['cases']),[(n,s['disagree'],round(s['mean_abs'],6))for n,s in stats.items()])
    with args.out.open('x',encoding='utf8') as f:
        json.dump(evidence,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    main()
