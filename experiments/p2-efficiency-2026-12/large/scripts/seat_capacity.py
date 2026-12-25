"""Measure Large P2 admission estimates without running any solve (Python 3.11+, psutil)."""
from argparse import ArgumentParser
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import subprocess
import tomllib

import psutil


STUDY = Path('runs/large')
RECORDS = Path(__file__).resolve().parents[1]
BASE = Path('shelter/part1000-run/run.toml')
BINARIES = (STUDY / 'study201/build/release/solvers.exe', Path('target/release/solvers.exe'))
THREADS = (16, 32, 64, 96)
HOSTS = (64, 96, 128)
GIB = 2**30
DROPPED = {8: (), 7: ('UTG1',), 6: ('UTG1', 'LJ'), 5: ('UTG', 'UTG1', 'LJ')}
HU = 'flop, turn, river when flop_players == 2 {'
MW = 'flop, turn, river when flop_players == 3 {'
RAISE = 'when aggressions == 1 { replace raise [50%, 100%, a] }'
MENUS = {
    'full': RAISE,
    'no-pot-raise': 'when aggressions == 1 { replace raise [50%, a] }',
    'jam-only-raise': 'when aggressions == 1 { replace raise [a] }',
    'no-raise': 'remove raise',
}
COMPONENTS = ('strategyBytes', 'tableBytes', 'workspaceBytes', 'treeBytes')


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'expected exactly one {old!r}')
    return text.replace(old, new, 1)


def without_hu_raises(rules):
    return [rule for rule in rules if not (
        'flop_players == 2 ' in rule and ('{ replace raise ' in rule or '{ remove raise ' in rule)
    )]


def fixture(base, original, seats, threads, boards, menu):
    text = replace_once(base, '\nplayers = 8\n', f'\nplayers = {seats}\n')
    for position in DROPPED[seats]:
        text = replace_once(text, f'\n{position} = "random"\n', '\n')
    text = replace_once(text, '\nthreads = 96\n', f'\nthreads = {threads}\n')
    text = replace_once(text, '\nboards = 32\n', f'\nboards = {boards}\n')
    text = replace_once(text, RAISE, MENUS[menu])
    settings = tomllib.loads(text)
    post = settings['tree']['script']
    baseline = original['tree']['script']
    if (post.split(HU)[0] != baseline.split(HU)[0]
            or post.split(MW)[1] != baseline.split(MW)[1]
            or post != replace_once(baseline, RAISE, MENUS[menu])):
        raise ValueError('changed a tree rule outside the chosen HU raise menu')
    settings['tree']['script'] = baseline
    settings['table']['players'] = 8
    settings['run']['threads'] = 96
    settings['solver']['leaves']['boards'] = 32
    settings['ranges'].update({seat: 'random' for seat in DROPPED[seats]})
    if settings != original:
        raise ValueError('changed extra config values')
    return text.encode('utf-8')


def validate(binary, directory, path):
    stdout = path.with_suffix('.json')
    stderr = path.with_suffix('.stderr')
    args = [str(binary), 'validate', str(path), '--resources', '--format', 'json',
            '--show-effective', '--cache-dir', str(directory / 'cache')]
    with stdout.open('wb') as out, stderr.open('wb') as err, psutil.Popen(
        args, stdout=out, stderr=err, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS
    ) as process:
        peak = 0
        for _ in range(1500):
            try:
                peak = max(peak, process.memory_info().peak_wset)
                if peak >= 2 * GIB:
                    process.kill()
                    raise RuntimeError(f'{path}: validator working set exceeded 2 GiB')
                process.wait(timeout=0.02)
            except psutil.NoSuchProcess:
                break
            except psutil.TimeoutExpired:
                continue
            break
        else:
            process.kill()
            raise RuntimeError(f'{path}: validator exceeded wait budget')
    return process.returncode, stdout, stderr, peak


def run(binary):
    directory = STUDY / 'study211/size'
    directory.mkdir(parents=True, exist_ok=True)
    base_bytes = (STUDY / BASE).read_bytes()
    digest = sha256(base_bytes).hexdigest()
    expected_digest = json.loads((RECORDS / 'size-sample.json').read_bytes())['source']['run.toml']
    historical = json.loads((STUDY / BASE.with_name('run.json')).read_bytes())['configHash']
    if digest != expected_digest:
        raise ValueError('shelter source does not match previously recorded bytes')
    base = base_bytes.decode('utf-8')
    original = tomllib.loads(base)

    # A direct player-only edit is invalid while the explicit 8-max ranges remain.
    invalid = directory / 'seat-only-7.toml'
    invalid.write_bytes(replace_once(base, '\nplayers = 8\n', '\nplayers = 7\n').encode('utf-8'))
    rc, _, err, peak = validate(binary, directory, invalid)
    problem = err.read_text(encoding='utf-8').strip()
    if rc != 2 or 'ranges.UTG1: unknown position for this table size' not in problem:
        raise ValueError(f'unexpected player-only validation result: {rc}: {problem}')

    results = []
    matrix = [(seats, 32, 'full') for seats in DROPPED]
    matrix += [(8, 16, 'full')] + [(8, 32, menu) for menu in MENUS if menu != 'full']
    # Measure the byte-identical source first; use its expanded PF rules as control.
    for seats, boards, menu in matrix:
        # Bracket the 64 GiB admission boundary without changing the training distribution.
        for threads in reversed((16, 24, 28, 29, 30, 31, 32, 64, 96) if seats == 7 else THREADS):
            path = directory / f'{seats}p-{boards}b-{threads}t-{menu}.toml'
            data = fixture(base, original, seats, threads, boards, menu)
            path.write_bytes(data)
            rc, out, err, working_set = validate(binary, directory, path)
            peak = max(peak, working_set)
            if rc:
                raise ValueError(f'{path}: {err.read_text(encoding="utf-8")}')
            report = json.loads(out.read_bytes())
            if (report['status'], report['gameKind'], report['ruleHitStatus']) != (
                    'valid', 'mw-preflop', 'not-checked'):
                raise ValueError(f'{path}: unexpected validator report')
            config = report['effectiveConfig']
            if (report['table']['players'] != seats or config['run']['threads'] != threads
                    or config['run']['memory'] != 'auto'
                    or config['solver']['leaves']['boards'] != boards
                    or config['solver']['leaves']['eval_boards'] != original['solver']['leaves']['eval_boards']
                    or {r['position']: r['range'] for r in report['ranges']} != {
                        position: value for position, value in original['ranges'].items()
                        if position not in DROPPED[seats]}):
                raise ValueError(f'{path}: unexpected effective settings')
            rules = report['tree']['rules']
            if not results:
                if data != base_bytes or report['configHash'] != historical:
                    raise ValueError('8-max/32-board/96-thread baseline did not reproduce the shelter config')
                base_rules, base_params = rules, report['tree']['params']
            if (without_hu_raises(rules) != without_hu_raises(base_rules)
                    or report['tree']['params'] != base_params
                    or (menu == 'full' and rules != base_rules)):
                raise ValueError(f'{path}: expanded non-HU-raise rules changed')
            res = report['resources']
            total = res['memoryEstimateBytes']
            if (res['strategyBytes'] != 16 * res['slots'] or total != sum(res[k] for k in COMPONENTS)
                    or res['withinLimit'] != (total <= res['memoryLimitBytes'])):
                raise ValueError(f'{path}: unexpected resource accounting')
            results.append(dict(seats=seats, training_boards=boards, threads=threads, hu_menu=menu,
                                source_sha256=sha256(data).hexdigest(), config_hash=report['configHash'],
                                resources=res, fits_80pct_host_gib=[host for host in HOSTS
                                                                     if total <= host * GIB * 4 // 5]))
            print(path.stem, f'{total / GIB:.2f} GiB', flush=True)

    with binary.open('rb') as handle:
        binary_hash = file_digest(handle, 'sha256').hexdigest()
    print(f'Max sampled validator peak working set: {peak / 2**20:.1f} MiB')
    return dict(binary=binary.as_posix(), binary_sha256=binary_hash,
                base=dict(path=(STUDY / BASE).as_posix(), sha256=digest, config_hash=historical),
                command='solvers validate <input> --resources --format json --show-effective --cache-dir <scratch>',
                eval_boards=original['solver']['leaves']['eval_boards'], hu_raise_rules=MENUS,
                absent_random_ranges=DROPPED, player_only_rejection=dict(exit_code=2, stderr=problem),
                admission_gates_bytes={host: host * GIB * 4 // 5 for host in HOSTS},
                semantics=[
                    'validate has no --threads flag: [run] threads controls the modeled concurrency, not the one-CPU validator affinity.',
                    'withinLimit uses the local auto budget; fits_80pct_host_gib applies the separate hypothetical budgets.',
                    'These are final-pass admission estimates, not solve RSS, timing, quality or equivalence results. P2 does not check which rules fire.',
                    'Fewer seats preserve surviving ranges and all PF rules, but change game and positional labels; fewer training boards change sampling; HU variants change the postflop game.',
                ], rows=results)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, default=next((p for p in BINARIES if p.is_file()), None))
    args = parser.parse_args()
    if args.binary is None:
        parser.error('no existing solvers.exe found; use --binary')
    os.environ['OPENBLAS_NUM_THREADS'] = '1'
    process = psutil.Process()
    process.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    process.cpu_affinity([4])
    record = run(args.binary)
    (RECORDS / 'seat-capacity.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
