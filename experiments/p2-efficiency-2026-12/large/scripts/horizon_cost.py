"""Charge both copy/serialization steps to the final response, retaining the original timing separately."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from ordered_train import load,write
from policy_curve import prepare,transform
from screen import checksum


def charge(path,records):
    ref=records/'pure-horizon-F.json'
    data=load(ref)
    result=[]
    with TemporaryDirectory(dir=path) as work:
        for g,prior in zip('ab',data['training'],strict=True):
            time=load(records/f'pure-horizon-F-{g}-time.json')
            source=path/g/'pf-match-pure.json'
            target=Path(work)/f'{g}.json'
            original=path/f'{g}-both.json'
            if (time['pure']!=prior['pure']['after'] or checksum(original)!=prior['both']['after'] or
                    checksum(path/g/'pf-all.json')!=time['original'] or time['binary']!=load(path/g/'trial.json')['binary']):
                raise ValueError('different trial or profile')
            t=perf_counter()
            doc=load(source)
            transform(doc,'redistribute')
            target.write_text(json.dumps(doc,separators=(',',':'),allow_nan=False),encoding='utf-8')
            elapsed=perf_counter()-t
            src,_,_=prepare(load(source))
            pure,_,_=prepare(load(path/f'{g}-pure.json'))
            q,_,_=prepare(load(target))
            ref_q,_,_=prepare(load(original))
            err=max(float(abs(ref_q[k]-q[k]).max()) for k in q)
            first=max(float(abs(src[k]-pure[k]).max()) for k in src)
            if (first!=time['error'] or err>1e-10 or q.keys()!=ref_q.keys() or pure.keys()!=src.keys() or elapsed<=0):
                raise ValueError('different input or combined strategy')
            total=elapsed+time['seconds']+time['save']
            result.append(dict(seed=time['seed'],input=checksum(source),combined=checksum(target),error=err,elapsed=elapsed,total=total,
                               next_seconds=time['extra']))
            print('COST',time['seed'],total,time['extra'],err,flush=True)
    write(records/'pure-horizon-cost.json',dict(source=checksum(ref),measurements=result))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('path',type=Path)
    p.add_argument('records',type=Path)
    a=p.parse_args()
    charge(a.path,a.records)
