"""Study 225. Hold the entire 219 strategy fixed and resample only HU boards."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time

import numpy as np
import zstandard

from six_utg_reply import (CLASSES, LARGE, RESULTS, decisions, direct, propagate,
                           read_object, sha, source, write_changed)

OUT = LARGE/'study225'
STATE = LARGE/'study220/5000.mwckpt'
BASE = LARGE/'study219/part5000-run'
SEEDS = [0, 22401, *range(22501, 22508)]
SC = 'T9s 98s 87s 76s 65s 54s 43s'.split()
SEATS = ['HJ', 'CO', 'BTN', 'SB', 'BB']
NAME = 'six-sc.json'


def sample(seed):
    return OUT/f'{seed}.zst'


def collect(exe, missing):
    cache = Path(os.environ['LOCALAPPDATA'])/'solvers'
    for row in (LARGE/'study219/payload.sha256').read_text().splitlines():
        digest, name = row.split()
        if name.startswith('cache/'):
            assert sha(cache/name.removeprefix('cache/')) == digest, name
    args = [exe, STATE, cache, *map(str, missing)]
    with subprocess.Popen(args, stdout=subprocess.PIPE, bufsize=1 << 20,
                          creationflags=getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)) as proc:
        try:
            for seed in missing:
                dest = sample(seed)
                tmp = dest.with_suffix('.tmp')
                with tmp.open('wb') as f, zstandard.ZstdCompressor(level=2).stream_writer(f) as sink:
                    for line in proc.stdout:
                        sink.write(line)
                        if line.startswith(b'{'):
                            assert json.loads(line)['seat'] == 3
                            break
                    else:
                        raise RuntimeError(f'Incomplete seed {seed}, exit={proc.wait()}')
                tmp.replace(dest)
                yield seed
            assert not proc.stdout.read() and proc.wait() == 0
        finally:
            if proc.poll() is None:
                proc.terminate()


def measure(seed, ref, policy):
    tree, leaves, _ = source(sample(seed))
    original, _, _ = propagate(tree, leaves, 'original')
    folded, _, _ = propagate(tree, leaves, 'direct')
    if seed == 0:
        assert np.array_equal(original.mean(0).astype('f4'), ref['root']['ev'][:, 1].astype('f4'))
        _, policy, _ = propagate(tree, leaves, 'best')
    held, _, _ = propagate(tree, leaves, 'best', policy)
    freq = tree[0][4][1]
    assert np.max(abs(freq - ref['root']['p'][:, 1])) < 1/65535
    calls = {}
    for _, kids, labels, path, p in tree:
        if not direct(path):
            continue
        seat = SEATS[next(i for i, a in enumerate(path[1:]) if a != 'fold')]
        assert labels == ref[seat]['actions'] and labels[1].startswith('call:')
        f, c = kids[:2]
        assert not tree[f][1] and not tree[c][1] and (leaves[[f, c], 0] > 0).all()
        fold = leaves[f, 1:].mean(0)/leaves[f, 0]
        call = leaves[c, 1:].mean(0)/leaves[c, 0]
        assert np.max(abs(fold+3)) < 1e-9
        if seed == 0:
            assert np.array_equal(call.astype('f4'), ref[seat]['ev'][:, 1].astype('f4'))
        calls[seat] = (p[1], call-fold)
    assert set(calls) == set(SEATS)
    return policy, dict(open=freq, ev=original.mean(0), direct_fold=folded.mean(0),
                        reply_delta=(original-folded).mean(0), held=held.mean(0),
                        **{f'call_minus_fold_{s}':calls[s][1] for s in SEATS},
                        **{f'call_rate_{s}':calls[s][0] for s in SEATS})


def summary(x):
    n = len(x)
    row = dict(mean=float(x.mean()), low=float(x.min()), high=float(x.max()), positive=int((x>0).sum()))
    if n > 1:
        sd = float(x.std(ddof=1))
        row.update(sd=sd, se=sd/n**0.5)
        if n == 8:
            half = 2.3646242516*row['se']
            row['t95'] = [row['mean']-half, row['mean']+half]
    return row


def report(panels, provenance):
    seeds = list(panels)
    assert seeds[0] == 0
    n = len(seeds)-1
    hands = {}
    for name in [*SC, '65s-76s']:
        a, _, b = name.partition('-')
        i = CLASSES.index(a)
        series = {}
        for k in panels[0]:
            values = np.asarray([x[k][i] - (x[k][CLASSES.index(b)] if b else 0.) for x in panels.values()])
            if k == 'open' or k.startswith('call_rate_'):
                assert np.all(values == values[0])
                if not b:
                    series[k] = float(values[0])
            else:
                series[k] = dict(saved=float(values[0]), samples=values[1:].tolist(),
                                 independent=summary(values[1:]) if n else None)
        hands[name] = series
    payload = (json.dumps(dict(study=219, iteration=5000, board_count=1024, saved_seed=0,
                        independent_seeds=seeds[1:], complete=seeds==SEEDS, unit='bb',
                        sources=provenance, hands=hands), indent=1, allow_nan=False)+'\n').encode()
    write_changed(LARGE/'public'/NAME, payload)
    if seeds == SEEDS:
        write_changed(RESULTS/NAME, payload)
    for name in ['76s', '65s', '65s-76s']:
        x = hands[name]
        print(n, name, 'EV, direct fold, difference, held:',
              [round(x[k]['samples'][-1] if n else x[k]['saved'], 5) for k in ('ev','direct_fold','reply_delta','held')],
              'independent', x['ev']['independent'], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe', type=Path, help='225 isolated utg_reply executable; omit to verify collected data')
    args = parser.parse_args()
    capture = read_object(STATE.parent/'capture.json')
    assert STATE.stat().st_size == capture['bytes'] and sha(STATE) == capture['sha256']
    provenance = dict(checkpoint=capture['sha256'], solution=sha(BASE/'solution.mwsol'),
                      engine=sha(LARGE/'study219/src.tar.gz'))
    ref = decisions(BASE)
    missing = [s for s in SEEDS if not sample(s).exists()]
    if missing and not args.exe:
        parser.error('missing seeds: '+str(missing))
    stream = collect(args.exe, missing) if missing else iter(())
    panels = {}
    policy = None
    start = time.monotonic()
    for seed in SEEDS:
        if seed in missing:
            assert next(stream) == seed
        policy, panels[seed] = measure(seed, ref, policy)
        provenance[str(seed)] = sha(sample(seed))
        print('verified', seed, round(time.monotonic()-start, 1), 's', flush=True)
        if missing or seed == SEEDS[-1]:
            report(panels, provenance)
    assert next(stream, None) is None


if __name__ == '__main__':
    main()
