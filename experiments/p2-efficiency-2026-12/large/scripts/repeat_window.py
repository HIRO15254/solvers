"""Predict the next cumulative strategy by repeating a saved window in realization space.

Apply only to profiles from the same game and phase. A forecast is not a
trained checkpoint. Validate weight/order by replaying a known cumulative save.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
import tempfile
import time

from ensemble import mix
from reweight import mass
from screen import checksum,movement


def project(current,window,out,t,width,cubic=False):
    if not 0<width<=t:raise ValueError('invalid window')
    weight=(lambda k:(k*(k+1))**2)if cubic else mass
    ratio=1-weight(t)/weight(t+width)
    start=time.perf_counter();missing=mix(current,window,out,right_weight=ratio)
    return dict(t=t,width=width,cubic=cubic,right_weight=ratio,unreached=missing,seconds=time.perf_counter()-start,
                current=checksum(current),window=checksum(window),forecast=checksum(out))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('current',type=Path);p.add_argument('window',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--t',type=int,required=True);p.add_argument('--width',type=int,required=True)
    p.add_argument('--cubic',action='store_true');p.add_argument('--previous',type=Path)
    a=p.parse_args()
    if a.previous:
        if a.t<2*a.width:raise ValueError('not enough prefix for the replay')
        with tempfile.TemporaryDirectory(dir=a.out.parent)as tmp:
            replay=Path(tmp)/'replay.json'
            project(a.previous,a.window,replay,a.t-a.width,a.width,a.cubic)
            error=movement(a.current,replay)['tv']
            if not 0<=error<1e-10:raise ValueError(f'failed realization replay: {error}')
    report=project(a.current,a.window,a.out,a.t,a.width,a.cubic)
    if a.previous:report.update(previous=checksum(a.previous),replay_error=error)
    print(json.dumps(report,allow_nan=False))
