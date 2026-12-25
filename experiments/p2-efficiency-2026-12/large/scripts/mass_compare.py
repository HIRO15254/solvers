"""Pair pre/post mass-kernel builds with the same search.patch telemetry."""
import argparse
import json
import os
from pathlib import Path

from screen import checksum, input_text, run
from transfer import fixture


def results(folder):
    samples = []
    for line in (folder/'stderr.log').read_text(encoding='utf-8').splitlines():
        if not line.startswith('PROBE '):
            continue
        record = json.loads(line[6:])
        evaluation = record['evaluation']
        duration = evaluation.pop('evaluation_seconds')
        samples.append(dict(t=record['iteration'], evaluation=evaluation, eval_seconds=duration,
                            reaches=record['timings']['reaches'], train_seconds=record['seconds'],
                            profile=checksum(folder/f"{record['iteration']}.json")))
    if [p['t'] for p in samples] != [4,8]:
        raise ValueError('missing checks')
    return samples


def paired(args):
    args.dest.mkdir(parents=True, exist_ok=False)
    variants = {'before':args.before, 'after':args.after}
    for variant in variants:
        (args.dest/variant).mkdir()
    report = dict(binaries={k:checksum(v) for k,v in variants.items()}, threads=args.threads, games=[])
    os.environ['PROBE_EVAL_SEED'] = '8212'
    for game in ['g3','g4c','g4i']:
        text = input_text(game,8) if game=='g3' else fixture(game,8)
        text = text.replace('check_every = 32','check_every = 4').replace('eval_boards = 128','eval_boards = 64')
        pair = dict(game=game,seed=112,eval_seed=8212,observations=[])
        order = ['before','after'] if game!='g4c' else ['after','before']
        for arm in order:
            config, folder = run(variants[arm],args.dest/arm,game,112,'base',8,text=text,threads=args.threads)
            if pair.setdefault('input_hash',config['config']) != config['config']:
                raise ValueError('input mismatch')
            rows = results(folder)
            if not pair['observations']:
                pair['observations'] = [dict(t=r['t'],profile=r['profile'],evaluation=r['evaluation']) for r in rows]
            for sample, row in zip(pair['observations'],rows,strict=True):
                if any(sample[k]!=row[k] for k in ['t','profile','evaluation']):
                    raise ValueError(f"{game} t={sample['t']}: numerical mismatch")
                sample[arm] = {k:row[k] for k in ['reaches','eval_seconds','train_seconds']}
        report['games'].append(pair)
        end = pair['observations'][-1]
        print('EXACT',game,end['profile'],end['before'],end['after'],flush=True)
    (args.dest/'mass-pairs.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('before',type=Path)
    p.add_argument('after',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--threads',default=2,type=int)
    paired(p.parse_args())
