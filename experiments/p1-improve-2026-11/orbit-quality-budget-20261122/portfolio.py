"""Compare two short suit encodings with one deeper solve; select whole profiles by stock full-tree BR."""
import argparse
import json
import os
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from measure import ROOT, SOURCE, sha, trial

HERE = Path(__file__).resolve().parent


def select_profiles(rows, raw):
    choices = {}
    for first in range(0, 8, 2):
        labels = (first, first + 1) if raw else (first,)
        idx = min(labels, key=lambda i: rows[str(i)]['halfNashConvPctPot'])
        choices[str(first)] = {'inputIndex': idx, 'halfNashConvPctPot': rows[str(idx)]['halfNashConvPctPot']}
    return choices


def run(binary, planner, out, scratch):
    proto_bytes = (HERE/'portfolio-plan.json').read_bytes()
    proto = json.loads(proto_bytes)
    if proto['source'] != SOURCE or len(set(proto['boards'])) != 8 or out.exists():
        raise ValueError('unexpected plan or non-fresh output')
    binary, planner = binary.resolve(strict=True), planner.resolve(strict=True)
    scratch.mkdir(parents=True, exist_ok=True)
    os.environ['RAYON_NUM_THREADS'] = '32'
    base = (ROOT/proto['config']).read_text(encoding='utf-8')
    marker = '[solver.stop]\ntarget = "0.1%pot"'
    if base.count(marker) != 1 or '[solver]' in base or '[run]' in base:
        raise ValueError('source config changed')
    results = {'source': SOURCE, 'preregisteredAt': '82389d5a97c4b7eaa809fad486fb380c06941d68',
               'planSha256': sha(proto_bytes), 'driverSha256': sha(Path(__file__).read_bytes()),
               'trialSha256': sha((HERE/'measure.py').read_bytes()), 'solverSha256': sha(binary.read_bytes()),
               'plannerSha256': sha(planner.read_bytes()), 'threads': 32, 'rounds': []}
    with TemporaryDirectory(dir=scratch) as tmp:
        work = Path(tmp)
        panel = work/'boards.txt'
        panel.write_bytes(('\n'.join(proto['boards'])+'\n').encode())
        configs = {}
        for n in (150, 300):
            cfg = work/f'{n}.toml'
            cfg.write_bytes(base.replace(marker, f'[solver]\nstorage = "f32"\n[solver.stop]\nmax_iterations = {n}\ncheck_every = {n}\n[run]\nthreads = 32\nfinal_checkpoint = false').encode())
            configs[n] = cfg
        for k in range(3):
            runs = {}
            order = [('deep', 'plan', 300), ('diversified', 'raw', 150)]
            for tag, mode, n in order if k % 2 == 0 else reversed(order):
                with TemporaryDirectory(dir=work) as d:
                    trial_start = perf_counter()
                    arm = trial(binary, planner, configs[n], panel, Path(d), mode, n)
                    start = perf_counter()
                    picks = select_profiles(arm['measured'], mode == 'raw')
                    arm['selectionSeconds'] = perf_counter() - start
                    arm['selected'] = picks
                    arm['totalSeconds'] = perf_counter() - trial_start
                    if arm['totalCfrIterations'] != 1200:
                        raise ValueError(('unequal iteration budget', arm['totalCfrIterations']))
                    runs[tag] = arm
            results['rounds'].append(runs)
        with TemporaryDirectory(dir=work) as d:
            results['independentRaw300'] = trial(binary, planner, configs[300], panel, Path(d), 'raw', 300)
    ref = results['rounds'][0]
    for t in results['rounds']:
        for key in ('deep','diversified'):
            if t[key]['selected'] != ref[key]['selected']:
                raise ValueError(('inconsistent quality',key))
    audit = results['independentRaw300']['measured']
    deep = {i:p['halfNashConvPctPot'] for i,p in ref['deep']['selected'].items()}
    if any(audit[i]['halfNashConvPctPot'] != v for i,v in deep.items()):
        raise ValueError('held-out deep quality changed')
    div = {i:p['halfNashConvPctPot'] for i,p in ref['diversified']['selected'].items()}
    ratio = median(t['diversified']['totalSeconds']/t['deep']['totalSeconds'] for t in results['rounds'])
    wins = sum(div[i] < deep[i] for i in deep)
    results['decision'] = {'improvedOrbits': wins, 'worstDeepPctPot': max(deep.values()),
                           'worstDiversifiedPctPot': max(div.values()), 'pairedMedianSecondsRatio': ratio,
                           'passed': wins >= 3 and max(div.values()) <= max(deep.values()) and ratio <= 1.05}
    out.write_bytes((json.dumps(results,indent=2,allow_nan=False)+'\n').encode())
    print('SUIT_PORTFOLIO',results['decision'])


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path); p.add_argument('planner', type=Path); p.add_argument('out', type=Path)
    p.add_argument('--scratch', type=Path, required=True)
    args = p.parse_args(); run(args.binary, args.planner, args.out, args.scratch)
