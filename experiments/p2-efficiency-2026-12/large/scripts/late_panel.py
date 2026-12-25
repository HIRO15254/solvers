"""Test on a single independent later HU + three-way bank, not a training target."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess

from panel import gap, grade
from screen import checksum, movement


def build(a):
    # Match the high-deal fixture exactly except for evaluation cadence and
    # horizon. Never shorten the underlying three-way refresh schedule.
    cfg=a.control/'138-base/input.toml'
    source=json.loads((a.control/'first-table.json').read_bytes())
    if any(r['config']!=checksum(cfg)for r in source['cases']):
        raise ValueError('changed input')
    text=cfg.read_text(encoding='utf-8')
    if not all(s in text for s in ['check_every = 32','max_iterations = 256','refresh_until = 192']):
        raise ValueError('unexpected horizon')
    a.root.mkdir(parents=True,exist_ok=False)
    bank=a.root/'input.toml'
    bank.write_text(text.replace('check_every = 32','check_every = 512').replace('max_iterations = 256','max_iterations = 512'),encoding='utf-8',newline='\n')
    with (a.root/'log.txt').open('wb')as log:
        subprocess.run([a.binary,'solve',bank,'--out',a.root/'run','--threads','2'],
                       env=dict(os.environ,LARGE_TELEMETRY=str(a.root)),stdout=log,stderr=subprocess.STDOUT,check=True)
    if not (a.root/'2-512.json').exists():
        raise ValueError('incomplete reference')
    print('LATE_BANK',checksum(a.root/'2-512.json'),flush=True)


def measure(a):
    ref=a.root/'2-512.json'
    model=a.root/'run/checkpoint.mwckpt'
    ledger=json.loads((a.control/'first-table.json').read_bytes())
    inputs=[(dict(arm='common',t=512,seed=0,start=0),ref)]
    for p in a.records:
        for entry in json.loads(p.read_bytes())['cases']:
            arm,seed=entry['arm'],entry['seed']
            if entry['config']!=ledger['cases'][0]['config'] or entry['points'][-1]['t']!=256:
                raise ValueError('unmatched game or horizon')
            folder=p.parent/f'{seed}-{arm}'
            if checksum(folder/'input.toml')!=entry['config']:
                raise ValueError('different source configuration')
            times={r['t']:r for r in entry['points']}
            for t in [128,192,256]:
                if checksum(folder/f'{t}.json')!=times[t]['profile']:
                    raise ValueError('profile hash mismatch')
            raw=folder/'256.json'
            gamma,=[float(term[6:]) for term in arm.split('+') if term.startswith('gamma=')] or [2.0]
            if gamma not in (2,3):
                raise ValueError('only fixed quadratic and cubic PF averaging are supported')
            export='--export-window-cubic' if gamma==3 else '--export-window'
            for start in (0,128,192):
                desc=dict(arm=arm,t=256,seed=seed,start=start)
                if any(d==desc for d,_ in inputs):
                    continue
                f=raw
                if start:
                    f=a.root/f'{a.name}-{seed}-{arm}-{start}.json'
                    subprocess.run([a.sampler,export,str(start),'256',folder/f'{start}.json',raw,f],check=True)
                inputs.append((desc,f))
    if len(inputs)<4:
        raise ValueError('no comparisons requested')
    results=grade(a.binary,model,[f for _,f in inputs],['--seed',str(a.eval_seed),'--eval-boards',str(a.eval_boards)])
    error=gap(results[0],results[1])
    if error>1e-10:
        raise ValueError('checkpoint mismatch')
    doc=dict(binary=checksum(a.binary),sampler=checksum(a.sampler),input=checksum(a.root/'input.toml'),
             control=ledger['cases'][0]['config'],checkpoint=checksum(model),error=error,eval_seed=a.eval_seed,boards=a.eval_boards,rows=[])
    for (desc,f),e in zip(inputs,results[1:],strict=True):
        r=dict(desc,profile=checksum(f),conv=e['nash_conv']/3,held=e['held_nash_conv']/3,
               worst=max(v['gain']for v in e['seats']),tv=movement(ref,f)['tv'])
        doc['rows'].append(r)
        print('LATE_SCORE',r['seed'],r['arm'],r['start'],r['conv'],r['held'],r['tv'],flush=True)
    with (a.root/f'{a.name}.json').open('x',encoding='utf-8')as out:
        json.dump(doc,out,indent=2,allow_nan=False)
        out.write('\n')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('sampler',type=Path)
    p.add_argument('control',type=Path)
    p.add_argument('root',type=Path)
    p.add_argument('records',nargs='+',type=Path)
    p.add_argument('--name',default='scores')
    p.add_argument('--reuse',action='store_true')
    p.add_argument('--eval-seed',type=int,default=11939)
    p.add_argument('--eval-boards',type=int,default=64)
    args=p.parse_args()
    if not args.reuse:
        build(args)
    measure(args)
