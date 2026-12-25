"""floor_build.sh's binary at the original 256 boards must reproduce sparse_confirm.py's native branch exactly."""
import json
import os
import subprocess

from beta_panel import CACHE
from floor_panel import BIN, WORK
from sparse_confirm import DATES, RUN as STATES, SEEDS
from sparse_panel import SHIFT
from switch_panel import GAMES

for game, (seed, ev) in zip(GAMES, SEEDS):
    env = dict(os.environ, RANK_GAME=game, ORDERED_JUDGE='ordered', SPARSE_ARM='native', SPARSE_TEMPER='1',
               SPARSE_SHIFT=str(SHIFT), SPARSE_DATES=' '.join(map(str, DATES)), FLOOR_BOARDS='256',
               SWITCH_STATE=str(STATES/f'{game}-{seed}.state'))
    env.pop('RANK_TRAIN', None)
    out = subprocess.run([BIN, STATES/f'{game}-{DATES[-1]}.toml', CACHE, str(seed), str(ev)], env=env,
                         capture_output=True)
    assert out.returncode == 0, out.stderr.decode(errors='replace')[-1800:]
    rows = list(map(json.loads, out.stdout.splitlines()))
    with (STATES/f'{game}-{seed}-native.jsonl').open('rb') as f:
        prior = [r for r in map(json.loads, f) if r['judge'] == 'native']
    same = [all(a[k] == b[k] for k in ('t', 'eval_seed', 'nash', 'held', 'nodes')) for a, b in zip(rows, prior, strict=True)]
    print(game, seed, 'matches archive', same, flush=True)
    assert len(same) == len(DATES) and all(same)
