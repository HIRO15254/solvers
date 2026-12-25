"""Reduce the complete repeated class means printed by strata.patch."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean, variance


def summarize(case):
    rows = case['means']
    if len(rows) != 3 * 169 or any(len(r) != 2 or any(len(x) != 16 for x in r) for r in rows):
        raise ValueError('expected 16 independent batches for each arm, seat and hand')
    if case['draws'] != len(rows) * 16 * 32:
        raise ValueError('inconsistent number of hero-conditioned deals')
    def by_group(group):
        vs = [mean(variance(row[i]) for row in group) for i in (0, 1)]
        # A scale check, not a statistical test of equal expected value.
        observed = mean((mean(a)-mean(b))**2 for a, b in group)
        return dict(variance=vs, ratio=vs[1]/vs[0], squared_gap=observed,
                    expected_squared_gap=sum(vs)/16)
    record = {k:v for k,v in case.items() if k != 'means'}
    record['all'] = by_group(rows)
    record['per_seat'] = [by_group(rows[i:i+169]) for i in range(0,len(rows),169)]
    record['variance_time_ratio'] = record['all']['ratio']*case['seconds'][1]/case['seconds'][0]
    return record


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('log', type=Path)
    p.add_argument('out', type=Path)
    args = p.parse_args()
    data = args.log.read_text(encoding='utf-8')
    records = [summarize(json.loads(line.split('STRATA ',1)[1]))
               for line in data.splitlines() if 'STRATA ' in line]
    if [r['case'] for r in records] != ['broad','tight'] or 'test result: ok. 1 passed' not in data:
        raise ValueError('expected a successful paired trial')
    patch = Path(__file__).with_suffix('.patch')
    report = dict(change=hashlib.sha256(patch.read_bytes()).hexdigest(),cases=records)
    args.out.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    for r in records:
        print(r['case'],r['all'],r['variance_time_ratio'],[v['ratio'] for v in r['per_seat']])


if __name__ == '__main__':
    main()
