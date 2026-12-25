"""Factor the endpoint changes into BTN root, later BTN decisions and opponents using all six orders."""
from argparse import ArgumentParser
from itertools import permutations
import json
from math import fsum
from pathlib import Path
from statistics import mean

from bank_replay import replay
from compare import CLASSES,COMBOS
from ordered_train import GAMES_TRAIN,inputs,load,write
from screen import checksum
from train_leverage import MODES
from transfer_loss import price_rows
from transfer_scores import cohort,report


DRAWS={'D':72000,'B':72010}
NAMES=tuple(str(mask) for mask in range(8))
KEYS=('conv','held','absolute','signed','bias','root_abs','root_signed','root_held','full_held','either_abs')


def cross(root,g,base,alt):
    x,y=map(load,(base,alt))
    if {k:v for k,v in x.items() if k!='nodes'}!={k:v for k,v in y.items() if k!='nodes'}:
        raise ValueError('different profile header')
    groups=[]
    for a,b in zip(x['nodes'],y['nodes'],strict=True):
        if any(a[k]!=b[k] for k in ('path','actions','actor')) or (not a['path'] and a['actor']!=0):
            raise ValueError('different games or unexpected first seat')
        groups.append(1 if not a['path'] else 2 if a['actor']==0 else 4)
    if groups.count(1)!=1 or set(groups)!={1,2,4}:
        raise ValueError('incomplete decomposition')
    files=[base]
    for mask in range(1,7):
        rows=[(y if mask&k else x)['nodes'][i] for i,k in enumerate(groups)]
        path=root/f'{g}-{mask}.json'
        path.write_text(json.dumps(dict(x,nodes=rows),allow_nan=False,separators=(',',':')),encoding='utf-8')
        files.append(path)
    return files+[alt]


def parts(values):
    # Integrate marginal changes over all six orders, including interactions.
    terms=[[],[],[]]
    for order in permutations(range(3)):
        mask=0
        for i in order:
            after=mask|(1<<i)
            terms[i].append(values[after]-values[mask])
            mask=after
    result=[mean(v) for v in terms]
    if abs(fsum(result)-(values[7]-values[0]))>1e-11:
        raise ValueError('incomplete attribution')
    return [values[0],*result,values[7]]


def details(root,game,r,i,base,alt,summary):
    a,b=[cohort(path,f'raise-to:{game.opening}')[0][1] for path in (base,alt)]
    either={h:max(a.get(h,0),b.get(h,0)) for h in a.keys()|b.keys()}
    def avg(w,vals):
        return fsum(weight*vals[h] for h,weight in w.items())/fsum(w.values())
    entries=[]
    hands=[]
    for mask in range(8):
        pair=summary[str(mask)][2*i:2*i+2]
        x,y=[price_rows(root/'prices'/f"control{8*i+mask}-all-{draw}.jsonl.zst")[0] for draw in (r['eval_seed'],r['eval_seed']+1)]
        if x['probabilities']!=y['probabilities'] or x['path'] or y['path']:
            raise ValueError('different starting point')
        diff=[]
        abs_gap=[]
        loss=[]
        for h,(px,py) in enumerate(zip(x['ev'],y['ev'],strict=True)):
            u,v=px[1]-px[0],py[1]-py[0]
            p=x['probabilities'][h][1]
            diff.append((u+v)/2)
            abs_gap.append((abs(u)+abs(v))/2)
            loss.append(((int(u>0)-p)*v+(int(v>0)-p)*u)/2)
        z={k:mean(p[k] for p in pair) for k in KEYS[:5]}
        z.update(root_abs=avg(a,abs_gap),root_signed=avg(a,diff),root_held=avg(a,loss),full_held=avg(dict(enumerate(COMBOS)),loss),either_abs=avg(either,abs_gap))
        if abs(z['root_abs']-mean(p['seat'][0]['absolute'] for p in pair))>1e-12:
            raise ValueError('wrong opening mix')
        entries.append(z)
        hands.append((diff,abs_gap,[v[1] for v in x['probabilities']]))
    values={k:parts([v[k] for v in entries]) for k in KEYS}
    for m in range(8):
        if hands[m][2]!=hands[m&1][2]:
            raise ValueError('unexpected root change')
    later=[r for r in load(alt)['nodes'] if r['actor']==0 and r['path'] and len(r['actions'])>1]
    if not later:
        raise ValueError('no later decisions')
    group=[]
    for h,w in a.items():
        signed=parts([v[0][h] for v in hands])
        gap=parts([v[1][h] for v in hands])
        uniform=sum(all(abs(p-1/len(r['actions']))<1e-12 for p in r['probabilities'][h]) for r in later)
        group.append(dict(hand=CLASSES[h],weight=w/fsum(a.values()),p=hands[0][2][h],q=hands[7][2][h],
                          uniform=uniform,decisions=len(later),signed=signed,gap=gap))
    for j in range(5):
        if abs(fsum(v['weight']*v['gap'][j] for v in group)-values['root_abs'][j])>1e-12:
            raise ValueError('hand sum differs')
    return dict(values=values,mask=entries,hands=group)


def run(a):
    c=a.case
    ref=a.records/f'train-leverage-{c}.json'
    old=load(ref)
    root=a.out/c
    root.mkdir(parents=True,exist_ok=True)
    bank=a.study/f'study69/{c}/bank'
    game=GAMES_TRAIN[c]
    files=[]
    fixed=[]
    for i,g in enumerate('ab'):
        paths=[a.trained/c/f'{g}-{m}/pf-all.json' for m in MODES]
        if any(inputs(p.parent)!=inputs(bank) for p in paths) or [checksum(p) for p in paths]!=old['bank']['profiles'][4*i+1:4*i+4:2]:
            raise ValueError('different training files')
        fixed.append(paths[0])
        files.extend(cross(root,g,*paths))
    if a.task=='replay':
        r=replay(a.binary,a.cache,bank,root/'prices',files,seed=DRAWS[c])
        write(root/'prices.json',r)
    else:
        r=load(root/'prices.json')
    if (any(r[k]!=old['bank'][k] for k in ('binary','sha256','threads','eval_boards')) or r['eval_seed']!=DRAWS[c] or
            r['profiles']!=[checksum(p) for p in files] or len(set(r['profiles']))!=16):
        raise ValueError('different bank or score order')
    panel=report(root,game,r,modes=NAMES,prices_dir=root/'prices',fixed_paths=fixed)
    r.pop('scores')
    learners=[]
    for i,t in enumerate(old['training']):
        z=details(root,game,r,i,files[8*i],files[8*i+7],panel['paired'])
        learners.append(dict(z,seed=t['seed']))
        print('CROSS',c,t['seed'],{k:[round(v,6) for v in z['values'][k]] for k in ('conv','root_abs','root_signed','full_held','either_abs')},flush=True)
    write(a.records/f'leverage-cross-{c}.json',dict(case=c,bank=r,training=learners,source=checksum(ref),paired=panel['paired']))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','trained','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=DRAWS)
    p.add_argument('task',choices=('replay','score'))
    run(p.parse_args())
