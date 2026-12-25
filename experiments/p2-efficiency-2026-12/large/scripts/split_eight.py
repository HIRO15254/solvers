"""Offline unilateral PF substitutions on both archived 8-max solutions. Not NashConv."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from subprocess import run
from time import perf_counter

import numpy as np
import psutil

from compare import Document
from ordered_train import load, write
from reweight import mass
from screen import checksum
from split_forward import WEIGHTS, MIX, estimate


SOURCES = {'public': ('challenger', 'shelter', 'shelter'),
           'standard': ('steady', 'steady', 'protected')}


def sources(d, tag):
    early, late, bank = SOURCES[tag]
    return d/early/'2-350.json', d/late/'2-1000.json', d/bank/'part1000-run'


def build(d, tag):
    early, late, bank = sources(d, tag)
    sha = checksum(early)
    if sha != load(bank.parent/'references.json')['350']:
        raise ValueError('unverified 350-step profile')
    dest = d/'study171'/f'{tag}.json'
    dest.parent.mkdir(exist_ok=True)
    fraction = mass(350)/mass(1000)
    depth = []
    maximum = drift = error = math_time = 0.
    count = first = 0
    totals = np.zeros((2, 2))
    start = perf_counter()
    with early.open(encoding='utf8') as a, late.open(encoding='utf8') as b, dest.open('w', encoding='utf8') as out:
        out.write('{"format":"p2-class-profile","version":1,"nodes":[')
        for left, right in zip(Document(a).nodes(), Document(b).nodes(), strict=True):
            actor, path, actions = (right[k] for k in ('actor','path','actions'))
            if any(left[k] != right[k] for k in ('actor','path','actions')):
                raise ValueError('wrong tree')
            del depth[len(path):]
            if not path and not count:
                reach = np.ones((2, 8, 169))
            elif path and len(depth) == len(path) and path[:-1] == depth[-1][0]:
                _, seat, labels, before, joint = depth[-1]
                reach = before.copy()
                reach[:, seat] = joint[:, :, labels.index(path[-1])]
            else:
                raise ValueError('not in DFS order')
            pf = np.array([left['probabilities'], right['probabilities']])
            if pf.shape != (2,169,len(actions)) or not np.isfinite(pf).all() or pf.min() <= 0 or abs(pf.sum(axis=2)-1).max() > 1e-10:
                raise ValueError('invalid input profile')
            initial = all(node[1] != actor for node in depth)
            own = reach[:,actor]
            depth.append((path, actor, actions, reach, own[:,:,None]*pf))
            tick = perf_counter()
            _, corrected, e = estimate(pf[0], pf[1], own[0], own[1], fraction, initial)
            math_time += perf_counter()-tick
            if not np.isfinite(corrected).all() or corrected.min() < 0 or abs(corrected.sum(axis=1)-1).max() > 1e-10:
                raise ValueError('invalid output profile')
            delta = corrected-pf[1]
            error = max(error,e)
            maximum = max(maximum,float(abs(delta).max()))
            if initial:
                drift = max(drift, float(abs(WEIGHTS@delta).max()))
            marginal = reach[1]@MIX
            weight = marginal.prod()
            tv = float((MIX*own[1])@abs(delta).sum(axis=1))*.5/marginal[actor]
            totals[int(not initial)] += (weight,weight*tv)
            right['probabilities'] = corrected.tolist()
            if count:
                out.write(',')
            out.write(json.dumps(right,allow_nan=False,separators=(',',':')))
            count += 1
            first += initial
        out.write(']}')
    elapsed = perf_counter()-start
    if count != 24764 or max(drift,error) > 1e-9:
        raise ValueError('incomplete transfer')
    meta = dict(cut=sha,end=checksum(late),corrected=checksum(dest),rows=count,initial=first,
                fraction=fraction,drift=drift,error=error,max_change=maximum,math=math_time,wall=elapsed,
                tv=(totals[:,1]/totals[:,0]).tolist(),combined=totals[:,1].sum()/totals[:,0].sum())
    write(dest.with_suffix('.proof.json'),meta)
    print(tag,meta,flush=True)


def price(a, tag):
    d = a.study
    folder = d/'study171'
    _, ref, bank = sources(d, tag)
    profiles = [p for t in SOURCES for p in (sources(d,t)[1],folder/f'{t}.json')]
    report = folder/f'{tag}.replay.json'
    env = dict(os.environ, GAME_FILE=str(a.game), RUN_DIR=str(bank), REFERENCE=str(ref),
               EQUITY_DIR=str(a.cache), RAYON_NUM_THREADS='2', ALTERNATIVES=os.pathsep.join(map(str,profiles)),
               REPORT=str(report), SUBSETS='1')
    if psutil.virtual_memory().available < 6*2**30:
        raise MemoryError('insufficient room for one reference')
    tick = perf_counter()
    run([a.binary, 'seat_replay', '--ignored', '--nocapture'],check=True,env=env)
    write(folder/f'{tag}.timing.json',dict(wall=perf_counter()-tick,source=checksum(report),
          profiles=[checksum(f) for f in profiles],game=checksum(a.game),reader=checksum(a.binary),
          solution=checksum(bank/'solution.mwsol')))


def result(a):
    d = a.study
    folder = d/'study171'
    policies = {}
    prices = {}
    ids = []
    for t in SOURCES:
        proof = load(folder/f'{t}.proof.json')
        early, late, _ = sources(d,t)
        if [checksum(f) for f in (early,late,folder/f'{t}.json')] != [proof[k] for k in ('cut','end','corrected')]:
            raise ValueError('profile mismatch')
        policies[t] = proof
        ids.extend((proof['end'],proof['corrected']))
    for idx,t in enumerate(SOURCES):
        _, _, bank = sources(d,t)
        timer = load(folder/f'{t}.timing.json')
        f = folder/f'{t}.replay.json'
        run_info = load(bank/'run.json')
        ev = run_info['evaluation']
        hashes = dict(line.split()[::-1] for line in (bank/'hashes.sha256').read_text().splitlines())
        if timer['solution'] != hashes['solution.mwsol'] or timer['profiles'] != ids or checksum(f) != timer['source'] or checksum(bank/'run.json') != hashes['run.json']:
            raise ValueError('invalid bank or replay')
        z = load(f)
        checks = z['checks']
        rows = z['rows']
        names = [x['name'] for x in checks]
        if len(rows)!=4 or len(names)!=8 or any(x['absent'] or x['partial'] or x['seat'] != i or abs(x['gain']-x['stored'])>1e-8 for i,x in enumerate(checks)):
            raise ValueError('missing EV or failed BR reconstruction')
        if abs(sum(x['stored'] for x in checks)-ev['nash_conv'])>1e-8 or any(any(x['restricted']) for x in rows) or max(map(abs,rows[2*idx]['total']))>1e-12:
            raise ValueError('nonzero control or inconsistent prices')
        pairs = {}
        for i,s in enumerate(SOURCES):
            base,alt = rows[2*i:2*i+2]
            def diff(k):
                return np.asarray(alt[k])-np.asarray(base[k])
            total, first, stages, subsets = map(diff,('total','first','stages','subsets'))
            if abs(stages.sum(axis=1)-total).max()>1e-10 or abs(subsets[:,15]-total).max()>1e-10 or abs(subsets[:,0]).max()>1e-12:
                raise ValueError('failed all-stage decomposition')
            pairs[s] = dict(base=base['mean'],adjusted=alt['mean'],mean=total.mean(),first=first.mean(),later=(total-first).mean(),
                            positive=int((total>0).sum()),seat=total.tolist(),first_seat=first.tolist(),stages=stages.mean(axis=0).tolist(),
                            unopened=subsets[:,1].mean(),after_raise=subsets[:,14].mean(),interaction=(total-subsets[:,1]-subsets[:,14]).mean())
            print('BANK',t,'PROFILE',s,pairs[s],flush=True)
        prices[t] = dict(config=run_info['configHash'],control_nc=ev['nash_conv']/8,control_held=ev['held_nash_conv']/8,
                         seats=names,checks=checks,evidence=timer,pairs=pairs)
    if len({b['config'] for b in prices.values()}) != 1 or len({tuple(b['seats']) for b in prices.values()}) != 1:
        raise ValueError('different games')
    return dict(source=policies,banks=prices)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for k in ('study','records','binary','cache','game'):
        p.add_argument(k,type=Path)
    p.add_argument('mode',choices=('make','price','record','check'))
    a = p.parse_args()
    if a.mode in ('make','price'):
        for tag in SOURCES:
            if a.mode == 'make':
                build(a.study,tag)
            else:
                price(a,tag)
    else:
        data = result(a)
        out = a.records/'split-eight.json'
        if a.mode == 'record':
            write(out,data)
        elif data != load(out):
            raise ValueError('record mismatch')
