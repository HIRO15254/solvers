"""Independent 2.5/3bb pairs plus a six-seat challenge reusing a previously priced reference."""
from argparse import ArgumentParser
from dataclasses import asdict
import json
from pathlib import Path
from statistics import mean

import numpy as np

from anchor_score import ESTIMATORS
from bank_replay import replay
from ordered_train import inputs,load,write
from reduced_reply import propose
from screen import checksum
from sync_report import opener,rows
from transfer_game import GAMES,OPEN_PAIRS
from transfer_report import check
from transfer_scores import cohort,measure,report


DRAWS={'B':70600,'F':70610,'H':70620,'I':70630,'G':69000}
CASES=('B','J','F','K','H','L','I','G')


def six(records,folder,root,prices,fixed):
    # The six-player calibration file contains the same two draws, learner 1603 only.
    old=records/'anchor-G.json'
    ref=load(old)
    if any(prices[k]!=ref['bank'][k] for k in ('eval_seed','eval_boards','threads','sha256','binary')) or checksum(fixed[0])!=ref['bank']['profiles'][0]:
        raise ValueError('wrong six-player control or fits')
    locked=[cohort(path,'raise-to:3') for path in fixed]
    fits=[json.loads(line.split('ANCHOR ',1)[1]) for line in (root/'prices/stderr.log').read_text(encoding='utf-8').splitlines() if 'ANCHOR ' in line]
    data=[]
    for j,score in enumerate(prices['scores']):
        draw=score['seed']
        base,=[r for r in ref['results'] if r['profile']=='all' and r['learner']==0 and r['draw']==draw]
        table={r['actor']:r for r in rows(root/f'prices/control0-all-{draw}.jsonl.zst') if opener(r)}
        block=fits[j*6*len(ESTIMATORS):(j+1)*6*len(ESTIMATORS)]
        paired={}
        for method in ESTIMATORS:
            batch=[r for r in block if r['fit']==method]
            if [r['seat'] for r in batch]!=list(range(6)):
                raise ValueError('incomplete seat sampling')
            quotes={}
            for r,v in zip(batch,score['eval']['seats'],strict=True):
                if method=='lab' and (r['gain'],r['held'],r['value'])!=(v['gain'],v['held_gain'],v['value']):
                    raise ValueError('wrong reference evaluation')
                if r['open']:
                    entry,=r['open']
                    original=table[r['seat']]
                    ev=np.array(entry['ev']).reshape(169,2)
                    if original['path']!=entry['path'] or not np.isfinite(ev).all():
                        raise ValueError('mismatched open')
                    quotes[r['seat']]=dict(path=entry['path'],reach=original['reach'],ev=ev.tolist())
            a,b=(measure(quotes,h) for h in locked)
            adjusted=dict(conv=mean(x['gain'] for x in batch),held=mean(x['held'] for x in batch),
                          outside=sum(x['outside'] for x in batch),worst=max(abs(x['worst']['ev']) for x in batch),
                          absolute=a['absolute'],signed=a['signed'],bias=a['bias'],other_abs=b['absolute'],other_bias=b['bias'])
            paired[method]=dict(all={k:base['estimates'][method][k] for k in adjusted},pure=adjusted)
        data.append(dict(draw=draw,paired=paired))
    if len(fits)!=2*6*len(ESTIMATORS) or len(data)!=2:
        raise ValueError('unmatched six-player samples')
    return dict(recycled=checksum(old),draws=data,other_seed=load(folder/'b/trial.json')['seed'])


def run(binary,cache,study,records,out,case):
    game=GAMES[case]
    path=records/f'transfer-{case}.json'
    ref=load(path)
    if ref['game']!=asdict(game):
        raise ValueError('different game')
    src=study/'study69'/case
    bank=src/'bank'
    root=out/case
    root.mkdir(parents=True)
    fixed=[src/g/'pf-all.json' for g in 'ab']
    training=[]
    files=[]
    for g,prior,f in zip('ab',ref['training'],fixed,strict=True):
        folder=src/g
        cfg=load(folder/'trial.json')
        if (inputs(folder)!=inputs(bank) or checksum(f)!=prior['mass']['before'] or
                checksum(folder/'training.jsonl.zst')!=prior['mass']['signals'] or
                any(cfg[k]!=prior['training'][k] for k in ('seed','steps','config','prefix'))):
            raise ValueError('unexpected control or final state')
        if case=='G' and g=='b':
            continue
        dest=root/f'{g}-pure.json'
        meta=propose(folder,cfg['steps'],[dest],['pure'])['pure']
        if case!='G':
            files.append(f)
        files.append(dest)
        training.append(dict(seed=cfg['seed'],steps=cfg['steps'],meta=meta))
    seed=DRAWS[OPEN_PAIRS.get(case,case)]
    data=replay(binary,cache,bank,root/'prices',files,seed=seed)
    if (data['sha256']['input.toml']!=ref['bank']['config'] or data['eval_boards']!=ref['bank']['eval_boards'] or
            load(bank/'trial.json')['seed']!=ref['bank']['seed'] or len({ref['bank']['seed'],*(t['training']['seed'] for t in ref['training'])})!=3):
        raise ValueError('wrong continuation bank')
    write(root/'prices.json',data)
    if case=='G':
        d=six(records,src,root,data,fixed)
        print('SIX_COMPARE',[(m,[round(mean(x['paired'][m][k]['conv'] for x in d['draws']),7) for k in ('all','pure')]) for m in ESTIMATORS],flush=True)
    else:
        d=report(root,game,data,modes=('all','pure'),prices_dir=root/'prices',fixed_paths=fixed)
        d['fail']=check(d,'pure')
        print('OPEN_COMPARE',case,d['fail'],[round(x['conv'],7) for x in d['summary'].values()],flush=True)
    data.pop('scores')
    d.update(case=case,training=training,game=ref['game'],bank={**data,'seed':ref['bank']['seed']},source=checksum(path))
    write(root/'result.json',d)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=CASES)
    run(**vars(p.parse_args()))
