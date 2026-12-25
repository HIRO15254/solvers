"""Replay one long standard solution in the earlier uncompressed study engine."""
from argparse import ArgumentParser
from pathlib import Path
from audit_training import EVAL, load, checksum, write, trial
from id_windows import rows


def compare(a):
    d=a.study/'study201'
    source=d/'bank'
    old=d/'before-packing'
    b=load(source/'trial.json')
    if a.action=='learn':
        trial(a.binary,d,old.name,3,256,8,16,8,22039,100,'single',arm='base',threads=2,eval_seed=EVAL)
    t=load(old/'trial.json')
    fields=('arm','mode','variant','seats','steps','boards','eval_boards','first','seed','eval_seed','window','threads','prefix','config')
    if t['binary']!=checksum(a.binary) or b['binary']==t['binary'] or any(t[k]!=b[k] for k in fields):
        raise ValueError('unmatched control')
    names=['prefix-8.json','input.toml','pf-all.json','training.jsonl.zst',*(f'all-all-{e}.jsonl.zst' for e in [EVAL,EVAL+1])]
    matches={}
    for name in names:
        f,g=old/name,source/name
        if name.endswith('.zst'):
            n=0
            for x,y in zip(rows(f),rows(g),strict=True):
                if x!=y:
                    raise ValueError(('unequal prices',name,n,x['path']))
                n+=1
            if n==0:
                raise ValueError('empty comparison')
        else:
            if f.read_bytes()!=g.read_bytes():
                raise ValueError(('different file',name))
            n=None
        matches[name]=dict(before=checksum(f),after=checksum(g),rows=n)
    for x,y in zip(t['scores'],b['scores'],strict=True):
        for key in ('nash_conv','held_nash_conv','seats'):
            if x['eval'][key]!=y['eval'][key]:
                raise ValueError(('different score',key))
    result=dict(config={k:b[k] for k in fields},before=t['binary'],after=b['binary'],matches=matches,
                runs=[checksum(q/'trial.json') for q in [old,source]])
    output=a.records/'audit-identity.json'
    if a.action=='check':
        if load(output)!=result:
            raise ValueError('control records changed')
    else:
        write(output,result)
    print('Verified',t['steps'],[(k,v['rows']) for k,v in matches.items()])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('action',choices=('learn','collect','check'))
    compare(p.parse_args())
