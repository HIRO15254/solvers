"""Replicate first-only and full-path projection on two independent long-horizon panels."""
from argparse import ArgumentParser
from pathlib import Path

from long_bank import CASES,strategies
from mature_parts import score
from split_flow import NEW,checksum,constrain,load,write


def run(a,c):
    root=a.study/'study161'/c
    ref=a.records/f'split-parts-{c}.json'
    if a.stage!='make':
        if any(r['split']!=checksum(ref) for r in load(a.records/f'project-parts-{c}.json')):
            raise ValueError('wrong split source')
        score(a,c,root,'project',NEW)
        return
    root.mkdir(parents=True)
    original=load(a.records/f'long-bank-{c}.json')
    targets=strategies(a.study,c)
    records=[]
    for g,t in zip('ab',load(ref),strict=True):
        k=(240,g,'following')
        f=targets[k]
        q=a.study/'study157'/c/f'{g}-root.json'
        if original['profiles'][list(targets).index(k)]!=checksum(f) or checksum(q)!=t['root'] or t['learner']!=g:
            raise ValueError('changed strategy input')
        r=dict(learner=g,seed=t['seed'],source=t['source'],split=checksum(ref),original=checksum(f),proposal=checksum(q),costs={})
        for mode in NEW:
            meta=constrain(load(f),load(q),mode,root/f'{g}-{mode}.json')
            r[mode]=meta.pop('profile')
            r['costs'][mode]=meta
            print('TRANSFER_CONSTRAINT',c,g,mode,meta['rows'],meta['peak'],meta['before'],meta['after'],meta['seconds'],flush=True)
        records.append(r)
    write(a.records/f'project-parts-{c}.json',records)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('make','grade','saved'))
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
