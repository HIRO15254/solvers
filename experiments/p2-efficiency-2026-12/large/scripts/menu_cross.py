"""Swap the saved three-way provider only. No retraining, fingerprint changes or PF updates."""
from argparse import ArgumentParser
from pathlib import Path
import tomllib

from bank_replay import replay
from menu_transfer import SEEDS,checksum,load,write,paths
from triple_transfer import HU,MW


def matched(a,c):
    refs=[a.records/name for name in (f'split-rebank-{c}.json',f'menu-transfer-{c}.json')]
    prior,current=map(load,refs)
    banks=[a.study/d/c/'bank' for d in ('study147','study178')]
    _,_,selector=paths(a.study,c)
    files=[a.study/'study163'/c/g/f'pf-{suffix}.json' for g in 'ab' for suffix in ('all','first')]
    if (current['reference']!=checksum(refs[0]) or current['cohort']!=checksum(selector/'pf-all.json') or
            current['profiles']!=prior['bank']['profiles'] or [checksum(f) for f in files]!=current['profiles'] or
            checksum(a.binary)!=prior['bank']['binary'] or (current['seed'],current['draw'])!=SEEDS[c]):
        raise ValueError('mismatched menu sources')
    config=[]
    hashes=[prior['bank']['sha256'],current['bank']]
    for bank,receipt,labels in zip(banks,(prior,current),hashes,strict=True):
        if checksum(bank/'trial.json')!=receipt['trial'] or any(checksum(bank/k)!=v for k,v in labels.items()):
            raise ValueError('different source bank')
        text=tomllib.loads((bank/'input.toml').read_text(encoding='utf8'))
        script=text['tree']['script']
        text['tree']['script']=script[:script.index(HU)]+script[script.index(MW):]
        config.append(text)
    if (config[0]!=config[1] or hashes[0].keys()!=hashes[1].keys() or
            hashes[0]['frozen-tables.bin']==hashes[1]['frozen-tables.bin']):
        raise ValueError('different three-way rules or unchanged continuation')
    return banks,files,hashes,refs


def run(a,c):
    banks,files,hashes,refs=matched(a,c)
    base=load(refs[0])['bank']
    for i,mode in enumerate(('table','hu')):
        # The forward direction is cheap. Validate reverse additivity with
        # the first unmodified learner; do not impute the other three NCs.
        root=a.study/'study179'/c/mode
        bank=root/'bank'
        other='frozen-tables.bin'
        expected={**hashes[i],other:hashes[1-i][other]}
        profiles=files if i==0 else files[:1]
        if a.stage=='grade':
            bank.mkdir(parents=True)
            for name in (*expected,'trial.json'):
                (bank/name).hardlink_to(banks[1-i if name==other else i]/name)
        if (any(checksum(bank/name)!=v for name,v in expected.items()) or
                checksum(bank/'trial.json')!=checksum(banks[i]/'trial.json')):
            raise ValueError('changed more than the three-way table')
        if a.stage=='grade':
            write(root/'prices.json',replay(a.binary,a.cache,bank,root/'prices',profiles,seed=base['eval_seed']))
        grades=load(root/'prices.json')
        if (grades['sha256']!=expected or grades['profiles']!=base['profiles'][:len(profiles)] or
                any(grades[k]!=base[k] for k in ('binary','threads','eval_seed','eval_boards'))):
            raise ValueError('different evaluation inputs')
        for s in grades['scores']:
            ev=s['eval']
            if abs(sum(v['gain'] for v in ev['seats'])-ev['nash_conv'])>1e-9:
                raise ValueError('seat gains do not sum')
        print('CROSSOVER',c,mode,len(grades['scores']),round(grades['wall'],3),flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('stage',choices=('grade','check'))
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
