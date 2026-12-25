"""Unmodified PF vs frozen redistribution on six-seat and long-run snapshots."""
import argparse
from dataclasses import replace
import json
from pathlib import Path

from bank_replay import replay
from ordered_train import inputs,load,write,GAMES_TRAIN
from policy_curve import transform
from screen import checksum
from transfer_game import GAMES
from transfer_report import check
from transfer_scores import report


# Training series, continuation, game, budget, seed for the first of two evaluations.
PLANS={
    'G':('study69/G/{}','study69/G/bank',GAMES['G'],32,69000),
    'B':('study82/B/{}','study69/B/bank',GAMES['B'],256,69010),
    'A':('study82/A/{}','study37/dense4',GAMES_TRAIN['A'],128,69020),
    'U':('study65/{}3-ref','study37/dense3',replace(GAMES['G'],seats=3),160,69030),
    'V':('study65/{}4-ref','study37/dense4',GAMES_TRAIN['A'],128,69040),
}


def run(binary,cache,study,out,code):
    src,target,game,steps,seed=PLANS[code]
    bank=study/target
    ref=load(bank/'trial.json')
    root=out/code
    root.mkdir(parents=True)
    files=[]
    fixed=[]
    training=[]
    for g in 'ab':
        folder=study/src.format(g)
        t=load(folder/'trial.json')
        f=folder/'pf-all.json'
        if (inputs(folder)!=inputs(bank) or t['seats']!=game.seats or t['steps']!=steps or
                checksum(folder/'input.toml')!=t['config'] or checksum(f)!=checksum(folder/f'{steps}.json')):
            raise ValueError('different input or checkpoint')
        pf=load(f)
        change=transform(pf,'redistribute')
        dest=root/f'{g}-adjusted.json'
        dest.write_text(json.dumps(pf,allow_nan=False,separators=(',',':')),encoding='utf-8')
        del pf
        files.extend([f,dest])
        fixed.append(f)
        training.append(dict(seed=t['seed'],arm=t['arm'],input=t['config'],steps=t['steps'],binary=t['binary'],
                             seconds=t['time']['seconds'],change=change,before=checksum(f),after=checksum(dest)))
    if len({ref['seed'],*(t['seed'] for t in training),seed,seed+1})!=5:
        raise ValueError('seed reused')
    write(root/'training.json',training)
    print('DEEP_INPUT',code,[t['change']['total'] for t in training],flush=True)
    prices=replay(binary,cache,bank,root/'prices',files,seed=seed)
    write(root/'prices.json',prices)
    result=report(root,game,prices,modes=('all','adjusted'),prices_dir=root/'prices',fixed_paths=fixed)
    prices.pop('scores')
    fail=check(result,'adjusted')
    result.update(code=code,bank={**prices,'seed':ref['seed']},training=training,fail=fail)
    write(root/'result.json',result)
    print('DEEP_SCORE',code,fail,[r['conv'] for r in result['summary'].values()],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','out'):
        parser.add_argument(key,type=Path)
    parser.add_argument('code',choices=PLANS)
    run(**vars(parser.parse_args()))
