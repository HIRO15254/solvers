"""Test whether a selected non-monotone PF estimate persists on new boards."""
import argparse
import json
import os
from pathlib import Path
from reference import control
from screen import checksum, run


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('reference', type=Path)
    p.add_argument('root', type=Path)
    args = p.parse_args()
    original = json.loads((args.reference / 'reference.json').read_bytes())
    previous = next(c for c in original['challenges'] if c['seed']==102)['arms']['base']
    args.root.mkdir(parents=True, exist_ok=False)
    os.environ['PROBE_EVAL_SEED'] = str(previous['eval_seed'])
    rec, dest = run(args.binary, args.root, 'cash', 102, 'base', 384, text=control(384,192), threads=2)
    result = {'training_seed':102, 'binary':checksum(args.binary), 'profiles':{}, 'seeds':{}}
    for point in rec['points']:
        ref = next(p for p in previous['points'] if p['t']==point['t'])
        if any(ref[k]!=point[k] for k in ('sha256','conv','held','values')):
            raise ValueError('changed strategy or original evaluation')
        result['profiles'][point['t']] = ref['sha256']
    observations = result['seeds']
    for line in (dest/'stderr.log').read_text(encoding='utf-8').splitlines():
        tag, _, payload = line.partition(' ')
        if tag not in ('PROBE','REPLICATE'):
            continue
        row = json.loads(payload)
        ev = row['evaluation']
        seed = row.get('seed',previous['eval_seed'])
        observations.setdefault(seed,{})[row['iteration']] = dict(
            conv=ev['nash_conv']/2, held=ev['held_nash_conv']/2,
            aux=ev['auxiliary_nash_conv']/2, worst=max(s['gain'] for s in ev['seats']))
    if set(observations)!={7202,8200,8201,8202,8203} or any(set(v)!={192,384} for v in observations.values()):
        raise ValueError('incomplete panel')
    for seed,r in observations.items():
        print('REPLAY',seed, {k:round(r[384][k]-r[192][k],6) for k in r[192]})
    (args.root/'replicate.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
