"""Evaluate guidance/forgetting against the same fixed mix and independent PF cohorts."""
import argparse
import json
from pathlib import Path
from statistics import mean

from handoff_run import ARMS, CLOCKS, SEEDS
from planes_check import cohort
from planes_late_check import price
from screen import checksum
from sync_validate import check


def compare(root, records, n):
    steps, budget = CLOCKS[n]
    banks = [f'{kind}{n}-handoff' for kind in ('frozen', 'dense')]
    result = {bank: {} for bank in banks}
    if len({rec['binary'] for rec in records.values()}) != 1:
        raise ValueError('different builds')
    for bank, seed, ev in zip(banks, (199, 211), (34251, 34351), strict=True):
        r = records[bank]
        if (r['seed'], r['eval_seed'], r['dense'], r['arm'], r['eval_boards']) != (seed, ev, seed == 211, 'base', 32):
            raise ValueError('incorrect continuation')
        if r['compare'] != [[f'{g}{n}-{k}', 'clock'] for g in 'ab' for k in ARMS]:
            raise ValueError('incorrect comparison list')
    for g in 'ab':
        base = f'{g}{n}-ref'
        fixed = cohort(root, base)
        # Use the *other training seed's* reference set as a second, candidate-independent test.
        other = cohort(root, ('b' if g == 'a' else 'a')+f'{n}-ref')
        if not len(fixed) == len(other) == n-2:
            raise ValueError('missing seat')
        hashes = set()
        for arm, suffix in ARMS.items():
            case = f'{g}{n}-{arm}'
            r = records[case]
            if (r['arm'], r['seed'], r['steps'], r['clock']['budget']) != (
                    'seed3+shallow'+suffix, SEEDS[n][g == 'b'], steps, budget):
                raise ValueError('incorrect treatment or clock')
            if r['prefix'] != records[base]['prefix'] or r['config'] != records[base]['config']:
                raise ValueError('unpaired input')
            digest = checksum(root/case/'pf-clock.json')
            hashes.add(digest)
            for bank in banks:
                i = records[bank]['compare'].index([case, 'clock'])
                scores = price(root, records, bank, i, fixed, other)
                result[bank][case+'/clock'] = dict(steps=r['clock']['step'], budget=budget,
                    classes=sum(len(x[2]) for x in fixed.values()), sha256=digest, boards=scores)
        if len(hashes) != len(ARMS):
            raise ValueError('identical outputs from different arms')
    return result


def summarize(matched):
    summary = {}
    for arm in ARMS:
        rows = [x for bank in matched.values() for label, data in bank.items()
                if label.endswith('-'+arm+'/clock') for x in data['boards']]
        if len(rows) != 8:
            raise ValueError('incomplete factorial')
        summary[arm] = dict(conv=mean(x['conv'] for x in rows), held=mean(x['held'] for x in rows),
                            worst=mean(max(x['gains'].values()) for x in rows),
                            absolute=mean(x['absolute'] for x in rows), signed=mean(x['signed'] for x in rows),
                            seat_bias=mean(x['seat_bias'] for x in rows),
                            other=mean(x['initial']['absolute'] for x in rows))
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('report', type=Path)
    p.add_argument('out', type=Path)
    args = p.parse_args()
    records = json.loads(args.report.read_bytes())
    check(args.root, records)
    matched, stats = {}, {}
    for n in sorted({r['seats'] for r in records.values()}):
        scores = compare(args.root, records, n)
        matched.update(scores)
        stats[n] = summarize(scores)
        for arm, d in stats[n].items():
            print(n, arm, [records[f'{g}{n}-{arm}']['clock']['step'] for g in 'ab'],
                  {k: round(v, 5) for k, v in d.items()})
    args.out.write_text(json.dumps(dict(matched=matched, summary=stats), indent=1, allow_nan=False)+'\n',
                        encoding='utf-8')


if __name__ == '__main__':
    main()
