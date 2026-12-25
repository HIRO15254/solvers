"""Project a PF candidate onto selected terminal totals, ignoring cross-seat blockers.

Full ranges, equal stacks, 1/1/1 cash, 5% rounded up, cap 4. This is a
strategy transformation, not an adjustment to the tree or the rake engine.
"""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from aggregate_projection import project
from compare import Document
from opponent_history import W
from played import terminal
from screen import checksum


def read(path, reference=None):
    result = {}
    with path.open(encoding='utf8') as f:
        for node in Document(f).nodes():
            key = tuple(node['path'])
            labels = node['actions']
            actor = node['actor']
            p = np.asarray(node['probabilities'], dtype=float)
            if (key in result or not labels or len(labels) != len(set(labels))
                    or p.shape != (169,len(labels)) or not (p>0.).all()
                    or not np.max(np.abs(p.sum(1)-1.)) < 1e-12):
                raise ValueError('expected unique, fully supported decisions')
            if reference is not None and reference[key][:2] != (actor,labels):
                raise ValueError('different actor or menu')
            result[key] = actor,labels,p
    if not result or reference is not None and result.keys() != reference.keys():
        raise ValueError('different decisions')
    return result


def strata(tree, n, stack):
    actors = {k:x[0] for k,x in tree.items()}
    if n < 3 or set(actors.values()) != set(range(n)):
        raise ValueError('missing player')
    live, ante = [0]*n, [0]*n
    live[1] = live[2] = ante[2] = 1
    result = {}
    for path,(_,labels,_) in tree.items():
        for label in labels:
            child = path+(label,)
            if child in tree:
                continue
            pot,k,raises,locked = terminal(child,actors,live,ante,stack)
            xx = raises==0 and k==2 and child[-2:]==('check','check')
            charge = min((pot+19)//20,4) if k>=2 else 0
            result[child] = min(k,3),charge,locked,xx
    return result


def masses(tree, n):
    """Conditional class distribution per seat; chance of a public history."""
    ranges = [W]*n
    leaves = {}
    visited = 0

    def visit(path, mass):
        nonlocal visited
        if path not in tree:
            leaves[path] = mass
            return
        visited += 1
        s,labels,p = tree[path]
        before = ranges[s]
        totals = before@p
        for i,label in enumerate(labels):
            ranges[s] = before*p[:,i]/totals[i]
            visit(path+(label,), mass*totals[i])
        ranges[s] = before

    visit((),1.)
    if visited!=len(tree) or abs(sum(leaves.values())-1.)>1e-10 or min(leaves.values())<=0.:
        raise ValueError('invalid or disconnected profile')
    return leaves


def grouped(mass, keys):
    out = Counter()
    for k,v in mass.items():
        out[keys[k]] += v
    return out


def transform(tree, n, base, proposed, keys, dest):
    # Preserve relative likelihoods of terminal histories within each group.
    # Sum adjusted leaf masses back up, then disintegrate them with the NEW
    # actor range at each decision, including its earlier choices on the path.
    goal, current = grouped(base,keys), grouped(proposed,keys)
    factor = {g:goal[g]/v for g,v in current.items()}
    targets = {}

    def collect(path):
        if path not in tree:
            return proposed[path]*factor[keys[path]]
        child = np.asarray([collect(path+(label,)) for label in tree[path][1]])
        total = child.sum()
        targets[path] = child/total
        return total

    if abs(collect(())-1.)>1e-10:
        raise ValueError('terminal mass not conserved')
    ranges = [W]*n
    actual = Counter()
    max_steps = 0
    max_error = 0.
    count = 0

    def push(path, mass, f):
        nonlocal max_steps,max_error,count
        if path not in tree:
            actual[keys[path]] += mass
            return
        s,labels,p = tree[path]
        before = ranges[s]
        q,steps,error = project(p,before,targets[path])
        if not (q>0).all() or np.max(np.abs(q.sum(1)-1.))>1e-12:
            raise ValueError('invalid probabilities')
        max_steps = max(max_steps,steps)
        max_error = max(max_error,error)
        row = dict(path=path,actor=s,actions=labels,probabilities=q.tolist())
        if count:
            f.write(',')
        count += 1
        f.write(json.dumps(row,separators=(',',':'),allow_nan=False))
        totals = before@q
        for i,label in enumerate(labels):
            ranges[s] = before*q[:,i]/totals[i]
            push(path+(label,),mass*totals[i],f)
        ranges[s] = before

    with dest.open('x',encoding='utf8') as f:
        f.write('{"format":"p2-class-profile","version":1,"nodes":[')
        push((),1.,f)
        f.write(']}')
    err = max(abs(v-actual[g]) for g,v in goal.items())
    if count!=len(tree) or err>1e-10:
        raise ValueError('projection missed target')
    return dict(groups=len(goal),error=err,max_steps=max_steps,max_error=max_error,
                initial=max(abs(v-current[g]) for g,v in goal.items()),profile=checksum(dest))


def variants(base, candidate, seats, stack, folder):
    started = perf_counter()
    ref = read(base)
    tree = read(candidate,ref)
    fine = strata(tree,seats,stack)
    coarse = {k:(v[0]>=2,v[3]) for k,v in fine.items()}
    original = masses(ref,seats)
    del ref
    trial = masses(tree,seats)
    result = dict(base=checksum(base),candidate=checksum(candidate),nodes=len(tree),leaves=len(fine))
    paths = []
    for tag,keys in (('flop',coarse),('rake',fine)):
        dest = folder/(tag+'.json')
        result[tag] = transform(tree,seats,original,trial,keys,dest)
        paths.append(dest)
    result['seconds'] = perf_counter()-started
    return paths,result


if __name__=='__main__':
    p = ArgumentParser(description=__doc__)
    for key in ('base','candidate','folder'):
        p.add_argument(key,type=Path)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--stack',type=int,required=True)
    args = p.parse_args()
    args.folder.mkdir()
    _,report = variants(args.base,args.candidate,args.seats,args.stack,args.folder)
    with (args.folder/'summary.json').open('x',encoding='utf8') as f:
        json.dump(report,f,indent=2,allow_nan=False)
        f.write('\n')
    print('TERMINAL_FLOW',report,flush=True)
