"""Replay the ordinary HU path with shadow counterfactuals before each RFI player's update."""
from argparse import ArgumentParser
import os
from pathlib import Path

from held_train import trial,load,checksum,endpoint


def run(a,c,g):
    ref=a.study/'study190'/c/g/'normal'
    old=load(ref/'trial.json')
    source=load(a.records/f'depth-train-{c}-{g}.json')['runs']['normal']
    if source['trial']!=checksum(ref/'trial.json') or old['config']!=checksum(ref/'input.toml'):
        raise ValueError('reference configuration changed')
    root=a.study/'study193'/c
    path=root/g
    if a.stage=='learn':
        root.mkdir(parents=True,exist_ok=True)
        os.environ.update(HU_VIEW='normal',ID_REFERENCE=str(ref.resolve()),ACTIVE_ROWS='full',SYNC_PLANES='1')
        for k in ('SYNC_MATCH','SYNC_INITIAL','SIBLING','PAIR_BOARDS'):
            os.environ.pop(k,None)
        text=(ref/'input.toml').read_text(encoding='utf8')
        trial(a.binary,root,g,old['seats'],old['steps'],old['boards'],old['eval_boards'],old['first'],old['seed'],old['window'],
              'single',arm=old['arm'],threads=old['threads'],eval_seed=old['eval_seed'],make_fixture=lambda *_:text)
    now=load(path/'trial.json')
    if (now['binary']!=checksum(a.binary) or endpoint(path,now)!=endpoint(ref,old) or
            any(now[k]!=old[k] for k in ('config','seed','prefix','seats','steps','boards','eval_boards','first','arm','eval_seed','window','threads','variant','mode')) or
            [int(t.split()[2]) for t in now['tables'] if t.startswith('TABLE 2 ')]!=[1,8,16]):
        raise ValueError('diagnostics changed training')
    print('ID_MATCH',c,g,now['seed'],now['steps'],now['window'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('learn','check'))
    p.add_argument('cases',nargs='+',choices=('N3','N4'))
    a=p.parse_args()
    for c in a.cases:
        for g in 'ab':
            run(a,c,g)
