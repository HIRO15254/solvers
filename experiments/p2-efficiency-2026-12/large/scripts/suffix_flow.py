"""Paired physical deals for a cash subtree after consecutive folds.

Sum over all PF choices. Integrating the other seats independently gives a
cheap per-hand control with known mean for *any* actual deal marginal.
Never use the independent model as the answer.
"""
import argparse
import json
from pathlib import Path
import numpy as np

from checked_blinds import CLASS, draws
from compare import COMBOS
from first_response import stream
from played import terminal
from screen import checksum

NAMES = ('root','flop','multi','xx','capped','rake','21-24','41-44','61-64')
WEIGHTS = np.asarray(COMBOS)/1326


def scope(source, seats):
    prefix = ('fold',)*(seats-4)
    branch = {}
    for node in stream(source):
        path = tuple(node['path'])
        if path[:len(prefix)] == prefix or prefix[:len(path)] == path:
            if path in branch:
                raise ValueError('duplicate decision')
            branch[path] = node
    return prefix, branch


def replace(base, prefix, snapshot, opening=None):
    change = {k for k in base if k[:len(prefix)] == prefix}
    trial = base.copy()
    for node in json.loads(snapshot.read_bytes()):
        path = tuple(node['path'])
        if path not in change or any(node[k] != base[path][k] for k in ('actor','actions')):
            raise ValueError('changed tree or repeated judgment')
        change.remove(path)
        if opening is None or path[:len(prefix)+1] == prefix+(opening,):
            trial[path] = node
    if opening is not None and (not opening.startswith('raise-to:') or prefix+(opening,) not in base):
        raise ValueError('expected a nonterminal open size at the suffix root')
    if change:
        raise ValueError('incomplete snapshot')
    return trial


def prepare(branch, prefix, live, ante, stack):
    actors = {k:v['actor'] for k,v in branch.items()}
    xx = ('fold',)*(len(live)-2)+('check','check')
    weights = np.ones((len(live),169))
    control = np.zeros((len(live),169,len(NAMES)))
    expected = np.zeros(len(NAMES))
    steps = []
    decisions = set()

    def descend(path):
        if path not in branch:
            if len(path) <= len(prefix):
                raise ValueError('missing root')
            pot,n,_,_ = terminal(path,actors,live,ante,stack)
            fee = min(4,(pot+19)//20)
            feature = np.array([1,n>1,n>=3,path==xx,fee==4,fee,
                                21<=pot<=24,41<=pot<=44,61<=pot<=64],dtype=float)
            mass = weights @ WEIGHTS
            expected[:] += np.prod(mass)*feature
            for p,w in enumerate(weights):
                other = np.prod(mass[:p])*np.prod(mass[p+1:])
                control[p] += np.outer((w-mass[p])*other,feature)
            return feature
        decisions.add(path)
        row = branch[path]
        a = np.asarray(row['probabilities']).T.copy()
        labels = row['actions']
        p = actors[path]
        if (a.shape!=(len(labels),169) or len(set(labels))!=len(labels) or not 0<=p<len(live)
                or not np.all(a>=0) or not np.allclose(a.sum(0),1,rtol=0,atol=1e-9)):
            raise ValueError('invalid strategy')
        for act,w in zip(labels,a,strict=True):
            if len(path)<len(prefix) and act!='fold':
                continue
            saved = weights[p].copy()
            weights[p] *= w
            index = len(steps)
            steps.append(None)
            leaf = descend(path+(act,))
            steps[index] = len(path),p,w,leaf
            weights[p] = saved
        return None

    descend(())
    if decisions!=branch.keys() or np.max(abs(WEIGHTS @ control))>1e-12:
        raise ValueError('disconnected tree or nonzero control mean')
    return steps,control,expected


def integrate(plan, hands):
    steps,control,expected = plan
    reach = np.empty((max(d for d,*_ in steps)+2,len(hands)))
    reach[0] = 1.
    totals = np.zeros((len(NAMES),len(hands)))
    for depth,seat,w,leaf in steps:
        nxt = reach[depth+1]
        np.multiply(reach[depth],w[hands[:,seat]],out=nxt)
        if leaf is not None:
            for k in np.flatnonzero(leaf):
                if leaf[k]==1:
                    totals[k] += nxt
                else:
                    totals[k] += nxt*leaf[k]
    if not np.isfinite(totals).all() or totals[0].max()>1+1e-9 or totals.min()<0:
        raise ValueError('invalid realization weights')
    adjust = np.zeros_like(totals.T)
    for p,row in enumerate(control):
        adjust += row[hands[:,p]]
    return np.stack((totals.mean(1),(totals.T-adjust).mean(0)))


def estimate(batches):
    raw,cv = batches.mean(0)
    err,corrected = batches.std(0,ddof=1)/np.sqrt(len(batches))
    return {k:dict(raw=x,mean=y,raw_se=s,se=t) for k,x,y,s,t in zip(NAMES,raw,cv,err,corrected,strict=True)}


def run(a):
    seats = len(a.live)
    if not 4<=seats<=9 or seats!=len(a.ante) or a.samples<40 or a.samples%40:
        raise ValueError('expected at least four seats and forty equal batches')
    prefix,base = scope(a.source,seats)
    rng = np.random.default_rng(a.seed)
    hands = []
    for _ in range(40):
        deck = draws(seats+2,rng,a.samples//40)
        hands.append(CLASS[deck[:,::2],deck[:,1::2]])
    results = []
    for file in [a.source,*a.snapshots]:
        branch = base if file==a.source else replace(base,prefix,file,a.opening)
        plan = prepare(branch,prefix,a.live,a.ante,a.stack)
        values = np.stack([integrate(plan,b) for b in hands])
        if file==a.source:
            original = values
        delta = values-original
        if abs(delta[:,:,0]).max()>1e-10:
            raise ValueError('probability of entering subtree changed')
        results.append(dict(name=file.name,sha256=checksum(file),independent=dict(zip(NAMES,plan[2],strict=True)),
                            physical=estimate(values),delta=estimate(delta)))
        print('SUFFIX',file.name,*(round(v['mean']*100,6) for v in results[-1]['delta'].values()),flush=True)
    return dict(seats=seats,samples=a.samples,seed=a.seed,live=a.live,ante=a.ante,stack=a.stack,opening=a.opening,profiles=results)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('snapshots',type=Path,nargs='+')
    for key in ('live','ante'):
        p.add_argument('--'+key,type=int,nargs='+',required=True)
    p.add_argument('--stack',type=int,required=True)
    p.add_argument('--seed',type=int,default=15479)
    p.add_argument('--samples',type=int,default=80000)
    p.add_argument('--opening',help='only change decisions after this CO open, leaving its probability fixed')
    a = p.parse_args()
    a.out.write_text(json.dumps(run(a),indent=2,allow_nan=False)+'\n',encoding='utf8')
