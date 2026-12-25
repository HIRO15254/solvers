"""Full solves versus packed release, with an archived third comparison for every result."""
from argparse import ArgumentParser
import json
from pathlib import Path

from release_packed import PLANS,checksum,inspect,load,make,solve,write


def phase_time(folder,iterations):
    rows=[json.loads(line) for line in (folder/'progress.jsonl').read_bytes().splitlines() if line]
    final=[r for r in rows if r['phase']=='final-pass']
    if final[0]['phase_iteration']!=0 or final[-1]['phase_iteration']!=iterations:
        raise ValueError('wrong interval endpoints')
    stamps=[r['elapsed_secs'] for r in final]
    if any(x>=y for x,y in zip(stamps,stamps[1:])):
        raise ValueError('non-monotone clock')
    return stamps[-1]-stamps[0]


def compare(a,key):
    seats,seed,order=PLANS[key]
    dest=a.study/'study176'/key
    cfg=dest/'input.toml'
    archived=a.records/f'release-packed-{key}.json'
    ref=load(archived)
    if a.action=='run':
        dest.mkdir(parents=True)
        cfg.write_bytes(make(key).encode())
    if cfg.read_bytes()!=make(key).encode() or checksum(cfg)!=ref['config']:
        raise ValueError('unexpected input')
    bins=dict(A=a.base,B=a.triple)
    hashes={k:checksum(v) for k,v in bins.items()}
    if hashes['A']!=ref['binaries']['B'] or hashes['B'] in ref['binaries'].values():
        raise ValueError('expected archived packed solver and new update-only solver')
    measurements={}
    for tag in order:
        folder=dest/tag
        if a.action=='run':
            solve(bins[tag],cfg,folder)
        proof,timing=inspect(a.reader,folder,cfg,bins[tag])
        if proof!=ref['proof']:
            raise ValueError((key,tag,'differs from original',sorted(k for k in proof if proof[k]!=ref['proof'][k])))
        timing['interval']=phase_time(folder,8 if key[0].isdigit() else 4)
        measurements[tag]=timing
        print(key,tag,timing,flush=True)
    delta={k:100*(measurements['B'][k]/measurements['A'][k]-1) for k in ('wall','interval','reported')}
    print('TRIPLE_MATCH',key,ref['proof']['values'],delta,flush=True)
    out=dict(case=key,seats=seats,seed=seed,order=order,threads=3,reference=checksum(archived),
             binaries=hashes,config=ref['config'],proof=ref['proof'],time=measurements,delta=delta)
    path=a.records/f'release-triple-{key}.json'
    if a.action=='check':
        if load(path)!=out:
            raise ValueError('receipt mismatch')
    else:
        write(path,out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('base','triple','reader','study','records'):
        p.add_argument(name,type=Path)
    p.add_argument('action',choices=('run','collect','check'))
    p.add_argument('cases',nargs='+',choices=PLANS)
    a=p.parse_args()
    for key in a.cases:
        compare(a,key)
