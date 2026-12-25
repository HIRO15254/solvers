"""Reduce stale response weights when the *opponents* recently reached a line more often.

Output-only diagnostic. Does not change the CFR recurrence; correlation with
opponent policy means the result need not share any CFR average guarantee.
"""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time

import numpy as np

from compare import COMBOS, Document, TOTAL_COMBOS
from reweight import mass
from screen import checksum


W = np.asarray(COMBOS)/TOTAL_COMBOS


def retention(old, recent, actor):
    """Opponent-only growth and distribution overlap, ignoring cross-seat blockers."""
    a = old@W
    b = recent@W
    match = np.minimum(old,recent)@W
    a[actor] = b[actor] = match[actor] = 1.
    before, now = a.prod(), b.prod()
    if now == 0.:
        return 1., 1.
    return min(1., before/now), min(1., match.prod()/now)


def variants(early, current, left, right, n, folder, *, control=False):
    if not 0 < left < right:
        raise ValueError('invalid interval')
    started = time.perf_counter()
    r = mass(left)/mass(right)
    paths = [folder/f'{kind}.json' for kind in ('growth', 'overlap')]
    counts = np.zeros(2, dtype=np.int64)
    movement = np.zeros((n,3)) if control else None
    frames = []
    count = 0
    with ExitStack() as stack:
        sources = [Document(stack.enter_context(p.open(encoding='utf8'))).nodes() for p in (early,current)]
        outputs = [stack.enter_context(p.open('x',encoding='utf8')) for p in paths]
        if control:
            plans = stack.enter_context(TemporaryDirectory(dir=folder))
            storage = stack.enter_context((Path(plans)/'tail.bin').open('w+b'))
        for f in outputs:
            f.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for a, b in zip(*sources, strict=True):
            path, actor, menu = b['path'], b['actor'], b['actions']
            if any(a[k] != b[k] for k in ('path','actor','actions')) or not 0 <= actor < n:
                raise ValueError('mismatched snapshots')
            while len(frames) > len(path):
                frames.pop()
            if not path and count == 0:
                incoming = np.ones((2,n,169))
            else:
                if not path or len(frames) != len(path) or frames[-1][0] != path[:-1]:
                    raise ValueError('expected full DFS order')
                _, last, actions, prior, previous = frames[-1]
                incoming = prior.copy()
                incoming[:,last] = previous[:,:,actions.index(path[-1])]
            p = np.asarray([a.pop('probabilities'), b.pop('probabilities')])
            if (p.shape != (2,169,len(menu)) or not np.all(p >= 0.)
                    or not np.allclose(p.sum(2),1.,atol=1e-10,rtol=0)):
                raise ValueError('invalid probabilities')
            joint = incoming[:,actor,:,None]*p
            frames.append((path,actor,menu,incoming,joint))
            late = joint[1]-r*joint[0]
            if late.min() < -1e-10:
                raise ValueError('inconsistent cumulative strategy')
            np.maximum(late,0.,out=late)
            recent = np.maximum(0.,(incoming[1]-r*incoming[0])/(1.-r))
            keep = retention(incoming[0],recent,actor)
            if control:
                reach_now = incoming[1] @ W
                reach_now[actor] = 1.
                weight = np.prod(reach_now)*incoming[1,actor]*W
                denom = late.sum(1,keepdims=True)
                tail = np.divide(late, denom, out=p[1].copy(), where=denom>1e-14)
                movement[actor,2] += .5*(weight @ np.abs(tail-p[1]).sum(1))
                storage.write(memoryview(tail))
            for j,(f,k) in enumerate(zip(outputs,keep,strict=True)):
                if k >= 1.-1e-12:
                    result = p[1]
                else:
                    total = late+(r*k)*joint[0]
                    z = total.sum(1,keepdims=True)
                    result = np.divide(total,z,out=p[1].copy(),where=z>1e-14)
                    if not np.allclose(result.sum(1),1.,atol=1e-10,rtol=0):
                        raise ValueError('invalid reconstructed probabilities')
                    counts[j] += 1
                if control:
                    movement[actor,j] += .5*(weight @ np.abs(result-p[1]).sum(1))
                if count:
                    f.write(',')
                b['probabilities'] = result.tolist()
                f.write(json.dumps(b,separators=(',',':'),allow_nan=False))
            count += 1
        for f in outputs:
            f.write(']}')
        if control:
            # Match each seat's total movement under the original profile's
            # independent reach, not a reach taken from the later solution.
            den = movement[:,2:]
            factors = np.divide(movement[:,:2], den, out=np.zeros((n,2)), where=den>0.)
            if np.max(factors)>1.+1e-10:
                raise ValueError('change exceeds full tail')
            np.clip(factors,0.,1.,out=factors)
            np.testing.assert_allclose(factors*den,movement[:,:2],rtol=0,atol=1e-12)
            storage.seek(0)
            paths.extend([folder/'uniform-growth.json',folder/'uniform-overlap.json'])
            simple = [stack.enter_context(p.open('x',encoding='utf8')) for p in paths[2:]]
            for f in simple:
                f.write('{"format":"p2-class-profile","version":1,"nodes":[')
            source = Document(stack.enter_context(current.open(encoding='utf8'))).nodes()
            for i, node in enumerate(source):
                p = np.asarray(node.pop('probabilities'))
                tail = np.frombuffer(storage.read(p.size*8),dtype=np.float64).reshape(p.shape)
                for f,t in zip(simple,factors[node['actor']],strict=True):
                    node['probabilities'] = ((1.-t)*p+t*tail).tolist()
                    if i:
                        f.write(',')
                    f.write(json.dumps(node,separators=(',',':'),allow_nan=False))
            if storage.read(1):
                raise ValueError('extra tail rows')
            for f in simple:
                f.write(']}')
    if not count:
        raise ValueError('empty strategy')
    stats = dict(nodes=count, affected=counts.tolist(), seconds=time.perf_counter()-started,
                 hashes=[checksum(path) for path in paths])
    if control:
        stats.update(factors=factors.tolist(),movement=movement.tolist())
    return paths,stats


def compare(a):
    from anchored_panel import score
    previous = json.loads(a.baseline.read_bytes())
    if (a.out.exists() or 'PANEL_TRAINING_SEEDS' in os.environ
            or previous['native_scorer'] != checksum(a.native)):
        raise ValueError('changed execution conditions')
    os.environ.update(RAYON_NUM_THREADS='2', PANEL_VERIFY_FIRST='1')
    result = dict(baseline=checksum(a.baseline), order=['base','growth','overlap'], cases=[])
    if a.matched:
        result['order'].extend(('uniform-growth','uniform-overlap'))
    for src in a.folders:
        for case in json.loads((src/'result.json').read_bytes())['cases']:
            base = src/case['arm']
            old, end = (base/f'{t}.json' for t in (384,512))
            for t, path in [(384,old),(512,end)]:
                row, = [q for q in case['points'] if q['t']==t]
                if row['profile'] != checksum(path):
                    raise ValueError('input changed')
            ref, = [f for f in previous['fits'] if f['profiles']['base']==checksum(end)]
            with TemporaryDirectory(dir=a.out.parent) as folder:
                files, stats = variants(old,end,384,512,3,Path(folder),control=a.matched)
                os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
                try:
                    own = score(a.native,base/'run/checkpoint.mwckpt',end,[end,*files],ref['own']['seed'])
                finally:
                    del os.environ['PANEL_TRAINING_SEEDS']
                if (any(own[k]!=ref['own'][k] for k in ('control','checkpoint','boards'))
                        or own['scores'][0] != own['control']):
                    raise ValueError('nonidentical native replay')
                result['cases'].append(dict(arm=case['arm'],seed=case['seed'],before=checksum(old),
                                            base=checksum(end),stats=stats,own=own))
                print('REWEIGH',case['seed'],case['arm'],[r['conv'] for r in own['scores']],flush=True)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native',type=Path)
    parser.add_argument('baseline',type=Path)
    parser.add_argument('folders',type=Path,nargs=2)
    parser.add_argument('--matched',action='store_true',help='compare uniform recency at matched TV per seat')
    parser.add_argument('--out',required=True,type=Path)
    compare(parser.parse_args())
