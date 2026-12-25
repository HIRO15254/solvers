"""Reuse two other training histories and the original 4- and 3-player independent replay panels."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

from bank_replay import replay
from ordered_report import validate
from ordered_train import inputs,load,write
from pure_horizon import SHORT,plan
from screen import checksum
from split_root import PARTS,_split,make
from transfer_scores import report


def compare(a,c):
    early=SHORT[c][0]
    src,dest,game,n,seed=plan(c)
    baseline=a.records/f'pure-horizon-{c}.json'
    ref=load(baseline)
    root=a.study/'study158'/c
    if a.stage=='make':
        root.mkdir(parents=True)
    bank=a.study/dest
    files=[]
    originals=[]
    training=[]
    for g,entry in zip('ab',ref['training'],strict=True):
        phases=[a.study/s.format(g) for s in (early,src)]
        x,y=[load(f/'trial.json') for f in phases]
        steps=entry['early']['steps']
        if (not x['steps']==steps<n or y['steps']!=n or entry['seed']!=y['seed'] or
                any(x[k]!=y[k] for k in ('prefix','arm','first','boards','seats','seed')) or
                any(inputs(f)!=inputs(bank) for f in phases) or
                len({checksum(f/'frozen-tables.bin') for f in phases})!=1 or
                [checksum(f/'pf-all.json') for f in phases]!=[entry['early']['before'],entry['pure']['source']]):
            raise ValueError('trajectory pairing')
        meta=root/f'{g}.json'
        if a.stage=='make':
            record=_split(phases,root,c,g,steps,n,y['seed'],checksum(baseline))
            write(meta,dict(record,first=steps,last=n))
        record=load(meta)
        paths=[root/f'{g}-{m}.json' for m in PARTS]
        if (record['seed']!=y['seed'] or record['source']!=checksum(baseline) or
                [record[m] for m in PARTS]!=[checksum(p) for p in paths]):
            raise ValueError('profile or evidence mismatch')
        training.append(record)
        files.extend(paths)
        originals.append(phases[1]/'pf-all.json')
    if a.stage=='make':
        return
    if ref['bank']['binary']!=checksum(a.binary) or ref['bank']['seed']!=load(bank/'trial.json')['seed']:
        raise ValueError('different evaluator')
    if a.stage=='grade':
        write(root/'prices.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=seed))
    prices=load(root/'prices.json')
    if (any(prices[k]!=ref['bank'][k] for k in ('threads','sha256','binary','eval_boards','eval_seed')) or
            prices['profiles']!=[checksum(f) for f in files]):
        raise ValueError('different independent bank')
    panel=report(root,game,prices,modes=PARTS,prices_dir=root/'prices',fixed_paths=originals)
    prices.pop('scores')
    for method in PARTS:
        for r,s in zip(panel['paired'][method],ref['paired']['all'],strict=True):
            for v,u in ((r,s),(r['other'],s['other'])):
                v['seat']={str(k):info for k,info in v['seat'].items()}
                for field in ('classes','weight'):
                    if {k:e[field] for k,e in v['seat'].items()}!={k:e[field] for k,e in u['seat'].items()}:
                        raise ValueError('different fixed hands')
    for key in ('paired','summary'):
        panel[key]['all']=ref[key]['all']
    panel.update(case=c,source=checksum(baseline),training=training,bank=dict(prices,seed=ref['bank']['seed']))
    validate(panel,seed)
    write(a.records/f'split-transfer-{c}.json',panel)
    for k in ('all',*PARTS):
        print('TRANSFER_SCORE',c,k,*[round(panel['summary'][k][f],7) for f in ('conv','held','absolute','bias','signed','other_abs','other_bias')],flush=True)


def original(a):
    with TemporaryDirectory(dir=a.study) as tmp:
        for c in 'BI':
            for g,ref in zip('ab',load(a.records/f'split-parts-{c}.json'),strict=True):
                out=Path(tmp)/c/g
                out.mkdir(parents=True)
                rec=make(a,c,g,out)
                if any(rec[k]!=v for k,v in ref.items() if k!='seconds'):
                    raise ValueError('original study changed')
    print('ORIGINAL_PROFILES_IDENTICAL')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('make','grade','saved'))
    p.add_argument('cases',nargs='+',choices=SHORT)
    a=p.parse_args()
    if a.stage=='make':
        original(a)
    for c in a.cases:
        compare(a,c)
