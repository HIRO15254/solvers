"""Price opening-only and response-only profiles between the two sign-matching controls."""
from argparse import ArgumentParser
from pathlib import Path

from bank_replay import replay
from ordered_report import validate
from ordered_train import load,write
from overlay_inversions import store
from pure_horizon import ORDER,plan
from screen import checksum
from sync_report import opener
from transfer_loss import price_rows,split
from transfer_scores import cohort,measure,report


CROSS=('open','reply')
MODES=('both',*CROSS,'sign')
KEYS=('conv','held','absolute','signed','bias','other_abs','other_bias')


def cross(before,after,paths):
    x,y=load(before),load(after)
    moved=dict(open=0,reply=0)
    for u,v in zip(x['nodes'],y['nodes'],strict=True):
        if any(u[k]!=v[k] for k in ('actions','path','actor')):
            raise ValueError('different game')
        if u['probabilities']==v['probabilities']:
            continue
        if opener(u):
            u['probabilities'],v['probabilities']=v['probabilities'],u['probabilities']
            moved['open']+=1
        else:
            moved['reply']+=1
    if not min(moved.values()):
        raise ValueError('expected both changes')
    return dict(moved=moved,open=store(x,paths[0]),reply=store(y,paths[1]))


def parts(values):
    x,a,b,y=values
    return dict(open=((a-x)+(y-b))/2,reply=((b-x)+(y-a))/2,total=y-x,interaction=y-a-b+x)


def local(a,root,game,data,fixed):
    # HU classifications can depend on reach. Changing only the opener can
    # therefore change its quoted action EV even against the same PF replies.
    targets=[cohort(p,f'raise-to:{game.opening}') for p in fixed]
    saved={}
    for k,folder in [('both',a.study/f'study107/{a.case}'),('sign',a.study/f'study128/{a.case}'),('open',root),('reply',root)]:
        ids=load(folder/'prices.json')['profiles']
        saved[k]=(folder,ids)
    panels=[]
    first=0 if game.seats==3 else 3
    for j,sample in enumerate(data['paired']['both']):
        i,seed=sample['learner'],sample['draw']
        g='ab'[i]
        quotes={}
        for m,(folder,ids) in saved.items():
            k=ids.index(checksum(folder/f'{g}-{m}.json'))
            q=price_rows(folder/f'prices/control{k}-all-{seed}.jsonl.zst')
            row=data['paired'][m][j]
            for fixed_index,dst in ((i,row),(1-i,row['other'])):
                actual=measure(q,targets[fixed_index])
                if any(actual[h]!=dst[h] for h in ('signed','absolute','bias')):
                    raise ValueError('different archived opening prices')
            quotes[m]=q
        if any(quotes[x][s]['probabilities']!=quotes[y][s]['probabilities']
               for x,y in (('both','reply'),('open','sign')) for s in targets[i]):
            raise ValueError('unmatched RFI controls')
        result={}
        for start,end,last in (('both','open','sign'),('reply','sign','open')):
            p,q=quotes[start][first],quotes[end][first]
            gaps=[abs(y[1]-x[1]) for x,y in zip(p['ev'],q['ev'],strict=True)]
            if p['path'] or q['path'] or len(gaps)!=169 or any(x[0]!=0 for r in (p,q) for x in r['ev']):
                raise ValueError('not a root fold/open decision')
            result[start]=dict(max_ev=max(gaps),max_reach=max(abs(x-y) for x,y in zip(p['reach'],q['reach'],strict=True)),
                               fixed_ev=max(gaps[h] for h in targets[i][first][1]),
                               own=split(targets[i],[quotes[m] for m in (start,end,last)]),
                               other=split(targets[1-i],[quotes[m] for m in (start,end,last)]))
        panels.append(result)
    return panels


def run(a):
    c=a.case
    src,dest,game,steps,draw=plan(c)
    bank=a.study/dest
    root=a.out/c
    root.mkdir(parents=True,exist_ok=True)
    ref=a.records/f'long-exchange-{c}.json'
    z=load(ref)
    control=a.records/f'pure-horizon-{c}.json'
    before=load(control)
    if z['source']!=checksum(control) or checksum(a.binary)!=z['bank']['binary']:
        raise ValueError('different historical record')
    files=[]
    fixed=[]
    training=[]
    for g,t,b in zip('ab',z['training'],before['training'],strict=True):
        orig=a.study/src.format(g)/'pf-all.json'
        base=a.study/f'study107/{c}/{g}-both.json'
        target=a.study/f'study128/{c}/{g}-sign.json'
        if (checksum(orig)!=b['pure']['source'] or checksum(base)!=b['both']['after'] or checksum(target)!=t['sign']['sha'] or
                t['seed']!=b['seed'] or t['steps']!=steps):
            raise ValueError('different controls')
        fixed.append(orig)
        paths=[root/f'{g}-{m}.json' for m in CROSS]
        meta=root/f'{g}.json'
        if a.task=='grade':
            write(meta,dict(seed=t['seed'],steps=steps,**cross(base,target,paths)))
        r=load(meta)
        if r['seed']!=t['seed'] or [r[k] for k in CROSS]!=[checksum(p) for p in paths]:
            raise ValueError('different crossover')
        files.extend(paths)
        training.append(r)
    if a.task=='grade':
        prices=replay(a.binary,a.cache,bank,root/'prices',files,seed=draw)
        write(root/'prices.json',prices)
    else:
        prices=load(root/'prices.json')
    if any(prices[k]!=z['bank'][k] for k in ('threads','sha256','binary','eval_boards','eval_seed')) or prices['profiles']!=[checksum(f) for f in files]:
        raise ValueError('different pricing bank')
    out=report(root,game,prices,modes=CROSS,prices_dir=root/'prices',fixed_paths=fixed)
    prices.pop('scores')
    for m in CROSS:
        for r in out['paired'][m]:
            for v in (r,r['other']):
                v['seat']={str(s):u for s,u in v['seat'].items()}
    for k in ('summary','paired'):
        for m in ('both','sign','all'):
            out[k][m]=z[k][m]
    out.update(case=c,source=checksum(ref),training=training,bank=dict(prices,seed=z['bank']['seed']))
    validate(out,draw)
    splits={k:parts([out['summary'][m][k] for m in MODES]) for k in KEYS}
    for k,v in splits.items():
        if abs(v['open']+v['reply']-v['total'])>1e-12:
            raise ValueError('non-additive change')
        print('SIGN_ROLES',c,k,*(round(v[h],8) for h in ('open','reply','total','interaction')),flush=True)
    panels=local(a,root,game,out,fixed)
    print('ROOT_CHANGE',c,max(v[k]['max_ev'] for v in panels for k in v),flush=True)
    write(a.records/f'sign-roles-{c}.json',dict(out,parts=splits,local=panels))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=ORDER)
    p.add_argument('task',choices=('grade','score'))
    run(p.parse_args())
