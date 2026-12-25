"""Compare normal and packed g3 runs from the bit-store experiment."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import struct

from hu_precision import payload


def digest(f,length):
    h=sha256()
    while length:
        chunk=f.read(min(1024**2,length))
        if not chunk:raise ValueError('short read')
        length-=len(chunk);h.update(chunk)
    return h.hexdigest()


def result(root):
    profiles={p.name:sha256(p.read_bytes()).hexdigest()for p in sorted(root.glob('[12]-*.json'))}
    if not profiles:raise ValueError('no snapshots')
    stats=[];quality=[]
    for line in (root/'log').read_text().splitlines():
        if line.startswith('COMPUTE '):
            d=json.loads(line[8:]);stats.append({k:d[k]for k in ('phase','t','dense','retained','s')if k in d})
        if line.startswith('QUALITY '):
            d=json.loads(line[8:]);d['eval'].pop('evaluation_seconds');quality.append(d)
    if not stats or not quality:raise ValueError('missing telemetry')
    with (root/'run/checkpoint.mwckpt').open('rb')as f:
        start,end,t=payload(f,352,14789376,3,29,17)
        f.seek(10);header_size,=struct.unpack('<Q',f.read(8));origin=50+header_size
        f.seek(origin);header=digest(f,84) # Omit elapsed seconds, not the iteration or identity.
        f.seek(8,1);pf=digest(f,start-f.tell());hu=digest(f,end-start)
        regression=digest(f,29*3*8*(1+169*4));tables=digest(f,struct.unpack('<Q',f.read(8))[0])
        f.seek(struct.unpack('<Q',f.read(8))[0],1);begin=f.tell();n=f.seek(0,2)-32-begin;f.seek(begin)
        actions=digest(f,n)
    return dict(iteration=t,header=header,profiles=profiles,quality=quality,pf=pf,hu=hu,
                regression=regression,tables=tables,actions=actions,action_bytes=n),stats


def compare(left,right):
    a,x=result(left);b,y=result(right)
    if a!=b:raise ValueError(f'different fields: {[k for k in a if a[k]!=b[k]]}')
    if not all(l['dense']==l['retained']==r['dense'] and 0<r['retained']<=l['dense'] and
               (l['phase'],l['t'])==(r['phase'],r['t'])for l,r in zip(x,y,strict=True)):
        raise ValueError('mismatched storage, iteration or phase')
    return dict(equality=a,dense=x,packed=y)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__);p.add_argument('dense',type=Path);p.add_argument('packed',type=Path)
    a=p.parse_args();print(json.dumps(compare(a.dense,a.packed),allow_nan=False))
