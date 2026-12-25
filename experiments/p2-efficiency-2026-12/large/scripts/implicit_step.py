"""Two-step implicit approximation on log odds. No action removal or new EV call."""
from argparse import ArgumentParser
from contextlib import ExitStack
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

from anchored_panel import fit, score
from compare import Document
from screen import checksum


def directions(base, probe, corrector):
    if (base.ndim != 2 or probe.shape != base.shape or corrector.shape != base.shape
            or any(np.any(v <= 0) or not np.all(np.isfinite(v))
                   or np.max(np.abs(v.sum(1) - 1)) > 1e-12 for v in (base, probe, corrector))):
        raise ValueError('expected aligned, interior probability rows')
    # Both steps started from the same policy; the second used utilities at
    # the probe. Remove additive log-normalizers under the incumbent metric.
    a, b = np.log(probe/base), np.log(corrector/base)
    for d in (a, b):
        d -= np.sum(base*d, axis=1, keepdims=True)
    return a, b


def normalize(base, direction):
    raw = base * np.exp(direction)
    q = raw / raw.sum(1, keepdims=True)
    if not np.isfinite(q).all() or np.any(q <= 0):
        raise ValueError('noninterior result')
    return q


def amplified(base, probe, corrector):
    a, b = directions(base, probe, corrector)
    # A second step extrapolates the error between probe and corrector too.
    # Only use the fraction left after charging twice that error to the probe.
    energy = np.sum(base*a*a, axis=1, keepdims=True)
    error = np.sum(base*(b-a)**2, axis=1, keepdims=True)
    ratio = np.divide(error, energy, out=np.ones_like(error), where=energy > 0.)
    boost = np.maximum(0., 1.-2.*np.sqrt(ratio))
    return normalize(base, (1.+boost)*b), normalize(base, 2.*b), boost


def implicit(base, probe, corrector):
    a, b = directions(base, probe, corrector)
    # Model the update at t*a by a+t*(b-a) and fit t*a to that update.
    h = 2*a - b
    norm = np.sum(base*h*h, axis=1, keepdims=True)
    t = np.divide(np.sum(base*a*h, axis=1, keepdims=True), norm,
                  out=np.zeros_like(norm), where=norm > 0)
    np.clip(t, 0., 1., out=t)

    return normalize(base, a+t*(b-a)), normalize(base, a+.5*(b-a)), t


def transform(paths, folder, midpoint=True, amplify=False):
    start = perf_counter()
    method = amplified if amplify else implicit
    names = ('amplified', 'double') if amplify else ('implicit', 'midpoint')
    outputs = [folder/f'{name}.json' for name in (names if midpoint else names[:1])]
    counters = np.zeros(3, dtype=np.int64)
    with ExitStack() as stack:
        nodes = [Document(stack.enter_context(paths[k].open(encoding='utf8'))).nodes()
                 for k in ('base', 'naive', 'extra1')]
        streams = [stack.enter_context(p.open('x', encoding='utf8')) for p in outputs]
        for f in streams:
            f.write('{"format":"p2-class-profile","version":1,"nodes":[')
        count = 0
        for refs in zip(*nodes, strict=True):
            first = refs[0]
            if any(r[k] != first[k] for r in refs[1:] for k in ('path', 'actor', 'actions')):
                raise ValueError('different trees')
            rows = [np.asarray(r.pop('probabilities')) for r in refs]
            if rows[0].shape != (169, len(first['actions'])):
                raise ValueError('unexpected action count')
            learned, half, t = method(*rows)
            counters += [np.count_nonzero(t == 0), np.count_nonzero((t > 0) & (t < 1)),
                         np.count_nonzero(t == 1)]
            for dest, q in zip(streams, (learned, half)):
                if count:
                    dest.write(',')
                first['probabilities'] = q.tolist()
                dest.write(json.dumps(first, separators=(',', ':'), allow_nan=False))
            count += 1
        for f in streams:
            f.write(']}\n')
    if count == 0 or counters.sum() != 169*count:
        raise ValueError('incomplete strategy')
    return outputs, dict(nodes=count, shares=counters.tolist(), seconds=perf_counter()-start,
                         outputs=[checksum(q) for q in outputs])


def run(a):
    if 'PANEL_TRAINING_SEEDS' in os.environ or a.out.exists():
        raise ValueError('unexpected seed override or existing output')
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    old = json.loads(a.previous.read_bytes())
    report = dict(previous=checksum(a.previous), reader=checksum(a.reader), scorer=checksum(a.binary),
                  native_scorer=checksum(a.native), fits=[], independent=[])
    if any(report[k] != old[k] for k in ('reader', 'scorer', 'native_scorer')):
        raise ValueError('different execution binaries')
    a.first_turn = a.adaptive = a.subsets = a.repair = False
    with TemporaryDirectory(dir=a.out.parent) as tmp:
        all_paths = []
        for src in a.origins:
            for case in json.loads((src/'result.json').read_bytes())['cases']:
                idx = len(report['fits'])
                old_fit = old['fits'][idx]
                folder = Path(tmp)/str(idx)
                row, paths, checkpoint = fit(a, src, case, folder)
                if any(row[k] != old_fit[k] for k in ('seed', 'config', 'arm', 'profiles', 'solution')):
                    raise ValueError('different starting policies')
                outputs, stats = transform(paths, folder, amplify=a.amplify)
                files = [paths['base'], paths['extra1'], *outputs]
                os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
                try:
                    own = score(a.native, checkpoint, files[0], files, old_fit['own']['seed'])
                finally:
                    del os.environ['PANEL_TRAINING_SEEDS']
                compare(own, old_fit['own'], 1)
                report['fits'].append(dict(seed=row['seed'], arm=row['arm'], stats=stats, own=own))
                all_paths.extend(files)
        if len(all_paths) != 16:
            raise ValueError('expected four profile groups')
        for bank, control in zip((a.original, a.second), old['independent'], strict=True):
            new = score(a.binary, bank/'run/checkpoint.mwckpt', bank/'2-512.json', all_paths, control['seed'])
            compare(new, control, 4)
            report['independent'].append(new)
    if a.amplify:
        report['order'] = ['base', 'extra1', 'amplified', 'double']
    with a.out.open('x', encoding='utf8') as f:
        json.dump(report, f, allow_nan=False, indent=2)
        f.write('\n')


def compare(new, old, groups):
    if any(new[k] != old[k] for k in ('control', 'boards', 'seed', 'checkpoint')):
        raise ValueError('replay mismatch')
    for i in range(groups):
        if new['scores'][4*i:4*i+2] != old['scores'][5*i:5*i+3:2]:
            raise ValueError('different grade for incumbent or full correction')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for name in ('binary', 'native', 'reader', 'cache', 'original', 'second', 'previous'):
        parser.add_argument(name, type=Path)
    parser.add_argument('origins', nargs=2, type=Path)
    parser.add_argument('--amplify', action='store_true',
                        help='test larger corrections with a stability brake and without it')
    parser.add_argument('--out', required=True, type=Path)
    run(parser.parse_args())
