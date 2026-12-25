"""Separate a single extra iteration, the update rule and the export-only prior on 40bb."""
import argparse
import json
from functools import partial
import os
from pathlib import Path

from bank_replay import replay
from first_follow import replace
from ordered_train import inputs,load,write
from screen import checksum
from sequence_run import ARMS,GAMES_COMPARE
from sync_run import trial
from transfer_game import build
from transfer_scores import report


def equal_step(binary,root,out,g,training):
    cfg=load(root/f'{g}-later'/'trial.json')
    base=training['runs']['all']['step']
    if training['runs']['later']['step']!=base+1 or training['runs']['centered']['step']!=base:
        raise ValueError('expected one extra iteration')
    if checksum(binary)!=training['binary'] or cfg['seed']!=training['seed']:
        raise ValueError('different learner')
    os.environ['SYNC_PLANES']='1'
    os.environ.pop('SYNC_INITIAL',None)
    for count in (base+1,base):
        name=f'{g}-{count}'
        r=trial(binary,out,name,3,count,cfg['boards'],cfg['eval_boards'],cfg['first'],cfg['seed'],
                cfg['window'],'single',arm=ARMS['later'],eval_seed=cfg['eval_seed'],make_fixture=partial(build,game=GAMES_COMPARE['D']))
        if (r['prefix']!=training['prefix'] or inputs(out/name)!=inputs(root/f'{g}-later') or
                checksum(out/name/'frozen-tables.bin')!=checksum(root/f'{g}-later'/'frozen-tables.bin')):
            raise ValueError('different prefix, menu or tables')
        if count==base+1 and checksum(out/name/'pf-all.json')!=training['runs']['later']['strategy']:
            raise ValueError('matched-length rerun differs from the original clock export')


def contrast(binary,cache,bank,root,out,ref):
    paths=[]
    conversions=[]
    modes=('all','correct','later','both','full','full_correct','full_later','full_both')
    controls=[]
    for g,t in zip('ab',ref['training'],strict=True):
        s=t['runs']['all']['step']
        controls.append(root/f'{g}-all'/'pf-all.json')
        for name,source,step in [('regular',root/f'{g}-all'/'pf-clock.json',s),
                                 ('matched',out/f'{g}-{s}'/'pf-all.json',s),
                                 ('full',controls[-1],t['steps']),('full-later',root/f'{g}-later'/'pf-all.json',t['steps'])]:
            corrected=out/f'{g}-{name}.json'
            if name=='regular':
                corrected=source.with_name('pf-initial.json')
                if checksum(corrected)!=t['runs']['all']['correction']['strategy']:
                    raise ValueError('changed regular correction')
            else:
                conversions.append(replace(source,root/f'{g}-all'/'prefix-8.json',step,corrected))
            paths.extend([source,corrected])
    prices=out/'prices'
    result=replay(binary,cache,bank,prices,paths,seed=ref['bank']['eval_seed'])
    if any(result[k]!=ref['bank'][k] for k in ('sha256','binary','threads','eval_boards')):
        raise ValueError('different pricing')
    write(prices/'prices.json',result)
    d=report(root,GAMES_COMPARE['D'],result,modes=modes,prices_dir=prices,fixed_paths=controls)
    # Numeric seat keys become strings in the persisted reference.
    if json.loads(json.dumps(d['paired']['all'],allow_nan=False))!=ref['paired']['all']:
        raise ValueError('regular clock results do not match')
    result.pop('scores')
    d.update(bank=result,conversions=conversions,source=checksum(root/'base.json'))
    write(out/'contrast.json',d)
    print('CONTROLLED',d['summary'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('binary','pricing','cache','bank','root','out'):
        p.add_argument(name,type=Path)
    p.add_argument('tasks',nargs='+',choices=('a','b','contrast'))
    a=p.parse_args()
    ref=load(a.root/'base.json')
    if ref['code']!='D' or ref['tag']!='base':
        raise ValueError('only the 40bb test has the required timing gap')
    a.out.mkdir(parents=True,exist_ok=True)
    for task in a.tasks:
        if task=='contrast':
            contrast(a.pricing,a.cache,a.bank,a.root,a.out,ref)
        else:
            equal_step(a.binary,a.root,a.out,task,ref['training']['ab'.index(task)])
