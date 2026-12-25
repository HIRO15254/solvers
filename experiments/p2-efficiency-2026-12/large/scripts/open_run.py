"""Study a finite opening-loss floor. Never adjust the prices reported by the evaluator."""
import argparse
import json
import os
from pathlib import Path

from handoff_run import CLOCKS, LIMITS, SEEDS
from screen import checksum
from sync_run import trial


def treatments(revisit):
    base='seed3+shallow'
    return {'ref':base,'revisit':base+'+revisit'} if revisit else {'ref':base,'bound':base+'+bound-open'}


def schedule(n,holdout):
    if holdout:
        return {3:(128,18,(807,811)),4:(96,42,(823,827))}[n]
    return (*CLOCKS[n], SEEDS[n])


def run(binary, reference, out, n, g, revisit, holdout):
    arms=treatments(revisit)
    if revisit:
        os.environ['CHECK_REVISIT']='1'
    first, _, boards, _ = LIMITS[n]
    steps, budget, seeds = schedule(n,holdout)
    os.environ['SYNC_PLANES']='1'
    seed=seeds[g=='b']
    for arm in (arms if g=='a' else reversed(arms)):
        trial(binary,out,f'{g}{n}-{arm}',n,steps,boards,16,first,seed,steps//4,'single',
              arm=arms[arm],seconds=budget)
    orig=reference/f'{g}{n}-ref'
    base=out/orig.name
    test=out/f'{g}{n}-{next(reversed(arms))}'
    if holdout:
        # A longer run with different random streams has no prior control.
        import tomllib
        previous,now=[tomllib.loads((d/'input.toml').read_text(encoding='utf-8')) for d in (orig,base)]
        if any(previous[k]!=now[k] for k in ('tree','table','economics','ranges')):
            raise ValueError('holdout changed the game')
    else:
        for file in ('input.toml',f'prefix-{first}.json','pf-all.json','hu-all.bin.zst',
                     'training.jsonl.zst','frozen-tables.bin','all-all-20171.jsonl.zst','all-all-20172.jsonl.zst'):
            if checksum(orig/file)!=checksum(base/file):
                raise ValueError(f'control drift: {file}')
    for file in ('input.toml',f'prefix-{first}.json'):
        if checksum(base/file)!=checksum(test/file):
            raise ValueError(f'unpaired {file}')
    def nodes(d):
        return json.loads((d/'pf-all.json').read_bytes())['nodes']
    for a,b in zip(nodes(base),nodes(test),strict=True):
        if any(a[k]!=b[k] for k in ('actor','actions','path')):
            raise ValueError('tree changed')
    counts={}
    for line in (test/'stderr.log').read_text(encoding='utf-8').splitlines():
        if line.startswith('OPEN_BOUND '):
            _,t,p,hits=line.split()
            if (int(t),int(p)) in counts or not 0<=int(hits)<=169:
                raise ValueError('invalid counter')
            counts[int(t),int(p)]=int(hits)
    seats=set(range(n))-{1,2}
    if counts.keys()!={(t,p) for p in seats for t in range(1,17)}:
        raise ValueError('incomplete opening updates')
    detail={p:[counts[t,p] for t in range(1,17)] for p in sorted(seats)}
    if not sum(counts.values()) and checksum(base/'pf-all.json')!=checksum(test/'pf-all.json'):
        raise ValueError('unexplained change')
    (test/'hits.json').write_text(json.dumps(detail)+'\n', encoding='utf-8')
    print('PAIRED',n,g,detail,flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('binary','reference','out'):
        p.add_argument(name,type=Path)
    p.add_argument('g',choices=('a','b'))
    p.add_argument('seats',nargs='+',type=int,choices=CLOCKS)
    p.add_argument('--revisit',action='store_true')
    p.add_argument('--holdout',action='store_true')
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    for n in args.seats:
        run(args.binary,args.reference,args.out,n,args.g,args.revisit,args.holdout)


if __name__=='__main__':
    main()
