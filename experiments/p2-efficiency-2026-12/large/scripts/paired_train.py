"""Change only the final pass's later HU updater's boards, per HU pair rather than by seat."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path

from ordered_train import endpoint,measure
from rank_signal import summary,rows
from rank_train import LIMITS,load,checksum,write,trial,response

MODES=('shared','half','separate')


def read_arm(path,t,limit,c,mode):
    times=measure(path,t,limit)
    logs=(path/'stderr.log').read_text(encoding='utf8').splitlines()
    marks=[l.split()[1:] for l in logs if l.startswith('PAIRED ')]
    diff=MODES.index(mode)*t['boards']//2
    if len(marks)!=t['steps'] or not marks:
        raise ValueError('missing board signatures')
    for i,(iteration,label,sample,changed,early,late) in enumerate(marks,1):
        if (label!=mode or sample!=marks[0][2] or int(iteration)!=i or int(changed)!=diff or
                (early==late)!=(mode=='shared')):
            raise ValueError('wrong stream or board count')
    phases=[json.loads(l[6:]) for l in logs if l.startswith('PROBE ')]
    if [r['iteration'] for r in phases]!=[t['first'],t['steps']]:
        raise ValueError('unexpected iteration markers')
    source=path/'training.jsonl.zst'
    key=['fold','raise-to:5'] if c=='N3' else ['fold','fold','raise-to:3']
    x,=[v for v in rows(source) if v['path']==key and v['actor']==2]
    if x['actions'][0]!='fold' or not x['actions'][1].startswith('call:'):
        raise ValueError('wrong blind call')
    files=['pf-clock.json','pf-all.json']
    return dict(**times,boards=diff,sampling=marks[0][2],signatures=[r[-2:] for r in marks],trial=checksum(path/'trial.json'),
                hashes={k:checksum(path/k) for k in files},training=checksum(source),prep=phases[1]['timings']['board_preparation'],
                bb=[response(path/k,t['seats']) for k in files],all=summary(x['all_ev']),recent=summary(x['recent_ev']))


def run(a,c,g):
    origin=a.study/'study184'/c/g/'current'
    src=a.records/f'rank-train-{c}-{g}-current.json'
    t=load(src)
    prev=load(origin/'trial.json')
    binary=checksum(a.binary)
    if (t['trial']!=checksum(origin/'trial.json') or t['config']!=checksum(origin/'input.toml') or
            t['binary']==binary or t['seed']!=prev['seed'] or (t['limit'],t['steps'])!=LIMITS[c]):
        raise ValueError('wrong current-reach control')
    text=(origin/'input.toml').read_text(encoding='utf8')
    out=a.study/'study186'/c/g
    result=dict(source=checksum(src),seed=t['seed'],case=c,binary=binary,patch=checksum(a.records/'scripts/paired-boards.patch'),
                control=t['binary'],limit=t['limit'],steps=t['steps'],boards=prev['boards'],runs={})
    # Reverse execution order for the second training seed. The original is also graded at the same count.
    for m in MODES if g=='a' else reversed(MODES):
        dest=out/m
        if a.stage=='learn' or (a.stage=='continue' and not (dest/'trial.json').exists()):
            out.mkdir(parents=True,exist_ok=True)
            os.environ.update(ACTIVE_ROWS='full',SYNC_PLANES='1',PAIR_BOARDS=m)
            for k in ('SYNC_MATCH','SYNC_INITIAL','SIBLING'):
                os.environ.pop(k,None)
            trial(a.binary,out,m,prev['seats'],prev['steps'],prev['boards'],prev['eval_boards'],prev['first'],prev['seed'],
                  prev['window'],'single',arm=prev['arm'],eval_seed=prev['eval_seed'],threads=prev['threads'],seconds=t['limit'],
                  make_fixture=lambda *_:text)
        rec=load(dest/'trial.json')
        if (rec['binary']!=binary or checksum(dest/'input.toml')!=t['config'] or
                checksum(dest/f"prefix-{rec['first']}.json")!=prev['prefix'] or any(prev[k]!=rec[k] for k in
                ('prefix','seed','eval_seed','config','boards','eval_boards','first','steps','threads','arm','window','variant','mode'))):
            raise ValueError('unmatched protocol')
        if m=='shared':
            reference=endpoint(origin,prev)
            if endpoint(dest,rec)!=reference:
                raise ValueError('changed control')
            result['proof']=reference
        item=read_arm(dest,rec,t['limit'],c,m)
        result['runs'][m]=item
        print('PAIR',c,g,m,item['sampling'],item['step'],round(item['final'],3),'C-F',round(item['all']['call_fold'],4),
              'Call %',[round(100*v[1],2) for v in item['bb']],flush=True)
    for group in zip(*(result['runs'][m]['signatures'] for m in MODES),strict=True):
        if len({r[0] for r in group})!=1 or len({r[1] for r in group})!=3:
            raise ValueError('early stream changed or late stream repeated')
    file=a.records/f'paired-train-{c}-{g}.json'
    if a.stage=='check':
        if load(file)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('paired training receipt mismatch')
    else:
        write(file,result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('learn','continue','collect','check'))
    p.add_argument('case',choices=LIMITS)
    p.add_argument('learners',nargs='+',choices=('a','b'))
    a=p.parse_args()
    for g in a.learners:
        run(a,a.case,g)
