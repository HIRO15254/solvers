"""Compare the accelerated PF at 96 with standard 128, not an interpolation.

The first four cases suggested the milestone. The next four retest it.
This reports actual scores at the saved points, not first-crossing times.
"""
import argparse
import json
from pathlib import Path
from statistics import median

from screen import checksum, movement

ARM = 'gamma=3+beta=0.7+post=2'


def compare(root, seeds, peers):
    data = json.loads((root/'transfer.json').read_bytes())
    results = []
    if len(data['cases'])!=4 or {(c['game'], c['seed']) for c in data['cases']} != {(g,s) for g in ['g4c','g4i'] for s in seeds}:
        raise ValueError('need two independent seeds for both four-seat games')
    for case in data['cases']:
        game, seed = case['game'],case['seed']
        def pick(arm, t):
            record = case['base'] if arm == 'base' else case['arms'][arm]
            point, = [p for p in record['points'] if p['t']==t]
            path = root/f"{game}-{seed}-{arm}-{record['points'][-1]['t']}"/f'{t}.json'
            if record['arm']!=arm or record['seed']!=seed or record['game']!=game or checksum(path)!=point['sha256']:
                raise ValueError('mismatched strategy')
            return point, path
        a, candidate = pick(ARM,96)
        b, base = pick('base',128)
        _, later = pick('base',160)
        ratio = {k:a[k]/b[k] for k in ('seconds','conv','worst')}
        delta = {k:a[k]-b[k] for k in ('held','aux_held')}
        distances = [movement(later,path)['tv'] for path in (candidate,base)]
        # The same-seed standard at 128 is part of its 160 average.
        # Compare both against two separate games of chance instead.
        other = [r for r in peers if r['game']==game]
        if len(other)!=2 or any(r['seed']==seed for r in other):
            raise ValueError('expected independent training seeds')
        independent = [[movement(r['path'],path)['tv'] for path in (candidate,base)] for r in other]
        results.append(dict(game=game,seed=seed,ratio=ratio,delta=delta,tv_to_160=distances,
                            both=ratio['conv']<1 and delta['held']<0,
                            candidate=a['sha256'],standard=b['sha256'],peer_tv=independent,
                            peer_seeds=[r['seed'] for r in other]))
    return dict(binary=data['binary'],threads=data['threads'],results=results,
                both=sum(r['both'] for r in results),
                median_seconds_ratio=median(r['ratio']['seconds'] for r in results))


def controls(root):
    records = []
    for case in json.loads((root/'transfer.json').read_bytes())['cases']:
        game,seed=case['game'],case['seed']
        path=root/f'{game}-{seed}-base-160'/'160.json'
        if checksum(path)!=case['base']['points'][-1]['sha256']:
            raise ValueError('inconsistent peer profile')
        records.append(dict(game=game,seed=seed,path=path))
    return records


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('screen',type=Path)
    p.add_argument('holdout',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    report=dict(arm=ARM,screen=compare(args.screen,[106,107],controls(args.holdout)),
                holdout=compare(args.holdout,[118,119],controls(args.screen)))
    args.out.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    for stage in ('screen','holdout'):
        r=report[stage]
        print(stage,r['both'],r['median_seconds_ratio'])
        for v in r['results']:
            print(v['game'],v['seed'],v['ratio'],v['delta'],v['tv_to_160'])


if __name__=='__main__':
    main()
