"""Correct a soft PF predictor for simultaneous movement, using a paired small board sample."""
import json
import math
import os
from pathlib import Path
import time

from panel import grade, gap
from screen import checksum
from tilt import tilt


def shift(p, ev, pot, change=None):
    if not ev:
        return p
    if change:
        old, new = change
        if old and new:
            ev = [x + (z - y) for x, y, z in zip(ev, old, new, strict=True)]
    q = tilt(p, ev, max(.1, .20 * pot), math.log(2.))
    if abs(math.fsum(q) - 1) > 1e-12 or any((a > 0) != (b > 0) or b < 0 for a, b in zip(p, q, strict=True)):
        raise ValueError('support or normalization changed')
    return q


def projected(raw, values, pair=None, *, only_open=False):
    out = []
    count = 0
    for n in raw['nodes']:
        key = tuple(n['path'])
        if only_open and sum(a.startswith('raise-to:') for a in key) != 1:
            out.append(n)
            continue
        rows, pot = values[key]
        probs = []
        for c, (p, ev) in enumerate(zip(n['probabilities'], rows, strict=True)):
            delta = None if pair is None else (pair[0][key][c], pair[1][key][c])
            q = shift(p, ev, pot, delta)
            count += int(q != p)
            probs.append(q)
        out.append(dict(n, probabilities=probs))
    return dict(raw, nodes=out), count


def read_values(stream, raw):
    block = {}
    for n in raw['nodes']:
        path, actor, actions, rows = json.loads(next(stream))
        if (path, actor, actions) != (n['path'], n['actor'], n['actions']) or len(rows) != 169:
            raise ValueError('wrong response tree')
        if any(not r or len(r) != len(actions) or not all(map(math.isfinite, r)) for r in rows):
            raise ValueError('incomplete response')
        block[tuple(path)] = rows
    return block


def correct(binary, folder, raw, values, tmp, seed, record):
    files = {}
    counts = {}
    def save(key, pair=None, only_open=False):
        doc, changed = projected(raw, values, pair, only_open=only_open)
        path = tmp / f'{key}.json'
        with path.open('x', encoding='utf8') as f:
            json.dump(doc, f, separators=(',', ':'), allow_nan=False)
        files[key] = path
        counts[key] = changed

    checkpoint = folder / 'run/checkpoint.mwckpt'
    target = tmp / 'actions.jsonl'
    if target.exists() or 'PANEL_VALUES' in os.environ or 'PANEL_TRAINING_SEEDS' in os.environ:
        raise ValueError('use an empty private output and unset PANEL_VALUES and PANEL_TRAINING_SEEDS')
    save('predictor')
    start = time.perf_counter()
    os.environ['PANEL_VALUES'] = str(target)
    os.environ['PANEL_TRAINING_SEEDS'] = f"{record['seed']}:{record['eval_seed']}"
    try:
        grades = grade(binary, checkpoint, [folder / '512.json', files['predictor']],
                       ['--seed', str(seed), '--eval-boards', '32'])
    finally:
        del os.environ['PANEL_VALUES']
        del os.environ['PANEL_TRAINING_SEEDS']
    if gap(*grades[:2]) != 0 or gap(*grades[1:]) == 0:
        raise ValueError('unexpected replay or identical predictor')
    with target.open('rb') as stream:
        base = read_values(stream, raw)
        if base != read_values(stream, raw):
            raise ValueError('replayed Qs differ')
        new = read_values(stream, raw)
        if next(stream, None) is not None or new == base:
            raise ValueError('unexpected response sample')
    save('corrected', (base, new))
    save('after_open', (base, new), True)
    save('predict_open', only_open=True)
    if not 0 < counts['after_open'] < counts['corrected']:
        raise ValueError('missing targeted changes')
    print('CORRECTION', seed, round(time.perf_counter()-start, 3), counts, flush=True)
    return files, counts, dict(checkpoint=checksum(checkpoint), paired_seed=seed, paired_boards=32,
                               values=checksum(target), evaluation_seconds=[g['evaluation_seconds'] for g in grades])
