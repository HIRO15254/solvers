"""Measure routed PF reach inside both passes. Leave first construction unchanged."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib

from rank_pairs import case_text, solve
from screen import checksum


def compare(binary, out, game):
    if out.exists():
        raise FileExistsError(out)
    data = dict(binary=checksum(binary), threads=1, game=game, times=[])
    with TemporaryDirectory(dir=out.parent) as workspace:
        cfg = Path(workspace)/'game.toml'
        text = case_text(game)
        cfg.write_text(text, encoding='utf8', newline='\n')
        solver = tomllib.loads(text)['solver']
        ends = [solver['leaves']['first_pass_iterations'], solver['stop']['max_iterations']]
        if min(ends) < 2 or max(ends) > 6:
            raise ValueError('different horizon')
        data['config'] = checksum(cfg)
        for arm in 'ABBA':
            os.environ.pop('ROUTE_TRAIN', None)
            if arm == 'B':
                os.environ['ROUTE_TRAIN'] = '1'
            with TemporaryDirectory(dir=workspace) as root:
                os.environ['ROUTE_TIMES'] = root
                hashes, elapsed = solve(binary, cfg)
                timings = [json.loads((Path(root)/f'{i}.json').read_bytes()) for i in (1, 2)]
            if (data.setdefault('output', hashes) != hashes or not hashes['evaluations']
                    or not hashes['profiles'] or [t['t'] for t in timings] != ends
                    or any(t['mode'] != (arm == 'B') or t['time'] <= 0 for t in timings)):
                raise ValueError('strategy, score or execution mode mismatch')
            shape = [[t['seats'], t['nodes']] for t in timings]
            if data.setdefault('shape', shape) != shape:
                raise ValueError('different tree size')
            row = dict(arm=arm, reaches=sum(t['time'] for t in timings), **elapsed)
            data['times'].append(row)
            print('TRAIN_ROUTE', game, row, flush=True)
    with out.open('x', encoding='utf8') as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--game', choices=('h2', 'g3', 'g4i'), required=True)
    args = p.parse_args()
    compare(args.binary, args.out, args.game)
