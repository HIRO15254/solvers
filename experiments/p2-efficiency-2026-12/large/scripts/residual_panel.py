"""Run after RANK_WORK=residual-live bash .../rank_live_build.sh (repository root)."""
import csv
import json
from pathlib import Path
import sys

from ordered_panel import solve
from rank_panel import config, SEEDS

ROOT = Path('runs/large/study232/residual-live')
BIN = ROOT / 'build/release/examples/rank_live.exe'
# Same raise-to amounts, economics, postflop game, card mapping and seeds.
# Padding creates a second 4-active game with two forced, uninformative folds.
GRID = {'4x60':(4,60,0), '6x150':(6,150,0), '6x60':(6,60,0), '4x150':(4,150,0), 'pad150':(6,150,2)}
ARMS = ('native','delta8','ordered')


def fixture(game,out,iterations,every,eval_boards):
    n,stack,pad = GRID[game]
    raw = config(n,stack,'17',iterations,every,4,eval_boards)
    if pad:
        at = '  when aggressions == 1 {'
        assert raw.count(at)==1
        raw = raw.replace(at,'  when unopened && position in [UTG, HJ] { remove raise }\n'+at)
    path = out/(game+'.toml')
    path.write_text(raw,encoding='utf-8')
    return path


def trial(path,game,arm,seeds,it,every):
    n,_,pad = GRID[game]
    raw,rows,timing = solve(path,game,arm,*seeds,'ordered',it,every,binary=BIN,sites=n-pad)
    final = rows[it,'native']['nodes']
    assert all(d['actions']==['fold'] for d in final[:pad]) and final[pad]['actions']==['fold','raise-to:3']
    assert sum(d['path'][-1].endswith(':all-in') for d in final if d['path'])==n-pad
    for judge in ('ordered','native'):
        timing[judge+'_eval_seconds'] = sum(r['evaluation_seconds'] for r in rows.values() if r['judge']==judge)
    timing['train_plus_ordered'] = timing['seconds']+timing['ordered_eval_seconds']
    return raw,rows,timing


def smoke():
    dest = ROOT/'smoke'
    dest.mkdir(exist_ok=True)
    for game in ('4x60','6x150','pad150'):
        path = fixture(game,dest,12,4,8)
        arms = {}
        for arm in ('ordered','delta1','delta8'):
            _,rows,clock = trial(path,game,arm,SEEDS[0],12,4)
            arms[arm] = {k:(r['nash'],r['held'],r['nodes']) for k,r in rows.items()}
            if arm=='delta8': assert clock['skipped']>0
        assert arms['delta1']==arms['ordered'],game
        assert all(arms['delta8'][4,j]==arms['ordered'][4,j] for j in ('native','ordered'))
        print(game,'all-step calibration == Ordered; initial calibration == delta8')


def run():
    it,every = 64,16
    with (ROOT/'panel.jsonl').open('wb') as panel,(ROOT/'residual-cost.csv').open('w',newline='') as f:
        writer = None
        for g,game in enumerate(GRID):
            path = fixture(game,ROOT,it,every,32)
            for j,seeds in enumerate(SEEDS):
                order = ARMS[g%3:]+ARMS[:g%3]
                for arm in (order[::-1] if j else order):
                    raw,rows,clock = trial(path,game,arm,seeds,it,every)
                    if game=='6x150' and arm in ('native','ordered'):
                        # Same as the earlier trial except for fewer observations
                        # and a different second judge. Neither may affect learning.
                        with (ROOT.parent/'ordered-live/panel.jsonl').open('rb') as old:
                            ref = {r['t']:r for r in map(json.loads,old) if r['game']=='rejam150' and r['seed']==seeds[0]
                                   and r['arm']==arm and r['judge']=='native' and r['t']%every==0}
                        assert len(ref)==it//every
                        for t,r in ref.items():
                            assert all(rows[t,'native'][k]==r[k] for k in ('nodes','nash','held'))
                    panel.write(raw)
                    panel.flush()
                    if writer is None:
                        writer = csv.DictWriter(f,fieldnames=[*clock,'refresh','unsupported'] if 'refresh' not in clock else clock)
                        writer.writeheader()
                    writer.writerow(clock)
                    f.flush()


if __name__=='__main__':
    if sys.argv[1:]==['--smoke']: smoke()
    elif len(sys.argv)==1: run()
    else: raise SystemExit('residual_panel.py [--smoke]')
