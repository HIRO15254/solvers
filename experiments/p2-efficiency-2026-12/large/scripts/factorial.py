"""A fresh 2x2 paired retest of two-pass budget and PF discount schedule."""
from argparse import ArgumentParser, Namespace
import json
from pathlib import Path

from budget_split import MATCHED, WARMUPS, trial
from milestone import ARM
from screen import checksum, movement


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--threads',type=int,default=4)
    args=p.parse_args()
    args.dest.mkdir(parents=True,exist_ok=False)
    full,short=WARMUPS['g4c']
    total=MATCHED+full
    report=dict(binary=checksum(args.binary),threads=args.threads,total=total,game='g4c',cases=[])
    order=[('base',full),(ARM,short),('base',short),(ARM,full)]
    for arm in ['base',ARM]:
        (args.dest/arm).mkdir()
    for seed in [128,129]:
        records=[]
        for arm,first in order if seed==128 else order[::-1]:
            if (args.dest/'STOP').exists():
                raise SystemExit('stopped between comparisons')
            context=Namespace(binary=args.binary,threads=args.threads,total=total,game='g4c',dest=args.dest/arm)
            r=trial(context,seed,first,arm=arm)
            records.append(dict(r,arm=arm))
            report['cases'].append(records[-1])
            if len(records)==4:
                ref=args.dest/'base'/f'{seed}-{full}'/f'{MATCHED}.json'
                for n in [full,short]:
                    configs=[a['config']for a in records if a['first']==n]
                    if len(configs)!=2 or configs[0]!=configs[1]:
                        raise ValueError('the two policies must see identical inputs')
                for v in records:
                    folder=args.dest/v['arm']/f"{seed}-{v['first']}"
                    for point in ['matched','end']:
                        row=v[point]
                        path=folder/f"{row['t']}.json"
                        if checksum(path)!=row['sha256']:
                            raise ValueError('wrong profile')
                        row['vs_control']=movement(ref,path)
            part=args.dest/'factorial.part'
            part.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            part.replace(args.dest/'factorial.json')
            print('FACTOR',seed,arm,first,r['end']['conv'],r['end']['held'],r['end']['train_seconds'],flush=True)


if __name__=='__main__':
    main()
