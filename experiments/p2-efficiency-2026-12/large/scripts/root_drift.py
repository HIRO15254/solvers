"""Replay two unchanged first-in portfolios and isolate reach-dependent HU strategy lookup."""
from argparse import ArgumentParser
import os
from pathlib import Path

import numpy as np

from bank_replay import replay
from compare import CLASSES
from ordered_train import load,write
from pure_horizon import plan
from screen import checksum
from sync_report import rows
from transfer_loss import price_rows


CASES=('Ab','Ba','Aa','Bb')


def raw(book,prices,s):
    arr=list(rows(book))
    labels=[tuple(t['path']) for t in arr]
    if not labels or len(set(labels))!=len(labels):
        raise ValueError('missing or duplicate terminal')
    w,m,v=[np.array([r[k] for r in arr]) for k in ('weight','mass','value')]
    if not (w.shape==m.shape==v.shape==(len(labels),169)) or (m<0).any() or not (w>0).all():
        raise ValueError('invalid reach')
    denom=(w*m).sum(axis=0)
    if (denom<=0).any():
        raise ValueError('undefined opening')
    factor=w/denom
    contribution=v*factor
    calculated=contribution.sum(axis=0)
    q=price_rows(prices)[s]
    original=np.array(q['ev'])[:,1]
    if (q['path'] or any(path[0]!=q['actions'][1] for path in labels) or
            not np.array_equal(calculated.astype(np.float32),original.astype(np.float32))):
        raise ValueError(('different root prices',max(abs(original-calculated))))
    hu=[j for j,r in enumerate(arr) if r['hu'] is not None]
    base=np.array([arr[j]['hu'][0] for j in hu])
    sample=np.array([arr[j]['hu'][1] for j in hu])
    if not hu or not all(s in arr[j]['active'] and len(arr[j]['active'])==2 for j in hu):
        raise ValueError('unexpected HU branch')
    return dict(w=w,m=m,v=v,hu=hu,labels=labels,active=[t['active'] for t in arr],contribution=contribution,
                opening=np.array(q['probabilities'])[:,1],
                base=base,sample=sample,raw=sample*factor[hu],original=original,price=calculated)


def compare(a,b,f,expected,classes):
    if any(a[k]!=q[k] for q in (b,f) for k in ('hu','labels','active')):
        raise ValueError('different terminal actions')
    hu=a['hu']
    rest=np.ones(len(a['labels']),dtype=bool)
    rest[hu]=False
    for q in (b,f):
        if (any(not np.array_equal(a[k],q[k]) for k in ('w','m','base')) or not np.array_equal(a['v'][rest],q['v'][rest])):
            raise ValueError('changed follow-up, conditional mass or non-HU payoff')
    if not all(np.array_equal(a[k],f[k]) for k in ('v','original','sample')):
        raise ValueError('residual after fixing HU choice of bucket')
    play=b['raw']-a['raw']
    total=b['contribution'][hu]-a['contribution'][hu]
    regression=total-play
    if abs(total.sum(axis=0)-(b['price']-a['price'])).max()>1e-11:
        raise ValueError('unexplained action value movement')
    shift=b['original']-a['original']
    if abs(shift).max()!=expected['max_ev'] or abs(shift[classes]).max()!=expected['fixed_ev']:
        raise ValueError('different historical peak')
    largest=int(abs(shift).argmax())
    if not np.array_equal(b['opening'],f['opening']) or np.array_equal(a['opening'],b['opening']):
        raise ValueError('wrong experimental control')
    effects=[]
    for j,k in enumerate(hu):
        effects.append(dict(path=a['labels'][k],active=a['active'][k],play=float(play[j,largest]),
                            regression=float(regression[j,largest]),total=float(total[j,largest]),peak=float(abs(total[j]).max())))
    effects.sort(key=lambda t:-abs(t['total']))
    return dict(terminals=len(a['labels']),hu=len(hu),moved=int(np.count_nonzero(shift)),fixed_count=len(classes),
                fixed_moved=int(np.count_nonzero(shift[classes])),fixed_peak=float(abs(shift[classes]).max()),
                worst=CLASSES[largest],fixed=largest in classes,old=float(a['original'][largest]),new=float(b['original'][largest]),
                p_old=float(a['opening'][largest]),p_new=float(b['opening'][largest]),
                unchanged_moved=int(np.count_nonzero((a['opening']==b['opening'])&(shift!=0))),
                held=float(f['original'][largest]),peak=float(abs(shift).max()),play=float(play[:,largest].sum()),
                regression=float(regression[:,largest].sum()),branches=effects,
                rounding=max(float(abs(q['original']-q['price']).max()) for q in (a,b)),
                direct_max=float(abs(play.sum(axis=0)).max()),regression_max=float(abs(regression.sum(axis=0)).max()),
                residual=float(abs(f['price']-a['price']).max()))


def run(a):
    c,g=a.case
    i='ab'.index(g)
    _,dest,game,_,draw=plan(c)
    root=a.out/a.case
    ref=a.records/f'sign-roles-{c}.json'
    source=load(ref)
    bank=a.study/dest
    before=a.study/f'study107/{c}'
    after=a.study/f'study129/{c}'
    pair=[before/f'{g}-both.json',after/f'{g}-open.json']
    pilot=source['training'][i]
    if pilot['open']!=checksum(pair[1]):
        raise ValueError('different RFI profile')
    root.mkdir(parents=True,exist_ok=True)
    os.environ.pop('DRIFT_MAP',None)
    for mode,policies in (('native',pair),('locked',pair[1:])):
        if mode=='locked':
            os.environ['DRIFT_MAP']=str(pair[0])
        if a.task=='run':
            record=replay(a.binary,a.cache,bank,root/mode,policies,seed=draw)
            write(root/f'{mode}.json',record)
        else:
            record=load(root/f'{mode}.json')
        if (record['profiles']!=[checksum(q) for q in policies] or record['binary']!=checksum(a.binary) or
                any(record[k]!=source['bank'][k] for k in ('sha256','threads','eval_seed','eval_boards'))):
            raise ValueError('different continuation or replay')
    stats=load(root/'native.json')
    for k,folder in enumerate((before,after)):
        saved=load(folder/'prices.json')
        pos=saved['profiles'].index(checksum(pair[k]))
        for d in (0,1):
            x,y=stats['scores'][2*k+d]['eval'],saved['scores'][2*pos+d]['eval']
            x.pop('evaluation_seconds')
            y.pop('evaluation_seconds')
            if x!=y or checksum(root/f'native/control{k}-all-{draw+d}.jsonl.zst')!=checksum(folder/f'prices/control{pos}-all-{draw+d}.jsonl.zst'):
                raise ValueError('did not reproduce the archived independent score')
    results=[]
    previous=[]
    seat=0 if game.seats==3 else 3
    for d in (0,1):
        books=[raw(root/mode/f'root-{2*j+d}.jsonl.zst',root/mode/f'control{j}-all-{draw+d}.jsonl.zst',seat)
               for mode,j in (('native',0),('native',1),('locked',0))]
        fixed=source['paired']['both'][2*i+d]['seat'][str(seat)]['classes']
        t=compare(*books,source['local'][2*i+d]['both'],fixed)
        results.append(dict(draw=draw+d,**t))
        previous.append(books[1]['original']-books[0]['original'])
        print('DRIFT',a.case,draw+d,t['worst'],t['old'],t['new'],t['play'],t['regression'],t['residual'],t['branches'][0],flush=True)
    for d,t in enumerate(results):
        t['other_shift']=float(previous[1-d][CLASSES.index(t['worst'])])
    write(a.records/f'root-drift-{a.case}.json',dict(case=a.case,seed=pilot['seed'],source=checksum(ref),
          hash=checksum(a.binary),profiles=stats['profiles'],bank=source['bank']['seed'],boards=stats['eval_boards'],draws=results))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=CASES)
    p.add_argument('task',choices=('run','score'))
    run(p.parse_args())
