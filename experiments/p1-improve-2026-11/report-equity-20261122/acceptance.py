"""Time the user-visible CLI on one boot; require every non-time CSV cell to match."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from bench import CASES, normalized, sha


def run(base, candidate, out):
    here = Path(__file__).resolve().parent
    repo = here.parents[2]
    cases = {k: (here / (k + '.toml'), boards) for k, boards in CASES.items()}
    cases.update({
        'dense-turn': (here / 'turn.toml', CASES['turn']),
        'target-flop': (repo / 'examples/hu-postflop/flop_4bp.toml', CASES['flop']),
        'target-turn': (here.parent / 'configs/turn_srp.toml', CASES['turn']),
    })
    data = {'binarySha256': {'base': sha(base), 'candidate': sha(candidate)}, 'cases': {}}
    with tempfile.TemporaryDirectory() as d:
        for case, (source, boards) in cases.items():
            config = Path(d) / f'{case}.toml'
            reference = None
            for threads in (16, 32):
                text = source.read_text(encoding='utf-8')
                if case == 'dense-turn':
                    for narrow in ('AA,KK,QQ,AKs,AQs,KQs,76s', 'JJ,TT,99,AJs,KJs,QJs,T9s,98s'):
                        if text.count(narrow) != 1:
                            raise ValueError(source)
                        text = text.replace(narrow, 'random')
                if '[run]' in text:
                    if text.count('threads = 1\n') != 1:
                        raise ValueError(source)
                    text = text.replace('threads = 1\n', f'threads = {threads}\n')
                else:
                    text += f'\n[run]\nthreads = {threads}\n'
                config.write_bytes(text.encode())
                env = dict(os.environ, RAYON_NUM_THREADS=str(threads))
                rec = {'configSha256': sha(config), 'boards': boards, 'pairs': []}
                def once(binary):
                    start = time.perf_counter()
                    result = subprocess.check_output([binary, 'report', config, '--boards', boards],
                                                     encoding='utf-8', env=env)
                    return time.perf_counter() - start, normalized(result)
                for rep in range(-1, 5):
                    pair = {}
                    order = (('base', base), ('candidate', candidate))
                    for variant, binary in (order if rep % 2 == 0 else reversed(order)):
                        elapsed, rows = once(binary)
                        if reference is None:
                            reference = rows
                        if len(rows) != len(boards.split(',')) or rows != reference:
                            raise ValueError((case, threads, variant, reference, rows))
                        if case.startswith('target-'):
                            pot = {'target-flop': 48.5, 'target-turn': 5.5}[case]
                            if any(float(row['nash_conv']) > 0.002 * pot for row in rows):
                                raise ValueError((case, 'missed 0.1% pot target', rows))
                        pair[variant] = elapsed
                    if rep >= 0:
                        rec['pairs'].append(pair)
                # Worst-case observations and exact CSV rows are retained as well as medians.
                rec['rows'] = reference
                ratio = statistics.median(p['candidate']/p['base'] for p in rec['pairs'])
                data['cases'][f'{case}-{threads}'] = rec
                print(f'{case} {threads}: median paired ratio {ratio:.4f}', flush=True)
                out.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    if args.out.exists():
        parser.error('refusing to overwrite output')
    run(args.base.resolve(strict=True), args.candidate.resolve(strict=True), args.out)
