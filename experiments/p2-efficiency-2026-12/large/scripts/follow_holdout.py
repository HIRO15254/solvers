"""Second continuation and new draws for the combined four-seat result, without tuning."""
from argparse import ArgumentParser
from pathlib import Path

from bank_replay import replay
from ordered_train import GAMES_TRAIN, load, write
from screen import checksum
from transfer_report import check
from transfer_scores import report


def run(binary,cache,banks,history,training,follow,output):
    a=load(training/'A/base.json')
    b=load(follow/'A/result.json')
    prior=load(history/'A/dense.json')
    bank=banks/'dense4'
    if b['source']!=checksum(training/'A/base.json') or any(checksum(bank/k)!=v for k,v in prior['bank']['sha256'].items()):
        raise ValueError('different sources')
    profiles=[]
    fixed=[]
    for i,g in enumerate('ab'):
        fixed.append(history/'A'/f'{g}-all'/'pf-all.json')
        plain=training/'A'/f'{g}-all'/'pf-clock.json'
        changed=follow/'A'/f'{g}-centered.json'
        r=a['training'][i]
        if (checksum(fixed[i])!=r['runs']['all']['sha256']['pf-all.json'] or
                checksum(plain)!=r['runs']['all']['strategy'] or checksum(changed)!=b['changes'][2*i+1]['after']):
            raise ValueError('mismatched strategies')
        profiles.extend((plain,changed))
    prices=replay(binary,cache,bank,output,profiles,seed=63020)
    write(output/'prices.json',prices)
    d=report(output,GAMES_TRAIN['A'],prices,modes=('all','combined'),prices_dir=output,fixed_paths=fixed)
    prices.pop('scores')
    d.update(bank={**prices,'seed':prior['bank']['seed']},source=checksum(follow/'A/result.json'),fail=check(d,'combined'))
    write(output/'result.json',d)
    print('HOLDOUT',d['fail'],d['summary'])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','banks','history','training','follow','output'):
        p.add_argument(k,type=Path)
    run(**vars(p.parse_args()))
