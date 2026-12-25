"""A fixed extra-iteration control for the joint first-action extraction."""
import argparse
import json
import os
from pathlib import Path
import tomllib

from handoff_run import LIMITS
from open_extract import extract, grade
from screen import checksum
from sync_run import trial


SCHEDULE={3:(160,(853,857)),4:(128,(859,863))}


def train(binary,root,n,g):
    steps,seeds=SCHEDULE[n]
    first,_,boards,_=LIMITS[n]
    os.environ['SYNC_PLANES']='1'
    root.mkdir(parents=True,exist_ok=True)
    base=f'{g}{n}-ref'
    records={}
    for extra in ([0,1] if g=='a' else [1,0]):
        key='more' if extra else 'ref'
        records[key]=trial(binary,root,f'{g}{n}-{key}',n,steps+extra,boards,16,first,seeds[g=='b'],steps//4,'single')
    if records['ref']['prefix']!=records['more']['prefix']:
        raise ValueError('changed first pass')
    a,b=[tomllib.loads((root/f'{g}{n}-{k}/input.toml').read_text(encoding='utf-8')) for k in ('ref','more')]
    if any(a[k]!=b[k] for k in ('tree','table','economics','ranges')):
        raise ValueError('game changed')
    row=extract(root/base,root/base/'pf-joint.json',n,'joint')
    row.update(seed=seeds[g=='b'],steps=steps,seconds_per_step=records['ref']['time']['seconds']/(steps-first),
               controls={k:{i:r[i] for i in ('config','binary','prefix','time','wall','steps')} for k,r in records.items()})
    print('EXTRA',base,row['seconds'],row['seconds_per_step'],flush=True)
    (root/base/'pair.json').write_text(json.dumps(row,indent=1,allow_nan=False)+'\n',encoding='utf-8')


def compare(binary,cache,banks,root,out,n):
    steps,seeds=SCHEDULE[n]
    modes=('ref','more','joint')
    paths=[]
    changes={}
    for g,seed in zip('ab',seeds,strict=True):
        base=root/f'{g}{n}-ref'
        proof=json.loads((base/'pair.json').read_bytes())
        src=base/'pf-all.json'
        extra=root/f'{g}{n}-more/pf-all.json'
        new=base/'pf-joint.json'
        if (seed,steps,checksum(src),checksum(new))!=(proof['seed'],proof['steps'],proof['before'],proof['after']):
            raise ValueError('mismatched source')
        if checksum(extra)!=checksum(extra.with_name(f'{steps+1}.json')):
            raise ValueError('mismatched extra step')
        changes[g]=dict(**proof,more=checksum(extra))
        paths.extend([src,extra,new])
    work=out/str(n)
    work.mkdir(parents=True)
    grade(binary,cache,banks,root,work,n,paths,modes,changes,40251)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary',type=Path)
    parser.add_argument('root',type=Path)
    parser.add_argument('g',choices=('a','b','compare'))
    parser.add_argument('seats',type=int,nargs='+',choices=SCHEDULE)
    parser.add_argument('--grade',nargs=3,type=Path,metavar=('CACHE','BANKS','OUT'))
    args=parser.parse_args()
    if (args.g=='compare')!=bool(args.grade):
        parser.error('compare requires --grade CACHE BANKS OUT')
    for n in args.seats:
        if args.grade:
            cache,banks,out=args.grade
            compare(args.binary,cache,banks,args.root,out,n)
        else:
            train(args.binary,args.root,n,args.g)
