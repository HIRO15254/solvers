"""Check the vectorized swaps against a scalar pair loop and price every affected opening class."""
from argparse import ArgumentParser
from math import fsum
from pathlib import Path
from statistics import mean

from compare import COMBOS,CLASSES
from ordered_report import validate
from ordered_train import load,write
from paired_open import evaluate
from rfi_inversion import DRAWS,MODES,POLICIES
from screen import checksum
from transfer_loss import price_rows


def oracle(v,r):
    p=v['before']
    early,last=r['early'],r['tail']
    edges=[(i,j) for i in range(169) for j in range(169) if p[i]<p[j] and early[i]>early[j] and last[i]>last[j]]
    n=[0]*169
    for a,b in edges:
        n[a]+=COMBOS[b]
        n[b]+=COMBOS[a]
    if len(edges)!=r['pairs'] or max(n)!=r['norm']:
        raise ValueError('wrong swap graph')
    q=p.copy()
    for a,b in edges:
        transfer=COMBOS[a]*COMBOS[b]*(p[b]-p[a])/(2*max(n))
        q[a]+=transfer/COMBOS[a]
        q[b]-=transfer/COMBOS[b]
    if max(abs(a-b) for a,b in zip(q,r['after'],strict=True))>1e-12:
        raise ValueError('wrong transfer')


def point(draws,seat,q):
    row=[r[seat] for r in draws]
    if any(abs(a[1]-p)>1e-14 or abs(a[0]-(1-p))>1e-14 for d in row for a,p in zip(d['probabilities'],q,strict=True)):
        raise ValueError('opening strategy not as planned')
    gap=[[a[1]-a[0] for a in d['ev']] for d in row]
    def loss(g):
        return fsum(w*(max(x,0.)-p*x) for w,p,x in zip(COMBOS,q,g,strict=True))/1326
    full=evaluate(draws,seat,dict(enumerate(COMBOS)))
    return dict(gap=gap,held=full['held'],loss=mean(map(loss,gap)),open=full['open'])


def measure(root,records,c):
    src=records/f'recover-open-{c}.json'
    z=load(src)
    seed=DRAWS[c]
    if z['bank']['eval_seed']!=seed or z['case']!=c or z['source']!=checksum(records/f'shadow-reply-{c}.json'):
        raise ValueError('wrong comparison')
    out=[]
    for j,m in enumerate(MODES):
        panel={key:{k:z[key][f'{m}_{k}'] for k in POLICIES} for key in ('paired','summary')}
        validate(panel,seed)
        for i,t in enumerate(z['training']):
            paths={}
            for k,key in enumerate(POLICIES):
                slot=8*i+4*j+k
                if k>=2 and z['bank']['profiles'][slot]!=t[m]['files'][key]:
                    raise ValueError('different pricing order')
                paths[key]=[price_rows(root/c/'prices'/f'control{slot}-all-{d}.jsonl.zst') for d in (seed,seed+1)]
            for s,v in t[m]['seats'].items():
                actor=int(s)
                p=v['before']
                entry=dict(seed=t[m]['seed'],learner=i,arm=m,seat=actor,plans={})
                for k in POLICIES:
                    if k in v['plans']:
                        oracle(v,v['plans'][k])
                        q=v['plans'][k]['after']
                    else:
                        q=p
                    w=point(paths[k],actor,q)
                    if abs(w['open']-fsum(x*y for x,y in zip(COMBOS,p,strict=True))/1326)>1e-13:
                        raise ValueError('open rate changed')
                    if k in v['plans']:
                        base=entry['plans']['latest']
                        gain=[fsum(f*(y-x)*d for f,x,y,d in zip(COMBOS,p,q,g,strict=True))/1326 for g in base['gap']]
                        w.update(direct=gain,combos=v['plans'][k]['combos'],repricing=w['held']-base['held']+mean(gain))
                    entry['plans'][k]=w
                out.append(entry)
                print('INVERSION_HELD',c,m,t[m]['seed'],actor,[round(w['held'],8) for w in entry['plans'].values()],
                      'DIRECT',[[round(g,8) for g in w['direct']] for w in entry['plans'].values() if 'direct' in w])
    write(records/f'rfi-shift-{c}.json',dict(source=checksum(src),hands=CLASSES,combos=list(COMBOS),results=out))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('cases',nargs='+',choices=DRAWS)
    a=p.parse_args()
    for c in a.cases:
        measure(a.root,a.records,c)
