"""Check that separately trained opener blocks reconstruct a full cash solve."""
from argparse import ArgumentParser
import json
from pathlib import Path

from opener_replay import combine, load
from screen import checksum


def verify(root):
    base = load(root / 'full', 'result.json')
    count = base['seats'] - 1
    runs = []
    for block in [None, *range(count)]:
        folder = root / ('full' if block is None else str(block))
        state = load(folder, 'state.json')
        result = load(folder, 'result.json')
        if state['block'] != block or any(result[k] != base[k] for k in ('nodes','seats','seed','boards','t')):
            raise ValueError('different game, block or budget')
        if not state['pf'] or not state['hu'] or state['slots'] <= 0:
            raise ValueError('empty block')
        if (folder / 'cost.json').exists():
            result['cost'] = load(folder, 'cost.json')
        runs.append(dict(**state, **result))
    control, *parts = runs
    if control['slots'] != sum(r['slots'] for r in parts):
        raise ValueError('different allocation')
    for k in ('pf','hu'):
        whole = combine([control[k]])
        union = combine([r[k] for r in parts])
        if whole.keys() != union.keys():
            raise ValueError(f'{k} incomplete partition')
        changed = [z for z in whole if whole[z] != union[z]]
        if changed:
            raise ValueError(f'{k}: {len(changed)} changed, first node {changed[0]}')
    for whole, *split in zip(*(r['refresh'] for r in runs), strict=True):
        if any(s[0] != whole[0] for s in split) or any(sum(s[i] for s in split) != whole[i] for i in (1,2)):
            raise ValueError('different solved or fallback count')
    tapes = [root / f'{i}.tape' for i in range(count-1)]
    if any(p.stat().st_size <= 32 or (p.stat().st_size - 32) % (2*8*169*base['t']) for p in tapes):
        raise ValueError('invalid tape length')
    return dict(runs=runs, tapes=[dict(bytes=f.stat().st_size, hash=checksum(f)) for f in tapes],
                partition=max(r['slots'] for r in parts)/control['slots'],
                time_ratio=sum(r['training'] for r in parts)/control['training'])


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('--out', type=Path, required=True)
    a = p.parse_args()
    data = verify(a.root)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write('\n')
    print('ALL_OPENERS_EXACT', data['partition'], data['time_ratio'])
