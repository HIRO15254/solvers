"""One simultaneous soft policy edit from stored action values. Experiment only.

Do not modify the solution/checkpoint. Price on new boards at a fixed HU and
three-way continuation, not on the action-value sample used for the edit.
"""
from argparse import ArgumentParser
import json
import math
from pathlib import Path
import subprocess
import time

from panel import grade, gap
from screen import movement, checksum


def tilt(row,values,temperature,limit,margin=0.):
    if not values:
        return row
    if not all(math.isfinite(v)for v in values):
        raise ValueError('invalid payout')
    best=max(v for p,v in zip(row,values,strict=True)if p>0.)
    x=[p*math.exp(max(-limit,min(0.,v-best+margin)/temperature)) if p else 0.
       for p,v in zip(row,values,strict=True)]
    z=math.fsum(x)
    return [p/z for p in x]


def read_source(reader,run,profile):
    report=json.loads((run/'run.json').read_bytes())
    if report['utilityUnit']!='BB':
        raise ValueError('cash only')
    raw=json.loads(profile.read_bytes());nodes={tuple(r['path']):r for r in raw['nodes']}
    if len(nodes)!=len(raw['nodes']):
        raise ValueError('duplicate information set')
    with subprocess.Popen([reader,run/'solution.mwsol'],stdout=subprocess.PIPE)as proc:
        h=json.loads(next(proc.stdout));ev={}
        if (h['hash'],h['iterations'],h['first'])!=(report['configHash'],report['iterations'],report['pass1Iterations']):
            raise ValueError('unexpected solution provenance')
        for line in proc.stdout:
            path,actor,actions,pot,saved,values=json.loads(line);key=tuple(path);src=nodes[key]
            if key in ev or src['actor']!=actor or src['actions']!=actions or len(values)!=169:
                raise ValueError('different tree')
            for actual,rounded in zip(src['probabilities'],saved,strict=True):
                if max(abs(x-y)for x,y in zip(actual,rounded,strict=True))>1e-4:
                    raise ValueError('not the original unrounded PF')
            ev[key]=(values,pot/h['bb'])
        if proc.wait() or ev.keys()!=nodes.keys():
            raise ValueError('incomplete action-value source')
    return raw,ev,report


def exchange(raw, values, *, previous=None):
    """Split a bounded EV move by frequency/composition or agreement with prior drift."""
    from itertools import combinations
    import numpy as np
    from compare import COMBOS

    names = ('full', 'other', 'aligned') if previous is not None else ('full', 'mix', 'level')
    if previous is not None and len(previous['nodes']) != len(raw['nodes']):
        raise ValueError('different prior tree')
    out = {k: [] for k in names}
    counts = dict.fromkeys(out, 0)
    seats = 1 + max(node['actor'] for node in raw['nodes'])
    reach = {(): np.tile(np.asarray(COMBOS, dtype=float), (seats, 1))}
    for index, node in enumerate(raw['nodes']):
        key = tuple(node['path'])
        actor = node['actor']
        w = reach.pop(key)
        rows, pot = values[key]
        p = np.array(node['probabilities'])
        if p.shape != (169, len(node['actions'])) or not np.allclose(p.sum(axis=1), 1, atol=1e-10, rtol=0):
            raise ValueError('malformed profile')
        if previous is not None:
            prior = previous['nodes'][index]
            if any(node[k] != prior[k] for k in ('actor', 'path', 'actions')):
                raise ValueError('different previous decisions')
            old = np.asarray(prior['probabilities'])
            if (old.shape != p.shape or np.any(old < 0) or
                    not np.allclose(old.sum(axis=1), 1, atol=1e-10, rtol=0)):
                raise ValueError('invalid previous profile')
        for i, act in enumerate(node['actions']):
            child = (*key, act)
            if child in values:
                reach[child] = w.copy()
                reach[child][actor] *= p[:, i]
        valid = np.array([bool(r) for r in rows]) & (w[actor] > 0)
        ev = np.asarray([r or [0.] * p.shape[1] for r in rows])
        if ev.shape != p.shape or not np.isfinite(ev).all():
            raise ValueError('bad EVs')
        total, component = np.zeros_like(p), np.zeros_like(p)
        for i, j in combinations(range(p.shape[1]), 2):
            joint = valid * p[:, i] * p[:, j]
            mass = w[actor] @ joint
            if not mass:
                continue
            score = np.clip((ev[:, i] - ev[:, j]) / max(.1, pot * .20), -.4, .4)
            move = joint * score
            if previous is None:
                part = joint * ((w[actor] @ move) / mass)
            else:
                # Compare odds by cross multiplication, even when an old
                # action had zero support. Ties provide no trend evidence.
                drift = p[:, i] * old[:, j] - p[:, j] * old[:, i]
                part = np.where(drift * score > 0., move, 0.)
            total[:, i] += move
            total[:, j] -= move
            component[:, i] += part
            component[:, j] -= part
        if previous is None and np.max(np.abs(w[actor] @ (total - component))) > 1e-10:
            raise ValueError('composition changed the original weighted marginal')
        for name, delta in zip(names, (total, total - component, component), strict=True):
            new = p + delta
            if (not np.isfinite(new).all() or np.any(new < 0) or np.any((new > 0) != (p > 0))
                    or np.max(np.abs(new.sum(axis=1) - 1)) > 1e-10):
                raise ValueError('invalid exchange')
            counts[name] += int(np.any(new != p, axis=1).sum())
            out[name].append(dict(node, probabilities=new.tolist()))
    if reach or not all(counts.values()):
        raise ValueError('incomplete or ineffective exchange')
    return out, counts


def variants(a):
    raw,ev,report=read_source(a.reader,a.run,a.profile)
    names=['base'];files=[a.profile];times=[0.]
    # label, early odds limit and pot fraction, later limits, dead band.
    rules=[('soft',2.,.20,2.,.20,0.),('medium',4.,.05,4.,.05,0.),('bold',16.,.01,16.,.01,0.),
           ('deep',1.,.05,4.,.05,0.),('late',1.,.01,16.,.01,0.)]
    if a.exchange:
        started=time.perf_counter()
        adjusted,_=exchange(raw,ev)
        for name,rows in adjusted.items():
            dest=a.dest/f'{name}.json'
            dest.write_text(json.dumps(dict(raw,nodes=rows),separators=(',',':'),allow_nan=False),encoding='utf8')
            names.append(name);files.append(dest);times.append(time.perf_counter()-started)
        rules=[]
    elif a.conservative:
        rules=[rules[0],('small',1.25,.40,1.25,.40,0.),('margin',2.,.20,2.,.20,.01),
               ('split',2.,.20,4.,.05,0.),('split-margin',2.,.20,4.,.05,.01),
               ('before',2.,.20,1.,.20,0.),('after',1.,.20,2.,.20,0.)]
    for label,early,early_scale,late,late_scale,band in rules:
        started=time.perf_counter();out=[]
        for src in raw['nodes']:
            path=tuple(src['path'])
            values,pot=ev[path]
            deep=sum(act.startswith('raise-to:')for act in path)>=2
            odds,scale=(late,late_scale)if deep else (early,early_scale)
            if odds==1.:
                out.append(src);continue
            temp=max(.1,pot*scale);limit=math.log(odds)
            adjusted=[tilt(row,v,temp,limit,pot*band)for row,v in zip(src['probabilities'],values,strict=True)]
            out.append(dict(src,probabilities=adjusted))
        times.append(time.perf_counter()-started)
        dest=a.dest/f'{label}.json';dest.write_text(json.dumps(dict(raw,nodes=out),separators=(',',':'),allow_nan=False),encoding='utf8')
        names.append(label);files.append(dest)
    return names,files,times,{s['seat']:s['position'] for s in report['evaluation']['seats']}


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('reader',type=Path)
    p.add_argument('run',type=Path);p.add_argument('profile',type=Path);p.add_argument('dest',type=Path)
    p.add_argument('--seeds',type=int,nargs='+',default=[12031,12032]);p.add_argument('--boards',type=int,default=64)
    modes=p.add_mutually_exclusive_group()
    modes.add_argument('--conservative',action='store_true',help='test adjustment size, margin and raise-level interactions')
    modes.add_argument('--exchange',action='store_true',help='separate EV changes in level and hand composition')
    a=p.parse_args();a.dest.mkdir(parents=True,exist_ok=False)
    labels,paths,times,positions=variants(a)
    model=a.run/'checkpoint.mwckpt'
    report=dict(binary=checksum(a.binary),checkpoint=checksum(model),solution=checksum(a.run/'solution.mwsol'),
                boards=a.boards,profiles=[],scores=[])
    for name,path,t in zip(labels,paths,times,strict=True):
        report['profiles'].append(dict(name=name,hash=checksum(path),seconds=t,tv=movement(a.profile,path)['tv']))
    for seed in a.seeds:
        rows=grade(a.binary,model,paths,['--seed',str(seed),'--eval-boards',str(a.boards)])
        error=gap(rows[0],rows[1])
        if error>1e-10:
            raise ValueError('reference does not match checkpoint')
        scores=[]
        for label,e in zip(labels,rows[1:],strict=True):
            n=len(e['seats'])
            r=dict(label=label,conv=e['nash_conv']/n,held=e['held_nash_conv']/n,aux=e['auxiliary_nash_conv']/n,
                   worst=max(s['gain']for s in e['seats']),seats={positions[s['seat']]:s['gain']for s in e['seats']})
            scores.append(r)
            print('TILT',seed,label,*[round(r[k],6)for k in ['conv','held','aux','worst']],flush=True)
        report['scores'].append(dict(seed=seed,error=error,rows=scores))
    (a.dest/'tilt.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf8')


if __name__=='__main__':
    main()
