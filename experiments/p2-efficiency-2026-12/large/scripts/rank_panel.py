"""Run paired isolated solves from the repository root, never writing a checkpoint."""
import json
import os
from pathlib import Path
import subprocess
import sys

WORK = Path('runs/large/study232/rank-live')
BINARY = WORK / 'build/release/examples/rank_live.exe'
CACHE = WORK.parent / 'rfi-matched/cache'
GAMES = {'open25': (3, 25, 'a'), 'rejam60': (4, 60, '10'), 'rejam150': (6, 150, '17')}
SEEDS = ((313, 19001), (997, 29123))


def config(players, stack, size, iterations, every, boards, evaluation):
    return f'''schema = "solvers.nlh/v1"
[table]
players = {players}
bb_chips = 1
stack = "{stack}c"
sb = "1c"
bb_ante = "1c"
[economics]
kind = "cash"
[economics.rake]
rate = 0.05
cap = "4c"
when = "flop_dealt"
allocation = "main-first"
rounding = "up"
rounding_unit = "1c"
[tree]
script = """
preflop {{
  when unopened {{ remove call replace raise [3] }}
  when aggressions == 1 {{
    if position == BB {{ replace raise [{size}] }}
    else if last_preflop_aggressor_position == BB {{ replace raise [{size}] }}
    else {{ remove call remove raise }}
  }}
  when aggressions >= 2 {{ replace raise [a] }}
}}
flop, turn, river {{ replace bet [50%] remove raise }}
"""
[solver]
kind = "trunk"
bunching = true
[solver.leaves]
leaf_groups = "none"
flop_groups = "none"
reach = "current"
boards = {boards}
eval_boards = {evaluation}
[solver.values]
two_way = "joint"
three_way = "checkdown"
[solver.stop]
max_iterations = {iterations}
check_every = {every}
[run]
threads = 4
'''


def run(out, games, seeds, **settings):
    out.mkdir(exist_ok=True, parents=True)
    with (out/'panel.jsonl').open('wb') as trial, (out/'native.jsonl').open('wb') as original:
        for idx, game in enumerate(games):
            path = out / f'{game}.toml'
            path.write_text(config(*GAMES[game], **settings), encoding='utf-8')
            for j, (seed, ev) in enumerate(seeds):
                for use_rank in ([True, False] if (idx + j) % 2 else [False, True]):
                    env = dict(os.environ, RANK_GAME=game)
                    env.pop('RANK_TRAIN', None)
                    if use_rank:
                        env['RANK_TRAIN'] = '1'
                    cmd = [BINARY, path, CACHE, str(seed), str(ev)]
                    result = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, check=True,
                                            creationflags=getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0))
                    seen = set()
                    for line in result.stdout.splitlines():
                        row = json.loads(line)
                        judge, t = row['judge'], row['t']
                        assert (judge, t) not in seen
                        seen.add((judge, t))
                        (trial if judge == 'rank' else original).write(line + b'\n')
                    assert seen == {(q, t) for q in ('rank', 'native') for t in range(settings['every'],settings['iterations']+1,settings['every'])}
                    trial.flush()
                    original.flush()
                    print(game, seed, row['arm'], t, round(row['seconds'],4), row['nash'], row['held'], flush=True)


if __name__ == '__main__':
    if sys.argv[1:] == ['--smoke']:
        run(WORK/'smoke', GAMES, SEEDS[:1], iterations=4, every=4, boards=4, evaluation=8)
    elif len(sys.argv) == 1:
        run(WORK, GAMES, SEEDS, iterations=64, every=16, boards=4, evaluation=32)
    else:
        raise SystemExit('rank_panel.py [--smoke]')
