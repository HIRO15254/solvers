"""Carry forward earlier action values using paired changes of a local HU solve."""
import argparse
import json
from pathlib import Path

import numpy as np

from paired_leaf import digest
from predict_calls import score


def paired_changes(cache, scores, raw):
    doc = json.loads(raw.read_bytes())
    source = json.loads(cache.read_bytes())
    evidence = json.loads(scores.read_bytes())
    origin, target = source['runs']
    proof, = (v for v in evidence['cases'] if v['report'] == digest(raw))
    if (proof['target'] != target['source'] or proof['sample'] != doc['sample'] or proof['line'] != doc['line']
            or origin['source']['config'] != target['source']['config']
            or any(evidence[k] != source[k] for k in ('t2', 'ranks', 'reader'))):
        raise ValueError('incompatible studies')
    old, = (r for r in origin['decisions'] if r['line'] == doc['line'])
    new, = (r for r in target['decisions'] if r['line'] == doc['line'])
    w = np.asarray(new['weight'])
    first = np.asarray(old['truth'])
    moved = first + (np.asarray(new['checkdown']) - old['checkdown'])
    values = {v['mode']: np.asarray(v['residual']) for v in doc['modes']}
    if any(v.shape != (doc['boards'], 169) or not np.isfinite(v).all() for v in values.values()):
        raise ValueError('bad per-board values')
    # Only the change due to joint HU updates is measured. The action values
    # from the source may come from a later snapshot than the available HU.
    shifts = {k: values[k] - values['original'] for k in ('short', 'eighth')}
    truth = np.asarray(new['truth'])
    result = dict(line=doc['line'], seats=doc['seats'], source=origin['source'], target=target['source'],
                  report=proof['report'], old=score(first, truth, w), transport=score(moved, truth, w), changes={})
    for k, boards in shifts.items():
        records = []
        for runouts in (boards, boards[::2], boards[1::2]):
            delta = runouts.mean(axis=0)
            level = float(w @ delta)
            se = float(np.std(runouts @ w, ddof=1) / np.sqrt(len(runouts)))
            records.append(dict(level=level, se=se, old=score(first+delta, truth, w),
                                transport=score(moved+delta, truth, w), common=score(first+level, truth, w),
                                relative=score(first+delta-level, truth, w)))
        result['changes'][k] = records
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--case', nargs=3, type=Path, action='append', required=True,
                   metavar=('SUBSET', 'SCORES', 'HU_REPORT'))
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    cases = [paired_changes(*row) for row in args.case]
    with args.out.open('x', encoding='utf8') as f:
        json.dump(dict(cases=cases), f, indent=2, allow_nan=False)
        f.write('\n')
