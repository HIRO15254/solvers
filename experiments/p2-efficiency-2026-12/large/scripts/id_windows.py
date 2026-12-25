"""Open minus Fold for identical nonblind seats, hands and weights at every comparison point."""
from argparse import ArgumentParser
from math import fsum,isfinite
from pathlib import Path
from statistics import mean

from compare import COMBOS,CLASSES
from held_train import load,write,checksum,rows

ARCHIVE=('study34/3-acc','study34/3-base','study34/3-long','study35/4-acc','study35/4-base','study35/4-long','sync-start34/6-long')
NORMAL=tuple(f'study190/N{n}/{g}/normal' for n in (3,4) for g in 'ab')
SEATS=('BTN','SB','BB','CO','HJ','UTG')


def rfi(path):
    out={}
    for r in rows(path):
        p=r['actor']
        if p in (1,2) or set(r['path'])-{'fold'}:
            continue
        if p in out or len(r['actions'])!=2 or r['actions'][0]!='fold' or not r['actions'][1].startswith('raise-to:'):
            raise ValueError('not single-size RFI')
        out[p]=r
    return out


def gap(pair):
    if pair is None or pair[0]!=0 or not isfinite(pair[1]):
        raise ValueError('undefined price or nonzero Fold')
    return pair[1]


def stats(hands,fn):
    pairs=[(h['w'],fn(h)) for h in hands]
    total=fsum(w for w,_ in pairs)
    def avg(f):
        return fsum(w*f(x) for w,x in pairs)/total
    return dict(signed=avg(float),absolute=avg(abs),positive=avg(lambda x:x>0),near=avg(lambda x:abs(x)<=.01))


def snapshot(root):
    meta=load(root/'trial.json')
    if checksum(root/'input.toml')!=meta['config']:
        raise ValueError('changed input')
    names=['all-all']
    if meta['mode']!='single':
        names+=['recent-all','all-recent','recent-recent']
    if meta['mode']=='full':
        names+=['recent-refreshed']
    sources={}
    def read(file):
        sources[file]=checksum(root/file)
        return rfi(root/file)
    train=read('training.jsonl.zst')
    if set(train)!=set(range(meta['seats']))-{1,2}:
        raise ValueError('missing nonblind seat')
    prices={name:[read(f"{name}-{meta['eval_seed']+j}.jsonl.zst") for j in (0,1)] for name in names}
    hands=[]
    for p,r in train.items():
        base=prices['all-all'][0][p]
        for name,draws in prices.items():
            for d in draws:
                if (d[p]['actions']!=r['actions'] or d[p]['path']!=r['path'] or
                        d[p]['probabilities']!=prices[name][0][p]['probabilities'] or
                        (name.startswith('all-') and d[p]['probabilities']!=base['probabilities'])):
                    raise ValueError('unpaired hands or strategies')
        for i,pair in enumerate(base['probabilities']):
            x=pair[1]
            if not .1<=x<=.9:
                continue
            v={name:[gap(d[p]['ev'][i]) for d in draws] for name,draws in prices.items()}
            hands.append(dict(actor=p,seat=SEATS[p],index=i,hand=CLASSES[i],p=x,w=COMBOS[i]*x*(1-x),
                              all=gap(r['all_ev'][i]),tail=gap(r['recent_ev'][i]),prices=v))
    if not hands:
        raise ValueError('empty fixed cohort')
    return dict(meta={k:meta[k] for k in ('seats','steps','window','boards','eval_boards','seed','eval_seed','arm','mode')},
                trial=checksum(root/'trial.json'),sources=sources,hands=hands)


def summarize(hands):
    out={k:stats(hands,lambda h:h[k]) for k in ('all','tail')}
    for k in hands[0]['prices']:
        out[k]=stats(hands,lambda h:mean(h['prices'][k]))
    out['drawGap']=stats(hands,lambda h:h['prices']['all-all'][0]-h['prices']['all-all'][1])
    out['displayDraws']=[stats(hands,lambda h:h['prices']['all-all'][i]) for i in range(2)]
    return out


def run(a):
    out={}
    for case in ARCHIVE+NORMAL:
        data=snapshot(a.study/case)
        hands=data.pop('hands')
        groups={'total':hands,**{seat:[h for h in hands if h['seat']==seat] for seat in sorted({h['seat'] for h in hands})}}
        data['metrics']={k:dict(n=len(v),**summarize(v)) for k,v in groups.items()}
        out[case]=data
        report=data['metrics']['total']
        print(case,len(hands),[(k,round(v['signed'],5),round(v['absolute'],5)) for k,v in report.items() if isinstance(v,dict)],flush=True)
    dest=a.records/'id-windows.json'
    if a.stage=='check':
        if out!=load(dest):
            raise ValueError('changed fixed cohort metrics')
    else:
        write(dest,out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('stage',choices=('collect','check'))
    run(p.parse_args())
