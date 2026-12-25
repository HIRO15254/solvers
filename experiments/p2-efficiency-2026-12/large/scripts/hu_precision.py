"""Probe the exponent range of sampled HU state, never replacing a checkpoint.

For trusted v11 checkpoints with regression and solved three-way leaves only.
The product's admission and full checksum validation are still needed to
restore a run. Supply layout counts from its matching resource report.
"""
from argparse import ArgumentParser
import hashlib
import json
import math
import os
from pathlib import Path
import struct

from table_slice import varint


def payload(f,nodes,slots,seats,hu,three):
    if min(nodes,slots,hu,three)<1 or not 3<=seats<=9:raise ValueError('invalid shape')
    tag,ver,size=struct.unpack('<8sHQ',f.read(18))
    if tag!=b'SLVRMWCP' or ver!=11 or size>256*1024**2:raise ValueError('not a v11 checkpoint')
    f.seek(50+size)
    name,v,t,elapsed=struct.unpack('<8sI64xQd',f.read(92))
    if name!=b'P2L1STA1' or v not in (1,2) or not math.isfinite(elapsed):raise ValueError('bad state header')
    # Each nonroot node has exactly one incoming edge. PF profile, regrets,
    # sums take one real per edge/class; reaches take two per node/seat/class.
    start=f.tell()+8*169*(3*(nodes-1)+2*nodes*seats)
    end=start+16*slots
    f.seek(end+hu*seats*8*(1+169*4))
    cache_size,=struct.unpack('<Q',f.read(8));token=varint(three)
    if not three+len(token)<=cache_size<=64*1024**2 or f.read(len(token))!=token:
        raise ValueError('layout misses three-way table header')
    f.seek(cache_size-len(token),1)
    metadata,=struct.unpack('<Q',f.read(8))
    trailing=os.fstat(f.fileno()).st_size-f.tell()-metadata-32
    if not metadata or (v==1 and trailing!=0) or (v==2 and (trailing<=0 or trailing%4)):
        raise ValueError('bad footer offset')
    return start,end,t


def wide32(x):
    # Sign, all 11 exponent bits, and 20 fractional bits; ties to even.
    bits,=struct.unpack('<Q',struct.pack('<d',x))
    upper=(bits+0x7fffffff+((bits>>32)&1))>>32
    return struct.unpack('<d',struct.pack('<Q',upper<<32))[0]


def probe(f,shape):
    start,end,t=payload(f,**shape)
    blocks=16;chunk=min(32768,(end-start)//(8*blocks));single=struct.Struct('<f');parts=[]
    for i in range(blocks):
        at=start+8*(((2*i+1)*(end-start))//(16*blocks)-chunk//2)
        f.seek(at);raw=f.read(chunk*8)
        if len(raw)!=chunk*8:raise ValueError('short HU sample')
        nz=negative=lost=positive_lost=small=huge=0;lo=math.inf;hi=worst=0.
        wide_lost=wide_overflow=0;wide_error=0.
        for (x,)in struct.iter_unpack('<d',raw):
            if not math.isfinite(x):raise ValueError('nonfinite stored value')
            if not x:continue
            u=abs(x);negative+=x<0;nz+=1;lo=min(lo,u);hi=max(hi,u)
            y=wide32(u)
            if not math.isfinite(y):
                wide_overflow+=1
            else:
                wide_lost+=y==0;wide_error=max(wide_error,abs(u-y)/u)
            if u>float.fromhex('0x1.fffffep127'):
                huge+=1;continue
            reduced=single.unpack(single.pack(u))[0]
            lost+=reduced==0;positive_lost+=reduced==0 and x>0;small+=0<reduced<2.**-126
            worst=max(worst,abs(u-reduced)/u)
        parts.append(dict(offset=at-start,sample=hashlib.sha256(raw).hexdigest(),nonzero=nz,negative=negative,lost=lost,
                          positive_lost=positive_lost,subnormal=small,overflow=huge,minimum=lo if nz else None,
                          maximum=hi,worst=worst,wide_lost=wide_lost,wide_overflow=wide_overflow,wide_error=wide_error))
    return dict(iteration=t,shape=shape,hu_bytes=end-start,words_per_sample=chunk,parts=parts)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__);p.add_argument('checkpoint',type=Path)
    for name in ('nodes','slots','seats','hu','three'):p.add_argument('--'+name,type=int,required=True)
    args=vars(p.parse_args());path=args.pop('checkpoint')
    with path.open('rb')as f:result=probe(f,args)
    print(json.dumps(result,allow_nan=False))
