"""Vary only the relative HU rank reference, keeping a matched final-pass clock."""
from argparse import ArgumentParser
from pathlib import Path
import os
import tomllib

from compare import COMBOS,TOTAL_COMBOS
from menu_train import setup,load,write,checksum,trial

# Stop beyond the time limit to record the first excluded step as well.
LIMITS={'N3':(10,33),'N4':(24,24)}
MODES=('current','average')


def response(file,n):
    node,=[r for r in load(file)['nodes'] if r['actor']==2 and len(r['path'])==n-1 and
           r['path'][:-1]==['fold']*(n-2) and r['path'][-1].startswith('raise-to:')]
    if len(node['actions'])!=3 or node['actions'][0]!='fold' or not node['actions'][1].startswith('call:'):
        raise ValueError('not BB vs SB open')
    return [sum(w*p for w,p in zip(COMBOS,col,strict=True))/TOTAL_COMBOS for col in zip(*node['probabilities'],strict=True)]


def run(a,c,g,mode):
    prev,base,old=setup(a.study,a.records,c,g)
    binary=load(a.records/'packed-train-R3-a.json')['binaries']['packed']
    if checksum(a.binary)!=binary:
        raise ValueError('wrong training build')
    ref=a.study/'study181'/c/g
    receipt=load(a.records/f'menu-train-{c}-{g}.json')
    if checksum(ref/'input.toml')!=receipt['config'] or checksum(ref/'trial.json')!=receipt['source']:
        raise ValueError('different multi-size base')
    limit,steps=LIMITS[c]
    text=old.replace('reach = "current"',f'reach = "{mode}"')
    for key,value in (('max_iterations',steps),('check_every',steps),('eval_boards',8)):
        before=prev['eval_boards'] if key=='eval_boards' else prev['steps']
        text=text.replace(f'{key} = {before}\n',f'{key} = {value}\n')
    cfg=tomllib.loads(old)
    cfg['solver']['stop'].update(max_iterations=steps,check_every=steps)
    cfg['solver']['leaves'].update(reach=mode,eval_boards=8)
    if tomllib.loads(text)!=cfg:
        raise ValueError('unintended config difference')
    root=a.study/'study184'/c/g
    folder=root/mode
    if a.stage=='learn':
        root.mkdir(parents=True,exist_ok=True)
        os.environ.update(SYNC_PLANES='1',ACTIVE_ROWS='full')
        for key in ('SYNC_MATCH','SYNC_INITIAL','SIBLING'):
            os.environ.pop(key,None)
        trial(a.binary,root,mode,prev['seats'],steps,prev['boards'],8,prev['first'],prev['seed'],steps//4,
              'single',arm=prev['arm'],threads=prev['threads'],eval_seed=prev['eval_seed'],seconds=limit,
              make_fixture=lambda *_:text)
    t=load(folder/'trial.json')
    if ((folder/'input.toml').read_bytes()!=text.encode() or t['config']!=checksum(folder/'input.toml') or
            t['steps']!=steps or t['eval_boards']!=8 or t['binary']!=binary or any(t[k]!=prev[k] for k in
            ('seed','seats','boards','first','threads','arm','eval_seed'))):
        raise ValueError('different training protocol')
    lines=(folder/'stderr.log').read_text(encoding='utf8').splitlines()
    def clock(tag):
        tokens,=[l.split()[1:] for l in lines if l.startswith(tag+' ')]
        return tokens
    step,seconds,budget=clock('SYNC_CLOCK')
    excluded,after=clock('SYNC_OVER')
    if not (int(step)+1==int(excluded) and float(seconds)<=float(budget)==limit<float(after)<=t['time']['seconds']):
        raise ValueError('invalid clock bracket')
    prefix=f"prefix-{t['first']}.json"
    files=[prefix,'pf-clock.json','pf-all.json']
    if t['prefix']!=checksum(folder/prefix) or (mode=='current' and t['prefix']!=receipt['prefix']):
        raise ValueError('mismatched first pass')
    tracks={}
    for study,tag in (('study163','single'),('study181','multi')):
        source=a.study/study/c/g
        expected={'cut':base['split'],'all':base['control']} if tag=='single' else receipt['files']
        for k in ('cut','all'):
            if checksum(source/f'pf-{k}.json')!=expected[k]:
                raise ValueError('trajectory changed')
        if checksum(source/prefix)!=(base if tag=='single' else receipt)['prefix']:
            raise ValueError('earlier first pass changed')
        tracks[tag]=[response(source/file,t['seats']) for file in (prefix,'pf-cut.json','pf-all.json')]
    result=dict(case=c,seed=t['seed'],mode=mode,trial=checksum(folder/'trial.json'),binary=t['binary'],config=t['config'],
                files={file:checksum(folder/file) for file in files},limit=limit,step=int(step),seconds=float(seconds),
                over=float(after),steps=steps,training=t['time']['seconds'],wall=t['wall'],prefix=t['prefix_seconds'],
                bb=[response(folder/file,t['seats']) for file in files],history=tracks)
    dest=a.records/f'rank-train-{c}-{g}-{mode}.json'
    if a.stage=='check':
        if load(dest)!=result:
            raise ValueError('training receipt mismatch')
    else:
        write(dest,result)
    print('RANK',c,g,mode,step,seconds,after,'Call %',[round(row[1]*100,2) for row in result['bb']],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('learn','collect','check'))
    p.add_argument('case',choices=LIMITS)
    p.add_argument('learners',nargs='+',choices=('a','b'))
    a=p.parse_args()
    for g in a.learners:
        for mode in MODES if (g=='a')==(a.case=='N3') else reversed(MODES):
            run(a,a.case,g,mode)
