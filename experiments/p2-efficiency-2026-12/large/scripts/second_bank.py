"""Hold the preflop game fixed and change only the seed of the three-way solver.

Use the existing budget selections; never pick profiles again after seeing
new continuation values. Compare both the original and a fresh board seed.
"""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess

from panel import grade,gap
from screen import checksum


def build(a):
    a.dest.mkdir(parents=True,exist_ok=False)
    text=(a.bank/'input.toml').read_text(encoding='utf8')
    if text.count('[solver.values.solve]')!=1 or 'seed =' in text:
        raise ValueError('expected original default-seed input')
    cfg=a.dest/'input.toml'
    cfg.write_text(text.replace('[solver.values.solve]',f'[solver.values.solve]\nseed = {a.variant}'),encoding='utf8',newline='\n')
    with (a.dest/'train.log').open('wb')as f:
        subprocess.run([a.binary,'solve',cfg,'--out',a.dest/'run','--threads','2'],check=True,
                       env=dict(os.environ,LARGE_TELEMETRY=str(a.dest)),stdout=f,stderr=subprocess.STDOUT)
    print('SECOND_BANK_TRAINED',flush=True)


def measure(a,proof,choices):
    model=a.dest/'run/checkpoint.mwckpt';ref=a.dest/'2-512.json'
    if ((a.bank/'input.toml').read_bytes().replace(b'[solver.values.solve]',f'[solver.values.solve]\nseed = {a.variant}'.encode())
            !=(a.dest/'input.toml').read_bytes()):
        raise ValueError('unmatched effective input')
    before=a.bank/'run/pass1.profile.json';after=a.dest/'run/pass1.profile.json'
    if checksum(before)!=checksum(after) or checksum(ref)==proof['rows'][0]['profile']:
        raise ValueError('expected identical first pass and changed final pass')
    doc=dict(binary=checksum(a.binary),original=proof['checkpoint'],checkpoint=checksum(model),first=checksum(after),
             variant=a.variant,input=checksum(a.dest/'input.toml'),reference=checksum(ref),boards=64,rows=[])
    paths=[ref]
    for r in choices:
        path=a.control/f"{r['seed']}-{r['arm']}"/f"{r['t']}.json"
        if r['config']!=proof['control'] or checksum(path)!=r['profile']:
            raise ValueError('changed profile')
        paths.append(path)
    for seed in [11971,12082]:
        rows=grade(a.binary,model,paths,['--seed',str(seed),'--eval-boards','64'])
        error=gap(*rows[:2])
        if error>1e-10:
            raise ValueError('checkpoint replay error')
        for r,e in zip([dict(arm='bank',seed=0,t=512),*choices],rows[1:],strict=True):
            row=dict(evaluation=seed,arm=r['arm'],seed=r['seed'],t=r['t'],profile=r.get('profile',doc['reference']),
                     conv=e['nash_conv']/3,held=e['held_nash_conv']/3,worst=max(s['gain']for s in e['seats']),
                     aux=e['auxiliary_nash_conv']/3,error=error)
            doc['rows'].append(row)
            print('OTHER_BANK',seed,r['seed'],r['arm'],round(row['conv'],6),round(row['held'],6),flush=True)
    with (a.dest/'second.json').open('x',encoding='utf8')as out:
        json.dump(doc,out,indent=2,allow_nan=False);out.write('\n')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('bank',type=Path);p.add_argument('control',type=Path)
    p.add_argument('dest',type=Path);p.add_argument('records',type=Path,nargs='+');p.add_argument('--reuse',action='store_true')
    p.add_argument('--variant',type=int,default=12081)
    args=p.parse_args();proof=json.loads((args.bank/'scores.json').read_bytes())
    if args.variant<=0 or checksum(args.bank/'input.toml')!=proof['input']:
        raise ValueError('need an independent seed and original game')
    selected={}
    labels=['base','seed3','seed3+excess+gamma=3+beta=0.7+post=2','seed3+shallow+launch=8']
    for f in args.records:
        d=json.loads(f.read_bytes())
        if d['bank']!=proof['checkpoint'] or d['seed']!=11971 or d['boards']!=64 or checksum(args.binary)!=d['binary']:
            raise ValueError('changed grader')
        for r in d['rows']:
            if r['arm'] in labels and r['fraction']==1:
                if selected.setdefault((r['seed'],r['arm']),r)['profile']!=r['profile']:
                    raise ValueError('ambiguous choice')
    inputs=[selected[s,k]for s in (140,141)for k in labels]
    if not args.reuse:
        build(args)
    measure(args,proof,inputs)
