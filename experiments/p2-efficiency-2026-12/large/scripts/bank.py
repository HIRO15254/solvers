"""Grade PF policies against two independent common HU continuations on g4c."""
import argparse
import json
import math
import os
from pathlib import Path

from milestone import ARM
from screen import checksum, run
from transfer import fixture


def sources(root):
    log=json.loads((root/'transfer.json').read_bytes())
    for case in log['cases']:
        if case['game']!='g4c':
            raise ValueError('only the same four-player cash game can be graded here')
        for record in [case['base'],*case['arms'].values()]:
            arm=record['arm']
            last=record['points'][-1]['t']
            folder=root/f"g4c-{case['seed']}-{arm}-{last}"
            expected=fixture('g4c',last)
            if (folder/'input.toml').read_text(encoding='utf-8')!=expected:
                raise ValueError('different input')
            for point in record['points']:
                t=point['t']
                if t not in (96,128):
                    continue
                path=folder/f'{t}.json'
                if point['sha256']!=checksum(path):
                    raise ValueError(f'changed profile: {path}')
                yield path,dict(seed=case['seed'],t=t,arm=arm,sha256=point['sha256'])


def summarize(e):
    return dict(conv=e['nash_conv']/4,held=e['held_nash_conv']/4,
                worst=max(s['gain']for s in e['seats']),values=[s['value']for s in e['seats']],
                auxiliary=e['auxiliary_nash_conv']/4,aux_held=e['auxiliary_held_nash_conv']/4)


def grade(args,seed,arm):
    paths,profiles=zip(*sources(args.profiles),strict=True)
    if seed in {p['seed']for p in profiles}:
        raise ValueError('the continuation must use an independent training seed')
    os.environ['GRADE_PF']=os.pathsep.join(str(path.resolve())for path in paths)
    eval_seed=9500+seed
    os.environ['PROBE_EVAL_SEED']=str(eval_seed)
    text=fixture('g4c',args.limit).replace('check_every = 32',f'check_every = {args.limit}')
    record,folder=run(args.binary,args.dest,'g4c',seed,arm,args.limit,text=text,threads=args.threads)
    lines=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
    native,=[json.loads(line[6:])['evaluation']for line in lines if line.startswith('PROBE ')]
    grades=[json.loads(line[7:])for line in lines if line.startswith('GRADED ')]
    if [r['id'] for r in grades]!=list(range(len(paths)+1)):
        raise ValueError('incomplete or reordered grade output')
    check=summarize(grades[0]['evaluation'])
    other=summarize(native)
    differences=[abs(check[k]-other[k])for k in other if k!='values']
    differences.extend(abs(a-b)for a,b in zip(check['values'],other['values'],strict=True))
    error=max(differences)
    if not math.isfinite(error) or error>1e-11:
        raise ValueError(f'native evaluation changed by {error}')
    rows=[dict(profile,**summarize(item['evaluation']))for profile,item in zip(profiles,grades[1:],strict=True)]
    return dict(seed=seed,arm=arm,eval_seed=eval_seed,config=record['config'],
                reference=record['points'][-1]['sha256'],native=other,replay_error=error,rows=rows)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('profiles',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--threads',default=2,type=int)
    p.add_argument('--limit',default=192,type=int)
    args=p.parse_args()
    args.dest.mkdir(parents=True,exist_ok=False)
    result=dict(binary=checksum(args.binary),limit=args.limit,threads=args.threads,cases=[])
    for seed,arm in [(132,'base'),(133,ARM)]:
        if (args.dest/'STOP').exists():
            raise SystemExit('stopped before next continuation')
        case=grade(args,seed,arm)
        result['cases'].append(case)
        part=args.dest/'bank.part'
        part.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
        part.replace(args.dest/'bank.json')
        for row in case['rows']:
            print('BANK',seed,row['seed'],row['arm'],row['t'],row['conv'],row['held'],flush=True)


if __name__=='__main__':
    main()
