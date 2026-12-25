"""Preserve every reraise: move only folds to calls on jointly favorable hands."""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from blind_defense import gather
from blind_price import extract, line, reach
from compare import Document
from screen import checksum


def change(p, floor, cost, fold, call):
    if (not 0 <= fold < p.shape[1] or not 0 <= call < p.shape[1] or fold == call
            or not np.isfinite(cost) or cost <= 0 or not np.isfinite(floor).all()
            or floor.shape != p.shape[:1] or (p < 0).any()
            or not np.allclose(p.sum(1), 1., atol=1e-12, rtol=0)):
        raise ValueError('invalid action or cost')
    edge = np.maximum(floor, 0.)
    part = edge/(cost+edge)
    delta = p[:,fold]*part
    x = p.copy()
    x[:,fold] -= delta
    x[:,call] += delta
    np.testing.assert_allclose(x.sum(1), 1., atol=1e-12, rtol=0)
    if (x < 0).any() or np.any(x[p[:,fold] == 0.] != p[p[:,fold] == 0.]):
        raise ValueError('invalid transfer')
    return x


def update(source, destination, path, menu, old, new):
    count = moved = 0
    with source.open(encoding='utf8') as f, destination.open('x', encoding='utf8') as g:
        g.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for node in Document(f).nodes():
            if count:
                g.write(',')
            if tuple(node['path']) == path:
                if node['actor'] != 2 or node['actions'] != menu:
                    raise ValueError('BB response mismatch')
                np.testing.assert_allclose(node['probabilities'],old,atol=1e-12,rtol=0)
                node['probabilities'] = new.tolist()
                moved += 1
            g.write(json.dumps(node, separators=(',', ':'), allow_nan=False))
            count += 1
        g.write(']}')
    if moved != 1:
        raise ValueError('missing or duplicate action')
    return count


def prepare(a):
    if a.out.exists() or not 2 <= a.fit <= len(a.pair):
        raise ValueError('need new output directory and at least two fitting solutions')
    path = line(a.n)[0]+(a.actions[0],)
    values, headers, policies = [], [], []
    for run, profile in a.pair:
        nodes, q, header = gather(a.reader,run,profile,a.n,a.actions)
        _, menu, p = nodes[path]
        if headers and (menu != options or header['hash'] != headers[0]['hash']):
            raise ValueError('different game or actions')
        options = menu
        call_label, = [k for k in menu if k.startswith('call:')]
        fold, call = menu.index('fold'), menu.index(call_label)
        cost = float(call_label.split(':')[1])/header['bb']
        start, labels, opening = nodes[path[:-1]]
        if start != 1:
            raise ValueError('SB required')
        prior, _ = extract(profile,a.n)
        prior[-2] = opening[:,labels.index(a.actions[0])]
        w = reach(prior,a.seed,a.count).mean(0)[1]
        edge = q[path][:,call]-q[path][:,fold]
        values.append(edge)
        headers.append(header)
        policies.append((p,w))
    floor = np.min(values[:a.fit],axis=0)
    a.out.mkdir()
    results = []
    for i, ((_,profile),(p,w),edge) in enumerate(zip(a.pair,policies,values,strict=True)):
        tests = []
        for name, direction in (('common',floor),('own',edge)):
            x = change(p,direction,cost,fold,call)
            diff = p[:,fold]-x[:,fold]
            delta = edge*diff
            if (i < a.fit or name == 'own') and (delta < 0).any():
                raise ValueError('negative fitted gain')
            item = dict(policy=name, gain=float(w@delta), less_fold=float((w@diff)/w.sum()),
                        changed=int(np.count_nonzero(diff)), negative=int(np.sum(delta < 0)))
            if i < a.fit:
                dest = a.out/f'{i}-{name}.json'
                if update(profile,dest,path,menu,p,x) != headers[i]['count']:
                    raise ValueError('wrong node count')
                item['hash'] = checksum(dest)
            tests.append(item)
        results.append(dict(profile=checksum(profile), original_fold=float((w@p[:,fold])/w.sum()),
                            at=float(w.sum()), tests=tests))
    doc = dict(sources=headers, reader=checksum(a.reader), fit=a.fit, price=cost,
               actions=menu, cases=results, count=1326 if a.n==3 else a.count,
               seed=None if a.n==3 else a.seed)
    with (a.out/'report.json').open('x',encoding='utf8') as f:
        json.dump(doc,f,indent=2,allow_nan=False)
        f.write('\n')
    print('CALL_ONLY', [(c['original_fold'],[(t['gain'], t['less_fold']) for t in c['tests']])
                        for c in results],flush=True)


if __name__ == '__main__':
    ap = ArgumentParser(description=__doc__)
    ap.add_argument('reader',type=Path)
    ap.add_argument('--pair',action='append',nargs=2,required=True,type=Path)
    ap.add_argument('--n',type=int,choices=range(3,10),required=True)
    ap.add_argument('--actions',nargs=2,required=True)
    ap.add_argument('--fit',type=int,default=2)
    ap.add_argument('--seed',type=int,default=62003)
    ap.add_argument('--count',type=int,default=65536)
    ap.add_argument('--out',type=Path,required=True)
    prepare(ap.parse_args())
