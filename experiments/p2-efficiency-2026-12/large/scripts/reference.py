"""Independent long controls for a small cash game. Never consumes a Large input."""
import argparse
import json
import os
from pathlib import Path
import statistics
import tomllib

from race import interpolate
from screen import checksum, input_text, movement, run


def control(limit, stride):
    fixture = input_text('h2', limit)
    text = (fixture.replace('stack = 12', 'stack = 150\nsb = 1\nbb_chips = 1\nchip_rounding = "nearest"')
            .replace('[tree]', '''[economics]
kind = "cash"

[economics.rake]
rate = 0.05
cap = 4
when = "flop_dealt"
rounding = "up"
rounding_unit = 1

[tree]''').replace('check_every = 32', f'check_every = {stride}').replace('eval_boards = 128','eval_boards = 512'))
    doc = tomllib.loads(text)
    if doc['tree'] != tomllib.loads(fixture)['tree'] or doc['table']['stack'] != 150:
        raise ValueError('unexpected fixture')
    return text


def save(folder, result):
    part = folder / 'reference.part'
    part.write_text(json.dumps(result, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    part.replace(folder / 'reference.json')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('folder', type=Path)
    p.add_argument('--threads', type=int, default=2)
    p.add_argument('--arms', nargs='+', default=['gamma=4', 'gamma=3+beta=0.7'])
    args = p.parse_args()
    args.folder.mkdir(parents=True, exist_ok=False)
    report = dict(binary=checksum(args.binary), threads=args.threads, controls=[], challenges=[])
    def solve(seed, arm, limit, stride):
        if (args.folder / 'STOP').exists():
            raise SystemExit('stopped before next control')
        os.environ['PROBE_EVAL_SEED'] = str(7100+seed)
        rec, folder = run(args.binary, args.folder, 'cash', seed, arm, limit,
                          text=control(limit, stride), threads=args.threads)
        rec['eval_seed'] = 7100+seed
        return rec,folder
    refs = []
    for seed in [100,101]:
        rec, folder = solve(seed,'base',1024,256)
        final = folder / '1024.json'
        refs.append(final)
        rec['last_move'] = movement(final,folder / '768.json')
        report['controls'].append(rec)
        save(args.folder,report)
        print('REFERENCE',seed,[(r['t'], r['conv'],r['held']) for r in rec['points']],rec['last_move'],flush=True)
    report['between_controls'] = [movement(a,b) for a,b in (refs,refs[::-1])]
    save(args.folder,report)
    print('BETWEEN',report['between_controls'],flush=True)
    # Disjoint training and evaluation streams from both references. The
    # challenger and its own standard baseline see the same boards.
    for seed in [102,103]:
        case = dict(seed=seed, arms={})
        report['challenges'].append(case)
        for arm in ['base']+(args.arms if seed%2==0 else args.arms[::-1]):
            rec,folder = solve(seed,arm,384 if arm=='base' else 256,64)
            if arm=='base':
                base = rec['points']
            for point in rec['points']:
                point['to_controls'] = [movement(p,folder / f"{point['t']}.json") for p in refs]
                point['mean_tv'] = statistics.mean(x['tv'] for x in point['to_controls'])
                if arm!='base':
                    for metric in ['conv','held','mean_tv']:
                        ref = interpolate(base,point['seconds'],metric)
                        point['matched_'+metric] = ref
            case['arms'][arm]=rec
            save(args.folder,report)
            print('CHALLENGE',seed,arm,[(v['t'],v['conv'],v['mean_tv']) for v in rec['points']],flush=True)


if __name__=='__main__':
    main()
