"""Test preselected schedules on four-seat games, with no further selection."""
import argparse
import json
import os
from pathlib import Path
import tomllib

from race import assess, interpolate
from reference import control
from screen import FIXTURES, checksum, run
from separate import metrics


def fixture(name, t):
    original = (FIXTURES / f'{name}.toml').read_text(encoding='utf-8')
    before, rest = original.split('[solver]')
    if name == 'g4c':
        cash = control(t,32)
        before = (cash.split('[tree]')[0].replace('players = 2','players = 4')
                  + '[tree]' + before.split('[tree]')[1])
    config = before + '[solver]' + (rest.replace('kind = "trunk"','kind = "trunk"\nbunching = true')
        .replace('first_pass_iterations = 2','leaf_groups = "none"')
        .replace('\nboards = 8','\nboards = 32').replace('eval_boards = 64','eval_boards = 128')
        .replace('max_iterations = 2',f'max_iterations = {t}')
        .replace('check_every = 1000','check_every = 32').replace('check_every = 2','check_every = 32'))
    doc = tomllib.loads(config)
    if doc['tree'] != tomllib.loads(original)['tree'] or doc['table']['players'] != 4:
        raise ValueError('unexpected fixture')
    if name == 'g4c' and (doc['table']['stack'] != 150 or doc['table']['bb_ante'] != 1):
        raise ValueError('expected 150bb with BBA')
    return config


def transfer(args):
    args.dest.mkdir(parents=True,exist_ok=False)
    arms = args.arms
    result = dict(binary=checksum(args.binary), threads=args.threads, cases=[])
    for seed in args.seeds:
        for game in args.games:
            case = dict(game=game,seed=seed,eval_seed=8000+seed,arms={})
            result['cases'].append(case)
            os.environ['PROBE_EVAL_SEED'] = str(case['eval_seed'])
            for arm in ['base']+(arms if seed%2 == 0 else arms[::-1]):
                if (args.dest/'STOP').exists():
                    raise SystemExit('stopped before next game')
                limit = 160 if arm=='base' else 96
                record, folder = run(args.binary,args.dest,game,seed,arm,limit,
                                     text=fixture(game,limit),threads=args.threads)
                for p in record['points']:
                    p.update(metrics(folder,p['t']))
                if arm == 'base':
                    base = case['base'] = record
                    source = folder
                else:
                    case['arms'][arm] = record
                    r = record['comparison'] = assess(base,source,record,folder)
                    end = record['points'][-1]
                    for key in ('aux','aux_held','worst'):
                        ref = interpolate(base['points'],end['seconds'],key)
                        r[key+'_delta'] = end[key]-ref if ref is not None else None
                tmp=args.dest/'transfer.part'
                tmp.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
                tmp.replace(args.dest/'transfer.json')
                print('TRANSFER',game,seed,arm,record['points'][-1]['seconds'],record.get('comparison'),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--threads',type=int,default=4)
    p.add_argument('--games',choices=['g4c','g4i'],nargs='+',default=['g4c','g4i'])
    p.add_argument('--seeds',type=int,nargs='+',default=[106,107])
    p.add_argument('--arms',nargs='+',default=['gamma=3+beta=0.7', 'gamma=3+beta=0.7+post=2'])
    transfer(p.parse_args())
