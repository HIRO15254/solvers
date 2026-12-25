"""228: paired HU re-evaluation, never changing a policy or the cached three-way table."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time

import numpy as np

from six_live import CLASSES, COMBOS, LARGE, read_object, write_changed
from six_utg_reply import sha

ROOT = LARGE / 'study228'
STATE = LARGE / 'study220/5000.mwckpt'
BASE = LARGE / 'study219/part5000-run'
OTHER = LARGE / 'study223/part7500-run'
SEATS = ('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO')
SEEDS = (0, 22801, 22802)
PAIRS = ('3bet-call', '4bet-call', '5bet-jam-call')


def cohort(folder, t):
    solution = folder / 'solution.mwsol'
    assert sha(solution) == read_object(folder / 'proof.json')['solution.mwsol']
    lines = subprocess.check_output([LARGE / 'solution_rows.exe', solution]).splitlines()
    meta = json.loads(lines[0])
    assert meta['iterations'] - meta['first'] == t and meta['boards'] == 1024
    assert len(lines) - 1 == meta['count'] == 2576 and meta['bb'] == 1
    nodes = {}
    for line in lines[1:]:
        path, seat, labels, pot, p, q = json.loads(line)
        nodes[tuple(path)] = (seat, labels, pot, np.asarray(p, 'f4').astype(float), np.asarray(q, 'f4'))
    assert len(nodes) == meta['count']
    rows = {}
    for path in sorted(nodes):
        s, labels, pot, p, q = nodes[path]
        depth = sum(a.startswith('raise-to:') for a in path)
        if not 1 <= depth <= 3:
            continue
        call = next((i for i, a in enumerate(labels) if a.startswith('call:')), None)
        raise_ = next((i for i, a in enumerate(labels) if a.startswith('raise-to:')
                       and a.endswith(':all-in') == (depth == 3)), None)
        if call is None or raise_ is None:
            continue
        reach = np.ones((6, 169))
        for i, x in enumerate(path):
            actor, actions, _, freq, _ = nodes[path[:i]]
            reach[actor] *= freq[:, actions.index(x)]
        opponents = math.prod(v for j, v in enumerate(reach @ COMBOS / 1326) if j != s)
        if not opponents:
            continue
        for c, (a, b) in enumerate(p[:, [raise_, call]]):
            if not (0.1 <= a <= .9 and 0.1 <= b <= .9 and reach[s, c] > 0):
                continue
            w = COMBOS[c] * reach[s, c] * opponents * a * b
            rows[path, c, labels[raise_], labels[call]] = dict(
                pair=PAIRS[depth-1], query=[path, s, c, raise_, call], seat=SEATS[s], hand=CLASSES[c],
                pot=pot, weight=float(w), raise_to=labels[raise_], p_raise=float(a), p_call=float(b),
                saved=q[c, [raise_, call]].tolist())
    return rows


def cases():
    primary = cohort(BASE, 5000)
    secondary = cohort(OTHER, 7500)
    assert [sum(r['pair'] == pair for r in secondary.values()) for pair in PAIRS] == [700,417,1023]
    for key, r in primary.items():
        if key in secondary:
            other = secondary[key]
            assert other['query'] == r['query']
            r['other'] = other['saved'][0] - other['saved'][1]
            r['other_weight'] = other['weight']
    return list(primary.values())


def capture(rows, exe, checkpoint):
    cache = Path(os.environ['LOCALAPPDATA']) / 'solvers'
    for line in (LARGE / 'study219/payload.sha256').read_text().splitlines():
        digest, name = line.split()
        if name.startswith('cache/'):
            assert sha(cache / name.removeprefix('cache/')) == digest
    request = json.dumps([r['query'] for r in rows], separators=(',', ':')).encode()
    manifest = dict(query=hashlib.sha256(request).hexdigest(), binary=sha(exe), state=checkpoint,
                    solution=sha(BASE/'solution.mwsol'), other=sha(OTHER/'solution.mwsol'))
    manifest_path = ROOT / 'capture.json'
    if manifest_path.exists():
        assert read_object(manifest_path) == manifest
    else:
        write_changed(manifest_path, json.dumps(manifest, indent=1).encode())
    missing = [s for s in SEEDS if not (ROOT / f'{s}.jsonl').exists()]
    if not missing:
        return
    env = dict(os.environ, PAIR_SEEDS=','.join(map(str, missing)))
    start = time.monotonic()
    with subprocess.Popen([exe, STATE, cache], env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, creationflags=getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)) as proc:
        try:
            proc.stdin.write(request)
            proc.stdin.close()
            for seed in missing:
                payload = bytearray()
                for seat in range(6):
                    line = proc.stdout.readline()
                    if not line:
                        raise RuntimeError(f'Incomplete seed {seed}: {proc.wait()}')
                    item = json.loads(line)
                    assert (item['seed'], item['seat']) == (seed, seat)
                    assert [i for i, _ in item['values']] == [i for i,r in enumerate(rows) if r['query'][1] == seat]
                    payload.extend(line)
                    print(seed, SEATS[seat], len(item['values']), 'pairs', item['leaves'], 'HU leaves', round(time.monotonic()-start,1), 's', flush=True)
                write_changed(ROOT / f'{seed}.jsonl', bytes(payload))
                yield seed
            assert not proc.stdout.read() and proc.wait() == 0
        finally:
            if proc.poll() is None:
                proc.terminate()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe', type=Path, required=True)
    args = parser.parse_args()
    checkpoint = read_object(STATE.parent / 'capture.json')
    rows = cases()
    print('fixed pairs / common', [(p, sum(r['pair']==p for r in rows), sum(r['pair']==p and 'other' in r for r in rows)) for p in PAIRS], flush=True)
    assert STATE.stat().st_size == checkpoint['bytes'] and sha(STATE) == checkpoint['sha256']
    write_changed(ROOT / 'cases.json', json.dumps(rows,allow_nan=False).encode())
    for seed in capture(rows, args.exe, checkpoint['sha256']):
        print('panel saved', seed, flush=True)


if __name__ == '__main__':
    main()
