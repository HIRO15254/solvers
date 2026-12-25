"""Repeat the training-board and discount experiment with refreshed three-way values."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import tomllib

from milestone import ARM
from race import assess
from reference import control
from screen import checksum, input_text, run
from separate import metrics


BUDGET='joint=0.90'
FAST=ARM+'+debt=4'
ARMS=['base',BUDGET,FAST,FAST+'+'+BUDGET]


def fixture(t):
    # Use the existing g3 tree unchanged. Keep its own ante, add the same
    # 150bb cash conditions as the four-seat holdout and solve 3-way leaves.
    game=input_text('g3',t)
    cash=control(t,32).split('[tree]')[0].replace('players = 2','players = 3')
    config=cash+'[tree]'+game.split('[tree]')[1]
    config=config.replace('refresh_every = 2','refresh_every = 32').replace('refresh_until = 2','refresh_until = 96')
    doc=tomllib.loads(config)
    if doc['tree']!=tomllib.loads(game)['tree'] or doc['table']['players']!=3 or doc['table']['stack']!=150:
        raise ValueError('unexpected game or menu')
    if doc['solver']['values']['solve']['refresh_until']!=96:
        raise ValueError('unexpected refresh schedule')
    return config


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--threads',type=int,default=2)
    args=p.parse_args()
    args.dest.mkdir(parents=True,exist_ok=False)
    doc=dict(binary=checksum(args.binary),threads=args.threads,cases=[])
    for seed in (134,135):
        case=dict(seed=seed,eval_seed=9600+seed,arms={})
        os.environ['PROBE_EVAL_SEED']=str(case['eval_seed'])
        doc['cases'].append(case)
        folders={}
        for arm in ARMS if seed==134 else ARMS[::-1]:
            if (args.dest/'STOP').exists():
                raise SystemExit('stopped between games')
            limit=160 if arm=='base'else 96
            record,folder=run(args.binary,args.dest,'g3',seed,arm,limit,text=fixture(limit),threads=args.threads)
            for r in record['points']:
                r.update(metrics(folder,r['t']))
            record['tier']=[list(map(int,line.split()[1:]))for line in (folder/'stderr.log').read_text(encoding='utf-8').splitlines()if line.startswith('TIER ')]
            if bool(record['tier'])!=(BUDGET in arm):
                raise ValueError('bad board budget switch')
            case['arms'][arm]=record
            folders[arm]=folder
            if len(folders)==len(ARMS):
                for name in ARMS[1:]:
                    item=case['arms'][name]
                    item['comparison']=assess(case['arms']['base'],folders['base'],item,folders[name])
            part=args.dest/'combined.part'
            part.write_text(json.dumps(doc,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            part.replace(args.dest/'combined.json')
            end=next(r for r in record['points']if r['t']==96)
            print('COMBINED',seed,arm,end['seconds'],end['hu_seconds'],end['conv'],end['held'],flush=True)


if __name__=='__main__':
    main()
