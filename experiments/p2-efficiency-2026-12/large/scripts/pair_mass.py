"""Change only the layout of the lower and tied card sums, not the PF tree or probabilities."""
from argparse import ArgumentParser
from pathlib import Path

from ordered_train import load,write
from real_packed import collect
from real_sibling import run,times
from screen import checksum


def verify(a):
    packed=load(a.records/'real-packed.json')
    for name,digest in packed['source'].items():
        directory=a.root if name=='2-1000.json' else a.root/'part1000-run'
        if checksum(directory/name)!=digest:
            raise ValueError('different Large source')
    if not a.saved:
        run(a.binary,a.cache,a.root,a.log)
    data=collect(a.log,load(a.records/'real-sibling.json'))
    prev={(x['z'],x['seed']):x for x in packed['samples']}
    for r in data['samples']:
        old=prev.pop((r['z'],r['seed']))
        if any(v!=old[k] for k,v in r.items() if k!='ns'):
            raise ValueError('changed updates, group layout or input')
    if prev:
        raise ValueError('missing samples')
    for n,t in data['counts'].items():
        rows=[r for r in data['samples'] if r['count']==int(n)]
        t['omit']={str(z):times([r for r in rows if r['z']!=z])['delta'] for z in sorted({r['z'] for r in rows})}
        print('PAIR_MASS',n,t['delta'],t['faster'],min(t['omit'].values()),max(t['omit'].values()),flush=True)
    name='pair-mass'+(f'-{a.repeat}' if a.repeat else '')+'.json'
    write(a.records/name,dict(binary=checksum(a.binary),source=packed['source'],**data))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','root','log','records'):
        p.add_argument(k,type=Path)
    p.add_argument('--repeat',choices=('b','c'))
    p.add_argument('--saved',action='store_true')
    verify(p.parse_args())
