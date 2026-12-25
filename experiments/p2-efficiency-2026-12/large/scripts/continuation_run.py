"""Run with the sync-complete patch on top of the campaign's clock build."""
from argparse import ArgumentParser
from pathlib import Path

from sync_run import trial


ARMS = {'early':(16,16), 'more':(128,16), 'later':(16,64), 'both':(128,64)}
SEEDS = (136,163)


def cases(group):
    if group=='four':
        yield dict(case='complete4', seats=4, steps=40, boards=6, evaluation=32,
                   first=6, seed=153, window=10, mode='cross',complete=True)
    elif group=='identity':
        yield dict(case='identity', seats=3,steps=8,boards=4,evaluation=8,
                   first=4,seed=73,window=8,mode='cross',complete=True)
    elif group in ('a','b'):
        seed=SEEDS[group=='b']
        order=list(ARMS) if group=='a' else list(reversed(ARMS))
        for arm in order:
            samples,until=ARMS[arm]
            yield dict(case=f'{group}-{arm}',seats=3, steps=64,boards=8,evaluation=64,
                       first=8,seed=seed,window=16,seconds=18,mode='cross' if arm=='early' else 'single',
                       complete=arm=='early',value_deals=samples,refresh_until=until,table_experiment=True)
    else:
        # Compare exactly the same set of PF policies in two independent environments.
        compare=[(f'{g}-{arm}',policy) for g in ('a','b') for arm in ARMS for policy in ('clock','all')]
        compare.extend((g+'-early',p) for g in ('a','b') for p in ('recent','complete'))
        dense=group=='dense'
        yield dict(case=group,seats=3,steps=96,boards=8,evaluation=64,first=8,
                   seed=211 if dense else 199,eval_seed=32251 if dense else 32151,
                   window=24,mode='single',arm='base',dense=dense,compare=compare)


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('binary',type=Path)
    parser.add_argument('root',type=Path)
    parser.add_argument('groups',nargs='+',choices=('a','b','four','identity','frozen','dense'))
    args=parser.parse_args()
    args.root.mkdir(parents=True,exist_ok=True)
    for group in args.groups:
        for case in cases(group):
            trial(args.binary,args.root,**case)


if __name__=='__main__':
    main()
