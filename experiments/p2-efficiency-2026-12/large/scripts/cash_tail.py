"""Test whether the short four-seat PF gain persists beyond the screening horizon."""
import argparse
import json
import os
from pathlib import Path

from milestone import ARM
from race import interpolate
from screen import checksum, movement, run
from separate import metrics
from transfer import fixture


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--threads',type=int,default=2)
    args=p.parse_args()
    args.dest.mkdir(parents=True,exist_ok=False)
    text=fixture('g4c',512).replace('check_every = 32','check_every = 128').replace(
        'eval_boards = 128','eval_boards = 256')
    results=dict(binary=checksum(args.binary),threads=args.threads,cases=[])
    paths={}
    def save():
        tmp=args.dest/'tail.part'
        tmp.write_text(json.dumps(results,indent=2,allow_nan=False)+'\n',encoding='utf-8')
        tmp.replace(args.dest/'tail.json')
    for seed in [124,125]:
        os.environ['PROBE_EVAL_SEED']=str(seed+8300)
        case=dict(seed=seed,eval_seed=seed+8300,arms={})
        results['cases'].append(case)
        for arm in (['base',ARM] if seed==124 else [ARM,'base']):
            if (args.dest/'STOP').exists():
                raise SystemExit('stopped before next comparison')
            record,folder=run(args.binary,args.dest,'g4c',seed,arm,512,text=text,threads=args.threads)
            paths[seed,arm]=folder
            case['arms'][arm]=record
            if [p['t'] for p in record['points']]!=[128,256,384,512]:
                raise ValueError('unexpected measurement interval')
            for point in record['points']:
                point.update(metrics(folder,point['t']))
            save()
            print('CASH_TAIL',seed,arm,[(p['t'],p['conv'],p['held']) for p in record['points']],flush=True)
    for case, other in zip(results['cases'],reversed(results['cases']),strict=True):
        peer=paths[other['seed'],'base']/'512.json'
        for arm,record in case['arms'].items():
            for p in record['points']:
                path=paths[case['seed'],arm]/f"{p['t']}.json"
                if checksum(path)!=p['sha256']:
                    raise ValueError('wrong strategy')
                p['peer_tv']=movement(peer,path)['tv']
        # Cap both time axes at their common measured duration; no extrapolation.
        t=min(arm['points'][-1]['seconds'] for arm in case['arms'].values())
        case['equal_time']={arm:{k:interpolate(rec['points'],t,k) for k in ('conv','held','worst','aux_held','peer_tv')}
                            for arm,rec in case['arms'].items()}
        case['seconds']=t
        print('PAIRED_TAIL',case['seed'],case['equal_time'],flush=True)
    save()


if __name__=='__main__':
    main()
