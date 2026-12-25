"""Screen early three-way solve budgets and cross-grade on one frozen table.

Run on an isolated speed1 copy with search.patch and then ramp3.patch.
The final refresh always uses the full deal counts, the same flops and the
same seed. Regrading at 96 changes only the three-way valuation table.
"""
import argparse
import json
import os
from pathlib import Path
import tomllib

from race import assess
from screen import checksum, input_text, run


def run_trial(args, seed, arm):
    limit = 160 if arm == 'base' else 96
    interval = 32 if arm == 'spaced' else 16
    source = input_text('g3',limit)
    text = source.replace('refresh_every = 2',f'refresh_every = {interval}').replace(
        'refresh_until = 2','refresh_until = 64')
    if arm != 'base':
        text = text.replace('check_every = 32','check_every = 96')
    doc = tomllib.loads(text)
    schedule=doc['solver']['values']['solve']
    if schedule != dict(training_deals=20000,value_deals=100,refresh_every=interval,refresh_until=64):
        raise ValueError('unexpected deal schedule')
    if doc['tree']!=tomllib.loads(source)['tree']:
        raise ValueError('tree changed')
    record,folder=run(args.binary,args.dest,'g3',seed,arm,limit,text=text,threads=args.threads)
    lines=(folder/'stderr.log').read_text(encoding='utf-8').splitlines()
    refreshes=[]
    for line in lines:
        if line.startswith('REFRESH '):
            _,t,solved,fallback,seconds=line.split()
            refreshes.append(dict(t=int(t),solved=int(solved),fallback=int(fallback),seconds=float(seconds)))
    if [r['t'] for r in refreshes]!=[1,*range(interval,65,interval)] or not all(r['solved'] for r in refreshes):
        raise ValueError('missing three-player deals')
    record['refreshes']=refreshes
    record['refresh_seconds']=sum(r['seconds']for r in refreshes)
    record['native_hash'],=[line.split()[1]for line in lines if line.startswith('NATIVE ')]
    if arm!='base':
        common,=[json.loads(line[7:])for line in lines if line.startswith('COMMON ')]
        record['common_hash']=common['table']
        e=common['evaluation']
        n=len(e['seats'])
        record['common']=dict(conv=e['nash_conv']/n,held=e['held_nash_conv']/n,
                              worst=max(p['gain'] for p in e['seats']),values=[p['value']for p in e['seats']])
    return record,folder


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--threads',type=int,default=2)
    args=p.parse_args()
    args.dest.mkdir(parents=True,exist_ok=False)
    report=dict(binary=checksum(args.binary),threads=args.threads,cases=[])
    for seed in [120,121]:
        case=dict(seed=seed,eval_seed=8300+seed,arms={})
        report['cases'].append(case)
        os.environ['PROBE_EVAL_SEED']=str(case['eval_seed'])
        os.environ['PROBE_FROZEN']=str(args.dest/f'{seed}-frozen.bin')
        arms=['values','both','spaced']
        for arm in ['base']+(arms if seed%2==0 else arms[::-1]):
            if (args.dest/'STOP').exists():
                raise SystemExit('stopped between trials')
            record,folder=run_trial(args,seed,arm)
            if arm=='base':
                base=case['base']=record
                source=folder
                target=next(p for p in record['points']if p['t']==96)
            else:
                if base['native_hash']!=record['common_hash']:
                    raise ValueError('not the same frozen table')
                case['arms'][arm]=record
                result=record['comparison']=assess(base,source,record,folder)
                result.update(common_ratio=record['common']['conv']/target['conv'],
                              common_held_delta=record['common']['held']-target['held'],
                              refresh_ratio=record['refresh_seconds']/base['refresh_seconds'])
            part=args.dest/'ramp3.part'
            part.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            part.replace(args.dest/'ramp3.json')
            print('DEALS',seed,arm,round(record['refresh_seconds'],2),record.get('comparison'),flush=True)


if __name__=='__main__':
    main()
