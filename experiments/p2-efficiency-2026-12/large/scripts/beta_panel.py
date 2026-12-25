"""From repo root after convergence_build.sh. Same study232 diagnostics, longer horizons."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import hashlib
import json
import math
import os
from pathlib import Path
from statistics import mean, stdev
import subprocess

from convergence_panel import ROOT, GAMES, SEEDS, CACHE, BIN, fixture

WORK = ROOT/'beta'
PUBLIC = ROOT.parents[1]/'public/six-232'
ARMS = {'native':1.,'beta075':.75,'beta05':.5}
MILESTONES = (64,250,500,1000)
OBSERVATIONS = (64,*range(125,1001,125))


def save(path, rows):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0]); writer.writeheader(); writer.writerows(rows)
    tmp.replace(path)


def settings(game):
    original=ROOT/(game+'.toml')
    if not original.exists(): fixture(game)
    text=original.read_text(encoding='utf8')
    for old,new in [('max_iterations = 64','max_iterations = 1000'),('check_every = 16','check_every = 125'),
                    ('eval_boards = 128','eval_boards = 256')]:
        assert text.count(old)==1
        text=text.replace(old,new)
    target=WORK/original.name
    target.write_text(text,encoding='utf8')
    return target


def physical(log,arm):
    samples={}
    for line in log.splitlines():
        if line.startswith('PHYSICAL '):
            _,t,*dcfr=line.split(); t=int(t)
            assert t not in samples and list(map(float,dcfr))==[1.5,ARMS[arm],2.,0.]
            scores=[[],[]]; counts=[]; check=[]
            samples[t]=(scores,counts,check)
        elif line.startswith('BOARD '):
            _,b,s,g,n=line.split(); s=int(s)
            assert len(scores[s])==int(b)
            scores[s].append(float(g))
            if s==0: counts.append(int(n))
            else: assert counts[int(b)]==int(n)
        elif line.startswith('MEAN '): check.append(tuple(map(float,line.split()[1:])))
    assert tuple(samples)==MILESTONES
    data={}
    for t,(scores,counts,check) in samples.items():
        for x,(m,se) in zip(scores,check,strict=True):
            assert len(x)==128 and abs(mean(x)-m)<1e-10 and abs(stdev(x)/math.sqrt(len(x))-se)<1e-9
        assert counts==samples[64][1]
        data[t]={'accepted':sum(counts),'gains':list(map(mean,zip(*scores,strict=True)))}
    return data


def launch(game,arm,seeds,config,identity):
    seed,ev=seeds
    root=WORK/f'{game}-{seed}-{arm}'
    key=hashlib.sha256(identity+config.read_bytes()+root.name.encode()+str(ev).encode()).hexdigest()
    result=root.with_suffix('.json')
    panel=root.with_suffix('.jsonl')
    if result.exists():
        saved=json.loads(result.read_bytes())
        if saved['identity']==key and hashlib.sha256(panel.read_bytes()).hexdigest()==saved['sha256']:
            return saved['metrics']
    env=dict(os.environ,RANK_GAME=game,DCFR_ARM=arm,DCFR_MILESTONES=' '.join(map(str,MILESTONES)))
    tmp=panel.with_suffix('.tmp')
    with tmp.open('wb') as out:
        proc=subprocess.run([BIN,config,CACHE,str(seed),str(ev)],env=env,stdout=out,stderr=subprocess.PIPE,
                            creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
    log=proc.stderr.decode(errors='replace')
    if proc.returncode: raise RuntimeError((root,log[-2500:]))
    data=physical(log,arm)
    rows=[]
    with tmp.open('rb') as f:
        for x in map(json.loads,f):
            assert (x['game'],x['seed'],x['eval_seed'],x['arm'])==(game,seed,ev,arm)
            t=x['t']
            if t in data:
                rows.append(dict(game=game,seed=seed,eval_seed=ev,beta=ARMS[arm],iteration=t,
                                 seconds=x['seconds'],nash=x['nash'],held=x['held'],physical=mean(data[t]['gains'])))
    assert tuple(x['iteration'] for x in rows)==MILESTONES
    tmp.replace(panel)
    with panel.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
    tmp.write_text(json.dumps(dict(identity=key,sha256=digest,samples=data,metrics=rows)),encoding='utf8')
    tmp.replace(result)
    return rows


def run():
    WORK.mkdir(exist_ok=True)
    identity=hashlib.sha256(BIN.read_bytes()+Path(__file__).read_bytes()).digest()
    progress=[]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for g,game in enumerate(('4x60','btn12','6x150')):
            cfg=settings(game)
            arms=list(ARMS); order=arms[g:]+arms[:g]
            for a,b in zip(order,reversed(order)):
                jobs=[pool.submit(launch,game,arm,seeds,cfg,identity) for arm,seeds in zip((a,b),SEEDS)]
                for task in as_completed(jobs):
                    rows=task.result(); progress.extend(rows)
                    save(WORK/'beta-progress.csv',progress)
                    save(PUBLIC/'beta-progress.csv',progress)
                    print('DONE',len(progress)//len(MILESTONES),rows[-1],flush=True)
            print('TREE',game,'complete',flush=True)


if __name__=='__main__': run()
