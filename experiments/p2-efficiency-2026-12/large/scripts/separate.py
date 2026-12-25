"""Isolate the HU contribution without changing any PF training setting.

Input controls come from race.py. Here the exact same t, training inputs and
PF class-profile bytes are required because only HU *output* weights change.
Do not use this pairing with later value refreshes or average-reach mapping.
"""
import argparse
import json
import os
from pathlib import Path

from screen import checksum, run


def metrics(folder, t):
    for line in (folder / 'stderr.log').read_text(encoding='utf-8').splitlines():
        if not line.startswith('PROBE '):
            continue
        r = json.loads(line[6:])
        if r['iteration'] != t:
            continue
        e = r['evaluation']
        n = len(e['seats'])
        return dict(conv=e['nash_conv']/n, held=e['held_nash_conv']/n,
                    aux=e['auxiliary_nash_conv']/n, aux_held=e['auxiliary_held_nash_conv']/n,
                    worst=max(s['gain'] for s in e['seats']), values=[s['value'] for s in e['seats']])
    raise ValueError(f'missing t={t} in {folder}')


def compare(binary, source, dest, stage, threads):
    control = json.loads((source / 'race.json').read_bytes())
    if control['binary'] != checksum(binary):
        raise ValueError('different executable')
    selected = control['selected']
    cases = [c for c in control['cases'] if c['stage']==stage]
    if not cases or not all(set(selected)<=set(c['arms']) for c in cases):
        raise ValueError('requested stage not complete')
    dest.mkdir(parents=True, exist_ok=False)
    result = {'binary':control['binary'], 'threads':threads, 'stage':stage, 'samples':[]}
    for c in cases:
        seed, game, t = c['seed'],c['game'],c['t']
        os.environ['PROBE_EVAL_SEED'] = str(c['eval_seed'])
        standard = source / f'{game}-{seed}-base-{t+96}'
        for name in selected:
            if (dest / 'STOP').exists():
                raise SystemExit('stopped between solves')
            joint = source / f'{game}-{seed}-{name}-{t}'
            rec, path = run(binary,dest,game,seed,name+'+post=2',t,threads=threads)
            if rec['config'] != c['arms'][name]['config']:
                raise ValueError('different input')
            for point in rec['points']:
                j = point['t']
                if point['sha256'] != checksum(joint/f'{j}.json'):
                    raise ValueError('non-identical PF strategy; cannot isolate HU')
                row = dict(seed=seed, eval_seed=c['eval_seed'], game=game, arm=name, t=j,
                           sha256=point['sha256'], base=metrics(standard,j), joint=metrics(joint,j),
                           separate=metrics(path,j))
                result['samples'].append(row)
            part=dest/'separate.part'
            part.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            part.replace(dest/'separate.json')
            print('ISOLATED',game,seed,name,[(k,round(row[k]['conv'],6),round(row[k]['aux'],6))
                                           for k in ('base','joint','separate')],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('source',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--stage',choices=['screen','holdout'],default='screen')
    p.add_argument('--threads',type=int,default=2)
    args=p.parse_args()
    compare(args.binary,args.source,args.dest,args.stage,args.threads)
