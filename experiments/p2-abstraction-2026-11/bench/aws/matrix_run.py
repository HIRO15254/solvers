#!/usr/bin/env python3
"""Run a resumable matrix of fixed-line L1 solves from p1_tasks.py inputs."""
import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

LOCK = threading.Lock()


def load_inputs(inp, spec_path):
    spec = json.loads(spec_path.read_text(encoding='utf-8'))
    variants = {}
    for v in spec['variants']:
        name = v['name']
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]*', name) or name in variants:
            raise ValueError(f'invalid or duplicate variant: {name!r}')
        if not isinstance(v['threads'], int) or isinstance(v['threads'], bool) or v['threads'] < 1:
            raise ValueError(f'invalid threads for {name}')
        for k in ('train_flags', 'diag_flags'):
            if not isinstance(v[k], list) or not all(isinstance(x, str) for x in v[k]):
                raise ValueError(f'{name}: {k} must be a string array')
        variants[name] = v
    if not variants:
        raise ValueError('no variants')
    for name, v in variants.items():
        seen = {name}
        dep = v.get('depends_on')
        while dep:
            if dep not in variants or dep in seen:
                raise ValueError(f'{name}: missing or cyclic dependency {dep}')
            seen.add(dep)
            dep = variants[dep].get('depends_on')
    lines = []
    seen_bands = set()
    for row in (inp / 'bands.txt').read_text(encoding='utf-8').splitlines():
        if not row.strip():
            continue
        band, linefile, flopfile = row.split()
        if band in seen_bands or not re.fullmatch(r'[a-zA-Z0-9_-]+', band):
            raise ValueError(f'duplicate or invalid band {band}')
        seen_bands.add(band)
        if Path(linefile).name != linefile or Path(flopfile).name != flopfile:
            raise ValueError('input paths must be flat filenames')
        flops = inp / flopfile
        if not flops.is_file():
            raise ValueError(f'missing {flops}')
        for index, line in enumerate((inp / linefile).read_text(encoding='utf-8').strip().split(';'), 1):
            if not line or '\n' in line or '\r' in line:
                raise ValueError(f'invalid line in {linefile}')
            lines.append((band, index, line, flops))
    if not lines:
        raise ValueError('no lines')
    # An optional "lines" list of BAND:INDEX restricts the run; indices stay those of the full line files.
    wanted = spec.get('lines')
    if wanted is not None:
        if not isinstance(wanted, list) or not all(isinstance(x, str) for x in wanted) or len(set(wanted)) != len(wanted):
            raise ValueError('lines must be a list of distinct BAND:INDEX strings')
        missing = sorted(set(wanted) - {f'{band}:{index}' for band, index, _, _ in lines})
        if missing:
            raise ValueError(f'unknown lines: {missing}')
        lines = [row for row in lines if f'{row[0]}:{row[1]}' in wanted]
    return variants, lines


def stamp(message, results):
    with LOCK:
        with (results / 'progress.txt').open('a', encoding='utf-8') as f:
            f.write(f'{datetime.datetime.now(datetime.timezone.utc).isoformat()} {message}\n')


def digest(paths):
    h = hashlib.sha256()
    for p in paths:
        h.update(str(p.name).encode())
        with p.open('rb') as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                h.update(chunk)
    return h.hexdigest()


def timed(time_command, time_file, cmd, **kwargs):
    """Run cmd under GNU time, or (`none`, e.g. on Windows) record only its wall clock in GNU time's format."""
    if time_command != 'none':
        return subprocess.run([time_command, '-v', '-o', str(time_file), *cmd], **kwargs)
    start = time.perf_counter()
    result = subprocess.run(cmd, **kwargs)
    seconds = time.perf_counter() - start
    time_file.write_text(f'\tElapsed (wall clock) time (h:mm:ss or m:ss): {int(seconds // 60)}:{seconds % 60:05.2f}\n')
    return result


def run(args):
    inp, results = args.input.resolve(), args.results.resolve()
    results.mkdir(parents=True, exist_ok=True)
    out = results / 'out'
    variants, lines = load_inputs(inp, args.spec)
    if any(v['threads'] > args.cpus for v in variants.values()):
        raise ValueError('variant threads exceed CPU limit')
    # Binaries are provenance, not inputs: a reclaimed job rebuilds them with target-cpu=native on
    # whatever CPU type replaced the VM, so their bytes vary and must not invalidate finished steps.
    basefiles = [inp / 'eval-tree.toml', inp / 'profile.json', inp / 'bands.txt', args.spec,
                 inp / 'v2-f32-t32-r32.postcard', inp / 'v2-f128-t128-r128.postcard']
    binaries = digest([args.solver, args.diag])
    basefiles += [inp / row.split()[1] for row in (inp / 'bands.txt').read_text().splitlines() if row.strip()]
    basefiles += sorted({r[3] for r in lines})
    fingerprint = hashlib.sha256((digest(basefiles) + json.dumps(
        [args.diag_boards, args.rivers,
         digest([args.flops_override]) if args.flops_override else None])).encode()).hexdigest()
    def paths(name, row):
        band, index, _, _ = row
        parent = out / band / ('own-' + name)
        return parent / f'train{index}', parent / f'diag{index}.txt'
    def complete(name, row):
        d, diag = paths(name, row)
        try:
            marker = json.loads((d / 'done.json').read_text())
            return isinstance(marker, dict) and marker.get('input') == fingerprint and marker.get('diag') == digest([diag])
        except (OSError, ValueError, KeyError):
            return False
    def execute(name, row):
        v = variants[name]
        band, index, line, flops = row
        d, diag = paths(name, row)
        d.mkdir(parents=True, exist_ok=True)
        dep = v.get('depends_on')
        ref = paths(dep, row)[0] / 'postflop.bin' if dep else d / 'postflop.bin'
        subs = {'INPUT': str(inp), 'PROFILE': str(inp / 'profile.json'), 'REFERENCE': str(ref)}
        def expand(items):
            for item in items:
                for key, value in subs.items():
                    item = item.replace('{' + key + '}', value)
                yield item
        cards = ['--ehs2-cache', str(inp / 'v2-f32-t32-r32.postcard'),
                 '--l1-relative', '16x2:' + str(inp / 'v2-f128-t128-r128.postcard'),
                 '--l1-relative-prior', '10', '--l1-flop-groups', 'none', '--l1-hand', 'draws,pairs',
                 '--l1-leaf-flop-groups', 'own:49:' + str(inp / 'profile.json'),
                 '--l1-relative-opponent-levels', 'flop,turn,river', '--l1-relative',
                 '16x4:' + str(inp / 'v2-f128-t128-r128.postcard'), '--l1-relative-low-spr-levels', '2.5:2']
        tag = f'{name} {band} {index}'
        stamp('STEP_START ' + tag, results)
        (d / 'done.json').unlink(missing_ok=True)
        (d / 'failed.json').unlink(missing_ok=True)
        (d / 'postflop.bin').unlink(missing_ok=True)
        try:
            tmp = d / 'postflop.bin.tmp'
            cmd = [str(args.solver), '--config', str(inp / 'eval-tree.toml'), '--leaf-model', 'l1', *cards,
                   '--threads', str(v['threads']), '--l1-boards', '32', '--l1-seed', '1', '--seed', '1',
                   '--tables-dir', str(args.tables), '--fixed-profile', str(inp / 'profile.json'),
                   '--fixed-lines', line, '--iterations', '2000', *expand(v['train_flags']),
                   '--output-postflop', str(tmp), '--output', str(d / 'solve.json')]
            with (d / 'train.log').open('w') as log:
                timed(args.time, d / 'train.time', cmd, stdout=log, stderr=subprocess.STDOUT, check=True)
            tmp.replace(d / 'postflop.bin')
            cmd = [str(args.diag), '--config', str(inp / 'eval-tree.toml'), *cards, *expand(v['diag_flags']),
                   '--tables-dir', str(args.tables), '--profile', str(inp / 'profile.json'), '--postflop', str(d / 'postflop.bin'),
                   '--line', line, '--boards', str(args.diag_boards), '--flops', str(args.flops_override or flops), '--rivers', str(args.rivers)]
            with (d / 'diag.tmp').open('w') as output, (d / 'diag.log').open('w') as log:
                timed(args.time, d / 'diag.time', cmd, stdout=output, stderr=log, check=True)
            (d / 'diag.tmp').replace(diag)
            (d / 'done.tmp').write_text(json.dumps({'input': fingerprint, 'diag': digest([diag]), 'binaries': binaries}))
            (d / 'done.tmp').replace(d / 'done.json')
            stamp('STEP_DONE ' + tag, results)
        except Exception as exc:
            (d / 'failed.json').write_text(json.dumps({'error': str(exc)}))
            stamp('STEP_FAILED ' + tag, results)
            raise
    # A missing dependency snapshot is rebuilt even if its diagnosis is complete.
    pending = {(name, i) for i in range(len(lines)) for name in variants if not complete(name, lines[i])}
    changed = True
    while changed:
        changed = False
        for name, i in list(pending):
            dep = variants[name].get('depends_on')
            if dep and not (paths(dep, lines[i])[0] / 'postflop.bin').is_file() and (dep, i) not in pending:
                pending.add((dep, i)); changed = True
    running = {}
    failed = set()
    used = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.cpus)) as pool:
        while pending or running:
            for name, i in sorted(pending):
                dep = variants[name].get('depends_on')
                if dep and (dep, i) in failed:
                    pending.remove((name, i)); failed.add((name, i))
                    directory, _ = paths(name, lines[i])
                    directory.mkdir(parents=True, exist_ok=True)
                    (directory / 'done.json').unlink(missing_ok=True)
                    (directory / 'failed.json').write_text(json.dumps({'error': f'dependency {dep} failed'}))
                    stamp(f'STEP_FAILED {name} {lines[i][0]} {lines[i][1]} dependency', results)
                    continue
                threads = variants[name]['threads']
                if used + threads > args.cpus or (dep and ((dep, i) in pending or any(key == (dep, i) for key, _ in running.values()))):
                    continue
                if dep and not (paths(dep, lines[i])[0] / 'postflop.bin').is_file():
                    raise RuntimeError(f'missing dependency snapshot for {name}')
                pending.remove((name, i))
                running[pool.submit(execute, name, lines[i])] = ((name, i), threads)
                used += threads
            if not running:
                if pending:
                    raise RuntimeError('scheduler stalled')
                break
            done, _ = concurrent.futures.wait(running, return_when=concurrent.futures.FIRST_COMPLETED)
            for future in done:
                key, threads = running.pop(future); used -= threads
                try:
                    future.result()
                except Exception as exc:
                    print(f'{key}: {exc}', file=sys.stderr); failed.add(key)
    # Keep snapshots for failed/incomplete lines so a resume can use them.
    for i, row in enumerate(lines):
        if all(complete(name, row) for name in variants):
            for name in variants:
                (paths(name, row)[0] / 'postflop.bin').unlink(missing_ok=True)
    if failed:
        raise RuntimeError(f'{len(failed)} steps failed or blocked')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--results', type=Path, required=True)
    p.add_argument('--spec', type=Path, required=True)
    p.add_argument('--solver', type=Path, required=True)
    p.add_argument('--diag', type=Path, required=True)
    p.add_argument('--tables', type=Path, required=True)
    p.add_argument('--cpus', type=int, default=os.cpu_count() or 1)
    p.add_argument('--time', default='/usr/bin/time', help='GNU time, or none to record only the wall clock')
    p.add_argument('--diag-boards', type=int, default=2048)
    p.add_argument('--rivers', type=int, default=4)
    p.add_argument('--flops-override', type=Path)
    args = p.parse_args()
    if min(args.cpus, args.diag_boards, args.rivers) < 1:
        p.error('CPU and diagnosis counts must be positive')
    run(args)

if __name__ == '__main__':
    main()
