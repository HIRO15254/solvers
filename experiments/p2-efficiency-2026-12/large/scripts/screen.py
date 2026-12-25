"""Small, single-pass paired experiments. Only use an isolated convergence.patch build."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from compare import compare

FIXTURES = Path(__file__).resolve().parents[3] / 'p2-verify-2026-11/node-values-20261217/scripts'


def checksum(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def input_text(game, limit):
    text = (FIXTURES / f'{game}.toml').read_text(encoding='utf-8')
    return (text.replace('first_pass_iterations = 3', 'leaf_groups = "none"')
            .replace('\nboards = 8', '\nboards = 32').replace('eval_boards = 64', 'eval_boards = 128')
            .replace('max_iterations = 4', f'max_iterations = {limit}').replace('check_every = 2', 'check_every = 32')
            .replace('kind = "trunk"', 'kind = "trunk"\nbunching = true'))


def run(binary, root, game, seed, arm, limit, *, text=None, threads=4):
    dest = root / f'{game}-{seed}-{arm}-{limit}'
    dest.mkdir(exist_ok=True)
    config = dest / 'input.toml'
    config.write_text(input_text(game, limit) if text is None else text, encoding='utf-8', newline='\n')
    env = dict(os.environ, PROBE_SEED=str(seed), PROBE_ARM=arm, PROBE_DIR=str(dest), RAYON_NUM_THREADS=str(threads))
    # Non-standard state must not be resumed in another arm or shipped as a solution.
    with tempfile.TemporaryDirectory(dir=dest) as temp, (dest / 'stderr.log').open('wb') as log:
        process = subprocess.run([binary, 'solve', config, '--out', Path(temp) / 'run', '--threads', str(threads)],
                                 env=env, stdout=log, stderr=subprocess.STDOUT)
        if process.returncode:
            raise RuntimeError((dest / 'stderr.log').read_text(encoding='utf-8', errors='replace')[-800:])
    samples = [json.loads(line[6:]) for line in (dest / 'stderr.log').read_text(encoding='utf-8').splitlines()
               if line.startswith('PROBE ')]
    if not samples or samples[-1]['iteration'] != limit:
        raise ValueError('expected convergence.patch telemetry')
    results = []
    for rec in samples:
        t, metrics = rec['iteration'], rec['evaluation']
        seats = metrics['seats']
        path = dest / f'{t}.json'
        results.append(dict(t=t, seconds=rec['seconds'], hu_seconds=rec['timings']['postflop'],
                            conv=metrics['nash_conv'] / len(seats), held=metrics['held_nash_conv'] / len(seats),
                            values=[s['value'] for s in seats], sha256=checksum(path)))
    return dict(game=game, seed=seed, arm=arm, config=checksum(config), points=results), dest


def movement(ref, profile):
    diff = compare(ref, profile)
    delta = max((abs(value) for item in diff['first_in'] for value in item['frequency_delta'].values()
                 if value is not None), default=0.0)
    return dict(tv=diff['overall']['baseline_weighted_tv'], first_max=delta)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('root', type=Path)
    p.add_argument('--games', nargs='+', choices=['h2', 'g3'], default=['h2', 'g3'])
    p.add_argument('--seeds', nargs='+', type=int, default=[0, 1])
    p.add_argument('--threads', type=int, default=4)
    p.add_argument('--arms', nargs='+', default=['split', 'tail', 'ramp'])
    args = p.parse_args()
    args.root.mkdir(exist_ok=True, parents=True)
    summary = {'binary': checksum(args.binary), 'threads': args.threads, 'cases': []}
    for seed in args.seeds:
        for game in args.games:
            # Compare to the *same* ordinary profile at 64 and to its longer continuation.
            base, base_dir = run(args.binary, args.root, game, seed, 'base', 160, threads=args.threads)
            reference = base['points'][-1]
            baseline = next(point for point in base['points'] if point['t'] == 64)
            for arm in ['base'] + (args.arms[::-1] if seed % 2 else args.arms):
                if arm == 'base':
                    row, path, point = base, base_dir, baseline
                else:
                    row, path = run(args.binary, args.root, game, seed, arm,
                                    96 if arm == 'ramp' else 64, threads=args.threads)
                    point = row['points'][-1]
                profile = path / f"{point['t']}.json"
                for label, other in [('vs64', baseline), ('vs160', reference)]:
                    row[label] = movement(base_dir / f"{other['t']}.json", profile)
                    row[label]['ev_max'] = max(abs(a-b) for a, b in zip(point['values'], other['values'], strict=True))
                row['measured_at'] = point['t']
                summary['cases'].append(row)
                temp = args.root / 'summary.part'
                temp.write_text(json.dumps(summary, indent=2, allow_nan=False) + '\n', encoding='utf-8')
                temp.replace(args.root / 'summary.json')
                print(f"DONE {game} {seed} {arm} t={point['t']} time={point['seconds']:.2f} "
                      f"conv={point['conv']:.6f} held={point['held']:.6f} TV160={row['vs160']['tv']:.5f}", flush=True)


if __name__ == '__main__':
    main()
