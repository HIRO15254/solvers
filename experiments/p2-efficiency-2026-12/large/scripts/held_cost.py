"""Accept time comparisons only after identical PF snapshots and end scores."""
import argparse
import json
from pathlib import Path
from screen import checksum


def checked(folder):
    data=json.loads((folder/'result.json').read_bytes())
    if (data['arm']!='seed3+shallow+launch=8+reuse=5' or
            checksum(folder/'input.toml')!=data['config'] or
            [r['t'] for r in data['points']]!=list(range(16,145,16))):
        raise ValueError('need a protected-opener trial')
    previous=0.
    for r in data['points']:
        if not r['seconds']>previous or checksum(folder/f"{r['t']}.json")!=r['profile']:
            raise ValueError('invalid clock or profile')
        previous=r['seconds']
    return data


def pair(before,after):
    if before['binary']==after['binary']:
        raise ValueError('same executable')
    if any(before[k]!=after[k] for k in ('arm','seed','original','config','native','common')):
        raise ValueError('different run or final score')
    for a,b in zip(before['points'],after['points'],strict=True):
        if any(a[k]!=b[k] for k in ('t','profile','table')):
            raise ValueError(f"mismatch at {a['t']}")
    seconds=[r['points'][-1]['seconds'] for r in (before,after)]
    active=[t-r['points'][0]['seconds'] for t,r in zip(seconds,(before,after),strict=True)]
    return dict(before=before,after=after,seconds=seconds,after16=active)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('before',type=Path)
    p.add_argument('after',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    result=pair(checked(a.before),checked(a.after))
    with a.out.open('x',encoding='utf8') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')
    print('HELD_RESULTS',result['seconds'],result['after16'])
