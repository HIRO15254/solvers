"""Hold the slope fixed and remove the mean pair flow under each original local range."""
from argparse import ArgumentParser
import json
from pathlib import Path

from bank_replay import replay
from curve_grade import SEEDS
from ordered_train import inputs,load,write
from policy_curve import transform
from screen import checksum
from sequence_run import GAMES_COMPARE
from transfer_game import GAMES
from transfer_report import check
from transfer_scores import report


CODES=(*SEEDS,'F')
MODES=('all','half','redistribute')


def run(binary,cache,banks,study,previous,out,code):
    new=code=='F'
    game=GAMES_COMPARE['A2'] if code=='A2' else GAMES[code]
    src=study/('study89' if code=='A2' else 'study69')/code
    bank=banks/('dense4' if code=='A2' else f'{code}/bank')
    ref=load(bank/'trial.json')
    source=previous/code/'result.json'
    prior=None if new else load(source)
    root=out/code
    root.mkdir(parents=True)
    modes=MODES if new else MODES[1:]
    files=[]
    fixed=[]
    training=[]
    for i,g in enumerate('ab'):
        folder=src/(f'{g}-all' if code=='A2' else g)
        tr=load(folder/'trial.json')
        f=folder/('pf-clock.json' if code=='A2' else 'pf-all.json')
        if inputs(folder)!=inputs(bank) or tr['seed']==ref['seed'] or tr['arm']!='seed3+shallow':
            raise ValueError('different game or duplicate source')
        control=folder/'pf-all.json'
        if new:
            if checksum(f)!=checksum(folder/f"{tr['steps']}.json"):
                raise ValueError('wrong endpoint')
            row=dict(seed=tr['seed'],input=tr['config'],steps=tr['steps'],seconds=tr['time']['seconds'],
                     limit=None,fixed=checksum(control),before=checksum(f))
            files.append(f)
        else:
            row={k:v for k,v in prior['training'][i].items() if k not in ('change','after')}
            if (row['seed'],row['input'],row['fixed'],row['before'])!=(tr['seed'],tr['config'],checksum(control),checksum(f)):
                raise ValueError('not the previous source')
        fixed.append(control)
        row['changes']={}
        for mode in MODES[1:]:
            pf=load(f)
            change=transform(pf,mode)
            dest=root/f'{g}-{mode}.json'
            dest.write_text(json.dumps(pf,allow_nan=False,separators=(',',':')),encoding='utf-8')
            files.append(dest)
            row['changes'][mode]=dict(**change,after=checksum(dest))
        training.append(row)
    seed=67000 if new else SEEDS[code]
    prices=replay(binary,cache,bank,root/'prices',files,seed=seed)
    write(root/'prices.json',prices)
    d=report(root,game,prices,modes=modes,prices_dir=root/'prices',fixed_paths=fixed)
    prices.pop('scores')
    if not new:
        if any(prices[k]!=prior['bank'][k] for k in ('sha256','binary','threads','eval_seed','eval_boards')):
            raise ValueError('not the same prices')
        for k in ('paired','summary'):
            d[k]['all']=prior[k]['all']
    fail={mode:check(d,mode) for mode in MODES[1:]}
    for m,reasons in fail.items():
        if any(x['limit'] is not None and x['seconds']+x['changes'][m]['seconds']>x['limit'] for x in training):
            reasons.append('時間超過')
    d.update(code=code,source=None if new else checksum(source),bank={**prices,'seed':ref['seed']},training=training,fail=fail)
    write(root/'result.json',d)
    print('BALANCE',code,fail,[d['summary'][k]['signed'] for k in MODES],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('binary','cache','banks','study','previous','out'):
        p.add_argument(name,type=Path)
    p.add_argument('code',choices=CODES)
    run(**vars(p.parse_args()))
