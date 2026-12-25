"""Replay saved HU/T3 continuations from a local sync study. No training or checkpoint resume."""
import argparse
import json
import os
from pathlib import Path
import struct
import subprocess
import time

from screen import checksum


def replay(binary, cache, bank, dest, profiles, seed=None):
    r = json.loads((bank/'trial.json').read_bytes())
    if r['case'] != bank.name or r['mode'] != 'single' or r['arm'] != 'base':
        raise ValueError('expected a standard study bank')
    sources = [f"prefix-{r['first']}.json", 'input.toml', 'hu-all.bin.zst', 'frozen-tables.bin', 'pf-all.json']
    hashes = {s: checksum(bank/s) for s in sources}
    if hashes[sources[0]] != r['prefix'] or hashes['input.toml'] != r['config']:
        raise ValueError('input or prefix mismatch')
    ev = r['eval_seed'] if seed is None else seed
    if not profiles or len({p.resolve() for p in profiles}) != len(profiles):
        raise ValueError('provide distinct PF paths')
    env = dict(os.environ, BANK=str(bank), CACHE_ROOT=str(cache), PROBE_DIR=str(dest), PROBE_ARM='base',
               PROBE_SEED=str(r['seed']), PROBE_EVAL_SEED=str(ev), SYNC_VARIANT='native', SYNC_MODE='single',
               SYNC_WINDOW=str(r['window']), RAYON_NUM_THREADS=str(r['threads']),
               SYNC_COMPARE=os.pathsep.join(map(str, profiles)))
    for key in ('SYNC_PLANES', 'SYNC_SECONDS', 'SYNC_COMPLETE'):
        env.pop(key, None)
    dest.mkdir(parents=True)
    start = time.perf_counter()
    if bank/'pf-all.json' in profiles:
        with (dest/'native-pf.bin').open('xb') as raw:
            for node in json.loads((bank/'pf-all.json').read_bytes())['nodes']:
                row = struct.Struct(f"<{len(node['actions'])}d")
                for p in node['probabilities']:
                    raw.write(row.pack(*p))
    with (dest/'stderr.log').open('wb') as log:
        proc = subprocess.run([binary, 'replay_saved_continuation', '--ignored', '--nocapture'], env=env,
                              stdout=log, stderr=subprocess.STDOUT)
    wall = time.perf_counter()-start
    logs = (dest/'stderr.log').read_text(encoding='utf-8', errors='replace')
    if proc.returncode or 'test result: ok. 1 passed;' not in logs:
        raise RuntimeError(logs[-1400:])
    scores = [json.loads(x.split('SYNC_SCORE ', 1)[1]) for x in logs.splitlines() if 'SYNC_SCORE ' in x]
    if [(s['name'], s['seed']) for s in scores] != [(f'control{i}-all', j) for i in range(len(profiles)) for j in (ev,ev+1)]:
        raise ValueError('missing independent sample or wrong order')
    return dict(bank=bank.name, sha256=hashes, binary=checksum(binary), profiles=[checksum(p) for p in profiles],
                wall=wall, scores=scores, eval_seed=ev, eval_boards=r['eval_boards'], threads=r['threads'])


def verify(binary, cache, bank, dest):
    r = json.loads((bank/'trial.json').read_bytes())
    profiles = [bank/'pf-all.json', *(bank.parent/c/f'pf-{tag}.json' for c,tag in r['compare'])]
    result = replay(binary, cache, bank, dest, profiles)
    checks = {}
    for old, new in zip(r['scores'], result['scores'], strict=True):
        seed = old['seed']
        for score in (new, old):
            if not score['eval'].pop('evaluation_seconds') > 0:
                raise ValueError('missing evaluation timer')
        if new['seed'] != seed or new['eval'] != old['eval']:
            raise ValueError(f"{bank.name} {seed}: evaluation mismatch at {old['name']}")
        oldfile = f"{old['name']}-{seed}.jsonl.zst"
        newfile = f"{new['name']}-{seed}.jsonl.zst"
        checks[oldfile] = checksum(bank/oldfile)
        if checks[oldfile] != checksum(dest/newfile):
            raise ValueError(f'{bank.name}: different actions or reaches at {oldfile}')
    result.pop('scores')
    result.update(checked=checks, original_wall=r['wall'], original_training=r['time']['seconds'])
    print(bank.name, len(checks), 'scores and EV files matched;', round(r['wall'],2), '->', round(result['wall'],2), flush=True)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('cache', type=Path)
    p.add_argument('dest', type=Path)
    p.add_argument('banks', type=Path, nargs='+')
    args = p.parse_args()
    for bank in args.banks:
        dest = args.dest/bank.name
        row = verify(args.binary, args.cache, bank, dest)
        (dest/'checked.json').write_text(json.dumps(row, indent=1, allow_nan=False)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
