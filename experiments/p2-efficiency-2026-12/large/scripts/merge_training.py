"""Compare the phase reducer in real, short training passes, not just arrays."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib

from rank_pairs import case_text, solve
from screen import checksum


def study(binary, out):
    if out.exists():
        raise ValueError('new output required')
    report = dict(binary=checksum(binary), threads=1, cases=[])
    with TemporaryDirectory(dir=out.parent) as tmp:
        cfg = Path(tmp)/'game.toml'
        for game, boards, order in [('g3', 24, 'BA'), ('g3', 32, 'ABBA'), ('deep', 32, 'BAAB')]:
            raw = case_text(game).replace(f'\nboards = {8 if game == "g3" else 24}\n', f'\nboards = {boards}\n')
            raw = (raw.replace('first_pass_iterations = 8', 'first_pass_iterations = 2')
                   .replace('max_iterations = 24', 'max_iterations = 6')
                   .replace('check_every = 24', 'check_every = 6'))
            settings = tomllib.loads(raw)['solver']
            if settings['leaves']['boards'] != boards or settings['stop']['max_iterations'] > 6:
                raise ValueError('different workload')
            cfg.write_text(raw, encoding='utf8', newline='\n')
            item = dict(game=game, boards=boards, config=checksum(cfg), times=[])
            for arm in order:
                os.environ.pop('MERGE_HU', None)
                if arm == 'B':
                    os.environ['MERGE_HU'] = '1'
                hashes, times = solve(binary, cfg)
                if item.setdefault('output', hashes) != hashes:
                    raise ValueError('changed profile or evaluation')
                item['times'].append(dict(arm=arm, **times))
                print('MERGE_TRAINING', game, boards, arm, times, flush=True)
            report['cases'].append(item)
    with out.open('x', encoding='utf8') as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('out', type=Path)
    a = parser.parse_args()
    study(a.binary, a.out)
