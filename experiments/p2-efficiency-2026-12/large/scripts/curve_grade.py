"""Measure generalization when all players simultaneously use the chosen polynomial update."""
from argparse import ArgumentParser
import json
from pathlib import Path

from bank_replay import replay
from ordered_train import inputs,load,write
from policy_curve import choose,transform
from screen import checksum
from sequence_run import GAMES_COMPARE
from transfer_game import GAMES
from transfer_report import check
from transfer_scores import report


SEEDS={'E':66000,'I':66010,'A2':66020}


def run(binary,cache,banks,study,out,code):
    screen=out/'curve.json'
    chosen=load(screen)
    mode=choose(chosen['results'])
    if mode is None or mode!=chosen['winner']:
        raise ValueError('no prequalified candidate')
    fresh=code=='A2'
    game=GAMES_COMPARE[code] if fresh else GAMES[code]
    src=study/('study89' if fresh else 'study69')/code
    bank=banks/('dense4' if fresh else f'{code}/bank')
    ref=load(bank/'trial.json')
    root=out/code
    root.mkdir(parents=True)
    files=[]
    fixed=[]
    training=[]
    for i,g in enumerate('ab'):
        folder=src/(f'{g}-all' if fresh else g)
        tr=load(folder/'trial.json')
        if inputs(folder)!=inputs(bank) or tr['seed']==ref['seed'] or tr['arm']!='seed3+shallow':
            raise ValueError('different game or correlated source')
        f=folder/('pf-clock.json' if fresh else 'pf-all.json')
        if fresh:
            prior=load(src/f'{g}.json')
            t=prior['runs']['all']
            if checksum(f)!=t['strategy']:
                raise ValueError('different 4-player clock')
            seconds,limit,steps=t['seconds'],prior['budget'],t['step']
        else:
            seconds,limit,steps=tr['time']['seconds'],None,tr['steps']
            if checksum(f)!=checksum(folder/f'{steps}.json'):
                raise ValueError('not an endpoint')
        pf=load(f)
        change=transform(pf,mode)
        target=root/f'{g}-curve.json'
        target.write_text(json.dumps(pf,allow_nan=False,separators=(',',':')),encoding='utf-8')
        files.extend((f,target))
        fixed.append(folder/'pf-all.json')
        training.append(dict(seed=tr['seed'],input=tr['config'],steps=steps,seconds=seconds,limit=limit,
                             fixed=checksum(fixed[-1]),before=checksum(f),after=checksum(target),change=change))
    if len(set(t['seed'] for t in training))!=2:
        raise ValueError('repeated training')
    scores=replay(binary,cache,bank,root/'prices',files,seed=SEEDS[code])
    write(root/'prices.json',scores)
    d=report(root,game,scores,modes=('all','curve'),prices_dir=root/'prices',fixed_paths=fixed)
    scores.pop('scores')
    fail=check(d,'curve')
    if any(t['limit'] is not None and t['seconds']+t['change']['seconds']>t['limit'] for t in training):
        fail.append('時間超過')
    d.update(code=code,source=checksum(screen),mode=mode,bank={**scores,'seed':ref['seed']},training=training,fail=fail)
    write(root/'result.json',d)
    print('CURVE_GRADE',code,fail,d['summary'],[t['change']['seconds'] for t in training],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('binary','cache','banks','study','out'):
        p.add_argument(name,type=Path)
    p.add_argument('code',choices=SEEDS)
    run(**vars(p.parse_args()))
