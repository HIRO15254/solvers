"""RANK_WORK=ordered-live bash rank_live_build.sh, then run from the project root."""
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

from rank_panel import CACHE, GAMES, SEEDS, config

ROOT = Path('runs/large/study232/ordered-live')
BINARY = ROOT/'build/release/examples/rank_live.exe'
ARMS = ('native','ordered','mass','ordered4')


def solve(path,game,arm,seed,ev,judge,iterations,every,*,binary=BINARY,sites=None):
    env = dict(os.environ, RANK_GAME=game, ORDERED_JUDGE=judge)
    env.pop('RANK_TRAIN', None)
    if arm != 'native':
        env['RANK_TRAIN'] = arm
    cmd = [binary,path,CACHE,str(seed),str(ev)]
    result = subprocess.run(cmd,env=env,capture_output=True,creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
    if result.returncode:
        raise RuntimeError((cmd,arm,result.stderr.decode(errors='replace')))
    samples = {}
    for line in result.stdout.splitlines():
        row = json.loads(line)
        assert (row['arm'],row['seed'],row['eval_seed'],row['game']) == (arm,seed,ev,game)
        key = (row['t'],row['judge'])
        assert key not in samples
        samples[key] = row
    assert set(samples) == {(t,q) for t in range(every,iterations+1,every) for q in ('native',judge)}
    for t in range(every,iterations+1,every):
        a,b = samples[t,'native'], samples[t,judge]
        assert a['seconds']==b['seconds']
        assert all(x['strategy']==y['strategy'] for x,y in zip(a['nodes'],b['nodes'],strict=True))
    counts = [line.split()[1:] for line in result.stderr.decode().splitlines() if line.startswith('WALKS ')]
    extra = {}
    if arm in ('fresh','ordered','ordered4','delta1','delta8'):
        (steps,builds,hits,stale), = [tuple(map(int,line)) for line in counts]
        count = GAMES[game][0] if sites is None else sites
        assert steps == iterations and builds+hits+stale == 2*steps*count
        if arm.startswith('delta'):
            (refresh,unsupported), = [tuple(map(int,line.split()[1:])) for line in result.stderr.decode().splitlines() if line.startswith('CORRECTIONS ')]
            assert refresh==builds+hits
            assert refresh-unsupported==2*count*sum(t<=4 or (t-1)%int(arm[5:])==0 for t in range(1,steps+1))
            extra = dict(refresh=refresh,unsupported=unsupported)
        if arm=='fresh': assert hits==stale==0
        if arm=='ordered': assert hits>0 and stale==0
        if arm=='ordered4' and steps>=8: assert stale>0
    else:
        assert not counts
        builds=hits=stale=0
    timing = dict(game=game,arm=arm,seed=seed,eval_seed=ev,t=iterations,seconds=samples[iterations,'native']['seconds'],
                  rebuilds=builds,exact_reuses=hits,skipped=stale)
    timing.update(extra)
    print(*timing.values(),flush=True)
    return result.stdout, samples, timing


def run(smoke):
    out = ROOT/'smoke' if smoke else ROOT
    out.mkdir(parents=True,exist_ok=True)
    iterations,every,evaluation = (8,8,8) if smoke else (64,8,32)
    with (out/'panel.jsonl').open('wb') as panel, (out/'ordered-cache.csv').open('w',newline='',encoding='utf8') as f:
        writer = None
        for idx,(game,spec) in enumerate(GAMES.items()):
            path = out/f'{game}.toml'
            path.write_text(config(*spec,iterations,every,4,evaluation),encoding='utf8')
            for j,(seed,ev) in enumerate(SEEDS[:1] if smoke else SEEDS):
                order = list(('ordered','fresh','mass','ordered4') if smoke else ARMS)
                if (idx+j)%2: order.reverse()
                policies = {}
                for arm in order:
                    judge = ('mass' if arm=='mass' else 'ordered') if smoke else 'rank'
                    raw,rows,timing = solve(path,game,arm,seed,ev,judge,iterations,every)
                    panel.write(raw)
                    panel.flush()
                    if writer is None:
                        writer = csv.DictWriter(f,fieldnames=timing)
                        writer.writeheader()
                    writer.writerow(timing)
                    f.flush()
                    if smoke and arm in ('ordered','fresh'):
                        policies[arm] = [{k:v for k,v in x.items() if k not in ('seconds','evaluation_seconds','arm')} for x in rows.values()]
                if smoke:
                    assert policies['ordered']==policies['fresh'], game
                    print(game,'shared == fresh at all nodes for both judges',flush=True)


if __name__ == '__main__':
    if sys.argv[1:] not in ([],['--smoke']): raise SystemExit('ordered_panel.py [--smoke]')
    run(bool(sys.argv[1:]))
