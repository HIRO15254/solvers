"""Restrict the negative-regret ramp to the branch after everyone folds to the blinds."""
import argparse
import json
import os
from pathlib import Path

from handoff_run import CLOCKS, LIMITS, SEEDS
from screen import checksum
from sync_run import trial


ARMS = {'ref':'seed3+shallow', 'blind':'seed3+shallow+blinds', 'sb':'seed3+shallow+sb', 'bb':'seed3+shallow+bb'}


def variants(split):
    return ('ref','sb','bb') if split else ('ref','blind')


def run(binary, original, root, n, g, split):
    first, _, boards, _ = LIMITS[n]
    steps, budget = CLOCKS[n]
    os.environ['SYNC_PLANES'] = '1'
    seed = SEEDS[n][g == 'b']
    order = variants(split)
    for arm in (order if g == 'a' else reversed(order)):
        trial(binary, root, f'{g}{n}-{arm}', n, steps, boards, 16, first, seed, steps//4, 'single',
              arm=ARMS[arm], seconds=budget)
    base = root/f'{g}{n}-ref'
    ref = original/base.name
    for file in ['pf-all.json', 'training.jsonl.zst', 'frozen-tables.bin', 'hu-all.bin.zst',
                 'all-all-20171.jsonl.zst','all-all-20172.jsonl.zst']:
        if checksum(ref/file)!=checksum(base/file):
            raise ValueError(f'baseline changed at {file}')
    for arm in order[1:]:
        compare(ref,base,root/f'{g}{n}-{arm}',first,n,g,arm)


def compare(ref,base,candidate,first,n,g,arm):
    for file in ('input.toml', f'prefix-{first}.json', 'frozen-tables.bin'):
        if checksum(ref/file)!=checksum(base/file) or checksum(ref/file)!=checksum(candidate/file):
            raise ValueError(f'unpaired {file}')
    def rows(d):
        return json.loads((d/'pf-all.json').read_bytes())['nodes']
    original = rows(base)
    change = 0
    for a,b in zip(original,rows(candidate),strict=True):
        if any(a[k]!=b[k] for k in ('path','actor','actions')):
            raise ValueError('changed menu')
        if a!=b:
            change+=1
            if a['path'][:n-2]!=['fold']*(n-2):
                raise ValueError('outside policy changed at common iteration')
    count, = [int(x.split()[1]) for x in (candidate/'stderr.log').read_text(encoding='utf-8').splitlines()
              if x.startswith('BLIND_ROWS ')]
    branch = [r for r in original if r['path'][:n-2]==['fold']*(n-2)]
    expected = sum(r['actor'] in {'sb':(1,), 'bb':(2,), 'blind':(1,2)}[arm] for r in branch)
    if not 0<change<=len(branch)==12 or not count==expected>0:
        raise ValueError('incomplete blind branch')
    print('PAIRED',g,n,arm,'discounted',count,'changed blind decisions',change,flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('original',type=Path)
    p.add_argument('root',type=Path)
    p.add_argument('g',choices=('a','b'))
    p.add_argument('seats',type=int,nargs='+',choices=CLOCKS)
    p.add_argument('--split',action='store_true')
    args=p.parse_args()
    args.root.mkdir(parents=True, exist_ok=True)
    for n in args.seats:
        run(args.binary,args.original,args.root,n,args.g,args.split)


if __name__=='__main__':
    main()
