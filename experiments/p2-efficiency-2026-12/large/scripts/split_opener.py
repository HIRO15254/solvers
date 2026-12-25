"""Partition later decisions by whether this player made the first raise."""
from argparse import ArgumentParser
from pathlib import Path
from time import perf_counter

import numpy as np

from split_roles import CASES,LONG,Document,checksum,estimate,grade,inputs,load,mass,prepare,write


MODES=('opener','defender')


def classify(nodes):
    lookup={}
    groups={}
    size={k:0 for k in ('entry',*MODES)}
    count=dict(size)
    parents={}
    for row in nodes:
        k=tuple(row['path'])
        s=row['actor']
        if k:
            actor,labels,prior,raiser=lookup[k[:-1]]
            if raiser is None and k[-1].startswith('raise-to:'):
                raiser=actor
            seen={**prior,actor:(k[:-1],labels.index(k[-1]))}
        else:
            seen={}
            raiser=None
        if k in lookup:
            raise ValueError('duplicate history')
        lookup[k]=s,row['actions'],seen,raiser
        group='entry' if s not in seen else 'opener' if s==raiser else 'defender'
        groups[k]=group
        parents[k]=seen.get(s)
        width=len(row['actions'])
        if width>1:
            count[group]+=1
            size[group]+=8*169*width
    return groups,parents,dict(count=count,size=size,rows=len(groups))


def make(a,c,g,files,previous,root):
    prefix=a.study/'study150'/c/g/'pf-all.json' if c in LONG else files[0].parent/'pf-cut.json'
    if checksum(prefix)!=previous['prefix']:
        raise ValueError('different cut')
    early,plain,full=map(load,(prefix,*files[:2]))
    groups,parents,stats=classify(plain['nodes'])
    if stats['size']['entry']!=previous['entry_bytes']:
        raise ValueError('first action count changed')
    q=prepare(full)[0]
    p=prepare(plain)[0]
    ratio=mass(previous['cut'])/mass(previous['end'])
    hashes={}
    errors={}
    times={}
    for mode in MODES:
        # Only retain own prior sequences for selected branches; forced actions have unit probability.
        joint={}
        ones=np.ones((2,169))
        error=seconds=0.
        doc=load(files[0])
        for node,part in zip(doc['nodes'],early['nodes'],strict=True):
            k=tuple(node['path'])
            if any(node[x]!=part[x] for x in ('path','actor','actions')):
                raise ValueError('wrong prefix metadata')
            if groups[k] not in ('entry',mode):
                continue
            before=parents[k]
            if before is None:
                reach=ones
            else:
                parent,action=before
                reach=joint[parent][:,:,action]
            if len(node['actions'])==1:
                joint[k]=reach[:,:,None]
                continue
            head=np.asarray(part['probabilities'])
            tick=perf_counter()
            joint[k]=np.stack((head,p[k]))*reach[:,:,None]
            _,r,e=estimate(head,p[k],reach[0],reach[1],ratio,groups[k]=='entry')
            seconds+=perf_counter()-tick
            error=max(error,e,float(abs(r-q[k]).max()))
            node['probabilities']=r.tolist()
        path=root/f'{g}-{mode}.json'
        write(path,doc)
        out=prepare(load(path))[0]
        for k,group in groups.items():
            if group in ('entry',mode):
                error=max(error,float(abs(out[k]-q[k]).max()))
            elif not np.array_equal(out[k],p[k]):
                raise ValueError('changed excluded decision')
        if error>1e-10:
            raise ValueError('partial prefix differs from full computation')
        hashes[mode]=checksum(path)
        errors[mode]=error
        times[mode]=seconds
    print('CUT',c,g,stats,errors,times,flush=True)
    return dict(**stats,**hashes,error=errors,seconds=times)


def run(a,c):
    root=a.study/'study174'/c
    src=a.records/f'roles-parts-{c}.json'
    before=load(src)
    meta=a.records/f'opener-parts-{c}.json'
    if a.stage=='make':
        root.mkdir(parents=True,exist_ok=True)
        records=[]
    else:
        records=load(meta)
    for i,g in enumerate('ab'):
        files,info=inputs(a,c,g,i)
        if any(before[i][key]!=value for key,value in info.items()):
            raise ValueError('different first-action inputs')
        if a.stage=='make':
            records.append(dict(seed=info['seed'],previous=checksum(src),**make(a,c,g,files,before[i],root)))
        elif records[i]['previous']!=checksum(src) or records[i]['seed']!=info['seed']:
            raise ValueError('unmatched records')
    if a.stage=='make':
        write(meta,records)
    else:
        grade(a,c,root,meta,records,MODES,a.records/f'opener-grade-{c}.json')


def storage(a):
    ref=load(a.records/'roles-storage.json')
    path=a.study/'shelter'/'2-1000.json'
    if checksum(path)!=ref['source']:
        raise ValueError('different eight-player game')
    with path.open(encoding='utf-8') as src:
        _,_,stats=classify(Document(src).nodes())
    if (stats['rows']!=ref['rows'] or stats['size']['entry']!=ref['entry_bytes'] or
            sum(stats['size'].values())+(stats['rows']-sum(stats['count'].values()))*8*169!=ref['full_bytes']):
        raise ValueError('incorrect counts')
    print('LARGE_STORAGE',stats)
    write(a.records/'opener-storage.json',dict(**stats,previous=checksum(a.records/'roles-storage.json')))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('make','storage','grade','saved'))
    p.add_argument('cases',nargs='*')
    a=p.parse_args()
    if a.stage=='storage':
        storage(a)
    else:
        for c in a.cases or CASES:
            if c not in CASES:
                p.error('unknown case')
            run(a,c)
