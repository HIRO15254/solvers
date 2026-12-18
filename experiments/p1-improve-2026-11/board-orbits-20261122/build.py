"""Build the stock release CLI and link the experiment helper to its Cargo artifacts."""
import argparse
import json
import os
import subprocess
from pathlib import Path

BASELINE = '4d15a79a628056db579bec0f926b005070a9b4da'
LIBS = ('anyhow', 'hu_postflop', 'nlh', 'serde', 'serde_json', 'spot', 'toml_edit')
RIVER_LIBS = ('anyhow', 'economics', 'hu_engine', 'hu_postflop', 'nlh', 'rayon', 'serde', 'serde_json')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True, help=f'clean stock source at {BASELINE}')
    p.add_argument('--scratch', type=Path, required=True)
    p.add_argument('--cargo-log', type=Path, help='reuse successful stock cargo JSON build output')
    p.add_argument('--river-replay', action='store_true', help='also build the prior experiment’s unchanged river bridge')
    args = p.parse_args()
    source = args.source.resolve(strict=True)
    scratch = args.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    for key in ('CARGO_TARGET_DIR', 'CARGO_ENCODED_RUSTFLAGS', 'RUSTFLAGS'):
        env.pop(key, None)
    log = args.cargo_log
    if log is None:
        build = ['cargo', 'build', '--locked', '--release', '-p', 'cli', '-j', '2',
                 '--message-format=json-render-diagnostics']
        log = scratch / 'cargo.jsonl'
        with log.open('w') as out:
            subprocess.run(build, cwd=source, env=env, stdout=out, check=True)
    libs = {}
    stock = None
    succeeded = False
    for line in log.read_text(encoding='utf-8').splitlines():
        row = json.loads(line)
        if row['reason'] == 'build-finished':
            succeeded = row['success']
        if row['reason'] != 'compiler-artifact':
            continue
        name = row['target']['name']
        if name == 'solvers' and row['executable']:
            stock = Path(row['executable'])
        if name in LIBS or args.river_replay and name in RIVER_LIBS:
            for lib in row['filenames']:
                if lib.endswith('.rlib'):
                    if name in libs:
                        raise ValueError(f'ambiguous stock Cargo library: {name}')
                    libs[name] = lib
    required = set(LIBS) | (set(RIVER_LIBS) if args.river_replay else set())
    if not succeeded or stock is None or set(libs) != required:
        raise ValueError('stock Cargo build did not produce all expected artifacts')

    def link(name, code, dependencies):
        executable = scratch / (name + ('.exe' if os.name == 'nt' else ''))
        cmd = ['rustc', '--edition=2024', '-C', 'opt-level=3', '-C', 'lto=thin',
               '-C', 'codegen-units=1', '--crate-name', name.replace('-', '_'),
               '-L', f'dependency={stock.parent / "deps"}']
        for dep in dependencies:
            cmd += ['--extern', f'{dep}={libs[dep]}']
        subprocess.run([*cmd, code, '-o', executable], cwd=source, env=env, check=True)
        return str(executable)

    here = Path(__file__).resolve().parent
    planner = link('orbit-plan', here / 'orbit_plan.rs', LIBS)
    result = {'stock_solver': str(stock), 'planner': planner, 'required_baseline': BASELINE}
    if args.river_replay:
        code = here.parent / 'river-sequence-lp-20261122' / 'river_lp_bridge.rs'
        result['river_bridge'] = link('river-bridge', code, RIVER_LIBS)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
