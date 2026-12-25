"""Equal-board test of per-leaf flop groups and the first-pass budget.

Use a search.patch build in base mode. No game-tree changes, no injected
profiles and no resumed state. The first pass and final pass have separate
iteration clocks. Select the last measurements after checking both clocks.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import tomllib

from reference import control
from screen import checksum, movement
from transfer import fixture


MATCHED = 192
# Standard warmup, shortened warmup. Both games use three-way checkdown
# or no three-way terminals, so a global first pass is a valid control.
WARMUPS = {'h2': (192,64), 'g4c': (32,8)}


def trial(args,seed,first,*,arm='base'):
    folder = args.dest / f'{seed}-{first}'
    folder.mkdir()
    final = args.total-first
    if args.game=='g4c':
        original = fixture('g4c',final).replace('check_every = 32',f'check_every = {MATCHED}')
    else:
        original = control(final,MATCHED).replace('eval_boards = 512','eval_boards = 256')
    text = original
    if first:
        text=text.replace('leaf_groups = "none"',f'leaf_groups = "own"\nfirst_pass_iterations = {first}')
    cfg=tomllib.loads(text)
    assert cfg['tree']==tomllib.loads(original)['tree']
    assert cfg['solver']['stop']['max_iterations']+cfg['solver']['leaves'].get('first_pass_iterations',0)==args.total
    path=folder/'input.toml'
    path.write_text(text,encoding='utf-8',newline='\n')
    eval_seed=8200+seed
    env=dict(os.environ,PROBE_DIR=str(folder),PROBE_SEED=str(seed),PROBE_EVAL_SEED=str(eval_seed),
             RAYON_NUM_THREADS=str(args.threads),PROBE_ARM=arm)
    log=folder/'stderr.log'
    with tempfile.TemporaryDirectory(dir=folder) as tmp, log.open('wb') as stream:
        out=Path(tmp)/'run'
        start=time.perf_counter()
        subprocess.run([args.binary,'solve',path,'--out',out,'--threads',str(args.threads)],
                       stdout=stream,stderr=subprocess.STDOUT,check=True,env=env)
        wall=time.perf_counter()-start
        if first:
            (out/'pass1.profile.json').replace(folder/'first.json')
    rows=[json.loads(line[6:])for line in log.read_text(encoding='utf-8').splitlines()if line.startswith('PROBE ')]
    wanted=([first] if first else [])+sorted({MATCHED,final})
    if [r['iteration']for r in rows]!=wanted:
        raise ValueError(f'expected {wanted}, got {[r["iteration"] for r in rows]}')
    record=dict(seed=seed,eval_seed=eval_seed,config=checksum(path),first=first,final=final,wall=wall)
    prefix=0.0
    if first:
        prefix=rows.pop(0)['seconds']
        record.update(prefix_seconds=prefix,prefix_sha256=checksum(folder/'first.json'))
    for key,r in [('matched',rows[0]),('end',rows[-1])]:
        e=r['evaluation']
        n=len(e['seats'])
        t=r['iteration']
        record[key]=dict(t=t,train_seconds=prefix+r['seconds'],conv=e['nash_conv']/n,
                         held=e['held_nash_conv']/n,aux=e['auxiliary_nash_conv']/n,
                         worst=max(s['gain']for s in e['seats']),values=[s['value']for s in e['seats']],
                         sha256=checksum(folder/f'{t}.json'))
    return record


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--threads',default=2,type=int)
    p.add_argument('--game',choices=WARMUPS,default='h2')
    args=p.parse_args()
    full,short=WARMUPS[args.game]
    args.total=MATCHED+full
    args.dest.mkdir(parents=True,exist_ok=False)
    report=dict(binary=checksum(args.binary),threads=args.threads,total=args.total,game=args.game,cases=[])
    for seed in (116,117):
        one=[]
        for first in ([full,short,0] if seed==116 else [0,short,full]):
            if (args.dest/'STOP').exists():
                raise SystemExit('stopped between runs')
            row=trial(args,seed,first)
            one.append(row)
            report['cases'].append(row)
            if len(one)==3:
                ref=args.dest/f'{seed}-{full}'/f'{MATCHED}.json'
                if full==MATCHED:
                    # The global 192 profile is also the first pass of the full split.
                    if checksum(args.dest/f'{seed}-0'/f'{full}.json')!=checksum(args.dest/f'{seed}-{full}'/'first.json'):
                        raise ValueError('different first-pass trajectory')
                for r in one:
                    folder=args.dest/f"{seed}-{r['first']}"
                    for key in ('matched','end'):
                        r[key]['vs_full']=movement(ref,folder/f"{r[key]['t']}.json")
            part=args.dest/'budget.part'
            part.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            part.replace(args.dest/'budget.json')
            print('SPLIT',seed,first,row['matched']['conv'],row['end']['conv'],row['end']['held'],row['wall'],flush=True)


if __name__=='__main__':
    main()
