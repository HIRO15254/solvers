"""Compact, matched-horizon report from the actual published Large switch results."""
import csv
from pathlib import Path
from statistics import mean,median
import sys


def rows(path):
    with path.open(encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)


def save(path,values):
    tmp=path.with_suffix('.pending')
    with tmp.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(values[0]));w.writeheader();w.writerows(values)
    tmp.replace(path)


def comparison(root):
    physical={(r['arm'],r['t']):r for r in rows(root/'physical.csv')}
    by_date={}
    for r in rows(root/'switch-summary.csv'):
        if not r['formal']=='True' or r['boards']!='1024':continue
        key=('base' if r['arm']=='seed' else r['arm'],r['t'])
        by_date.setdefault(key,{})[r['ref'],r['cohort'],r['level'],r['spot'] or r['pair']]=r
    result=[]
    for (arm,t),table in by_date.items():
        if (arm,t) not in physical:continue
        e=table['seed','evaluation','overall',''];p=physical[arm,t]
        row=dict(t=t,arm=arm,nash_bb=e['nash_conv_bb'],held_bb=e['held_bb'])
        for key,cohort in [('fixed','fixed_7500'),('dynamic','dynamic_10_90')]:
            base=table['seed',cohort,'overall','']
            row[key+'_pairs']=base['ev_pairs'];row[key+'_mae_bb']=base['gap_mae_bb']
            for spot in ('RFI','3bet','4bet','Jam'):
                level='spot' if spot=='RFI' else 'focus'
                q=table['seed',cohort,level,spot]
                row[f'{key}_{spot}_mae_bb']=q['gap_mae_bb']
                if spot=='RFI':
                    row[f'{key}_RFI_signed_bb']=q['gap_signed_bb']
                    row[f'{key}_RFI_positive_weight']=q['positive_weight_fraction']
                if key=='fixed':
                    vs=table.get(('A',cohort,level,spot))
                    row[spot+'_tv_vs_A']=vs['range_tv'] if vs else (0 if arm=='A' else None)
        for key in ('fixed_reach_self_mae_bb','fixed_reach_self_gap_bb_per_1k','gain_vs_A_frozen_bb_per_1k','vs_A_mc_se'):row[key]=p[key]
        result.append(row)
    save(root/'comparison.csv',result)
    print('POINTS',len(result))


def clock(root,log,rate):
    # Exclude pilots and startup. Use the same every-25th training steps in each
    # branch. The observer's elapsed clock includes evaluations between progress
    # records, not the final save or transfer. Do not call it end-to-end cost.
    sample={a:{} for a in 'ABC'};progress={a:{} for a in 'ABC'}
    for line in log.read_text().splitlines():
        fields=line.split()
        if len(fields)==4 and fields[1]=='SWITCH_TIME':sample[fields[0]][int(fields[2])]=float(fields[3])
        if len(fields)==5 and fields[1:3]==['SIX_PROGRESS','2']:progress[fields[0]][int(fields[3])]=float(fields[4])
    results=[]
    for a in 'ABC':
        training=[sample[a][t] for t in range(7525,8001,25)]
        elapsed=(progress[a][8000]-progress[a][7501])/499
        results.append(dict(arm=a,n=len(training),training_mean=mean(training),training_median=median(training),
            training_usd_iter=mean(training)*rate/3600,with_evals_sec_iter=elapsed,with_evals_usd_iter=elapsed*rate/3600,spot_usd_hour=rate))
    save(root/'cost.csv',results);print('COST',results)


if __name__=='__main__':
    root=Path(sys.argv[1]);comparison(root)
    if len(sys.argv)==4:clock(root,Path(sys.argv[2]),float(sys.argv[3]))
