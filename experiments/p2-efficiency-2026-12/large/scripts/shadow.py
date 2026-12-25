"""Hold training and Postflop values fixed; vary only Preflop output averaging."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from screen import checksum, input_text, movement


def trial(binary, root, rates, game, seed, threads):
    dest = root / f'{game}-{seed}'
    dest.mkdir(parents=True, exist_ok=True)
    config = dest / 'input.toml'
    config.write_text(input_text(game, 128).replace('check_every = 32', 'check_every = 64'), encoding='utf-8', newline='\n')
    env = dict(os.environ, PROBE_SEED=str(seed), PROBE_DIR=str(dest), RAYON_NUM_THREADS=str(threads))
    with tempfile.TemporaryDirectory(dir=dest) as temp, (dest / 'stderr.log').open('wb') as log:
        status = subprocess.run([binary, 'solve', config, '--out', Path(temp) / 'run', '--threads', str(threads)],
                                env=env, stdout=log, stderr=subprocess.STDOUT)
    output = (dest / 'stderr.log').read_text(encoding='utf-8', errors='replace')
    if status.returncode:
        raise RuntimeError(output[-800:])
    rows = [json.loads(line[7:]) for line in output.splitlines() if line.startswith('SHADOW ')]
    if {(x['arm'], x['t']) for x in rows} != {(a, t) for a in ('base', 'pf3', 'pf4', 'delay16') for t in (64, 128)}:
        raise ValueError('expected both shadow checkpoints')
    references = rates / f'{game}-{seed}-base-160'
    results = []
    for row in rows:
        t, arm, e = (row[k] for k in ('t', 'arm', 'eval'))
        base = references / f'{t}.json'
        if checksum(dest / f'base-{t}.json') != checksum(base):
            raise ValueError('baseline does not reproduce at matched t')
        profile = dest / f'{arm}-{t}.json'
        if arm == 'pf3' and t == 64:
            # With no updates of the value table after iteration 2 the PF gamma=3
            # averages have to agree, even though the joint Postflop average differs.
            if checksum(profile) != checksum(rates / f'{game}-{seed}-tail-64' / '64.json'):
                raise ValueError('Preflop-only shadow differs from the paired power-3 average')
        matched = next(x['eval'] for x in rows if x['t'] == t and x['arm'] == 'base')
        diff = max(abs(s['value'] - ref['value']) for s, ref in zip(e['seats'], matched['seats'], strict=True))
        n = len(e['seats'])
        results.append(dict(t=t, arm=arm, training=row['training'], extra=row['extra'], sha256=checksum(profile),
                            conv=e['nash_conv']/n, held=e['held_nash_conv']/n, ev_delta=diff,
                            vs_base=movement(base, profile), vs160=movement(references/'160.json', profile)))
    return dict(game=game, seed=seed, config=checksum(config), rows=results)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('rates', type=Path)
    parser.add_argument('root', type=Path)
    parser.add_argument('--seeds', nargs='+', type=int, default=[0, 1])
    parser.add_argument('--threads', type=int, default=4)
    args = parser.parse_args()
    for seed in args.seeds:
        for game in ['h2', 'g3']:
            result = trial(args.binary, args.root, args.rates, game, seed, args.threads)
            result.update(binary=checksum(args.binary), threads=args.threads)
            (args.root / f'{game}-{seed}.json').write_text(json.dumps(result, indent=2, allow_nan=False) + '\n', encoding='utf-8')
            print('SHADOW', game, seed, [(x['t'], x['arm'], round(x['conv'], 6)) for x in result['rows']], flush=True)
