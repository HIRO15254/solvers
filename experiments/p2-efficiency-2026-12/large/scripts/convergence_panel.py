"""Run from repository root after convergence_build.sh. No production inputs modified."""
import csv
import json
import math
import os
from pathlib import Path
from statistics import mean, stdev
import subprocess

from ordered_grade import grade
from rank_panel import CACHE, SEEDS, config

ROOT = Path('runs/large/study232/convergence')
BIN = ROOT/'build/release/examples/rank_live.exe'
GAMES = {'4x60':(4,60), 'btn12':(6,150), '6x150':(6,150)}
ARMS = ('native','gamma1','beta05','gamma4','pf_plus')
STEPS = 64


def fixture(game):
    text = config(*GAMES[game], '17', STEPS, 16, 4, 128)
    if game == 'btn12':
        # Diagnostic HU leaves only. Early opens face BTN, late ones face BB/SB.
        a, b = text.index('  when aggressions == 1'), text.index('\n}\nflop')
        text = text[:a] + '''  when aggressions == 1 {
    if position == BTN { replace raise [12] }
    else if position == BB && last_preflop_aggressor_position in [BTN, SB] { replace raise [17] }
    else if last_preflop_aggressor_position == BB { replace raise [16] }
    else { remove call remove raise }
  }
  when aggressions == 2 {
    if preflop_participant { replace raise [36] }
    else { remove call remove raise }
  }
  when aggressions >= 3 { replace raise [a] }''' + text[b:]
    path = ROOT/(game+'.toml')
    path.write_text(text, encoding='utf8')
    return path


def solve(game, path, arm, seed, ev):
    r = subprocess.run([BIN,path,CACHE,str(seed),str(ev)], capture_output=True,
                       creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0),
                       env=dict(os.environ, RANK_GAME=game, DCFR_ARM=arm))
    log = r.stderr.decode(errors='replace')
    if r.returncode:
        raise RuntimeError((game,arm,seed,log))
    rows = list(map(json.loads,r.stdout.splitlines()))
    assert [x['t'] for x in rows] == [16,32,48,64]
    assert all((x['game'],x['seed'],x['eval_seed'],x['arm'])==(game,seed,ev,arm) for x in rows)
    if game=='btn12':
        paths = {tuple(n['path']):n['actions'] for n in rows[-1]['nodes']}
        for i in range(2):
            h = ('fold',)*i + ('raise-to:3',) + ('fold',)*(2-i) + ('raise-to:12','fold','fold')
            assert paths[h] == ['fold','call:9','raise-to:36'],paths[h]
    scores = [[],[]]
    accepted = []
    expected = []
    for line in log.splitlines():
        if line.startswith('REGRETS '):
            digest = line.split()[1]
        if line.startswith('BOARD '):
            _,b,s,y,n = line.split()
            sample = scores[int(s)]
            assert int(b) == len(sample)
            sample.append(float(y))
            if s=='0': accepted.append(int(n))
            else: assert int(n)==accepted[-1]
        if line.startswith('MEAN '):
            expected.append(tuple(map(float,line.split()[1:])))
    for x,(m,se) in zip(scores,expected,strict=True):
        assert len(x)==128 and abs(mean(x)-m)<1e-10 and abs(stdev(x)/math.sqrt(len(x))-se)<1e-9
    data = dict(game=game,seed=seed,eval_seed=ev,arm=arm,digest=digest,accepted=accepted,
                gains=list(map(mean,zip(*scores,strict=True))))
    print(game,seed,arm,*(round(rows[-1][x],6) for x in ('seconds','nash','held')),round(mean(data['gains']),6),flush=True)
    return r.stdout,data


def compare(samples, out):
    observations = []
    for game in GAMES:
        for seed,ev in SEEDS:
            block = {x['arm']:x for x in samples if (x['game'],x['seed'])==(game,seed)}
            base = block['native']
            assert set(block)==set(ARMS)
            assert all(base['digest']==block[a]['digest'] for a in ('gamma1','gamma4'))
            assert len({x['digest'] for x in block.values()})==3
            for arm,x in block.items():
                assert x['accepted']==base['accepted'] and x['eval_seed']==ev
                delta = [a-b for a,b in zip(x['gains'],base['gains'],strict=True)]
                observations.append(dict(game=game,seed=seed,arm=arm,physical_seed=ev+900001,
                    deals_seed=ev+900002,boards=len(delta),accepted=sum(x['accepted']),
                    native=mean(base['gains']),gain=mean(x['gains']),paired_delta=mean(delta),
                    paired_se=stdev(delta)/math.sqrt(len(delta)),regret_digest=x['digest']))
    with (out/'dcfr-physical.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=observations[0]); w.writeheader(); w.writerows(observations)


def run():
    out = ROOT/'report'
    out.mkdir(exist_ok=True)
    with (ROOT/'panel.jsonl').open('wb') as panel,(ROOT/'physical.jsonl').open('w') as physical:
        for g,game in enumerate(GAMES):
            path = fixture(game)
            order = ARMS[g:]+ARMS[:g]
            for i,seeds in enumerate(SEEDS):
                for arm in (order[::-1] if i else order):
                    raw,sample = solve(game,path,arm,*seeds)
                    panel.write(raw); panel.flush()
                    print(json.dumps(sample),file=physical,flush=True)
    with (ROOT/'physical.jsonl').open() as f:
        compare(list(map(json.loads,f)),out)
    grade(ROOT/'panel.jsonl',out)
    for file in out.glob('ordered-*.csv'):
        file.replace(out/file.name.replace('ordered-','dcfr-'))


if __name__=='__main__':
    run()
