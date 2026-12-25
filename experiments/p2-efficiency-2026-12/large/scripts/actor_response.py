"""Actor and opponent attribution of RFI EV changes, with a full reprice of each partial intervention."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from bank_replay import replay
from long_bank import CASES,checksum,load,select,setup,strategies,write
from sync_report import rows,weighted
from transfer_scores import measure


PARTS=('actor','others')
ARMS=('original',*PARTS,'all')


def swap(study,c,g,seat,out):
    src=load(study/'study151'/c/g/'pf-all.json')
    post=load(study/'study153'/c/f'{g}-balance.json')
    a,b=[],[]
    for x,y in zip(src['nodes'],post['nodes'],strict=True):
        if any(x[k]!=y[k] for k in ('actor','path','actions')):
            raise ValueError('different initial game')
        own=x['actor']==seat
        a.append(y if own else x)
        b.append(x if own else y)
    for part,nodes in zip(PARTS,(a,b),strict=True):
        if nodes==src['nodes'] or nodes==post['nodes']:
            raise ValueError('uninformative swap')
        write(out/f'{g}-{seat}-{part}.json',{**src,'nodes':nodes})


def effects(arm):
    own=arm['actor']-arm['original']
    other=arm['others']-arm['original']
    joint=arm['all']-arm['original']
    return dict(own=own,others=other,joint=joint,residual=joint-own-other)


def study(a,c):
    game,_,_=setup(a.study,c)
    base=a.study/'study152'/c/'bank'
    fixed=select(base,game)
    root=a.study/'study154'/c
    old=load(a.records/f'long-cross-{c}.json')
    after=load(a.records/f'mature-grade-{c}.json')
    meta=load(a.records/f'long-bank-{c}.json')
    exported=load(a.records/f'mature-parts-{c}.json')
    draw=meta['draw']
    refs=old['matrix']['240']['240']['240']['following']
    adjusted=after['panel']['balance']
    pf=strategies(a.study,c)
    pairs=[(g,s) for g in 'ab' for s in fixed]
    if (old['bank']!=checksum(a.records/f'long-bank-{c}.json') or after['source']!=checksum(a.records/f'long-cross-{c}.json') or
            meta['trial']!=checksum(base/'trial.json') or after['exports']!=checksum(a.records/f'mature-parts-{c}.json')):
        raise ValueError('changed controls')
    for i,g in enumerate('ab'):
        key=(240,g,'following')
        if (checksum(pf[key])!=meta['profiles'][list(pf).index(key)] or
                checksum(a.study/'study153'/c/f'{g}-balance.json')!=exported[i]['balance']):
            raise ValueError('changed controls')
    files=[root/f'{g}-{s}-{part}.json' for g,s in pairs for part in PARTS]
    if not a.saved:
        root.mkdir(parents=True)
        for g,s in pairs:
            swap(a.study,c,g,s,root)
        write(root/'prices.json',replay(a.binary,a.cache,base,root/'eval',files,seed=draw))
    prices=load(root/'prices.json')
    if (any(prices[k]!=after['prices'][k] for k in ('binary','threads','eval_seed','eval_boards','sha256')) or
            prices['binary']!=checksum(a.binary) or prices['profiles']!=[checksum(p) for p in files]):
        raise ValueError('different evaluation')
    nc={(s['name'],s['seed']):s['eval']['nash_conv']/game.seats for s in prices.pop('scores')}
    samples=[]
    for i,(g,s) in enumerate(pairs):
        learner='ab'.index(g)
        start=list(pf).index((240,g,'following'))
        paths=[(base,start),(root/'eval',2*i),(root/'eval',2*i+1),(a.study/'study153'/c/'prices',2*learner)]
        path,weights=fixed[s]
        for j in (0,1):
            seed=draw+j
            pre=refs[2*learner+j]
            post=adjusted[2*learner+j]
            points={}
            conv=dict(original=pre['conv'],all=post['conv'])
            for arm,(folder,n) in zip(ARMS,paths,strict=True):
                name=f'control{n}-all'
                node,=[r for r in rows(folder/f'{name}-{seed}.jsonl.zst') if r['path']==path]
                if node['actor']!=s or node['actions']!=['fold',f'raise-to:{game.opening}']:
                    raise ValueError('wrong RFI path')
                if points and node['probabilities']!=points['original']['probabilities']:
                    raise ValueError('changed Open frequency')
                if arm in PARTS:
                    conv[arm]=nc[name,seed]
                else:
                    control=pre if arm=='original' else post
                    if (control['draw']!=seed or control['learner']!=learner or
                            measure({s:node},{s:fixed[s]})['seat'][s]!=control['seat'][str(s)]):
                        raise ValueError('old prices did not match')
                points[arm]=node
            hands=[]
            for h,w in weights.items():
                v={arm:r['ev'][h][1]-r['ev'][h][0] for arm,r in points.items()}
                if any(r['reach'][h]<=0 or r['ev'][h][0]!=points['original']['ev'][h][0] for r in points.values()):
                    raise ValueError('undefined price or different fold')
                hands.append(dict(hand=h,weight=w,open=points['original']['probabilities'][h][1],prices=v,**effects(v)))
            signed={k:weighted([r['prices'][k] for r in hands],weights.values()) for k in ARMS}
            absolute={k:weighted([abs(r['prices'][k]) for r in hands],weights.values()) for k in ARMS}
            samples.append(dict(learner=g,actor=s,draw=seed,prices=signed,absolute=absolute,conv=conv,hands=hands,**effects(signed)))
        pair=samples[-2:]
        print('RESPONSE',c,g,s,len(weights),*[round(mean(r[k] for r in pair),8) for k in ('own','others','residual','joint')],flush=True)
    write(a.records/f'actor-response-{c}.json',dict(case=c,reference=checksum(a.records/f'mature-grade-{c}.json'),
              source=old['bank'],prices=prices,samples=samples))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('--saved',action='store_true')
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    for c in a.cases:
        study(a,c)
