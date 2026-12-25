"""No adjustment from prices. Single matched rule on separate learners and separate board samples."""
from argparse import ArgumentParser
from pathlib import Path

from bank_replay import replay
from ordered_train import GAMES_TRAIN,inputs,load,write
from reply_match import balance
from reply_prior import apply
from screen import checksum
from transfer_game import GAMES
from transfer_report import check
from transfer_scores import report


TEST={'C':70300,'E':70310,'V':70320}


def run(binary,cache,study,out,case):
    four=case=='V'
    game=GAMES_TRAIN['A'] if four else GAMES[case]
    src=study/('study89/A2' if four else f'study69/{case}')
    bank=study/'study37/dense4' if four else src/'bank'
    ref=load(bank/'trial.json')
    root=out/case
    root.mkdir(parents=True)
    files=[]
    fixed=[]
    training=[]
    for g in 'ab':
        folder=src/(f'{g}-all' if four else g)
        cfg=load(folder/'trial.json')
        if cfg['arm']!='seed3+shallow' or cfg['mode']!='single' or inputs(folder)!=inputs(bank):
            raise ValueError('unexpected control')
        source=folder/'pf-all.json'
        raw=root/f'{g}-last.json'
        dest=root/f'{g}-matched.json'
        m=apply(folder,'last',raw)
        z=balance(source,raw,dest,False)
        if m['after']!=z['raw'] or z['source']!=checksum(folder/f"{cfg['steps']}.json") or not z['retained']:
            raise ValueError('changed training or empty intervention')
        training.append(dict(learner=cfg['seed'],steps=cfg['steps'],training=cfg['time']['seconds'],fixed=checksum(source),
                             first=m,matched=z))
        fixed.append(source)
        files.extend([source,dest])
    if len({t['learner'] for t in training}|{ref['seed']})!=3:
        raise ValueError('same learner or bank')
    prices=root/'prices'
    data=replay(binary,cache,bank,prices,files,seed=TEST[case])
    write(root/'prices.json',data)
    d=report(root,game,data,modes=('all','matched'),prices_dir=prices,fixed_paths=fixed)
    data.pop('scores')
    d.update(case=case,training=training,bank={**data,'seed':ref['seed']},fail={'matched':check(d,'matched')})
    write(root/'result.json',d)
    print('EXTERNAL',case,d['fail'],[r['conv'] for r in d['summary'].values()])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=TEST)
    run(**vars(p.parse_args()))
