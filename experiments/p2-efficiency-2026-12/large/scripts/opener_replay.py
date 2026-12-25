"""Compare combined and split runs of the conditional three-seat cash solver."""
from argparse import ArgumentParser
import json
from pathlib import Path

from screen import checksum


def load(folder, name):
    return json.loads((folder / name).read_bytes())


def combine(parts):
    answer = {}
    for rows in parts:
        for z, value in rows:
            if z in answer:
                raise ValueError(f'duplicate branch: {z}')
            answer[z] = value
    return answer


def compare(folders):
    records = [load(f, 'result.json') for f in folders]
    full, entry, blinds = records
    if [s['part'] for s in records] != ['full', 'entry', 'blinds']:
        raise ValueError('need full, entry and blinds runs')
    for key in ('seats', 'seed', 'iteration', 'batch', 'nodes', 'focus', 'start'):
        if any(s[key] != full[key] for s in records):
            raise ValueError(f'unmatched {key}')
    if full['slots'] != entry['slots'] + blinds['slots'] or not min(s['slots'] for s in records):
        raise ValueError('invalid HU partition')
    for group in ('hu', 'pf'):
        if not all(s[group] for s in records) or combine([full[group]]) != combine([entry[group], blinds[group]]):
            raise ValueError(f'{group} accumulator mismatch')
    if (not full['refresh'] or blinds['refresh'] or
            [{k:v for k,v in r.items() if k != 'seconds'} for r in full['refresh']] !=
            [{k:v for k,v in r.items() if k != 'seconds'} for r in entry['refresh']]):
        raise ValueError('table refresh mismatch')
    t = full['iteration']
    saves = [i for i in range(1, t + 1) if i & (i - 1) == 0 or i % 50 == 0 or i == t]
    for i in saves:
        rows = [load(f, f'rows-{i}.json') for f in folders]
        def indexed(blocks):
            return combine([[(tuple(r['path']), r) for r in block] for block in blocks])
        if any(len(block) != len(r['pf']) for block, r in zip(rows, records, strict=True)):
            raise ValueError(f'incomplete saved decisions at {i}')
        if indexed(rows[:1]) != indexed(rows[1:]):
            raise ValueError(f'different PF profiles at {i}')
    tape = folders[1] / 'button.dat'
    root = min(rows[1], key=lambda r: len(r['path']))
    expected = 2 * 169 * 8 * len(root['actions']) * t
    if root['actor'] != 0 or root['actions'][0] != 'fold' or tape.stat().st_size != expected:
        raise ValueError('invalid BTN tape')
    for f, record in zip(folders, records, strict=True):
        if (f / 'cost.json').exists():
            record['cost'] = load(f, 'cost.json')
    return dict(runs=records, tape=checksum(tape), bytes=expected, saves=saves,
                partition=max(entry['slots'], blinds['slots']) / full['slots'],
                time_ratio=(entry['train'] + blinds['train']) / full['train'])


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('folders', type=Path, nargs=3)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    data = compare(a.folders)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write('\n')
    print('OPENER_MATCH', data['saves'], data['partition'], data['time_ratio'], flush=True)


if __name__ == '__main__':
    main()
