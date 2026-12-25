"""Cross-fit fixed ID sets across independent seeds. Interpolate scores only."""
import csv
from pathlib import Path
from statistics import mean
import sys

import rank_live_grade as grade


def score(path, judge):
    with path.open('rb') as panel:
        runs = grade.index(panel)
        for key, arms in sorted(runs.items()):
            game, seed, evaluation = key
            keys = sorted(k for k in runs if k[0] == game)
            other = keys[(keys.index(key)+1) % len(keys)]
            assert seed != other[1] and evaluation != other[2]
            ids, paths = {}, {}
            def nodes(cp):
                return grade.load_nodes(panel, cp, ids, paths)
            fixed = list(grade.frozen_cohort(nodes(runs[other]['native'][-1]), paths))
            a, b = (arms[k] for k in grade.ARMS)
            assert a[-1].t == b[-1].t
            native, rank = nodes(a[-1]), nodes(b[-1])
            target = min(a[-1].seconds, b[-1].seconds)
            slow = a if a[-1].seconds > b[-1].seconds else b
            lo = max((cp for cp in slow if cp.seconds <= target), key=lambda cp: cp.seconds)
            hi = min((cp for cp in slow if cp.seconds >= target), key=lambda cp: cp.seconds)
            f = (target-lo.seconds)/(hi.seconds-lo.seconds) if lo != hi else 0.
            def compare(cp):
                x = nodes(cp)
                return list(grade.compare_id(fixed, x if slow is a else native, x if slow is b else rank))
            lower, upper = compare(lo), compare(hi)
            finals = grade.compare_id(fixed,native,rank)
            for low, high, end in zip(lower,upper,finals,strict=True):
                assert low['group'] == high['group'] == end['group']
                assert low['weighting'] == high['weighting'] == end['weighting']
                if not end['positive_weight_paired_count']:
                    continue
                for r in (low, high, end):
                    assert r['mixed_count'] == r['paired_count'] and not r['unknown_weight_count']
                for mode in ('elapsed','iteration'):
                    row = dict(judge=judge,game=game,seed=seed,eval_seed=evaluation,cohort_seed=other[1],
                               match=mode,group=end['group'],weighting=end['weighting'],mixed=end['mixed_count'],
                               target_seconds=target if mode=='elapsed' else '',
                               slow_arm='native' if slow is a else 'rank',slow_lo=lo.t,slow_hi=hi.t,
                               native_final=a[-1].t, rank_final=b[-1].t)
                    for arm in grade.ARMS:
                        for metric in ('signed','abs','positive','negative','sign_bias'):
                            k = f'{arm}_{metric}'
                            row[k] = end[k] if mode=='iteration' else (1-f)*low[k]+f*high[k]
                    yield row


def main(root):
    rows = []
    for judge, filename in [('rank','panel.jsonl'),('native','native.jsonl')]:
        panel = root/filename
        grade.grade(panel, root/judge, True)
        rows.extend(score(panel,judge))
    with (root/'rank-crossfit.csv').open('w',encoding='utf-8',newline='') as stream:
        writer = csv.DictWriter(stream,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    for judge in grade.ARMS:
        for game in sorted({r['game'] for r in rows}):
            for kind in ('all','rfi','jam_call'):
                selected = [r for r in rows if (r['judge'],r['game'],r['match'],r['group'],r['weighting']) == (judge,game,'elapsed',kind,'reach')]
                if selected:
                    print(judge,game,kind,len(selected),'MAE/signed/positive', *[round(mean(r[arm+'_'+metric] for r in selected),6) for metric in ('abs','signed','positive') for arm in grade.ARMS])


if __name__ == '__main__':
    main(Path(sys.argv[1]))
