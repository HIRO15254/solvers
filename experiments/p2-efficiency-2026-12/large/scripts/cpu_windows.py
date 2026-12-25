"""Measure process CPU seconds in ordinary steps or through the full final pass, excluding evaluations."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import psutil

from screen import checksum


PREFIX = 'seed3+shallow+launch=8'
ARMS = {'full': ('flat=32', ''), 'half': ('flat=16', '+hu_budget=0'),
        'variable': ('pilot64=16', '+pilot64=16')}
SHORT = [(9, 16), (17, 31)]
LONG = [(1, 32), (33, 64), (65, 96), (97, 128), (129, 144)]
STAGED = [(t, min(t + 15, 118)) for t in range(1, 119, 16)]


def run(args, dest, seed, name):
    if args.stages:
        suffix = 'stages=' + str(('full', 'early', 'late').index(name))
        record = '' if name == 'full' else '+' + suffix
    else:
        suffix, record = ARMS[name]
    original = args.study / f'{seed}-{PREFIX}{record}'
    base = args.study / f'{seed}-base'
    config = original / 'input.toml'
    proof = json.loads((args.study / f'added-{PREFIX}{record}.json').read_bytes())
    case, = [r for r in proof['cases'] if r['seed'] == seed and r['arm'] == PREFIX + record]
    if case['config'] != checksum(config) or checksum(base / 'input.toml') != case['config']:
        raise ValueError('input mismatch')
    folder = dest / f'{seed}-{name}'
    folder.mkdir()
    cfg = folder / 'input.toml'
    text = config.read_text(encoding='utf8')
    if args.horizon:
        windows = STAGED if args.stages else LONG
        if name == 'full':
            windows = [w for w in windows if w[1] <= 96]
        changes = [('max_iterations = 96', windows[-1][1])]
        if not args.stages:
            changes.append(('check_every = 16', 32))
        # Solving freezes the last three-way table at 96. The common-table
        # diagnostic must also read that table, not update it or refit it.
        tables = folder / 'common'
        tables.mkdir()
        for _, t in windows:
            os.link(base / f'refresh-{min(t,96)}.bin', tables / f'refresh-{t}.bin')
    else:
        windows = SHORT
        tables = base
        changes = [('max_iterations = 96', 32), ('refresh_until = 96', 32)]
    edges = [e for start, end in windows for e in [('begin', start), ('end', end)]]
    for field, value in [*changes, ('eval_boards = 128', 16)]:
        if text.count(field) != 1:
            raise ValueError(f'unknown fixture: {field}')
        text = text.replace(field, f'{field.split()[0]} = {value}')
    cfg.write_text(text, encoding='utf8', newline='\n')
    root = folder / 'run'
    env = dict(os.environ, PROBE_SEED=str(seed), PROBE_EVAL_SEED=str(case['eval_seed']),
               PROBE_ARM=PREFIX + '+' + suffix, STANDARD_TABLES=str(tables),
               FIRST_PROFILE=str(root / 'pass1.profile.json'), PROBE_DIR=str(folder),
               RAYON_NUM_THREADS='1')
    if args.stages:
        env['PROBE_ENDPOINT_ONLY'] = '1'
    cmd = [args.binary, 'solve', cfg, '--out', root, '--threads', '1']
    events, sources, common = [], [], []
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, env=env) as child:
        clock = psutil.Process(child.pid)
        try:
            for line in child.stdout:
                if not line.startswith(b'WINDOW '):
                    if line.startswith(b'SNAPSHOT '):
                        snapshot = json.loads(line[9:])
                        sources.append(snapshot['source'])
                        common.append(snapshot['reference'])
                    if line.startswith(b'SOURCE '):
                        sources.append(line.split()[1].decode())
                    if line.startswith(b'COMMON '):
                        common.append(json.loads(line[7:])['hash'])
                    if line.startswith((b'Error:', b'error:')) or b'panicked' in line:
                        print(line.decode(errors='replace').strip(), flush=True)
                    continue
                _, edge, t, prep, hu = line.decode().split()
                if (edge, int(t)) != edges[len(events)]:
                    raise ValueError('unexpected training boundary')
                cpu = clock.cpu_times()
                events.append(dict(cpu=cpu.user + cpu.system, wall=time.perf_counter(),
                                   preparation=float(prep), postflop=float(hu)))
                child.stdin.write(b'continue\n')
                child.stdin.flush()
        except BaseException:
            child.kill()
            raise
        if child.wait() or len(events) != len(edges):
            raise RuntimeError('incomplete clock run')
    times = [t for _, t in windows] if args.horizon else [16, 32]
    hashes = [checksum(folder / f'{t}.json') for t in times]
    if checksum(root / 'pass1.profile.json') != case['prefix']:
        raise ValueError('different first pass')
    previous = {r['t']: r for r in case['points']}
    for t, sha, actual, shared in zip(times, hashes, sources, common, strict=True):
        point = previous[min(t, 96)]
        if (t <= 96 and sha != point['profile']) or actual != point['table'] or shared != point['common_table']:
            raise ValueError(f'changed strategy or three-way table at {t}')
        if args.horizon:
            (folder / f'{t}.json').rename(args.out.with_suffix('') / f'{seed}-{name}-{t}.json')
    spans = [{k: b[k] - a[k] for k in a} for a, b in zip(events[::2], events[1::2], strict=True)]
    if any(min(s.values()) <= 0 for s in spans):
        raise ValueError('missing timer data')
    row = dict(seed=seed, arm=name, original=case['config'], config=checksum(cfg),
               prefix=case['prefix'], profiles=hashes, spans=spans,
               total={k: sum(s[k] for s in spans) for k in spans[0]})
    if args.horizon:
        row.update(times=times, tables=sources, common=common)
    return row


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('study', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--horizon', action='store_true', help='include refreshes and extend the lower-budget variant')
    p.add_argument('--stages', action='store_true', help='compare both reduced schedules through 118 updates at equal board count')
    args = p.parse_args()
    if args.stages:
        args.horizon = True
    if args.out.exists():
        raise ValueError('new destination required')
    if args.horizon:
        args.out.with_suffix('').mkdir()
    report = dict(binary=checksum(args.binary), threads=1, windows=LONG if args.horizon else SHORT, runs=[])
    arms = ['full', 'variable'] if args.horizon else list(ARMS)
    if args.stages:
        report['windows'] = STAGED
        arms = ['full', 'early', 'late']
    for seed, order in [(136, arms), (137, list(reversed(arms)))]:
        for name in order:
            with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
                row = run(args, Path(tmp), seed, name)
            report['runs'].append(row)
            print('CPU_WINDOW', seed, name, row['total'], flush=True)
            if args.horizon:
                temp = args.out.with_suffix('.partial')
                temp.write_text(json.dumps(report, allow_nan=False), encoding='utf8')
                temp.replace(args.out.with_suffix('.progress'))
    with args.out.open('x', encoding='utf8') as f:
        json.dump(report, f, allow_nan=False, indent=2)
        f.write('\n')


if __name__ == '__main__':
    main()
