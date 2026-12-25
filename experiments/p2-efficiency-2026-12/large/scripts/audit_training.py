"""Paired controls on the 3-seat Large PF fixture. Each lane owns its artifacts and timer."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import shutil
import time

import psutil

from ordered_train import checksum, endpoint, inputs, load, measure, write
from sync_run import trial


ARMS = {'standard': 'base', 'initial': 'seed3', 'shallow': 'shallow', 'combined': 'seed3+shallow'}
SEEDS = (22031, 22032)
HORIZONS = (32, 64, 128, 256, 512)
CAP = 8
EVAL = 82130


def plan(lane):
    if lane == 'arms':
        for i, seed in enumerate(SEEDS):
            for mode in (list(ARMS) if i == 0 else reversed(ARMS)):
                yield f'{seed}-{mode}', seed, mode, 64, CAP, 'cross'
    elif lane == 'curve':
        # The two 64-iteration standard runs are already part of the arm experiment.
        for t in HORIZONS:
            if t != 64:
                for seed in SEEDS:
                    yield f'{seed}-t{t}', seed, 'standard', t, None, 'cross'
    elif lane == 'bank':
        yield 'bank', 22039, 'standard', 256, None, 'single'


def time_and_memory(binary, home, job):
    name, seed, mode, steps, clock, variant = job
    dest = home/name
    if dest.exists():
        raise ValueError(f'incomplete or existing destination: {dest}')
    if psutil.virtual_memory().available < 6*2**30 or shutil.disk_usage(home).free < 3*2**30:
        raise RuntimeError('not enough machine reserve')
    for k in ('SYNC_PLANES','SYNC_MATCH','SYNC_INITIAL','SIBLING','PAIR_BOARDS','DUEL_DRAWS','HU_VIEW'):
        os.environ.pop(k, None)
    os.environ['ACTIVE_ROWS'] = 'full'
    # Report children high water from outside the solver, not by adding work to its hot loop.
    from threading import Event, Thread
    peak = 0
    proc = psutil.Process()
    stop = Event()
    def sample():
        nonlocal peak
        while not stop.wait(.25):
            for child in proc.children():
                try:
                    info = child.memory_info()
                    peak = max(peak, getattr(info,'peak_wset',info.rss))
                except psutil.NoSuchProcess:
                    continue
    monitor = Thread(target=sample,daemon=True)
    monitor.start()
    try:
        trial(binary,home,name,3,steps,8,16,8,seed,min(100,steps//2),variant,
              arm=ARMS[mode],threads=2,eval_seed=EVAL,seconds=clock)
    finally:
        stop.set()
        monitor.join()
    if peak <= 0:
        raise ValueError('no memory observation')
    write(dest/'memory.json',dict(peak=peak))


def inspect(binary,home,job):
    name, seed, mode, steps, cap, variant = job
    dest = home/name
    t = load(dest/'trial.json')
    if (t['case']!=name or t['arm']!=ARMS[mode] or t['variant']!='native' or t['mode']!=variant
            or t['binary']!=checksum(binary) or t['config']!=checksum(dest/'input.toml')
            or t['prefix']!=checksum(dest/'prefix-8.json') or t['seed']!=seed or t['eval_seed']!=EVAL
            or (t['seats'],t['steps'],t['boards'],t['eval_boards'],t['first'],t['threads'])!=(3,steps,8,16,8,2)
            or t['window']!=min(100,steps//2)):
        raise ValueError(('different training',name))
    refresh=[list(map(int,r.split()[2:4])) for r in t['tables'] if r.startswith('TABLE 2 ')]
    if refresh!=[[1,7],[8,7],[16,7]]:
        raise ValueError(('different refresh',name,refresh))
    scores = [r['eval'] for r in t['scores'] if r['name']=='all-all']
    if len(scores)!=2:
        raise ValueError('wrong evaluation count')
    counts = [s['nash_conv']/3 for s in scores]
    # A completed solution can outlive the independent process-memory sampler.
    memory = dest/'memory.json'
    peak = load(memory)['peak'] if memory.is_file() else None
    return dict(name=name,mode=mode,steps=steps,seed=seed,trial=checksum(dest/'trial.json'),
                prefix=t['prefix'],binary=t['binary'],config=t['config'],clock=measure(dest,t,cap) if cap else None,
                seconds=t['time']['seconds'],wall=t['wall'],peak=peak,
                refresh=refresh,conv=sum(counts)/2,held=sum(s['held_nash_conv'] for s in scores)/6,
                endpoint=endpoint(dest,t)['sha256'])


def publish(a,rows,phase):
    path=a.study/'public'/f'audit201-{a.lane}.json'
    tmp=path.with_suffix('.tmp')
    write(tmp,dict(time=time.time(),state=phase,done=[{k:r[k] for k in ('name','steps','seconds','peak','conv','held')} for r in rows]))
    tmp.replace(path)


def main(a):
    home=a.study/'study201'
    home.mkdir(parents=True,exist_ok=True)
    reference=None
    prefixes={}
    results=[]
    for job in plan(a.lane):
        dest=home/job[0]
        if a.action=='learn':
            publish(a,results,job[0])
            if not (dest/'trial.json').is_file():
                try:
                    time_and_memory(a.binary,home,job)
                except Exception:
                    publish(a,results,'error: '+job[0])
                    raise
        record=inspect(a.binary,home,job)
        seed=record['seed']
        if prefixes.setdefault(seed,record['prefix'])!=record['prefix']:
            raise ValueError('different first pass within seed')
        current=inputs(dest)
        if reference is None:
            reference=current
        if current!=reference:
            raise ValueError('tree or economics changed')
        results.append(record)
        print('AUDIT',job[0],record['clock'] and record['clock']['step'],round(record['seconds'],2),round(record['conv'],6),flush=True)
    receipt=a.records/f'audit-training-{a.lane}.json'
    if a.action=='check':
        if load(receipt)!=results:
            raise ValueError('training records changed')
    else:
        write(receipt,results)
        publish(a,results,'done')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('binary','study','records'):
        p.add_argument(name,type=Path)
    p.add_argument('lane',choices=('arms','curve','bank'))
    p.add_argument('action',choices=('learn','check'))
    main(p.parse_args())
