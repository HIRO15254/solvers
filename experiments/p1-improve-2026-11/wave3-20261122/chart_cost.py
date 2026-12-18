"""Cost of drawing complete OOP charts, not the cost of solving the game."""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import tempfile
from time import perf_counter
import tomllib

# Same family, source and first river as the verified literal query. All histories
# check through two deals; the BB is the actor and only board-blocked hands leave its range.
RIVERS = {'mono': ('2s4d', '2c5d', '5s4h', '2h4s'), 'rainbow': ('2s4c', '4d2c', '5s4h', '2h4s')}


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def chart(config, history):
    assert config['ranges']['BB'] == 'QQ-TT,AKs-AQs,A5s,KQs,AKo'
    suits = 'cdhs'
    pairs = [r+a+r+b for r in 'QJT' for a,b in itertools.combinations(suits, 2)]
    pairs.extend('A'+a+'K'+b for a,b in itertools.product(suits, repeat=2))
    pairs.extend(r+s+t+s for r,t in ('AQ','A5','KQ') for s in suits)
    assert len(set(pairs)) == len(pairs) == 46
    dead = set(config['spot']['board'].split()) | set(re.findall(r'\[([2-9TJQKA][cdhs])\]', history))
    assert len(dead) == 5
    return [dict(history=history, combo=h, seat=0) for h in pairs if h[:2] not in dead and h[2:] not in dead]


def main(a):
    if a.output.exists():
        raise FileExistsError(a.output)
    audit = json.loads(a.audit.read_bytes())
    assert sha(a.helper) == audit['current_binary_sha256']
    result = {'method': 'One measured helper process, one open full .sol, complete JSON through stdout capture. One warmup and five alternating rounds; OS cache not flushed; no solve, no member training.',
              'platform': platform.platform(), 'threads': 1, 'auditSha256': sha(a.audit), 'helperSha256': sha(a.helper),
              'driverSha256': sha(Path(__file__)), 'cases': {}}
    env = {**os.environ, 'RAYON_NUM_THREADS': '1'}
    with tempfile.TemporaryDirectory() as td:
        for family, draws in RIVERS.items():
            folder = (a.inputs / (family+'-150-f32')).resolve()
            member, sol = folder/'1.toml', folder/'0/solution.sol'
            proof = audit['literal_cases'][family+'_150_f32']; config = tomllib.loads(member.read_text())
            assert sha(sol) == proof['inputs']['source_sol']['sha256'] and sha(member) == proof['inputs']['member_config']['sha256']
            charts = [chart(config, f'xx[{s[:2]}]xx[{s[2:]}]') for s in draws]
            anchor = dict(history=charts[0][0]['history'], combo='QcQd', seat=0); assert anchor in charts[0]
            arms = {'oneHand': [anchor], 'oneChart': charts[0], 'fourCharts': sum(charts, [])}
            paths = {}; walls = {m: [] for m in arms}; known = {}; sizes = {}
            for m, rows in arms.items():
                paths[m] = Path(td)/f'{family}-{m}.json'; paths[m].write_text(json.dumps(rows), encoding='utf-8')
            for k in range(-1,5):
                for m in (list(arms) if k % 2 == 0 else reversed(arms)):
                    start = perf_counter()
                    raw = subprocess.check_output([a.helper, 'query-sol-batch', member, sol, paths[m]], env=env, timeout=120)
                    seconds = perf_counter() - start
                    if k >= 0:
                        walls[m].append(seconds)
                    envelope = json.loads(raw); answers = envelope['answers']; sizes[m] = len(raw)
                    assert Path(envelope['source_artifact']) == sol and Path(envelope['member_config']) == member
                    for q,v in zip(arms[m], answers, strict=True):
                        key = (q['history'], q['combo']); assert key == (v['requested_history'], v['requested_combo'])
                        assert v['seat'] == 0 and v['member_training_iterations'] == 0 and v['source_iterations'] == 150
                        assert known.setdefault(key, v) == v
            assert known[anchor['history'],anchor['combo']] == proof['ordered_answers_bit_equal_to_previous_json'][0]
            summary = {m: statistics.median(w) for m,w in walls.items()}
            result['cases'][family] = {'histories': [c[0]['history'] for c in charts], 'liveComboCounts': list(map(len, charts)),
                'uniqueAnswers': len(known), 'outputBytes': sizes, 'seconds': walls, 'medianSeconds': summary,
                'matchedAcrossArms': True, 'pairedFullChartVsOneHand': statistics.median(x/y for x,y in zip(walls['oneChart'],walls['oneHand'],strict=True))}
            print(family, len(known), summary, flush=True)
    with a.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, indent=2, allow_nan=False); stream.write('\n')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ('audit','inputs','helper','output'):
        p.add_argument(arg, type=Path)
    main(p.parse_args())
