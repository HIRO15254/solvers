import argparse, csv, hashlib, io, json, pathlib, statistics, subprocess, time

ROOT = pathlib.Path(__file__).resolve().parents[3]
HERE = pathlib.Path(__file__).resolve().parent
CASES = {
    'flop': 'Ks7h2d,Kh8d3s,Kc7c2d',
    'turn': 'Ks7h2d3c,Kh8d3s4c,Kc7c2d9h',
    'river': 'Ks7h2d3c9s,Kh8d3s4cTs,Kc7c2d9hJd',
}

def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def normalized(text):
    rows = list(csv.DictReader(io.StringIO(text)))
    assert rows and 'wall_s' in rows[0], rows
    for row in rows: row.pop('wall_s')
    return rows

def main(base, candidate, out):
    if out.exists():
        raise FileExistsError(out)
    output = {'binary_sha256': {'base': sha(base), 'candidate': sha(candidate)}, 'cases': {}}
    for case, boards in CASES.items():
        records = []
        reference = None
        for rep in range(4):
            order = [('base', base), ('candidate', candidate)]
            for kind, binary in (order if rep % 2 == 0 else reversed(order)):
                command = [str(binary), 'report', str(HERE / (case + '.toml')), '--boards', boards]
                start = time.perf_counter()
                p = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
                elapsed = time.perf_counter() - start
                if p.returncode: raise RuntimeError((command, p.returncode, p.stdout, p.stderr))
                rows = normalized(p.stdout)
                if reference is None: reference = rows
                assert rows == reference, (case, kind, rows, reference)
                records.append({'rep': rep, 'binary': kind, 'seconds': elapsed, 'exit': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr})
                print(case, rep, kind, round(elapsed, 4), flush=True)
        med = {k: statistics.median(r['seconds'] for r in records if r['binary'] == k) for k in ('base', 'candidate')}
        output['cases'][case] = {'command': command[1:], 'config_sha256': sha(HERE / (case + '.toml')), 'records': records, 'median_seconds': med, 'ratio': med['candidate'] / med['base']}
    out.write_text(json.dumps(output, indent=2) + '\n', encoding='utf-8')
    print('ratios', {c: round(v['ratio'], 4) for c,v in output['cases'].items()})
if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Time interleaved three-board CLI reports, checking every non-time cell.')
    parser.add_argument('base', type=pathlib.Path)
    parser.add_argument('candidate', type=pathlib.Path)
    parser.add_argument('out', type=pathlib.Path, help='new JSON file in a scratch directory')
    args = parser.parse_args()
    main(args.base.resolve(strict=True), args.candidate.resolve(strict=True), args.out)
