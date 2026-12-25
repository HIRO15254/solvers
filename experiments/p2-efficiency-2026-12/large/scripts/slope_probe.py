"""Stress-test rare extrapolation on a shared saved HU policy; never train on these samples."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess

from panel import gap
from screen import checksum


def score(binary, checkpoint, paths, seed, boards):
    env=dict(os.environ,PANEL_PF=os.pathsep.join(str(p.resolve())for p in paths),RAYON_NUM_THREADS='2')
    result=subprocess.run([binary,'evaluate',checkpoint,'--seed',str(seed),'--eval-boards',str(boards)],
                          env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True)
    rows=[];marks=[]
    for line in result.stderr.splitlines():
        if line.startswith(b'SLOPE '):
            _,p,z,c,h,mean,t2,second,var,slope=line.split()
            marks.append(dict(seat=int(p),node=int(z),cls=int(c),half=int(h),mean=float(mean),exact=float(t2),
                              second=float(second),variance=float(var),slope=float(slope)))
        elif line.startswith(b'PANEL '):
            row=json.loads(line[6:])
            if row['id']!=len(rows):
                raise ValueError('wrong profile order')
            rows.append((row['evaluation'],marks));marks=[]
    if len(rows)!=len(paths)+1 or marks:
        raise ValueError('incomplete replay')
    return rows


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('original',type=Path)
    p.add_argument('guarded',type=Path)
    p.add_argument('bank',type=Path)
    p.add_argument('folder',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--seeds',type=int,nargs='+',default=[11939,11940,11941])
    p.add_argument('--boards',type=int,nargs='+',default=[16,64])
    args=p.parse_args()
    checkpoint=args.bank/'run/checkpoint.mwckpt'
    ledger=json.loads((args.bank/'scores.json').read_bytes())
    paths=[args.folder/'139-base/256.json',args.bank/'scores-139-base-192.json',args.bank/'scores-139-seed3-192.json']
    hashes=[checksum(f)for f in paths]
    if checksum(checkpoint)!=ledger['checkpoint'] or hashes!=[r['profile']for r in ledger['rows']
            if r['seed']==139 and (r['start']==192 or (r['start']==0 and r['arm']=='base'))]:
        raise ValueError('changed source')
    def summary(e):
        return dict(conv=e['nash_conv']/3,held=e['held_nash_conv']/3,worst=max(s['gain']for s in e['seats']))
    data=dict(checkpoint=ledger['checkpoint'],profiles=hashes,original=checksum(args.original),guarded=checksum(args.guarded),rows=[])
    for n in args.boards:
        for seed in args.seeds:
            a,b=(score(exe,checkpoint,paths,seed,n) for exe in [args.original,args.guarded])
            for i,((old,unused),(new,marks))in enumerate(zip(a,b,strict=True)):
                err=gap(old,new)
                if unused or (not marks and err!=0):
                    raise ValueError('changed output outside affected estimates')
                data['rows'].append(dict(boards=n,seed=seed,id=i,old=summary(old),new=summary(new),max_delta=err,affected=marks))
            print('SCALE',n,seed,[(r['id'],len(r['affected']),r['old']['conv'],r['new']['conv']) for r in data['rows'][-4:]],flush=True)
    with args.out.open('x',encoding='utf8')as f:
        json.dump(data,f,indent=2,allow_nan=False);f.write('\n')


if __name__=='__main__':
    main()
