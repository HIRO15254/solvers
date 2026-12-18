"""Run literal stock holdout solves and replay their unquantized/quantized policies."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = '4d15a79a628056db579bec0f926b005070a9b4da'
MARKER = '[solver.stop]\ntarget = "0.1%pot"'
PAIRS = {'mono': ('Jc 6c 3c', 'Jh 6h 3h'), 'rainbow': ('Ac Kd 6h', 'As Kh 6d')}
KINDS = ('mono', 'rainbow', 'unmerged')
LIBS = {'anyhow', 'hu_engine', 'hu_postflop', 'nlh', 'rayon', 'serde_json', 'spot', 'toml_edit'}


def write(path, data):
    path.write_bytes(data.encode())


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def stock(a):
    rows = [json.loads(line) for line in a.cargo_log.read_text(encoding='utf-8').splitlines()]
    assert any(r['reason'] == 'build-finished' and r['success'] for r in rows)
    exe, deps = None, {}
    for r in rows:
        if r['reason'] != 'compiler-artifact':
            continue
        name = r['target']['name']
        if name == 'solvers':
            exe = Path(r['executable']).resolve(strict=True)
        if name in LIBS:
            for path in r['filenames']:
                if path.endswith('.rlib'):
                    assert name not in deps
                    deps[name] = Path(path).resolve(strict=True)
    assert set(deps) == LIBS and exe
    return exe, deps


def build(a, stock_exe, deps, source=HERE / 'transfer.rs'):
    out = a.scratch / ('transfer.exe' if os.name == 'nt' else 'transfer')
    command = ['rustc', '--edition=2024', '-C', 'opt-level=3', '-C', 'lto=thin', '-C', 'codegen-units=1',
               '-L', f'dependency={stock_exe.parent / "deps"}']
    for name, path in sorted(deps.items()):
        command += ['--extern', f'{name}={path}']
    subprocess.run([*command, source, '-o', out], check=True)
    return out


def texts(a, kind, cap, precision):
    if kind == 'unmerged':
        p = HERE.parent / 'board-orbits-20261122' / 'symmetric.toml'
        base = p.read_text(encoding='utf-8').replace('storage = "f32"', 'storage = "f32"\niso_merging = false')
        base = base.replace('threads = 1', 'threads = 1\nfinal_checkpoint = true')
        return [base, base.replace('Ks 7h 2d', 'Kh 7d 2c')]
    source = a.public_config.read_text(encoding='utf-8')
    assert source.count(MARKER) == source.count('board = "Ks 7h 2d"') == 1
    stop = (f'[solver]\nstorage = "f32"\ncfr_precision = "{precision}"\n[solver.stop]\n'
            f'max_iterations = {cap}\ncheck_every = {cap}\n[run]\nthreads = 1\nfinal_checkpoint = true')
    return [source.replace(MARKER, stop).replace('board = "Ks 7h 2d"', f'board = "{b}"') for b in PAIRS[kind]]


def cases(a):
    for kind in KINDS:
        if kind not in a.kinds:
            continue
        opts = [(12, 'f32')] if kind == 'unmerged' else [(150, 'f32'), (300, 'f32'), (150, 'f64')]
        for cap, precision in opts:
            yield kind, cap, precision, a.scratch / f'{kind}-{cap}-{precision}'


def train(a, exe):
    for kind, cap, precision, directory in cases(a):
        directory.mkdir()
        for i, text in enumerate(texts(a, kind, cap, precision)):
            conf, dest = directory / f'{i}.toml', directory / str(i)
            write(conf, text)
            with (directory / f'{i}.log').open('wb') as log:
                subprocess.run([exe, 'solve', conf, '--out', dest], stdout=log, stderr=subprocess.STDOUT, check=True)
            monitor = json.loads((dest / 'manifest.json').read_bytes())
            result = json.loads((dest / 'run.json').read_bytes())
            summary = json.loads(subprocess.check_output([exe, 'export', dest / 'solution.sol', 'summary']))
            literal = [x.removeprefix('board = ').strip('"') for x in text.splitlines() if x.startswith('board = ')][0]
            assert (monitor['state'], monitor['completion'], result['iterations'], summary['board'], summary['iterations']) == (
                'completed', 'max-iterations', cap, literal, cap)
            assert summary['nash_conv'] == result['nashConv']
            print(kind, cap, precision, i, summary['board'], result['nashConv'], flush=True)


def evaluate(a, exe, helper):
    result = {'baseline': BASE, 'machine': platform.platform(), 'rustc': subprocess.check_output(['rustc', '-Vv'], text=True),
              'stock_sha256': digest(exe), 'helper_sha256': digest(helper), 'public_config_sha256': digest(a.public_config),
              'helper_source_sha256': digest(HERE / 'transfer.rs'),
              'holdout_sha256': digest(HERE.parent / 'orbit-quality-budget-20261122' / 'aws-results.json'), 'cases': {}}
    for _, _, _, directory in cases(a):
        scripts = [directory / f'{i}.toml' for i in (0, 1)]
        ckpt = directory / '0/checkpoint.ckpt'
        sol = directory / '0/solution.sol'
        checked = subprocess.run([helper, *scripts, ckpt, sol], capture_output=True, check=False)
        if checked.returncode:
            print(checked.stderr.decode(errors='replace'), flush=True)
            row = {'error': checked.stderr.decode(errors='replace'), 'returncode': checked.returncode}
        else:
            row = json.loads(checked.stdout)
        row['config_sha256'] = [digest(x) for x in scripts]
        row['source_checkpoint_sha256'], row['source_solution_sha256'] = digest(ckpt), digest(sol)
        keys = ('evP0', 'evP1', 'explP0', 'explP1', 'iterations', 'nashConv')
        row['independent_literal_solves'] = [
            {k: data[k] for k in keys}
            for i in (0, 1) if (data := json.loads((directory / str(i) / 'run.json').read_bytes()))
        ]
        result['cases'][directory.name] = row
        print(directory.name, 'error' if 'error' in row else 'replayed', flush=True)
    if 'unmerged' in a.kinds:
        directory = a.scratch / 'unmerged-12-f32'
        neg = [directory / f'asymmetric-{i}.toml' for i in (0, 1)]
        for i, path in enumerate(neg):
            raw = (directory / f'{i}.toml').read_text(encoding='utf-8')
            assert raw.count('AKs:0.8') == 1
            write(path, raw.replace('AKs:0.8', 'AKs:0.8,AsKs:0.4'))
        rejected = subprocess.run([helper, *neg, directory / '0/checkpoint.ckpt', directory / '0/solution.sol'],
                                  capture_output=True, text=True)
        assert rejected.returncode and 'no full weighted-range-preserving suit witness' in rejected.stderr, rejected
        result['asymmetric_negative'] = {'diagnostic': rejected.stderr.strip(),
                                         'override': 'BTN AsKs:0.4',
                                         'config_sha256': [digest(path) for path in neg]}
    assert a.out is not None
    with a.out.open('x', encoding='utf-8') as out:
        json.dump(result, out, indent=2, allow_nan=False)
        out.write('\n')
    assert all('error' not in r for r in result['cases'].values())


def query_check(a, exe, helper):
    directory = a.scratch / 'mono-150-f32'
    member, ckpt, sol = directory / '1.toml', directory / '0/checkpoint.ckpt', directory / '0/solution.sol'

    def invoke(mode, artifact, history, combo):
        return [helper, mode, member, artifact, history, combo]

    def checked(mode, artifact, history):
        actual = json.loads(subprocess.check_output(invoke(mode, artifact, history, 'QcQd')))
        replay = json.loads(subprocess.check_output(invoke(mode + '-audit', artifact, history, 'QcQd')))
        reference = replay['reference_literal_expanded_probabilities']
        assert actual['reference_literal_expanded_probabilities'] is None
        replay['reference_literal_expanded_probabilities'] = None
        assert actual == replay and actual['probabilities'] == reference
        assert actual['source_board'] == ['Jc', '6c', '3c'] and actual['member_board'] == ['Jh', '6h', '3h']
        assert actual['member_training_iterations'] == 0 and actual['source_iterations'] == 150
        assert (actual['source_to_member_root_cdhs'] != actual['source_to_member_at_node_cdhs']) == (history != 'root')
        return {**actual, 'reference_literal_expanded_probabilities': reference}

    cases = {}
    for history in ('root', 'xx[2s]xx[4d]'):
        native = checked('query', ckpt, history)
        packed = checked('query-sol', sol, history)
        assert native['source_representation'] == 'checkpoint-f32' and packed['source_representation'] == 'full-sol-u16'
        assert native['actions'] == packed['actions'] and native['source_history'] == packed['source_history']
        drift = max(abs(p-q) for p, q in zip(native['probabilities'], packed['probabilities'], strict=True))
        assert 0 < drift < 1e-4
        cases[history] = {'native': native, 'packed': packed, 'native_vs_packed_max_abs_delta': drift}

    # A genuine stock no-rivers artifact, not hand-damaged test bytes.
    partial = a.scratch / 'query-partial-config.toml'
    partial_run = a.scratch / 'query-partial-run'
    write(partial, (directory / '0.toml').read_text(encoding='utf-8') +
          '\n[output]\nsolution_streets = "no-rivers"\n')
    with (a.scratch / 'query-partial.log').open('wb') as log:
        subprocess.run([exe, 'solve', partial, '--out', partial_run], stdout=log, stderr=subprocess.STDOUT, check=True)

    rejects = {}
    for label, args, expected in (
        ('blocked_combo', invoke('query', ckpt, 'xx[2s]', '2sQc'), 'blocked by member board'),
        ('invalid_history', invoke('query', ckpt, 'xx[2s]xx[Jh]', 'QcQd'), 'invalid literal action history'),
        ('wrong_board_sol', invoke('query-sol', a.scratch / 'rainbow-150-f32/0/solution.sol', 'root', 'QcQd'),
         'no full weighted-range-preserving suit witness'),
        ('no_rivers_sol', invoke('query-sol', partial_run / 'solution.sol', 'root', 'QcQd'), 'full representative .sol required'),
    ):
        res = subprocess.run(args, capture_output=True, text=True)
        assert res.returncode and expected in res.stderr, res
        rejects[label] = res.stderr.strip()
    locked = a.scratch / 'negative-profile.toml'
    write(locked, member.read_text(encoding='utf-8') + '\n[profile.freeze_upstream]\nsolution = "not-present.sol"\n')
    res = subprocess.run([helper, 'query', locked, ckpt, 'root', 'QcQd'], capture_output=True, text=True)
    assert res.returncode and 'external tree or profile' in res.stderr, res
    rejects['freeze_profile'] = res.stderr.strip()

    # The member input may have a different requested budget; its policy is not used.
    low_budget_member = a.scratch / 'member-other-budget.toml'
    write(low_budget_member, member.read_text(encoding='utf-8').replace('150', '50').replace('final_checkpoint = true', 'final_checkpoint = false'))
    heavy = a.scratch / 'mono-300-f32/0/solution.sol'
    reused = json.loads(subprocess.check_output([helper, 'query-sol', low_budget_member, heavy, 'xx[2s]xx[4d]', 'QcQd']))
    assert reused['source_iterations'] == 300 and reused['member_training_iterations'] == 0

    with a.out.open('x', encoding='utf-8') as out:
        json.dump({'baseline': BASE, 'checkpoint_sha256': digest(ckpt), 'full_solution_sha256': digest(sol),
                   'partial_solution_sha256': digest(partial_run / 'solution.sol'), 'member_config_sha256': digest(member),
                   'helper_sha256': digest(helper), 'cases': cases, 'rejections': rejects,
                   'different_member_budget': reused}, out, indent=2)
        out.write('\n')
    print('Native and packed root/river queries verified without member training.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=('train', 'replay', 'query-check'))
    p.add_argument('--scratch', type=Path, required=True)
    p.add_argument('--cargo-log', type=Path, default=ROOT / 'runs/p1-round2-orbits/cargo-stock.jsonl')
    p.add_argument('--public-config', type=Path, default=ROOT / 'runs/p1-round2-orbits/source/examples/hu-postflop/flop_4bp.toml')
    p.add_argument('--kinds', nargs='+', choices=KINDS, default=KINDS)
    p.add_argument('--out', type=Path)
    a = p.parse_args()
    a.scratch = a.scratch.resolve()
    a.scratch.mkdir(parents=True, exist_ok=True)
    os.environ['RAYON_NUM_THREADS'] = '1'
    exe, deps = stock(a)
    if a.mode == 'train':
        train(a, exe)
    else:
        if a.out is None or a.out.exists():
            p.error('replay and query-check require a new --out file')
        helper = build(a, exe, deps)
        if a.mode == 'replay':
            evaluate(a, exe, helper)
        else:
            query_check(a, exe, helper)


if __name__ == '__main__':
    main()
