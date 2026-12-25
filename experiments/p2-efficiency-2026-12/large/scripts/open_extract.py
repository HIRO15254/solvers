"""Reweight first actions where terminal regrets and recent prices agree. No retraining."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from compare import COMBOS
from open_grade import accuracy
from open_run import schedule
from planes_check import cohort, gaps
from screen import checksum
from sync_report import rows


def balanced(row,signal,mode,controls=()):
    f,p=np.asarray(row['probabilities']).T
    h=np.flatnonzero(signal)
    if not h.size or np.all(signal[h]==signal[h[0]]):
        return dict(up=0,down=0,change=0.,drift=0.)
    if mode=='rank':
        basis=np.eye(13)
        design=basis[h//13]+basis[h%13]
    else:
        design=np.column_stack([np.ones(len(h)),*(col[h] for col in controls)])
    # Project in combo × mixing mass. Keeping both cards' rank counts also
    # keeps total open combos. No signal or pure action => never moved.
    combos=np.asarray(COMBOS)[h]
    mass=combos*p[h]*f[h]
    weights=np.sqrt(mass)
    fit=np.linalg.lstsq(design*weights[:,None],signal[h]*weights,rcond=None)[0]
    residual=signal[h]-design@fit
    delta=p[h]*f[h]*residual/max(1.,float(np.max(np.abs(residual))))
    before=p[h].copy()
    p[h]+=delta
    f[h]-=delta
    drift=(p[h]-before)*combos
    if (min(p.min(),f.min())<0 or np.max(abs(p+f-1.))>1e-12 or abs(drift.sum())>1e-10 or
            np.max(abs(design.T@drift))>1e-10):
        raise ValueError('lost exposure constraint')
    row['probabilities']=np.column_stack((f,p)).tolist()
    return dict(up=int(np.count_nonzero(delta>0)),down=int(np.count_nonzero(delta<0)),
                change=float(abs(drift).sum()/1326),drift=float(np.max(abs(design.T@drift))))


def response(r,t):
    if r['actor']!=t['actor'] or r['actions']!=t['actions'] or len(t['actions'])!=3:
        raise ValueError('unmatched response')
    p=np.asarray(r['probabilities'])
    ev=np.asarray(t['recent_ev'],dtype=float)
    reg=np.asarray(t['dcfr'])
    combos=np.asarray(COMBOS)
    shift=np.zeros_like(p)
    for i,j in [(0,1),(0,2),(1,2)]:
        direction=np.sign(ev[:,j]-ev[:,i])
        w=p[:,j]*p[:,i]
        use=(direction==np.sign(reg[:,j]-reg[:,i])) & (direction!=0) & (w>0)
        if not use.any() or np.all(direction[use]==direction[use][0]):
            continue
        # Center each exchange separately. Each action can lose at most
        # p_i * sum(p_j for j != i), even when both exchanges go against it.
        d=direction[use]
        d-=np.average(d,weights=w[use]*combos[use])
        move=w[use]*d/np.max(abs(d))
        shift[use,i]-=move
        shift[use,j]+=move
    q=p+shift
    drift=np.max(abs(combos@(q-p)))
    if q.min()<0 or np.max(abs(q.sum(axis=1)-1))>1e-12 or drift>1e-10:
        raise ValueError('response normalization failed')
    r['probabilities']=q.tolist()
    return dict(actor=t['actor'],change=float(combos@np.sum(abs(shift),axis=1)/2652),drift=float(drift))


def reply_columns(nodes,r,mode):
    # Opponents other than one 3-bettor fold. Each column is a probability
    # conditional on opening, so holding its dot product with the opening
    # range preserves the corresponding own realization mass.
    prefix=r['path']+[r['actions'][1]]
    cols=[]
    for node in nodes:
        path=node['path']
        if node['actor']!=r['actor'] or path[:len(prefix)]!=prefix:
            continue
        actions=[a for a in path[len(prefix):] if a!='fold']
        if len(actions)!=1 or not actions[0].startswith('raise-to:'):
            continue
        if node['actions'][0]!='fold':
            raise ValueError('expected 3-bet facing fold')
        table=np.asarray(node['probabilities']).T
        cols.extend(table[:1] if mode=='continue' else table[:-1])
    if not cols:
        raise ValueError('no 3-bet reply')
    return cols


def extract(source,dest,n,mode,*,opening='raise-to:3',small_blind_open=False):
    start=perf_counter()
    pf=json.loads((source/'pf-all.json').read_bytes())
    signals={tuple(r['path']):r for r in rows(source/'training.jsonl.zst')}
    moves={}
    responses={}
    for r in pf['nodes']:
        path=tuple(r['path'])
        if mode in ('defense','joint') and len(path)<n and path.count(opening)==1 and path.count('fold')==len(path)-1:
            responses['/'.join(path)]=response(r,signals[path])
        if mode=='defense' or any(a!='fold' for a in path) or r['actions'][0]!='fold':
            continue
        p=r['actor']
        t=signals[path]
        if (r['actions']!=['fold',opening] or r['actions']!=t['actions'] or r['path']!=t['path'] or p in moves):
            raise ValueError('not a binary RFI')
        up=down=0
        if mode!='late':
            signal=np.zeros(169)
        for i,(a,b,probs) in enumerate(zip(t['recent_ev'],t['dcfr'],r['probabilities'],strict=True)):
            if a[0] is None or a[1] is None:
                continue
            d=a[1]-a[0]
            if d*(b[1]-b[0])<=0:
                continue
            f,q=probs
            if mode!='late':
                if f*q>0:
                    signal[i]=1. if d>0 else -1.
                continue
            if d>0:
                probs[:]=[f*f,q*(1+f)]
                up+=int(q*f>0)
            else:
                probs[:]=[f*(1+q),q*q]
                down+=int(q*f>0)
            if min(probs)<0 or abs(sum(probs)-1)>1e-12:
                raise ValueError('invalid extraction')
        if mode=='late':
            moves[p]=dict(up=up,down=down)
        else:
            controls=reply_columns(pf['nodes'],r,mode) if mode in ('continue','reply') else ()
            moves[p]=balanced(r,signal,mode,controls)
            if controls:
                moves[p]['constraints']=len(controls)
    expected=set(range(n)) - ({2} if small_blind_open else {1,2})
    if mode!='defense' and set(moves)!=expected:
        raise ValueError('incomplete RFI')
    if mode in ('defense','joint'):
        if len(responses)!=n*(n-1)//2:
            raise ValueError('missing first response')
        moves.update(responses)
    dest.write_text(json.dumps(pf,separators=(',',':'),allow_nan=False),encoding='utf-8')
    duration=perf_counter()-start
    return dict(seconds=duration,moves=moves,signals=checksum(source/'training.jsonl.zst'),
                before=checksum(source/'pf-all.json'),after=checksum(dest))


def run(binary,cache,banks,root,out,n,holdout,balance,respond):
    if respond:
        modes=('ref','defense','joint')
    else:
        modes=('ref','mass','rank') if balance else ('ref','late')
    work=out/str(n)
    work.mkdir(parents=True)
    paths=[]
    changes={}
    steps,_,seeds=schedule(n,holdout)
    for g,seed in zip('ab',seeds,strict=True):
        base=root/f'{g}{n}-ref'
        t=json.loads((base/'trial.json').read_bytes())
        if (t['seed'],t['steps'],t['window'],t['arm'])!=(seed,steps,steps//4,'seed3+shallow'):
            raise ValueError('incorrect training profile')
        paths.append(base/'pf-all.json')
        for mode in modes[1:]:
            candidate=work/f'{g}-{mode}.json'
            row=extract(base,candidate,n,mode)
            changes[g if mode=='late' else g+'-'+mode]=dict(**row,training=t['time']['seconds'],seed=seed,steps=steps)
            paths.append(candidate)
    grade(binary,cache,banks,root,work,n,paths,modes,changes,39251 if holdout else 38251)


def grade(binary,cache,banks,root,work,n,paths,modes,changes,start):
    result=dict(changes=changes,banks={})
    for kind,seed in [('frozen',start),('dense',start+100)]:
        dest=work/kind
        record=replay(binary,cache,banks/f'{kind}{n}-handoff',dest,paths,seed=seed)
        scores=record.pop('scores')
        paired={}
        for i in range(len(paths)):
            g='ab'[i//len(modes)]
            fixed=cohort(root,f'{g}{n}-ref','all')
            other=cohort(root,('b' if g=='a' else 'a')+f'{n}-ref','all')
            code=modes[i%len(modes)]
            items=[]
            for s in scores[2*i:2*i+2]:
                ev=s['eval']
                file=dest/f"{s['name']}-{s['seed']}.jsonl.zst"
                gains={v['seat']:v['gain'] for v in ev['seats']}
                if len(gains)!=n or abs(sum(gains.values())-ev['nash_conv'])>1e-10:
                    raise ValueError('invalid aggregate')
                items.append(dict(seed=s['seed'],conv=ev['nash_conv']/n,held=ev['held_nash_conv']/n,
                                  worst=max(gains.values()),gains=gains,seat=accuracy(file,fixed),
                                  independent=gaps(file,other),**gaps(file,fixed)))
            paired[f'{g}-{code}/all']=items
        record['paired']=paired
        result['banks'][kind]=record
        for code in modes:
            rows=[x for g in 'ab' for x in paired[f'{g}-{code}/all']]
            print(n,kind,code,[round(sum(x[k] for x in rows)/len(rows),5)
                              for k in ('conv','held','worst','absolute','signed')],flush=True)
    (work/'result.json').write_text(json.dumps(result,indent=1,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    for name in ('binary','cache','banks','root','out'):
        parser.add_argument(name,type=Path)
    parser.add_argument('n',type=int,choices=(3,4))
    parser.add_argument('--holdout',action='store_true')
    variant=parser.add_mutually_exclusive_group()
    variant.add_argument('--balance',action='store_true')
    variant.add_argument('--respond',action='store_true')
    run(**vars(parser.parse_args()))
