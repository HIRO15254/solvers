"""Held-out transfer of the fixed composition-only correction to two matched PF exports."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

from ahead_flow import DRAWS, paths
from closing_signal import candidate, checksum, load, replay, rows, targets, write


CASES = ('N3','F','N4')


def inputs(study,c,g):
    history=study/f'study69/F/{g}' if c=='F' else study/f'study132/{c}/{g}-base'
    folder=study/f'study150/{c}/{g}'
    full=folder/'pf-combined.json' if c=='F' else study/f'study149/{c}/{g}-full.json'
    return history,dict(base=folder/'pf-original.json',extra=folder/'pf-all.json',full=full)


def banks(study,c):
    _,game,primary=paths(study,c)
    options={'old':primary}
    if c!='F':
        options['new']=study/f'study147/{c}/bank'
    return game,options


def build(a,c):
    game,choices=banks(a.study,c)
    home=a.study/'study204'/c
    if not a.check:
        home.mkdir(parents=True)
    flow=load(a.records/f'ahead-flow-{c}.json')
    if checksum(a.binary)!=flow['bank']['binary'] or DRAWS[c]!=flow['bank']['eval_seed']:
        raise ValueError('different evaluator or draws')
    files=[]
    meta=[]
    for j,g in enumerate('ab'):
        source,pf=inputs(a.study,c,g)
        ref=load(a.records/f'full-next-{c}-{g}.json')
        cfg=load(source/'trial.json')
        seen=checksum(pf['base'])
        if (seen!=checksum(source/'pf-all.json') or seen!=ref['profiles']['all'] or
                cfg['steps']!=ref['steps'] or cfg['seed']!=ref['seed'] or
                checksum(pf['extra'])!=ref['profiles']['following'] or
                flow['bank']['profiles'][4*j:4*j+3:2]!=[seen,ref['profiles']['following']]):
            raise ValueError('different T or T+1')
        full=ref['out'] if c=='F' else load(a.records/f'pending-amount-{c}-old.json')['training'][j]['full']['profile']
        if full!=checksum(pf['full']) or ref['regular']<=0:
            raise ValueError('different combined profile or cost')
        trial=dict(seed=cfg['seed'],steps=cfg['steps'],training=cfg['time']['seconds'],step=ref['regular'],
                   fullCost=ref['total'],ref=checksum(a.records/f'full-next-{c}-{g}.json'),
                   signal=checksum(source/'training.jsonl.zst'),base=seen,full=full,extra=ref['profiles']['following'])
        for mode,origin in [('mix','base'),('joint','full')]:
            # Include history parsing and profile I/O. The recipe itself only reads final regret differences.
            dest=home/f'{g}-{mode}.json'
            start=perf_counter()
            doc=load(pf[origin])
            ids=targets(doc,game.seats)
            keep={tuple(doc['nodes'][i]['path']) for i in ids}
            data={tuple(r['path']):r for r in rows(source/'training.jsonl.zst') if tuple(r['path']) in keep}
            movement,kernel=candidate(doc,data,ids,'composition')
            encoded=json.dumps(doc,allow_nan=False,separators=(',',':')).encode()
            if not a.check:
                dest.write_bytes(encoded)
            elapsed=perf_counter()-start
            if dest.read_bytes()!=encoded or not any(v['add']>0 for v in movement):
                raise ValueError('incorrect export or no correction')
            files.append(dest)
            trial[mode]=dict(profile=checksum(dest),moved=movement,kernel=kernel,elapsed=elapsed)
        meta.append(trial)
    receipt=home/'timing.json'
    if not a.check:
        write(receipt,meta)
    else:
        for x,y in zip(meta,load(receipt),strict=True):
            for arm in ('mix','joint'):
                for item in (x,y):
                    if not item[arm].pop('elapsed')>item[arm].pop('kernel')>0:
                        raise ValueError('invalid export timer')
            if x!=y:
                raise ValueError('different exported strategies')
    for key,bank in choices.items():
        prices=home/f'{key}.json'
        before=flow['bank'] if key=='old' else load(a.records/f'pending-amount-{c}-new.json')['prices']
        if not a.check:
            write(prices,replay(a.binary,a.cache,bank,home/key,files,seed=DRAWS[c]))
        result=load(prices)
        if (any(result[f]!=before[f] for f in ('binary','eval_seed','eval_boards','threads','sha256')) or
                result['profiles']!=[checksum(f) for f in files] or len(result['scores'])!=8):
            raise ValueError('unmatched grading bank')
        print(c,key,round(result['wall'],2),flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('study','records','binary','cache'):
        p.add_argument(name,type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    for code in a.cases:
        build(a,code)
