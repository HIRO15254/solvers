"""Predict changes in closing-call EV using changes in checkdown equity.

Use only preflop ranges for the new solution, with its action EV held back for
scoring. Full-range 1/1/1 cash, 5% to 4 points rounded up. No PF policy edits.
"""
from argparse import ArgumentParser
import json
from math import comb
from pathlib import Path
import struct
import subprocess

from blake3 import blake3
import numpy as np

from checked_blinds import CLASS, COMBOS
from compare import Document
from played import terminal
from screen import checksum


def outcome_counts(path, kind):
    raw = path.read_bytes()
    body = memoryview(raw)[242:]
    shape = {2:(169,169,3),5:(169,169,13,3)}[kind]
    size = 8*int(np.prod(shape))
    if (raw[:40]!=struct.pack('<8sIIQQQ',b'P2TRUNK\0',1,kind,0,0,size)
            or len(body)!=size or raw[72:242]!=b'\x01'*170
            or blake3(body).digest()!=raw[40:72]):
        raise ValueError('need complete, intact HU cache v1')
    return np.frombuffer(body,dtype='<u8').reshape(shape)


def equity_table(path):
    counts = outcome_counts(path,2)
    if not np.array_equal(counts,counts.transpose(1,0,2)[:,:,::-1]):
        raise ValueError('asymmetric HU outcomes')
    hands = np.array(np.triu_indices(52,1)).T
    hero = hands[np.unique(CLASS[tuple(hands.T)],return_index=True)[1]]
    valid = np.zeros((169,169))
    for i,(a,b) in enumerate(hero):
        available = hands[((hands!=a)&(hands!=b)).all(1)]
        valid[i] = np.bincount(CLASS[tuple(available.T)],minlength=169)
    exposure = np.asarray(COMBOS)[:,None]*comb(48,5)
    if not np.array_equal(counts.sum(2),valid*exposure):
        raise ValueError('hand order or board multiplicity mismatch')
    return valid,(counts[:,:,0]+.5*counts[:,:,1])/exposure


def read_blinds(reader, run, profile, seats, stack, table, *, alternatives=()):
    live,ante = [0]*seats,[0]*seats
    live[1] = live[2] = ante[2] = 1
    meta = json.loads((run/'run.json').read_bytes())
    if meta['utilityUnit']!='BB' or len(meta['evaluation']['seats'])!=seats:
        raise ValueError('full range cash required')
    root = ('fold',)*(seats-2)
    actors = {}
    lines = {}
    paths = {root:(np.ones(169),np.ones(169))}
    valid,won = table
    with profile.open(encoding='utf8') as f:
        for node in Document(f).nodes():
            path = tuple(node['path'])
            if path!=root[:len(path)] and path[:len(root)]!=root:
                if lines:
                    break
                continue
            s = node['actor']
            actors[path] = s
            if len(path)<len(root):
                continue
            menu = node['actions']
            p = np.asarray(node['probabilities'])
            if (s not in (1,2) or p.shape!=(169,len(menu)) or not (p>=0.).all()
                    or not np.max(abs(p.sum(1)-1.))<1e-10):
                raise ValueError('invalid blind policy')
            reach = paths.pop(path)
            villain = reach[2-s]
            mass = valid@villain
            if np.min(mass)<=0.:
                raise ValueError('opponent absent')
            for i,move in enumerate(menu):
                child = path+(move,)
                if move.startswith('call:'):
                    pot,k,raises,locked = terminal(child,actors,live,ante,stack)
                    if k!=2 or path in lines or menu.count('fold')!=1:
                        raise ValueError('expected a single closing call')
                    call = int(move.split(':')[1])
                    net = pot-min(4,(pot+19)//20)
                    # Closing a call costs exactly call more than folding.
                    # Return uncalled chips before calculating net pot.
                    equity = (won@villain)/mass
                    lines[path] = dict(actor=s,menu=menu,p=p,index=i,raises=raises,locked=locked,
                                       cd=equity*net-call,weight=reach[s-1]*mass*COMBOS,net=net,cost=call)
                    for name,den,numer,tied in alternatives:
                        award = net*(numer@villain)
                        if tied is not None and net%2:
                            # One contested pot, button at seat zero: SB takes
                            # the odd chip, BB does not. Never round per layer.
                            award += (.5 if s==1 else -.5)*(tied@villain)
                        lines[path][name] = award/(den@villain)-call
                elif move.startswith('raise-to:') or move=='check' and path==root:
                    new = list(reach)
                    new[s-1] = reach[s-1]*p[:,i]
                    paths[child] = tuple(new)
    if paths or not lines:
        raise ValueError('incomplete blind subgame')
    with subprocess.Popen([reader,run/'solution.mwsol'],stdout=subprocess.PIPE) as child:
        head = json.loads(next(child.stdout))
        if (head['hash'],head['iterations'],head['first'],head['bb'])!=(
                meta['configHash'],meta['iterations'],meta['pass1Iterations'],1):
            raise ValueError('different run or chip value')
        count = 0
        for data in child.stdout:
            count += 1
            history,actor,menu,_,strategy,q = json.loads(data)
            key = tuple(history)
            if key not in lines:
                continue
            rec = lines[key]
            if 'gap' in rec or actor!=rec['actor'] or rec['menu']!=menu:
                raise ValueError('different decision')
            np.testing.assert_allclose(strategy,rec['p'],rtol=0,atol=1e-4)
            ev = np.asarray(q)
            if ev.shape!=rec['p'].shape or not np.isfinite(ev).all():
                raise ValueError('missing action EV')
            rec['gap'] = ev[:,rec['index']]-ev[:,menu.index('fold')]
        if child.wait() or head['count']!=count or any('gap' not in x for x in lines.values()):
            raise ValueError('incomplete EV stream')
    ids = dict(config=head['hash'],profile=checksum(profile),solution=checksum(run/'solution.mwsol'),
               boards=head['boards'],iterations=head['iterations'])
    return lines,ids


def compare(old,new):
    if old.keys()!=new.keys():
        raise ValueError('different subgames')
    result = []
    for key,y in new.items():
        x = old[key]
        if any(x[k]!=y[k] for k in ('actor','menu','net','cost','locked','raises')):
            raise ValueError('different game')
        # Prediction never reads the new solution's postflop EV.
        predicted = x['gap'] + (y['cd']-x['cd'])
        weight = y['weight']/y['weight'].sum()
        actual = y['gap']
        def metrics(values):
            error = values-actual
            return dict(mae=float(weight@abs(error)),bias=float(weight@error),
                        wrong=float(weight@((values>0)!=(actual>0))),
                        loss=float(weight@(np.maximum(0.,actual)-actual*(values>0))))
        result.append(dict(path=key,actor=y['actor'],raises=y['raises'],locked=y['locked'],
                           net=y['net'],cost=y['cost'],weight=float(y['weight'].sum()),
                           delta=float(weight@(actual-x['gap'])),equity_part=float(weight@(y['cd']-x['cd'])),
                           old=metrics(x['gap']),transport=metrics(predicted),checkdown=metrics(y['cd'])))
    return result


def run(a):
    table = equity_table(a.table)
    data = [read_blinds(a.reader,folder,p,a.seats,a.stack,table) for folder,p in a.pair]
    if len(data)<2 or len({ids['config'] for _,ids in data})!=1:
        raise ValueError('need matching solutions')
    return dict(table=checksum(a.table),reader=checksum(a.reader),seats=a.seats,stack=a.stack,
                sources=[record for _,record in data],
                trials=[compare(x,data[-1][0]) for x,_ in data[:-1]])


if __name__=='__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('reader',type=Path)
    p.add_argument('table',type=Path)
    p.add_argument('--pair',type=Path,nargs=2,action='append',required=True)
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--stack',type=int,required=True)
    p.add_argument('--out',type=Path,required=True)
    args = p.parse_args()
    doc = run(args)
    with args.out.open('x',encoding='utf8') as f:
        json.dump(doc,f,indent=2,allow_nan=False)
        f.write('\n')
