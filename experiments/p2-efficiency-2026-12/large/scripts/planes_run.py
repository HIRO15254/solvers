"""Paired fixed-iteration identity and fixed-budget training with sync-planes.patch."""
from argparse import ArgumentParser
import os
from pathlib import Path

from sync_run import trial


# First pass, endpoint, boards/step, final-pass seconds. Clocks exclude evaluation.
LIMITS = {3: (8, 96, 8, 12), 4: (6, 56, 6, 17)}
SEEDS = {3: (136, 163), 4: (153, 181)}


def run(binary, root, seats, group):
    first, steps, boards, seconds = LIMITS[seats]
    if group in ('a', 'b'):
        seed = SEEDS[seats][group == 'b']
        arms = ['ref', 'planes'] if group == 'a' else ['planes', 'ref']
        for arm in arms:
            if arm == 'planes':
                os.environ['SYNC_PLANES'] = '1'
            else:
                os.environ.pop('SYNC_PLANES', None)
            trial(binary, root, f'{group}{seats}-{arm}', seats, steps, boards, 32, first, seed,
                  steps // 4, 'single', seconds=seconds)
    else:
        # The exact same binary without the cache grades both PF profiles.
        os.environ.pop('SYNC_PLANES', None)
        compare = [(f'{g}{seats}-{arm}', 'clock') for g in 'ab' for arm in ('ref', 'planes')]
        dense = group == 'dense'
        trial(binary, root, f'{group}{seats}', seats, 96 if seats == 3 else 48, boards, 48,
              first, 211 if dense else 199, 12, 'single', arm='base', compare=compare,
              eval_seed=32251 if dense else 32151, dense=dense)


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('root', type=Path)
    p.add_argument('seats', type=int, choices=LIMITS)
    p.add_argument('groups', nargs='+', choices=('a', 'b', 'frozen', 'dense'))
    args = p.parse_args()
    args.root.mkdir(exist_ok=True, parents=True)
    for group in args.groups:
        run(args.binary, args.root, args.seats, group)


if __name__ == '__main__':
    main()
