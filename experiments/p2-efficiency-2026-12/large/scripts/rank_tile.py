"""Generate all blind HU cash showdown rank adjustments from trained PF profiles."""
from argparse import ArgumentParser
import json
from math import comb
from pathlib import Path
import subprocess

import numpy as np

from bunched_calls import fold_weights
from call_transport import outcome_counts
from checked_blinds import COMBOS, extract
from compare import Document
from played import terminal
from screen import checksum


def gains(cache):
    a = outcome_counts(cache/'t2-v1.bin',2)
    b = outcome_counts(cache/'t2-ranks-v1.bin',5)
    if not np.array_equal(b.sum(2),5*a):
        raise ValueError('inconsistent rank counts')
    eye = np.eye(13)[::-1]
    hands = eye[np.arange(169)//13]+eye[np.arange(169)%13]
    left = 4.-hands[:,None,:]-hands[None,:,:]
    slope = (b-left[:,:,:,None]/48.*(5*a[:,:,None,:]))
    slope /= np.array(COMBOS)[:,None,None,None]*comb(48,5)
    return slope.reshape(169,169,39).astype('<f4')


def tasks(file, n, stack):
    fit,delta = fold_weights(extract(file,n)[0][:-2])
    root = ('fold',)*(n-2)
    actors = {}
    live,ante = [0]*n,[0]*n
    live[1] = live[2] = ante[2] = 1
    ranges = {root:(fit,fit)}
    with file.open(encoding='utf8') as f:
        for row in Document(f).nodes():
            path = tuple(row['path'])
            if len(path)>=len(root) and path[:len(root)]!=root:
                break
            s = row['actor']
            actors[path] = s
            if len(path)<len(root):
                continue
            if s not in (1,2):
                raise ValueError('invalid seat')
            current = ranges.pop(path)
            p = np.asarray(row['probabilities'])
            for i,label in enumerate(row['actions']):
                if label=='fold':
                    continue
                child = path+(label,)
                after = list(current)
                after[s-1] = p[:,i]*after[s-1]
                if label.startswith('raise-to:') or path==root and label=='check':
                    ranges[child] = after
                    continue
                pot,k,_,_ = terminal(child,actors,live,ante,stack)
                if k!=2 or pot%2!=1:
                    raise ValueError('expected two blinds and one ante')
                net = pot-min((pot+19)//20,4)
                for seat in (1,2):
                    risk = pot//2+int(seat==2)
                    payoff = np.asarray([net,(net+int(seat==1))//2,0])-risk
                    tilt = (delta[:,None]*payoff).astype('<f4').ravel()
                    yield tilt,after[2-seat]
    if ranges:
        raise ValueError('missing blind paths')


def run(a):
    board = gains(a.cache)
    full = [t for f in a.files for t in tasks(f,a.seats,a.stack)]
    if not full or any((r<=0).any() for _,r in full):
        raise ValueError('expected dense average strategy')
    samples = list(full)
    for j,(tilt,rho) in enumerate(full):
        # Sparse rows also exercise the last partial tile and non-contiguous hands.
        samples.append((tilt,np.where(np.arange(169)%10==j%10,rho,0.)))
    data = bytearray(memoryview(board).cast('B'))
    for tilt,rho in samples:
        data.extend(memoryview(tilt).cast('B'))
        data.extend(memoryview(rho).cast('B'))
    stream = subprocess.run([a.binary],input=data,stdout=subprocess.PIPE,check=True).stdout.splitlines()
    count,micros,alloc = map(int,stream[0].split())
    if count!=len(samples):
        raise ValueError('missing timed rows')
    values = np.array([json.loads(s) for s in stream[1:count+1]])
    # Independent check using the flattened matrix and the original f32 terms.
    for result,(tilt,rho) in zip(values,samples,strict=True):
        expect = np.cumsum(board*tilt,axis=2,dtype=np.float32)[:,:,-1]
        ref = np.cumsum(expect*rho,axis=1)[:,-1]
        np.testing.assert_array_equal(result,ref)
    times = {'dense':[],'sparse':[]}
    for s in stream[count+1:]:
        key,x,y = s.decode().split()
        times[key].append([int(x),int(y)])
    if any(len(v)!=12 for v in times.values()):
        raise ValueError('incomplete pairs')
    return dict(profiles=[checksum(p) for p in a.files],binary=checksum(a.binary),seats=a.seats,
                stack=a.stack,dense=len(full),terms=count*169,build_us=micros,allocation=alloc,ns=times)


if __name__=='__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('cache',type=Path)
    p.add_argument('files',type=Path,nargs='+')
    p.add_argument('--seats',type=int,required=True)
    p.add_argument('--stack',type=int,required=True)
    p.add_argument('--out',type=Path,required=True)
    a = p.parse_args()
    data = run(a)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(data,f,indent=2,allow_nan=False)
        f.write('\n')
