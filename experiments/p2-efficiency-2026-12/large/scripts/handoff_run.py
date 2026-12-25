"""2x2: pass-one PF guidance vs early forgetting. Use the sync-planes build."""
import argparse
import os
from pathlib import Path

from planes_run import LIMITS, SEEDS
from sync_run import trial


ARMS = {'ref': '', 'carry': '+launch=8', 'forget': '+warm', 'both': '+launch=8+warm'}
CLOCKS = {3: (80, 12), 4: (56, 22)}


def run(binary, root, n, group):
    first, _, boards, _ = LIMITS[n]
    steps, budget = CLOCKS[n]
    if group in ('a', 'b'):
        os.environ['SYNC_PLANES'] = '1'
        seed = SEEDS[n][group == 'b']
        for arm in (ARMS if group == 'a' else reversed(ARMS)):
            trial(binary, root, f'{group}{n}-{arm}', n, steps, boards, 16, first, seed,
                  steps//4, 'single', arm='seed3+shallow'+ARMS[arm], seconds=budget)
    else:
        os.environ.pop('SYNC_PLANES', None)
        dense = group == 'dense'
        # A single bank prices all candidates. Use fresh board draws, not training or prior grading draws.
        policies = [(f'{g}{n}-{arm}', 'clock') for g in 'ab' for arm in ARMS]
        trial(binary, root, f'{group}{n}-handoff', n, 96 if n == 3 else 48, boards, 32,
              first, 211 if dense else 199, 12, 'single', arm='base', compare=policies,
              eval_seed=34351 if dense else 34251, dense=dense)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('root', type=Path)
    p.add_argument('seats', type=int, choices=CLOCKS)
    p.add_argument('groups', nargs='+', choices=('a', 'b', 'frozen', 'dense'))
    args = p.parse_args()
    args.root.mkdir(parents=True, exist_ok=True)
    for group in args.groups:
        run(args.binary, args.root, args.seats, group)


if __name__ == '__main__':
    main()
