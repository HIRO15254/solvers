"""Paired mid-to-late retest on previously measured 4-player cash controls."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path

from combined import FAST
from race import interpolate
from screen import checksum, movement, run
from separate import metrics
from transfer import fixture


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('reference',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--threads',type=int,default=2)
    args=p.parse_args()
    history=json.loads((args.reference/'tail.json').read_bytes())
    if history['threads']!=args.threads:
        raise ValueError('use the same thread count as the reference')
    args.dest.mkdir(parents=True,exist_ok=False)
    text=fixture('g4c',512).replace('check_every = 32','check_every = 128').replace('eval_boards = 128','eval_boards = 256')
    doc=dict(binary=checksum(args.binary),reference=checksum(args.reference/'tail.json'),threads=args.threads,cases=[])
    arms=['counter=0.90',FAST+'+counter=0.90']
    for case,other in zip(history['cases'],reversed(history['cases']),strict=True):
        seed=case['seed']
        os.environ['PROBE_EVAL_SEED']=str(case['eval_seed'])
        base=case['arms']['base']['points']
        ref=args.reference/f'g4c-{seed}-base-512'
        partner=args.reference/f"g4c-{other['seed']}-base-512"/'512.json'
        if checksum(partner)!=other['arms']['base']['points'][-1]['sha256'] or (ref/'input.toml').read_text(encoding='utf-8')!=text:
            raise ValueError('wrong reference profiles')
        control,_=run(args.binary,args.dest,'g4c',seed,'base',128,text=text.replace('max_iterations = 512','max_iterations = 128'),threads=args.threads)
        start=control['points'][0]
        if any(start[k]!=base[0][k] for k in ['conv','held','values','sha256']):
            raise ValueError('changed control trajectory')
        for arm in arms if seed%2==0 else arms[::-1]:
            if (args.dest/'STOP').exists():
                raise SystemExit('stopped between runs')
            candidate,folder=run(args.binary,args.dest,'g4c',seed,arm,384,text=text.replace('max_iterations = 512','max_iterations = 384'),threads=args.threads)
            for r in candidate['points']:
                r.update(metrics(folder,r['t']))
                r['peer_tv']=movement(partner,folder/f"{r['t']}.json")['tv']
            last=candidate['points'][-1]
            scales={}
            for label,time in [('seconds',last['seconds']),('normalized',last['seconds']*base[0]['seconds']/start['seconds'])]:
                scales[label]={k:interpolate(base,time,k) for k in ['conv','held','worst','aux_held','peer_tv']}
            doc['cases'].append(dict(seed=seed,eval_seed=case['eval_seed'],arm=arm,control=start,candidate=candidate,matched=scales))
            part=args.dest/'board-tail.part'
            part.write_text(json.dumps(doc,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            part.replace(args.dest/'board-tail.json')
            print('BOARD_TAIL',seed,arm,last['seconds'],last['conv'],last['held'],last['peer_tv'],flush=True)


if __name__=='__main__':
    main()
