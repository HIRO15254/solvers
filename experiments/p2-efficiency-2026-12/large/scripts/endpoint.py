"""Score endpoint tapering at two horizons without changing the training policy."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from reference import control
from screen import checksum, movement


def compare(binary, reference, dest):
    controls = json.loads((reference/'reference.json').read_bytes())
    dest.mkdir(parents=True, exist_ok=False)
    result = dict(binary=checksum(binary), threads=controls['threads'], cases=[])
    for i, case in enumerate(controls['controls']):
        if (dest/'STOP').exists():
            raise SystemExit('requested stop between trials')
        seed = case['seed']
        folder = dest / str(seed)
        folder.mkdir()
        peer = controls['controls'][1-i]
        target = reference / f"cash-{peer['seed']}-base-1024" / '1024.json'
        if checksum(target) != peer['points'][-1]['sha256']:
            raise ValueError('wrong independent control')
        config = folder/'input.toml'
        config.write_text(control(1024,512), encoding='utf-8', newline='\n')
        env = dict(os.environ, PROBE_DIR=str(folder), PROBE_SEED=str(seed),
                   PROBE_EVAL_SEED=str(case['eval_seed']), RAYON_NUM_THREADS=str(controls['threads']))
        with tempfile.TemporaryDirectory(dir=folder) as tmp, (folder/'stderr.log').open('wb') as log:
            subprocess.run([binary,'solve',config,'--out',Path(tmp)/'run','--threads',env['RAYON_NUM_THREADS']],
                           check=True,env=env,stdout=log,stderr=subprocess.STDOUT)
        records = [json.loads(line[7:])for line in (folder/'stderr.log').read_text(encoding='utf-8').splitlines()
                   if line.startswith('SHADOW ')]
        if {(x['arm'], x['t']) for x in records} != {(a,t) for a in ('base','w2','w4') for t in (512,1024)}:
            raise ValueError('incomplete trajectory')
        samples = []
        for record in records:
            t, arm, e = (record[k] for k in ('t','arm','eval'))
            profile = folder / f'{arm}-{t}.json'
            base = next(p for p in case['points'] if p['t']==t)
            n = len(e['seats'])
            conv, held = e['nash_conv']/n, e['held_nash_conv']/n
            if arm == 'base' and (checksum(profile),conv,held) != (base['sha256'],base['conv'],base['held']):
                raise ValueError('baseline not reproduced')
            samples.append(dict(t=t, arm=arm, conv=conv, held=held, worst=max(s['gain'] for s in e['seats']),
                                aux=e['auxiliary_nash_conv']/n, elapsed=record['training'], extra=record['extra'],
                                peer_tv=movement(target,profile)['tv'], sha256=checksum(profile)))
        result['cases'].append(dict(seed=seed, eval_seed=case['eval_seed'], config=checksum(config), points=samples))
        part = dest/'endpoint.part'
        part.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n', encoding='utf-8')
        part.replace(dest/'endpoint.json')
        print('ENDPOINT',seed,[(p['t'],p['arm'],round(p['conv'],6),round(p['peer_tv'],5))for p in samples],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('reference',type=Path)
    p.add_argument('dest',type=Path)
    args=p.parse_args()
    compare(args.binary,args.reference,args.dest)
