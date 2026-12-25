"""Compare common-step selection with one fixed correction on other trained games."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess

import psutil

from anchor_select import summarize
from panel import grade, gap
from screen import checksum
from segment_choice import verify, verify_mix


def hold(a, folder, old, tmp):
    cfg, run = folder/'input.toml', folder/'run'
    base, state = folder/f"2-{old['t']}.json", run/'checkpoint.mwckpt'
    if (checksum(cfg) != old['config'] or checksum(base) != old['profiles']['base'] or
            checksum(run/'solution.mwsol') != old['solution'] or checksum(state) != old['checkpoint']):
        raise ValueError('different input, solution or checkpoint')
    env = dict(os.environ, FIT_SEGMENT='1', GAME_FILE=str(cfg), EQUITY_DIR=str(a.cache),
               RUN_DIR=str(run), REFERENCE=str(base), FIT_OUT=str(tmp))
    subprocess.run([a.reader, 'local_refinement', '--ignored', '--nocapture'], env=env, check=True)
    proof = json.loads((tmp/'segment.json').read_bytes())
    verify(proof, old['model'])
    if checksum(tmp/'extra1.json') != old['profiles']['extra1']:
        raise ValueError('different correction')
    grades = []
    paths = dict(base=base, extra1=tmp/'extra1.json')
    for k, node, endpoint in [('fast', 'damped', 'naive'), ('slow', 'refined', 'extra1')]:
        t = proof[k]['selected']
        choice, end = tmp/f'{node}.json', tmp/f'{endpoint}.json'
        proof[k]['max_error'] = verify_mix(base, end, choice, t)
        paths[k] = choice if 0 < t < 8 else (end if t else base)
    # Identical points were graded already; only add distinct new profiles.
    extra = list(dict.fromkeys(v for v in paths.values() if v not in (base, paths['extra1'])))
    print('SEGMENT_HOLD', folder.name, proof['fast']['selected'], proof['slow']['selected'], len(extra), flush=True)
    for prev in old['grades']:
        known = {p: prev['scores'][k] for k, p in paths.items() if k in ('base', 'extra1')}
        if extra:
            x, y, *fresh = grade(a.binary, state, [base, *extra],
                                 ['--seed', str(prev['seed']), '--eval-boards', '32'])
            if gap(x, y) != 0 or summarize(y) != known[base]:
                raise ValueError('control did not replay')
            known.update(zip(extra, map(summarize, fresh), strict=True))
        grades.append(dict(seed=prev['seed'], scores={k: known[p] for k, p in paths.items()}))
    return dict(source=old['checkpoint'], seats=old['training_seats'], proof=proof, grades=grades,
                profiles={k: checksum(p) for k, p in paths.items()})


def main(a):
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    previous = json.loads(a.previous.read_bytes())
    if (checksum(a.binary) != previous['scorer'] or previous['boards'] != 32 or a.out.exists()
            or 'PANEL_TRAINING_SEEDS' in os.environ):
        raise ValueError('different evaluator, override or output exists')
    doc = dict(reader=checksum(a.reader), previous=checksum(a.previous), cases=[])
    for source, old in zip(a.origins, previous['cases'], strict=True):
        if psutil.virtual_memory().available < 6400*2**20:
            raise MemoryError('insufficient headroom')
        with TemporaryDirectory(dir=a.out.parent) as tmp:
            doc['cases'].append(hold(a, source, old, Path(tmp)))
        partial = a.out.with_suffix('.part')
        partial.write_text(json.dumps(doc, indent=2, allow_nan=False)+'\n', encoding='utf8')
    partial.rename(a.out)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for name in ('binary', 'reader', 'cache', 'previous'):
        p.add_argument(name, type=Path)
    p.add_argument('origins', nargs='+', type=Path)
    p.add_argument('--out', required=True, type=Path)
    main(p.parse_args())
