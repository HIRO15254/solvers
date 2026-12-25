"""Causal test: keep a trained solver state; switch only the frozen three-way table.

Use only the trusted, matched checkpoints produced by extend_pair.py. The
continuation binary is a laboratory instrument, not a product resume path.
"""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import time

import blake3
from extend_pair import WARM, measure
from hu_precision import payload
from screen import checksum


def extract(root, case):
    path = root/case['arm']/'run/checkpoint.mwckpt'
    with path.open('rb') as f:
        _, end, iteration = payload(f, 334, 26743808, 3, 26, 17)
        f.seek(end + 26 * 3 * 8 * (1 + 169 * 4))
        size, = struct.unpack('<Q', f.read(8))
        data = f.read(size)
    if iteration != 512 or blake3.blake3(data).hexdigest() != case['points'][-1]['table']:
        raise ValueError('wrong final table or iteration')
    return data


def run(a, cases, origin, donor):
    case = cases[origin]
    folder = a.source/case['arm']
    cfg = folder/'input.toml'
    state = folder/'run/checkpoint.mwckpt'
    prefix = folder/'run/pass1.profile.json'
    if checksum(cfg) != case['config'] or checksum(prefix) != case['prefix']:
        raise ValueError('configuration or first-pass mismatch')
    old = case['points'][-1]
    new = cases[donor]['points'][-1]
    if checksum(folder/'512.json') != old['profile']:
        raise ValueError('wrong initial policy')
    base = a.dest/f'{origin}-{donor}'
    base.mkdir()
    log = base/'train.log'
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        work = Path(tmp)
        table = work/'table.bin'
        table.write_bytes(extract(a.source, cases[donor]))
        env = dict(os.environ, PROBE_DIR=str(base), PROBE_ARM='base', PROBE_SEED=str(case['seed']),
                   PROBE_EVAL_SEED=str(case['eval_seed']), CROSS_CHECKPOINT=str(state),
                   CROSS_TABLE=str(table), SOURCE_HASH=old['table'], DEST_HASH=new['table'],
                   STANDARD_TABLES=tmp, RAYON_NUM_THREADS='2')
        start = time.perf_counter()
        with log.open('xb') as out:
            cmd = [a.binary, 'solve', cfg, '--threads', '2', '--out', work/'run']
            res = subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT, env=env)
        if res.returncode:
            raise ValueError(log.read_text(errors='replace')[-700:])
        wall = time.perf_counter() - start
        if checksum(work/'run/pass1.profile.json') != case['prefix'] or checksum(base/'512.json') != old['profile']:
            raise ValueError('resume at 512 did not reproduce the stored averages')
    lines = log.read_text().splitlines()
    probes = [json.loads(s[6:]) for s in lines if s.startswith('PROBE ')]
    hashes = [s.split()[1] for s in lines if s.startswith('SOURCE ')]
    cross = [s.split()[1:] for s in lines if s.startswith('CROSS ')]
    if ([r['iteration'] for r in probes] != [640, 768, 896, 1024] or hashes != [new['table']] * 4
            or cross != [[old['table'], new['table']]] or any(s.startswith('TABLE ') for s in lines)):
        raise ValueError('unexpected table, refresh or observation')
    points = [dict(t=r['iteration'], seconds=r['seconds'], native=measure(r['evaluation']),
                   profile=checksum(base/f"{r['iteration']}.json")) for r in probes]
    return dict(seed=case['seed'], eval_seed=case['eval_seed'], origin=origin, donor=donor,
                prefix=case['prefix'], config=case['config'], initial=old['profile'], state=checksum(state),
                original=old['table'], table=new['table'], wall=wall, points=points)


def main(a):
    data = json.loads((a.source/'result.json').read_bytes())
    cases = {('base' if r['arm'] == 'base' else 'warm'): r for r in data['cases']}
    if (len(data['cases']) != 2 or cases['warm']['arm'] != WARM or
            any(cases['base'][k] != cases['warm'][k] for k in ('prefix', 'config', 'seed', 'eval_seed')) or
            extract(a.source, cases['base']) == extract(a.source, cases['warm'])):
        raise ValueError('need two matched solver states with distinct continuations')
    a.dest.mkdir(parents=True, exist_ok=False)
    trials = [('base', 'base'), ('warm', 'warm'), ('base', 'warm'), ('warm', 'base')]
    if a.reverse:
        trials.reverse()
    doc = dict(binary=checksum(a.binary), source=checksum(a.source/'result.json'), cases=[])
    for origin, donor in trials:
        if (a.dest/'STOP').exists():
            raise SystemExit('stopped between solves')
        r = run(a, cases, origin, donor)
        doc['cases'].append(r)
        tmp = a.dest/'result.part'
        tmp.write_text(json.dumps(doc, indent=2, allow_nan=False)+'\n', encoding='utf8')
        tmp.replace(a.dest/'result.json')
        print('CROSSED', r['seed'], origin, donor, [(p['t'], round(p['native']['conv'], 6)) for p in r['points']], flush=True)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('source', type=Path)
    p.add_argument('dest', type=Path)
    p.add_argument('--reverse', action='store_true')
    main(p.parse_args())
