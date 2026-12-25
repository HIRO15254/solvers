"""Replace only a complete folds-to-SB policy, then check local vs full-game deltas."""
import argparse
import json
import os
from pathlib import Path

import numpy as np

from blind_focus import branch, match
from compare import Document
from panel import grade, gap
from screen import checksum


def join(base, snapshot, dest, seats):
    source = json.loads(snapshot.read_bytes())
    replacement = branch(source, seats)
    if len(source) != len(replacement):
        raise ValueError('row outside blind scope')
    prefix = ('fold',) * (seats - 2)
    old = []
    total = 0
    temp = dest.with_suffix('.part')
    if dest.exists():
        raise FileExistsError(dest)
    writer = temp.open('x', encoding='utf8')
    try:
        with writer as out, base.open(encoding='utf8') as stream:
            out.write('{"format":"p2-class-profile","version":1,"nodes":[')
            for node in Document(stream).nodes():
                path = tuple(node['path'])
                if path[:len(prefix)] == prefix:
                    old.append(node)
                    node = replacement[path[len(prefix):]]
                if total:
                    out.write(',')
                json.dump(node, out, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
                total += 1
            out.write(']}\n')
        match(branch(old, seats), replacement)
        with base.open(encoding='utf8') as left, temp.open(encoding='utf8') as right:
            for a, b in zip(Document(left).nodes(), Document(right).nodes(), strict=True):
                path = tuple(a['path'])
                expected = replacement[path[len(prefix):]] if path[:len(prefix)] == prefix else a
                if b != expected or any(a[k] != b[k] for k in ('actor', 'path', 'actions')):
                    raise ValueError('changed tree or unintended edit')
        temp.rename(dest)
    finally:
        temp.unlink(missing_ok=True)
    print('JOINED', total, len(old), flush=True)


def verify(a):
    arm = a.root / 'base'
    base = arm / '512.json'
    case, = [c for c in json.loads((a.root/'result.json').read_bytes())['cases'] if c['arm'] == 'base']
    if checksum(base) != case['points'][-1]['profile']:
        raise ValueError('wrong reference')
    os.environ.update(PANEL_TRAINING_SEEDS=f"{case['seed']}:{case['eval_seed']}", PANEL_VERIFY_FIRST='1')
    local = [json.loads(p.read_bytes()) for p in (a.before, a.after)]
    fields = ('value', 'value_a', 'value_b', 'gain', 'held_a_to_b', 'held_b_to_a')
    partial = np.zeros((2, 3, len(fields)))
    seed, boards = local[0]['eval_seed'], local[0]['boards']
    for i, doc in enumerate(local):
        if (doc['seats'], doc['iteration'], doc['updates'], doc['eval_seed'], doc['boards']) != (3, 0, 0, seed, boards):
            raise ValueError('not paired zero-update evaluations')
        rec = doc['scores'][0]
        if rec['fixed'] != 0 or [s['hero'] for s in rec['scores']] != [1, 2]:
            raise ValueError('expected own mapping and both blinds')
        for seat in rec['scores']:
            partial[i, seat['hero']] = [seat['value'], *seat['halves'], seat['gain'], *seat['held']]
    checkpoint = arm/'run/checkpoint.mwckpt'
    original, control, trial = grade(a.binary, checkpoint, [base, a.joined],
                                      ['--seed', str(seed), '--eval-boards', str(boards)])
    if gap(original, control) != 0:
        raise ValueError('ordinary replay mismatch')
    full = np.array([[[r[k] for k in fields] for r in sorted(d['seats'], key=lambda x: x['seat'])]
                     for d in (control, trial)])
    change = full[1] - full[0]
    short = partial[1] - partial[0]
    if not np.any(abs(change) > 1e-6):
        raise ValueError('ineffective replacement')
    np.testing.assert_allclose(change, short, atol=1e-10, rtol=0.)
    doc = dict(seed=seed, boards=boards, fields=fields, binary=checksum(a.binary),
               checkpoint=checksum(checkpoint), base=checksum(base), joined=checksum(a.joined),
               full=full.tolist(), partial=partial.tolist(), error=float(abs(change-short).max()))
    with a.out.open('x', encoding='utf8') as out:
        json.dump(doc, out, allow_nan=False, indent=2)
        out.write('\n')
    print('JOIN_EXACT', doc['error'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='mode', required=True)
    make = commands.add_parser('join')
    for name in ('base', 'snapshot', 'dest'):
        make.add_argument(name, type=Path)
    make.add_argument('--seats', type=int, required=True, choices=range(3, 10))
    check = commands.add_parser('verify')
    for name in ('binary', 'root', 'joined', 'before', 'after', 'out'):
        check.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.mode == 'join':
        join(args.base, args.snapshot, args.dest, args.seats)
    else:
        verify(args)
