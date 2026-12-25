"""From repo root: bash .../switch_build.sh, then python .../switch_panel.py.
Warm start only on historical diagnostic fixtures. Never touch the Large checkpoint.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import os
import subprocess
import sys
from beta_panel import WORK as BETA, CACHE, SEEDS, PUBLIC, save

WORK=BETA.parents[1]/'late-switch'
BIN=WORK/'build/release/examples/rank_live.exe'
RUN=WORK/'forks'
GAMES=('4x60','6x150','btn12')
ARMS=('native','ordered','mass','ordered4')
FORK=1000
DATES=(1125,1250)


def digest(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()


def launch(game,pair,arm,config,identity):
    seed,ev=pair
    warm=arm=='warm'
    state=RUN/f'{game}-{seed}.state'
    root=RUN/f'{game}-{seed}-{arm}'
    data=root.with_suffix('.jsonl'); log=root.with_suffix('.log'); meta=root.with_suffix('.json')
    expect=dict(binary=identity,config=digest(config),game=game,seed=seed,ev=ev,arm=arm)
    if meta.exists():
        old=json.loads(meta.read_bytes())
        if (old['run']==expect and state.exists() and digest(state)==old['state'] and
                digest(data)==old['data'] and digest(log)==old['log']): return old
    env=dict(os.environ,RANK_GAME=game,ORDERED_JUDGE='ordered')
    env.pop('RANK_TRAIN',None)
    if not warm and arm!='native': env['RANK_TRAIN']=arm
    tmp=state.with_suffix('.partial') if warm else state
    if warm: tmp.unlink(missing_ok=True)
    env['SWITCH_STATE']=str(tmp)
    with data.open('wb') as out, log.open('wb') as err:
        proc=subprocess.run([BIN,config,CACHE,str(seed),str(ev)],env=env,stdout=out,stderr=err,
                            creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
    if proc.returncode: raise RuntimeError((root,log.read_text(errors='replace')[-1800:]))
    with data.open('rb') as f: rows=list(map(json.loads,f))
    assert [(x['t'],x['judge']) for x in rows]==[(t,j) for t in ((FORK,) if warm else DATES) for j in ('native','ordered')]
    assert all((r['game'],r['seed'],r['eval_seed'],r['arm'])==(game,seed,ev,'native' if warm else arm) for r in rows)
    if warm:
        with (BETA/f'{game}-{seed}-native.jsonl').open('rb') as f: prior=json.loads(list(f)[-1])
        assert prior['t']==FORK and prior['nodes']==rows[0]['nodes'] and prior['nash']==rows[0]['nash']
        tmp.replace(state)
    for x,y in zip(rows[::2],rows[1::2],strict=True):
        assert x['seconds']==y['seconds']>0 and all(a['strategy']==b['strategy'] for a,b in zip(x['nodes'],y['nodes'],strict=True))
    result=dict(run=expect,state=digest(state),data=digest(data),log=digest(log),seconds=rows[-1]['seconds'])
    meta.write_text(json.dumps(result),encoding='utf8')
    print(game,seed,arm,round(result['seconds'],3),round(rows[-2]['nash'],6),round(rows[-1]['nash'],6),flush=True)
    return result


def run(games):
    RUN.mkdir(exist_ok=True,parents=True)
    identity=digest(BIN)
    progress=[]
    with ThreadPoolExecutor(max_workers=2) as pool:
        for game in games:
            assert game in GAMES
            warm=BETA/f'{game}.toml'
            source=warm.read_text(encoding='utf8')
            assert source.count('max_iterations = 1000')==1 and 'check_every = 125' in source
            branch=RUN/warm.name
            branch.write_text(source.replace('max_iterations = 1000','max_iterations = 1250'),encoding='utf8')
            for pair_arms in [('warm','warm'),*zip(ARMS,reversed(ARMS))]:
                jobs=[pool.submit(launch,game,pair,arm,warm if arm=='warm' else branch,identity)
                      for pair,arm in zip(SEEDS,pair_arms,strict=True)]
                for job in jobs:
                    r=job.result(); item=r['run']
                    progress.append(dict(game=game,seed=item['seed'],arm=item['arm'],seconds=r['seconds'],state_sha256=r['state']))
                save(PUBLIC/'switch-progress.csv',progress)


if __name__=='__main__': run(sys.argv[1:] or GAMES)
