"""Continue the timing test on the same inputs. Use after planes_run.py, not a solver resume."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path

from planes_run import SEEDS
from sync_run import trial


def run(binary, root, group):
    if group in ('a', 'b'):
        old = json.loads((root/f'{group}4-ref'/'trial.json').read_bytes())
        os.environ['SYNC_PLANES'] = '1'
        trial(binary, root, f'{group}4-late', 4, 128, 6, 32, 6, SEEDS[4][group == 'b'],
              32, 'single', seconds=old['time']['seconds'])
    else:
        # Rebuild the two evaluation environments; check their bytes against the first study.
        os.environ.pop('SYNC_PLANES', None)
        dense = group == 'dense'
        policies = [(g+'4-ref', 'all') if arm == 'ref' else (g+'4-late', 'clock')
                    for g in 'ab' for arm in ('ref', 'late')]
        trial(binary, root, f'{group}4-late', 4, 48, 6, 48, 6, 211 if dense else 199,
              12, 'single', arm='base', compare=policies, eval_seed=32251 if dense else 32151,
              dense=dense)


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('root', type=Path)
    p.add_argument('groups', nargs='+', choices=('a', 'b', 'frozen', 'dense'))
    args = p.parse_args()
    for group in args.groups:
        run(args.binary, args.root, group)


if __name__ == '__main__':
    main()
