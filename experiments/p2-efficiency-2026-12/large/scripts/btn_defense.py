"""Test BB answers to a BTN open after SB folds at frozen action prices."""
from argparse import ArgumentParser
import json
from math import comb
from pathlib import Path
import subprocess
import numpy as np
from button_routes import parts, measure
from blind_focus import baseline, branch, match
from checked_blinds import CLASS, draws, extract
from screen import checksum


def fold_mass(live, weights, fold):
    # For a particular BB holding x,y, subtract all hands touching x or y,
    # then put xy back once. Sum over prior hands before grouping into classes.
    m=fold[CLASS]
    np.fill_diagonal(m,0.)
    used=(live@m)*live
    total=used.sum(axis=1)*.5
    a=live.T@(live*(weights*total)[:,None])
    x=used.T@(live*weights[:,None])
    both=live.T@(live*weights[:,None])
    v=a-x-x.T+m*both
    i=np.triu_indices(52,1)
    if v[i].min() < -1e-8:
        raise ValueError('negative live fold mass')
    return np.bincount(CLASS[i],weights=v[i].clip(min=0.),minlength=169)


def reaches(prefix,cards,rows,opening):
    entry,groups,_=parts(rows,opening)
    hits=np.zeros(169)
    for i in range(0,len(cards),1024):
        q=cards[i:i+1024]
        hands=CLASS[q[:,::2],q[:,1::2]]
        weights=prefix[np.arange(len(prefix)),hands[:,:-1]].prod(axis=1)*entry[hands[:,-1]]
        live=np.ones((len(q),52))
        live[np.arange(len(q))[:,None],q]=0.
        hits+=fold_mass(live,weights,groups[0][0])
    rest=52-cards.shape[1]
    hits/=len(cards)*comb(rest,2)*comb(rest-2,2)
    if hits.sum()<=0.:
        raise ValueError('BB never faces an open after SB folds')
    decision=(opening,'fold')
    source=rows[decision]
    probs=np.array(source['probabilities'])
    routes=measure(prefix,cards,rows,opening)
    for action,k in [('fold','uncontested'),('call','bb_only')]:
        mask=[a.split(':')[0]==action for a in source['actions']]
        p=probs[:,mask].sum(1)/probs.sum(1)
        np.testing.assert_allclose(hits@p,routes['btn']*routes['opening']*routes['shares'][k],rtol=0,atol=1e-11)
    return hits


def score(weights,ev,source,candidate):
    cols=source['actions']
    if candidate['actor']!=2 or cols!=candidate['actions']:
        raise ValueError('BB response mismatch')
    old=np.asarray(source['probabilities'])
    new=np.asarray(candidate['probabilities'])
    if ev.shape!=old.shape or not np.isfinite(ev).all():
        raise ValueError('invalid price table')
    fold=cols.index('fold')
    call,=[i for i,a in enumerate(cols) if a.startswith('call:')]
    if not np.all(ev[:,fold]==ev[0,fold]):
        raise ValueError('nonconstant fold price')
    delta=new/new.sum(1,keepdims=True)-old/old.sum(1,keepdims=True)
    # Difference relative to folding; no arbitrary value level contributes.
    components=weights@(delta*(ev-ev[:,[fold]]))
    direct=weights@(delta*ev).sum(1)
    np.testing.assert_allclose(components.sum(),direct,rtol=0,atol=1e-11)
    return dict(net=direct,at_node=direct/weights.sum(),call=components[call],raises=direct-components[call])


def native(reader,folder,target):
    metadata=json.loads((folder/'run.json').read_bytes())
    if metadata['utilityUnit']!='BB':
        raise ValueError('expected BB values')
    with subprocess.Popen([reader,folder/'solution.mwsol'],stdout=subprocess.PIPE) as child:
        header=json.loads(next(child.stdout))
        prefix=b'['+json.dumps(target,separators=(',',':')).encode()+b','
        matches=[]
        count=0
        for line in child.stdout:
            count+=1
            if line.startswith(prefix):
                matches.append(json.loads(line))
        if child.wait()!=0 or count!=header['count'] or (
                header['hash'],header['iterations'],header['first'])!=(
                metadata['configHash'],metadata['iterations'],metadata['pass1Iterations']):
            raise ValueError('incomplete or mismatched run')
    row,=matches
    return row


def run(a):
    profiles=[a.base,*a.profiles,*a.snapshots]
    cards=draws(a.seats,a.seed,a.count)
    root=baseline(a.base,a.seats,button=True)
    weights=reaches(extract(a.base,a.seats)[0][:-3],cards,root,a.opening)
    node=(a.opening,'fold')
    src=root[node]
    path,actor,actions,_,p,ev=native(a.reader,a.run,src['path'])
    if path!=src['path'] or actor!=2 or actions!=src['actions']:
        raise ValueError('different action history')
    np.testing.assert_allclose(p,src['probabilities'],rtol=0,atol=1.e-4)
    changes=[]
    for file in profiles:
        if file==a.base:
            rows=root
        elif file in a.snapshots:
            rows=branch(json.loads(file.read_bytes()),a.seats,button=True)
        else:
            rows=baseline(file,a.seats,button=True)
        match(root,rows)
        changes.append(dict(source=checksum(file),**score(weights,np.array(ev),src,rows[node])))
    return dict(source=checksum(a.run/'run.json'),reach=weights.sum(),deals=len(cards),rows=changes)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('base',type=Path)
    p.add_argument('reader',type=Path)
    p.add_argument('run',type=Path)
    p.add_argument('--seats',type=int,choices=range(3,10),required=True)
    p.add_argument('--opening',required=True)
    p.add_argument('--seed',type=int,default=62003)
    p.add_argument('--count',type=int,default=32768)
    p.add_argument('--profiles',nargs='*',type=Path,default=[])
    p.add_argument('--snapshots',nargs='*',type=Path,default=[])
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    report=run(a)
    with a.out.open('x',encoding='utf8') as out:
        json.dump(report,out,indent=2,allow_nan=False)
        out.write('\n')
    print('FROZEN_BB',report['reach'],[r['net'] for r in report['rows']])
