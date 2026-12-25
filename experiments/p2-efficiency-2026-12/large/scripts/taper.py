"""Compare adaptive weights to standard controls on the same deep HU fixture.

Do not tune on the independent control profiles. Evaluate all listed arms at all
four horizons in both directions. The second half of the run gets no early exit.
"""
import argparse
import json
import os
from pathlib import Path
import statistics

from reference import control
from race import interpolate
from screen import run, checksum, movement

ARMS = ('gamma=6', 'gamma=6+knee=32', 'gamma=3+beta=0.7',
        'gamma=6+knee=32+beta=0.7+recover=64')


def run_set(binary, controls, dest, threads, seeds, arms):
    originals = json.loads((controls / 'reference.json').read_bytes())
    if len(originals['controls']) != 2:
        raise ValueError('both independent controls are required')
    refs = []
    for case in originals['controls']:
        root = controls / f"cash-{case['seed']}-base-1024"
        if checksum(root / 'input.toml') != case['config']:
            raise ValueError('wrong reference input')
        end = root / '1024.json'
        if checksum(end) != case['points'][-1]['sha256']:
            raise ValueError('wrong reference profile')
        refs.append(end)
    dest.mkdir(parents=True, exist_ok=False)
    result = dict(binary=checksum(binary), threads=threads, controls=[checksum(p) for p in refs], trials=[])
    for seed in seeds:
        os.environ['PROBE_EVAL_SEED'] = str(7100+seed)
        case = dict(seed=seed, eval_seed=7100+seed, arms={})
        result['trials'].append(case)
        for arm in ['base', *(arms if seed%2==0 else arms[::-1])]:
            if (dest / 'STOP').exists():
                raise SystemExit('requested stop between arms')
            limit = 384 if arm=='base' else 256
            rec, folder = run(binary,dest,'cash',seed,arm,limit,text=control(limit,64),threads=threads)
            for point in rec['points']:
                point['toward'] = [movement(target,folder / f"{point['t']}.json")['tv'] for target in refs]
                point['mean_tv'] = statistics.mean(point['toward'])
                if arm != 'base':
                    base = case['arms']['base']['points']
                    point['by_time'] = {k:interpolate(base,point['seconds'],k) for k in ['conv','held','mean_tv']}
            case['arms'][arm] = rec
            part = dest / 'taper.part'
            part.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            part.replace(dest / 'taper.json')
            print('TAPER',seed,arm,[(p['t'],round(p['conv'],6),round(p['mean_tv'],5)) for p in rec['points']],flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary',type=Path)
    parser.add_argument('controls',type=Path)
    parser.add_argument('dest',type=Path)
    parser.add_argument('--threads',type=int,default=2)
    parser.add_argument('--arms', nargs='+', default=ARMS)
    parser.add_argument('--seeds', nargs='+', type=int, default=[104,105])
    args=parser.parse_args()
    run_set(args.binary,args.controls,args.dest,args.threads,args.seeds,args.arms)
