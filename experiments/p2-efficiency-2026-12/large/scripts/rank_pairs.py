"""Compare exact solver changes in separate release builds with observe.patch."""
from argparse import ArgumentParser
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import tomllib

import psutil

from screen import FIXTURES, checksum


def case_text(name):
    if name == 'refresh':
        # One sixteenth of a 2M/4000 three-player solve. Keep the deep
        # fixture's action menu; only the sample counts and horizon differ.
        text = (case_text('deep')
                .replace('first_pass_iterations = 8', 'first_pass_iterations = 3')
                .replace('max_iterations = 24', 'max_iterations = 4')
                .replace('check_every = 24', 'check_every = 4')
                .replace('[solver.values.solve]', '[solver.values]\nthree_way = \"solve\"\n\n'
                         '[solver.values.solve]\nflops = 128')
                .replace('training_deals = 20000', 'training_deals = 125000')
                .replace('value_deals = 100', 'value_deals = 250')
                .replace('refresh_every = 2', 'refresh_every = 4')
                .replace('refresh_until = 2', 'refresh_until = 4'))
        values = tomllib.loads(text)['solver']['values']
        if values['solve'] != dict(training_deals=125000, value_deals=250, flops=128,
                                   refresh_every=4, refresh_until=4):
            raise ValueError('unexpected leaf workload')
        return text
    if name != 'deep':
        return (FIXTURES / f'{name}.toml').read_text(encoding='utf8')
    from reference import control
    template = (FIXTURES / 'g3.toml').read_text(encoding='utf8')
    text = (control(24, 24).split('[tree]')[0].replace('players = 2', 'players = 3')
            + '[tree]' + template.split('[tree]')[1])
    text = (text.replace('kind = "trunk"', 'kind = "trunk"\nbunching = true')
            .replace('first_pass_iterations = 3', 'first_pass_iterations = 8')
            .replace('\nboards = 8', '\nboards = 24').replace('max_iterations = 4', 'max_iterations = 24')
            .replace('check_every = 2', 'check_every = 24'))
    doc = tomllib.loads(text)
    if doc['table']['players'] != 3 or doc['tree'] != tomllib.loads(template)['tree']:
        raise ValueError('unexpected fixture')
    return text


def solve(binary, cfg, *, measure_refresh=False, skip_priced=None):
    leaves = tomllib.loads(cfg.read_text(encoding='utf8'))['solver']
    ends = {1: leaves['leaves']['first_pass_iterations'], 2: leaves['stop']['max_iterations']}
    profiles, grades, times = {}, {}, {}
    refreshes = []
    priced, terminal_times, two_way_times = [], {}, {}
    refresh_seconds = 0.0
    cpu = {}
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=cfg.parent) as tmp:
        folder = Path(tmp)
        cmd = [binary, 'solve', cfg, '--out', folder / 'run', '--threads', '1']
        env = dict(os.environ, LARGE_TELEMETRY=str(folder), RAYON_NUM_THREADS='1')
        if skip_priced is not None:
            env.pop('PRICED_ONLY', None)
            if skip_priced:
                env['PRICED_ONLY'] = '1'
        with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
            clock = psutil.Process(child.pid)
            for line in child.stdout:
                if line.startswith(b'COMPUTE '):
                    r = json.loads(line[8:])
                    phase, t = r['phase'], r['t']
                    if t in (1, ends[phase]):
                        c = clock.cpu_times()
                        cpu[phase, t] = c.user + c.system
                    if r['save']:
                        profiles[f'{phase}-{t}'] = None
                    if t == ends[phase]:
                        times[phase] = r['times']['postflop']
                        terminal_times[phase] = r['times']['t3']
                        two_way_times[phase] = r['times']['t2']
                elif line.startswith(b'PRICED '):
                    priced.append(list(map(int, line.split()[1:])))
                elif line.startswith(b'QUALITY '):
                    q = json.loads(line[8:])
                    q['eval'].pop('evaluation_seconds')
                    key = f"{q['phase']}-{q['t']}"
                    if key in grades:
                        raise ValueError('duplicate evaluation')
                    payload = json.dumps(q['eval'], sort_keys=True, separators=(',', ':'), allow_nan=False)
                    grades[key] = hashlib.sha256(payload.encode()).hexdigest()
                elif measure_refresh and b'leaf3 refresh iteration=' in line:
                    match = re.search(rb'iteration=(\d+) solved=(\d+) fallbacks=(\d+) seconds=([\d.]+)$', line.rstrip())
                    if not match or not int(match[2]):
                        raise ValueError('incomplete or inactive three-player update')
                    refreshes.append([int(match[i]) for i in (1, 2, 3)])
                    refresh_seconds += float(match[4])
                elif b'Error:' in line or b'panicked' in line:
                    print(line.decode(errors='replace').rstrip(), flush=True)
            if child.wait():
                raise RuntimeError('solve failed')
        elapsed = time.perf_counter() - start
        for key in profiles:
            profiles[key] = checksum(folder / (key + '.json'))
        for phase, end in ends.items():
            key = f'{phase}-{end}'
            if key not in profiles or key not in grades or times[phase] <= 0:
                raise ValueError(f'incomplete pass: {key}')
        # First to last COMPUTE in the second pass. On the deep fixture
        # this excludes both initial and final evaluation. Diagnostic only:
        # the observer does not block the worker at each boundary.
        evidence = dict(profiles=profiles, evaluations=grades)
        elapsed_times = dict(wall=elapsed, hu=sum(times.values()), final_cpu=cpu[2, ends[2]] - cpu[2, 1])
        if measure_refresh:
            if [row[0] for row in refreshes][-2:] != [1, 4] or refresh_seconds <= 0:
                raise ValueError('missing first or last three-player update')
            evidence['refreshes'] = refreshes
            elapsed_times['refresh'] = refresh_seconds
        if skip_priced is not None:
            if not measure_refresh or (not skip_priced and priced):
                raise ValueError('incompatible priced-only run')
            if skip_priced and (not priced or priced[-2:] != [[t, 3*n] for t, n, _ in refreshes[-2:]]):
                raise ValueError('missing complete active rows')
        elapsed_times['t2'] = sum(two_way_times.values())
        elapsed_times['t3'] = sum(terminal_times.values())
        elapsed_times['final_t3'] = terminal_times[2]
        return evidence, elapsed_times


def main(a):
    a.folder.mkdir(parents=True, exist_ok=False)
    bins = {'A': a.baseline, 'B': a.candidate}
    result = dict(binaries={k: checksum(p) for k, p in bins.items()}, threads=1, cases=[])
    if a.covered:
        if not a.refresh or len(set(result['binaries'].values())) != 1:
            raise ValueError('--covered expects --refresh and the same switchable binary twice')
        result['skip_priced'] = 'B'
    elif len(set(result['binaries'].values())) != 2:
        raise ValueError('identical binaries')
    games = [('refresh', 'ABBA')] if a.refresh else [('g3', 'AB'), ('g4c', 'BA'), ('g4i', 'AB')]
    if not a.refresh and not a.short:
        games.append(('deep', 'ABBA'))
    for game, order in games:
        cfg = a.folder / (game + '.toml')
        cfg.write_text(case_text(game), encoding='utf8', newline='\n')
        case = dict(game=game, config=checksum(cfg), runs=[])
        result['cases'].append(case)
        for arm in order:
            if (a.folder / 'STOP').exists():
                raise SystemExit('stopped before next run')
            signature, timers = solve(bins[arm], cfg, measure_refresh=a.refresh,
                                      skip_priced=arm == 'B' if a.covered else None)
            if case.setdefault('evidence', signature) != signature:
                raise ValueError(f'different profile or evaluation: {game}, {arm}')
            case['runs'].append(dict(arm=arm, **timers))
            print('RANK_ROW', game, arm, len(signature['profiles']), len(signature['evaluations']), timers, flush=True)
        def total(arm, key):
            return sum(r[key] for r in case['runs'] if r['arm'] == arm)
        case['ratio'] = {k: total('A', k) / total('B', k) for k in timers if total('B', k) > 0}
        part = a.folder / 'result.part'
        part.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n', encoding='utf8')
        part.replace(a.folder / 'result.json')
        print('RANK_RESULT', game, case['ratio'], flush=True)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('baseline', type=Path)
    p.add_argument('candidate', type=Path)
    p.add_argument('folder', type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--refresh', action='store_true', help='measure three-player updates separately')
    mode.add_argument('--short', action='store_true', help='run only the three short cash and prize fixtures')
    p.add_argument('--covered', action='store_true', help='arm B skips raw three-way payoffs replaced by tables')
    main(p.parse_args())
