"""Reproduce 190 exactly, or split only the second pass's training board stream by actor."""
from argparse import ArgumentParser
import os
from pathlib import Path

from held_train import trial,load,checksum,endpoint


def run(a,c,g,mode):
    ref=a.study/'study190'/c/g/'normal'
    old=load(ref/'trial.json')
    source=load(a.records/f'depth-train-{c}-{g}.json')['runs']['normal']
    if source['trial']!=checksum(ref/'trial.json') or old['config']!=checksum(ref/'input.toml'):
        raise ValueError('reference changed')
    root=a.study/'study194'/c/g
    path=root/mode
    if a.stage=='learn' and not (path/'trial.json').exists():
        root.mkdir(parents=True,exist_ok=True)
        os.environ.update(HU_VIEW='normal',ID_REFERENCE=str(ref.resolve()),ACTIVE_ROWS='full',SYNC_PLANES='1')
        for k in ('SYNC_MATCH','SYNC_INITIAL','SIBLING','PAIR_BOARDS','ROLE_PF','SPLIT_TURNS','SAVE_DRIFT'):
            os.environ.pop(k,None)
        if mode=='roles':
            os.environ['ROLE_PF']='1'
        else:
            os.environ['SAVE_DRIFT']='1'
            if mode=='split':
                os.environ['SPLIT_TURNS']='1'
        text=(ref/'input.toml').read_text(encoding='utf8')
        trial(a.binary,root,mode,old['seats'],old['steps'],old['boards'],old['eval_boards'],old['first'],old['seed'],old['window'],
              'single',arm=old['arm'],threads=old['threads'],eval_seed=old['eval_seed'],make_fixture=lambda *_:text,
              compare=[] if mode=='roles' else [(mode,'drift')])
    now=load(path/'trial.json')
    if (now['binary']!=checksum(a.binary) or now['config']!=checksum(path/'input.toml') or
            any(now[k]!=old[k] for k in ('config','seed','prefix','seats','steps','boards','eval_boards','first','arm','eval_seed','window','threads','variant','mode')) or
            [int(t.split()[2]) for t in now['tables'] if t.startswith('TABLE 2 ')]!=[1,8,16]):
        raise ValueError('configuration changed')
    native=dict(now,scores=[s for s in now['scores'] if s['name']=='all-all'])
    if mode!='split' and endpoint(path,native)!=endpoint(ref,old):
        raise ValueError('changed control')
    if mode=='split' and checksum(path/'training.jsonl.zst')==checksum(ref/'training.jsonl.zst'):
        raise ValueError('missing independent draws')
    print('MATCH',c,g,mode,now['seed'],now['steps'],now['window'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('learn','check'))
    p.add_argument('panel',choices=('roles','pair'))
    p.add_argument('cases',nargs='+',choices=('N3','N4'))
    a=p.parse_args()
    for c in a.cases:
        for g in 'ab':
            for m in (['roles'] if a.panel=='roles' else (['same','split'] if g=='a' else ['split','same'])):
                run(a,c,g,m)
