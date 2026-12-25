"""Select PF corrections before loading HU state. Evaluate only with held draws."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import tomllib

from panel import gap, grade
from screen import checksum, movement


def summarize(e):
    n = len(e['seats'])
    return dict(conv=e['nash_conv']/n, held=e['held_nash_conv']/n,
                worst=max(s['gain'] for s in e['seats']), aux=e['auxiliary_nash_conv']/n)


def choose(proof):
    candidates = {'base': proof['gaps']}
    for t in (1, 4, 16):
        step = proof['steps'][t - 1]
        if step['t'] != t:
            raise ValueError('missing model endpoint')
        candidates[f'extra{t}'] = step['gain']
    guard = max(candidates['base'])
    eligible = [name for name, v in candidates.items() if max(v) <= guard]
    return dict(mean=min(candidates, key=lambda k: sum(candidates[k])),
                guarded=min(eligible, key=lambda k: sum(candidates[k])))


def run(a, folder, tmp):
    cfg = folder / 'input.toml'
    game = tomllib.loads(cfg.read_text(encoding='utf8'))
    if not game['solver']['bunching']:
        raise ValueError('expected fold cards')
    t = game['solver']['stop']['max_iterations']
    base = folder / f'2-{t}.json'
    root = folder / 'run'
    env = dict(os.environ, GAME_FILE=str(cfg), EQUITY_DIR=str(a.cache), RUN_DIR=str(root),
               REFERENCE=str(base), FIT_OUT=str(tmp))
    tmp.mkdir()
    start = time.perf_counter()
    subprocess.run([a.reader, 'local_refinement', '--ignored', '--nocapture'], env=env, check=True)
    seconds = time.perf_counter() - start
    proof = json.loads((tmp / 'audit.json').read_bytes())
    selection = choose(proof)
    print('SELECTED', folder.name, selection, round(seconds, 3), flush=True)
    files = {'base': base, **{f'extra{t}': tmp / f'extra{t}.json' for t in (1, 4, 16)}}
    state = root / 'checkpoint.mwckpt'
    data = dict(name=folder.name, t=t, config=checksum(cfg), solution=checksum(root/'solution.mwsol'),
                checkpoint=checksum(state), training_seats=len(proof['gaps']), model=proof,
                seconds=seconds, selection=selection, profiles={k: checksum(f) for k, f in files.items()},
                tv={k: movement(base, f)['tv'] for k, f in files.items() if k != 'base'}, grades=[])
    for seed in a.seeds:
        results = grade(a.binary, state, files.values(), ['--seed', str(seed), '--eval-boards', '32'])
        if gap(*results[:2]) != 0 or len(results[0]['seats']) != data['training_seats']:
            raise ValueError('source or seat mismatch')
        summary = {k: summarize(e) for k, e in zip(files, results[1:], strict=True)}
        data['grades'].append(dict(seed=seed, scores=summary))
        print('GRADED', folder.name, seed, [round(row['conv'], 6) for row in summary.values()], flush=True)
    return data


def main(a):
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    if len(set(a.seeds)) != len(a.seeds) or len(set(a.origins)) != len(a.origins):
        raise ValueError('duplicate evaluation seed or case')
    doc = dict(scorer=checksum(a.binary), reader=checksum(a.reader), boards=32, cases=[])
    for folder in a.origins:
        with tempfile.TemporaryDirectory(dir=a.out.parent) as tmp:
            doc['cases'].append(run(a, folder, Path(tmp)/'fits'))
        part = a.out.with_suffix('.part')
        part.write_text(json.dumps(doc, indent=2, allow_nan=False)+'\n', encoding='utf8')
    if a.out.exists():
        raise FileExistsError(a.out)
    part.rename(a.out)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for key in ('binary', 'reader', 'cache'):
        p.add_argument(key, type=Path)
    p.add_argument('origins', nargs='+', type=Path)
    p.add_argument('--seeds', nargs='+', type=int, required=True)
    p.add_argument('--out', type=Path, required=True)
    main(p.parse_args())
