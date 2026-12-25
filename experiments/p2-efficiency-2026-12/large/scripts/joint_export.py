"""Compare the simultaneous export with a measured next iteration, keeping strategy trajectories intact."""
from argparse import ArgumentParser
from functools import partial
import os
from pathlib import Path

import numpy as np

from bank_replay import replay
from ordered_train import GAMES_TRAIN,inputs,load,write
from policy_curve import prepare,transform
from pure_horizon import comparison
from screen import checksum
from sync_fixture import fixture
from sync_run import trial
from transfer_game import GAMES,build
from transfer_scores import report


SEEDS={'B':(10803,70800),'I':(10823,70810),'A':(10843,70820),'F':(1503,68000)}
PATHS={'all':'pf-original.json','both':'pf-both.json','following':'pf-all.json'}


def setup(study,c):
    if c=='A':
        return GAMES_TRAIN[c],study/'study37/dense4',study/'study86/A/a-all'
    return GAMES[c],study/f'study69/{c}/bank',study/f'study69/{c}/a'


def error(p,q):
    if p.keys()!=q.keys():
        raise ValueError('tree changed')
    return max(float(np.max(abs(v-q[k]))) for k,v in p.items())


def learn(binary,study,records,root,c,g,*,plan=None):
    if plan is None:
        game,bank,old=setup(study,c)
        cfg=load(old/'trial.json')
        start=SEEDS[c][0]
    else:
        game,bank,cfg,start=plan
    seed=start+10*(g=='b')
    steps=cfg['steps']
    os.environ.update(SYNC_PLANES='1',SYNC_MATCH='1')
    os.environ.pop('SYNC_INITIAL',None)
    row=trial(binary,root,g,game.seats,steps+1,cfg['boards'],cfg['eval_boards'],cfg['first'],seed,cfg['window'],
              'single',arm=cfg['arm'],eval_seed=cfg['eval_seed'],make_fixture=fixture if c=='A' else partial(build,game=game))
    folder=root/g
    if inputs(folder)!=inputs(bank) or (folder/'training.jsonl.zst').exists():
        raise ValueError('different game or unnecessary history')
    log=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
    stamp,=[s for s in log if s.startswith('JOINT_STEP ')]
    _,step,base,copy,next_time=stamp.split()
    base,copy,next_time=map(float,(base,copy,next_time))
    if int(step)!=steps or min(base,copy,next_time)<=0 or base+copy+next_time>row['time']['seconds']+1e-9:
        raise ValueError('invalid step timing')
    files={k:checksum(folder/f) for k,f in PATHS.items()}
    if len(set(files.values()))!=len(files):
        raise ValueError('empty adjustment or next iteration')
    times={}
    for line in log:
        if line.startswith('JOINT_COST '):
            _,name,t,save=line.split()
            times[name]=dict(seconds=float(t),save=float(save))
    if set(times)!={'adjusted','both','pure'} or any(min(t.values())<=0 for t in times.values()):
        raise ValueError('invalid export timing')
    before=load(folder/'pf-original.json')
    source,weights,_=prepare(before)
    pure=load(folder/'pf-pure.json')
    p,_,_=prepare(pure)
    diff=max(float(abs(weights[k]@(p[k]-v)).max()) for k,v in source.items())
    for doc in (pure,before):
        transform(doc,'redistribute')
    joined,_,_=prepare(load(folder/'pf-both.json'))
    separate=error(prepare(before)[0],prepare(load(folder/'pf-adjusted.json'))[0])
    combined=error(prepare(pure)[0],joined)
    if max(diff,separate,combined)>1e-10:
        raise ValueError('native distribution differs or unmatched action flow')
    r=dict(seed=seed,steps=steps,binary=row['binary'],config=row['config'],prefix=row['prefix'],prefix_seconds=row['prefix_seconds'],
           second=base,copy=copy,next_seconds=next_time,times=times,profiles=files,adjusted=checksum(folder/'pf-adjusted.json'),
           pure=checksum(folder/'pf-pure.json'),frozen=checksum(folder/'frozen-tables.bin'),combined_error=combined,
           adjusted_error=separate,mass_error=diff)
    if c=='F':
        ref=load(records/'balance-clock-F.json')['training']['ab'.index(g)]
        prior=load(records/'pure-horizon-F.json')['training']['ab'.index(g)]
        s=study/f'study107/F/{g}-both.json'
        baseline=load(records/'pure-horizon-cost.json')['measurements']['ab'.index(g)]
        if (files['all']!=ref['original'] or files['following']!=ref['following'] or checksum(s)!=prior['both']['after'] or
                r['prefix']!=ref['prefix'] or baseline['seed']!=seed or r['frozen']!=checksum(study/f'study69/F/{g}/frozen-tables.bin')):
            raise ValueError('historical step did not reproduce')
        r['oracle']=error(prepare(load(s))[0],joined)
        r['old']=baseline['total']
        if r['oracle']>1e-10:
            raise ValueError('different historical combination')
    write(root/f'{g}.json',r)
    print('JOINT_LEARN',c,seed,base,next_time,times['both'],combined,r.get('oracle'),flush=True)


def grade(replay_binary,cache,study,records,root,c,*,plan=None):
    if plan is None:
        game,bank,_=setup(study,c)
        start,draw=SEEDS[c]
    else:
        game,bank,cfg,start=plan
        draw=cfg['eval_seed']
    b=load(bank/'trial.json')
    training=[load(root/f'{g}.json') for g in 'ab']
    modes=('both',) if c=='F' else tuple(PATHS)
    files=[]
    fixed=[]
    for i,(g,t) in enumerate(zip('ab',training,strict=True)):
        if start+i*10!=t['seed'] or inputs(root/g)!=inputs(bank) or t['binary']!=training[0]['binary']:
            raise ValueError('different training source')
        paths={k:root/g/f for k,f in PATHS.items()}
        if {k:checksum(path) for k,path in paths.items()}!=t['profiles']:
            raise ValueError('different profile')
        fixed.append(paths['all'])
        files.extend(paths[k] for k in modes)
    if len({start,start+10,draw,draw+1,b['seed']})!=5:
        raise ValueError('overlapping seed')
    data=replay(replay_binary,cache,bank,root/'prices',files,seed=draw)
    write(root/'prices.json',data)
    r=report(root,game,data,modes=modes,prices_dir=root/'prices',fixed_paths=fixed)
    data.pop('scores')
    if c=='F':
        original=records/'pure-horizon-F.json'
        old=load(original)
        if any(data[k]!=old['bank'][k] for k in ('sha256','binary','eval_seed','threads','eval_boards')):
            raise ValueError('historical prices differ')
        for key in ('summary','paired'):
            for m in ('all','following'):
                r[key][m]=old[key][m]
        r['oracle']=max(abs(a[k]-z[k]) for a,z in zip(r['paired']['both'],old['paired']['both'],strict=True)
                        for k in ('conv','held','absolute','signed','bias'))
        r['source']=checksum(original)
    r.update(case=c,training=training,bank={**data,'seed':b['seed']},fail={m:comparison(r,m,'both') for m in ('all','following')})
    write(root/'result.json',r)
    print('JOINT_EVAL',c,[round(r['summary'][m]['conv'],7) for m in PATHS],r['fail'],r.get('oracle'),flush=True)


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    for k in ('binary','replay_binary','cache','study','records','out'):
        parser.add_argument(k,type=Path)
    parser.add_argument('case',choices=SEEDS)
    parser.add_argument('tasks',nargs='+',choices=('a','b','grade'))
    a=parser.parse_args()
    root=a.out/a.case
    root.mkdir(parents=True,exist_ok=True)
    for g in a.tasks:
        if g=='grade':
            grade(a.replay_binary,a.cache,a.study,a.records,root,a.case)
        else:
            learn(a.binary,a.study,a.records,root,a.case,g)
