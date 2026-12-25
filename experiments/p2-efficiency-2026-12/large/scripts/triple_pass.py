"""Three-way reach and update ablation. All arms already use rank codes and paired settlements."""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from real_sibling import run,times
from size_sample import DRAWS,checksum,estimate,load,write


def paired(samples,mode):
    rows=[]
    for sample in samples:
        pairs=[(int(k==mode),t) for k,t in zip(sample['order'],sample['ns'],strict=True) if k in (0,mode)]
        rows.append(dict(sample,order=[k for k,_ in pairs],ns=[v for _,v in pairs]))
    return rows


def summary(bins,rows):
    return dict(weighted=estimate(bins,rows),raw=times(rows),
                quicker=sum(times([r])['delta']<0 for r in rows),
                strata=[estimate([b],rows) for b in bins],
                panels=[[estimate(bins,rows,panel=i,seed=s) for s in DRAWS] for i in (0,1)])


def verify(log,ref,prior,public):
    lines=log.read_text(encoding='utf8').splitlines()
    dims,=[list(map(int,x.partition('REAL_TREE ')[2].split())) for x in lines if 'REAL_TREE ' in x]
    bins=[json.loads(x[9:]) for x in lines if x.startswith('REAL_BIN ')]
    rows=[json.loads(x.partition('REAL_PACKED ')[2]) for x in lines if x.startswith('REAL_PACKED ')]
    if (dims!=[ref[k] for k in ('decisions','nodes','hu')] or
            bins!=[{k:t[k] for k in ('cap','selected','sizes')} for t in prior['bins']] or
            not any('test result: ok. 1 passed;' in x for x in lines)):
        raise ValueError('tree or sample changed')
    totals=[0,0,0]
    for r,t in zip(rows,prior['samples'],strict=True):
        keys=['count','hits','nodes','seed','slots','z']
        if public:
            keys.append('digest')
        if any(r[k]!=t[k] for k in keys) or len(r['digest'])!=64:
            raise ValueError('unmatched external reference')
        order=[0,1,2,3,3,2,1,0] if r['seed']==DRAWS[0] else [3,2,1,0,0,1,2,3]
        if r['order']!=order or len(r['ns'])!=len(order) or min(r['ns'])<=0:
            raise ValueError('bad timing order')
        a,b,c=r['triple']
        if not 0<=b<=a<=c or any(v%r['count'] for v in (a,b,c)):
            raise ValueError('invalid eligibility count')
        totals=[x+y for x,y in zip(totals,r['triple'],strict=True)]
    if min(totals)<=0:
        raise ValueError('untested action shape')
    arms={name:summary(prior['bins'],paired(rows,m)) for m,name in enumerate(('tail','update','both'),1)}
    for k,v in arms.items():
        print(k,'quicker',v['quicker'],'weighted',round(v['weighted']['delta'],4),'raw',round(v['raw']['delta'],4),
              'strata',[round(x['delta'],3) for x in v['strata']],
              'split',[round(x['delta'],3) for g in v['panels'] for x in g])
    print('HITS',totals)
    return dict(samples=rows,counts=totals,arms=arms)


def main(a):
    public=a.tag=='public'
    earlier=a.records/'size-sample.json'
    prior=load(earlier)
    ref=load(a.records/'real-sibling.json')
    d=a.study
    source=d/('shelter' if public else 'protected')/'part1000-run'
    pf=d/('shelter' if public else 'steady')/'2-1000.json'
    files={name:source/name for name in ('run.toml','pass1.profile.json')}
    hashes={k:checksum(path) for k,path in files.items()}
    if any(hashes[k]!=prior['source'][k] for k in files):
        raise ValueError('changed input or initial profile')
    hashes['2-1000.json']=checksum(pf)
    if hashes['2-1000.json']!=load(a.records/'split-eight.json')['source'][a.tag]['end']:
        raise ValueError('different final strategy')
    root=d/'study175'
    log=root/('walk.log' if public else 'standard.log')
    if a.action=='run':
        root.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=root) as folder:
            link=Path(folder)
            (link/'part1000-run').mkdir()
            for name,path in files.items():
                (link/'part1000-run'/name).hardlink_to(path)
            (link/'2-1000.json').hardlink_to(pf)
            run(a.binary,a.cache,link,log)
    result=verify(log,ref,prior,public)
    output=dict(source=hashes,previous=checksum(earlier),binary=checksum(a.binary),log=checksum(log),**result)
    path=a.records/f'triple-pass-{a.tag}.json'
    if a.action=='check':
        if output!=load(path):
            raise ValueError('saved receipt mismatch')
    else:
        write(path,output)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for key in ('binary','cache','study','records'):
        p.add_argument(key,type=Path)
    p.add_argument('tag',choices=('public','standard'))
    p.add_argument('action',choices=('run','collect','check'))
    main(p.parse_args())
