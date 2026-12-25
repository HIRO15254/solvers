"""Compare physical HU average storage, retaining full-precision regrets and updates."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time

import psutil

from screen import checksum


ARM = 'seed3+shallow+launch=8'


def execute(args, seed, narrow, reference):
    arm = ARM + ('+resident' if narrow else '')
    source = args.study / f'{seed}-base'
    config = source / 'input.toml'
    if checksum(config) != reference['config']:
        raise ValueError('different input')
    root = args.dest / f'{seed}-{arm}'
    root.mkdir()
    log = root / 'solver.log'
    with TemporaryDirectory(dir=root) as folder, log.open('wb') as output:
        out = Path(folder) / 'run'
        profile = out / 'pass1.profile.json'
        env = dict(os.environ, PROBE_ARM=arm, PROBE_SEED=str(seed), PROBE_EVAL_SEED=str(reference['eval_seed']),
                   STANDARD_TABLES=str(source), PROBE_DIR=str(root), FIRST_PROFILE=str(profile), RAYON_NUM_THREADS='2')
        cmd = [args.binary, 'solve', config, '--out', out, '--threads', '2']
        start = time.perf_counter()
        peak = sampled = 0
        cpu = 0.
        with subprocess.Popen(cmd, env=env, stdout=output, stderr=subprocess.STDOUT) as worker:
            proc = psutil.Process(worker.pid)
            while worker.poll() is None:
                try:
                    info = proc.memory_info()
                    peak = max(peak, getattr(info, 'peak_wset', 0))
                    sampled = max(sampled, info.rss)
                    times = proc.cpu_times()
                    cpu = times.user + times.system
                except psutil.NoSuchProcess:
                    break
                try:
                    worker.wait(timeout=.2)
                except subprocess.TimeoutExpired:
                    pass
            if worker.wait():
                raise RuntimeError(f'run failed: {log}')
        wall = time.perf_counter() - start
        if checksum(profile) != reference['prefix']:
            raise ValueError('different pass one')
    lines = log.read_text(encoding='utf8').splitlines()
    capacity = [list(map(int, s.split()[1:])) for s in lines if s.startswith('RESIDENT ')]
    if ([r[0] for r in capacity] != [1, 2] or
            any(n <= 0 or size != n * (12 if i == 2 and narrow else 16) for i, n, size in capacity)):
        raise ValueError('physical capacity mismatch')
    scores = [json.loads(s[6:]) for s in lines if s.startswith('PROBE ')]
    common = [json.loads(s[7:]) for s in lines if s.startswith('COMMON ')]
    tables = [s.split()[1] for s in lines if s.startswith('SOURCE ')]
    prefix = scores.pop(0)
    if prefix['iteration'] != 16 or len(scores) != 6:
        raise ValueError('unexpected schedule')
    def metrics(e):
        if len(e['seats']) != 3:
            raise ValueError('wrong game')
        return dict(conv=e['nash_conv']/3, held=e['held_nash_conv']/3, aux=e['auxiliary_nash_conv']/3,
                    worst=max(s['gain'] for s in e['seats']))
    for s, c, table, old in zip(scores, common, tables, reference['points'], strict=True):
        t = s['iteration']
        if (t != old['t'] or c['iteration'] != t or checksum(root / f'{t}.json') != old['profile'] or
                table != old['table'] or c['hash'] != old['common_table'] or
                metrics(s['evaluation']) != old['native'] or metrics(c['evaluation']) != old['common']):
            raise ValueError(f'failed to reproduce reference at {seed}, {arm}, {t}')
    return dict(seed=seed, arm=arm, capacity=capacity, peak_working_set=peak or None, sampled_rss=sampled,
                wall=wall, sampled_cpu=cpu, training=scores[-1]['seconds'] + prefix['seconds'],
                endpoint=metrics(scores[-1]['evaluation']), profiles=[p['profile'] for p in reference['points']])


def main(a):
    a.dest.mkdir(parents=True, exist_ok=False)
    doc = dict(binary=checksum(a.binary), references=[], runs=[])
    cases = {}
    for narrow, suffix in enumerate(('', '+narrow=2')):
        path = a.study / f'added-{ARM}{suffix}.json'
        record = json.loads(path.read_bytes())
        if record['threads'] != 2:
            raise ValueError('expected two threads')
        doc['references'].append(checksum(path))
        for r in record['cases']:
            if r['arm'] == ARM + suffix:
                cases[r['seed'], narrow] = r
    for seed, order in [(136, (False, True)), (137, (True, False))]:
        for flag in order:
            if (a.dest / 'STOP').exists():
                raise SystemExit('stopped between pairs')
            row = execute(a, seed, flag, cases[seed, flag])
            doc['runs'].append(row)
            print('RESIDENT_TRIAL', seed, flag, row['capacity'][-1], row['peak_working_set'], row['training'], flush=True)
        if doc['runs'][-2]['profiles'] != doc['runs'][-1]['profiles']:
            raise ValueError('different PF trajectory')
        tmp = a.dest / 'measure.part'
        tmp.write_text(json.dumps(doc, allow_nan=False) + '\n', encoding='utf8')
        tmp.replace(a.dest / 'measure.json')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('study', type=Path)
    p.add_argument('dest', type=Path)
    main(p.parse_args())
