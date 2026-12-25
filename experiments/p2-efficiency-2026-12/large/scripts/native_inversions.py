"""Time native preflop exchange including signal capture, and compare to a real extra iteration."""
from argparse import ArgumentParser
from functools import partial
import os
from pathlib import Path

from bank_replay import replay
from joint_export import error,setup
from ordered_report import validate
from ordered_train import inputs,load,write
from overlay_inversions import sources
from policy_curve import prepare
from screen import checksum
from sync_fixture import fixture
from sync_run import trial
from transfer_game import build
from transfer_scores import report


SEEDS={'D':(12523,72510),'A':(12543,72520),'B':(12503,72500)}
PATHS={'all':'pf-original.json','joint':'pf-both.json','overlay':'pf-overlay.json','following':'pf-all.json'}


def timings(folder,steps):
    lines=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
    def values(label):
        return [s.split()[1:] for s in lines if s.startswith(label+' ')]
    (mark,base,copy,following),=values('JOINT_STEP')
    (count,cells,accum),=values('OPENING_COST')
    times={k:dict(compute=float(work),write=float(save)) for k,work,save in values('JOINT_COST')}
    if set(times)!={'both','overlay'} or int(mark)!=steps or int(count)<1 or int(cells)<2*169*int(count):
        raise ValueError('wrong export end or missing counters')
    total=float(accum)+sum(times['overlay'].values())
    if min(float(copy),float(base),float(following),float(accum),*(v for t in times.values() for v in t.values()))<=0:
        raise ValueError('bad timing record')
    return dict(training=float(base),snapshot=float(copy),extra=float(following),history=float(accum),nodes=int(count),
                bytes=int(cells)*16,times=times,charged=total,ratio=total/float(following))


def verify_legacy(a,folder,c,t,legacy):
    ref=a.records/f'overlay-inversions-{c}.json'
    r=load(ref)['training'][0]
    source=a.study/f'study124/{c}'
    if (t['seed']!=r['seed'] or t['steps']!=r['steps'] or t['profiles']['all']!=r['profiles']['all'] or
            t['prefix']!=checksum(legacy/f"prefix-{t['first']}.json") or t['nodes']!=r['overlay']['nodes']):
        raise ValueError('different baseline or tracked decisions')
    errors={}
    for mode in ('joint','overlay'):
        prior=source/f'a-{mode}.json'
        if checksum(prior)!=r['profiles'][mode]:
            raise ValueError('different reference profile')
        p=prepare(load(prior))[0]
        q=prepare(load(folder/PATHS[mode]))[0]
        errors[mode]=error(p,q)
    if max(errors.values())>1e-10:
        raise ValueError(('native and independent reconstruction differ',errors))
    print('NATIVE_MATCH',c,t['seed'],errors,flush=True)
    return dict(source=checksum(ref),errors=errors)


def learn(a,root,c,bank,game):
    legacy=sources(a.study,a.records,c,'a')[0]
    cfg=load(legacy/'trial.json')
    g=a.task
    seed=cfg['seed'] if g=='check' else SEEDS[c][0]+10*'ab'.index(g)
    steps=cfg['steps']
    os.environ.update(SYNC_PLANES='1',SYNC_MATCH='1')
    os.environ.pop('SYNC_INITIAL',None)
    row=trial(a.binary,root,g,game.seats,steps+1,cfg['boards'],cfg['eval_boards'],cfg['first'],seed,cfg['window'],
              'single',arm=cfg['arm'],eval_seed=cfg['eval_seed'],make_fixture=fixture if c=='A' else partial(build,game=game))
    folder=root/g
    if inputs(folder)!=inputs(bank) or (folder/'training.jsonl.zst').exists() or cfg['window']*4!=steps or row['arm']!='seed3+shallow':
        raise ValueError('different experiment')
    t=timings(folder,steps)
    t.update(seed=seed,steps=steps,binary=row['binary'],prefix=row['prefix'],config=row['config'],first=row['first'],
             boards=row['boards'],prefix_seconds=row['prefix_seconds'],profiles={k:checksum(folder/f) for k,f in PATHS.items()})
    if len(set(t['profiles'].values()))!=len(PATHS):
        raise ValueError('identical strategies')
    if g=='check':
        t['oracle']=verify_legacy(a,folder,c,t,legacy)
    write(root/f'{g}.json',t)
    print('NATIVE_TIME',c,seed,t['nodes'],t['history'],t['charged'],t['extra'],t['ratio'],flush=True)


def grade(a,root,c,bank,game):
    b=load(bank/'trial.json')
    first,draw=SEEDS[c]
    training=[]
    fixed=[]
    files=[]
    if len({first,first+10,b['seed'],draw,draw+1})!=5:
        raise ValueError('overlapping seeds')
    for i,g in enumerate('ab'):
        t=load(root/f'{g}.json')
        folder=root/g
        if (inputs(folder)!=inputs(bank) or t['binary']!=checksum(a.binary) or t['seed']!=first+10*i or
                t['config']!=checksum(folder/'input.toml') or t['prefix']!=checksum(folder/f"prefix-{t['first']}.json") or
                any(t[k]!=v for k,v in timings(folder,t['steps']).items())):
            raise ValueError('training or timing mismatch')
        for k,f in PATHS.items():
            path=folder/f
            if checksum(path)!=t['profiles'][k]:
                raise ValueError('changed candidate')
            if k=='all':
                fixed.append(path)
            files.append(path)
        training.append(t)
    if a.task=='grade':
        r=replay(a.replay,a.cache,bank,root/'prices',files,seed=draw)
        write(root/'prices.json',r)
    else:
        r=load(root/'prices.json')
    if (r['profiles']!=[checksum(p) for p in files] or r['binary']!=checksum(a.replay) or r['eval_seed']!=draw or
            any(v!=checksum(bank/k) for k,v in r['sha256'].items())):
        raise ValueError('different bank or candidates')
    z=report(root,game,r,modes=tuple(PATHS),prices_dir=root/'prices',fixed_paths=fixed)
    r.pop('scores')
    z.update(case=c,training=training,bank=dict(r,seed=b['seed']))
    if c in ('D','A'):
        t=load(root/'check.json')
        if t['binary']!=training[0]['binary'] or t['oracle']['source']!=checksum(a.records/f'overlay-inversions-{c}.json'):
            raise ValueError('different validation build')
        z['proof']=t
    validate(z,draw)
    write(a.records/f'native-inversions-{c}.json',z)
    for m,v in z['summary'].items():
        print('NATIVE_PRICE',c,m,[round(v[k],8) for k in ('conv','held','absolute','signed','bias','other_abs','other_bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','replay','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=SEEDS)
    p.add_argument('task',choices=('check','a','b','grade','score'))
    a=p.parse_args()
    c=a.case
    root=a.out/c
    root.mkdir(parents=True,exist_ok=True)
    game,bank,_=setup(a.study,c)
    if a.task in ('check','a','b'):
        learn(a,root,c,bank,game)
    else:
        grade(a,root,c,bank,game)
