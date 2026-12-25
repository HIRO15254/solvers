"""Are suffix-only realization averages also better when everyone switches?

Compare to the same raw trajectory at fixed time; unlike unilateral replay,
all players use the candidate. Grade with a separate postflop checkpoint.
"""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time

from panel import grade,gap
from screen import checksum
from time_panel import select


def suffix(a,folder,case,dirname,first,last):
    inputs=[dirname/f"{p['t']}.json"for p in (first,last)]
    if any(checksum(path)!=p['profile']for path,p in zip(inputs,[first,last],strict=True)):
        raise ValueError('changed trajectory')
    out=folder/f"{case['seed']}-{case['arm']}-{first['t']}.json"
    cmd='--export-window-cubic'if 'gamma=3'in case['arm'].split('+')else '--export-window'
    start=time.perf_counter()
    proc=subprocess.run([a.sampler,cmd,str(first['t']),str(last['t']),*inputs,out],capture_output=True,check=True)
    elapsed=time.perf_counter()-start
    tag,x,y,empty=proc.stderr.split()
    if tag!=b'WINDOW' or (int(x),int(y))!=(first['t'],last['t']) or elapsed>1:
        raise ValueError('suffix processing outside time budget or wrong window')
    return out,elapsed,int(empty)


def study(a,folder):
    root=a.records[0].parent;ref=a.bank/'2-512.json';model=a.bank/'run/checkpoint.mwckpt'
    info=json.loads((a.bank/'scores.json').read_bytes())
    if (checksum(model)!=info['checkpoint'] or checksum(ref)!=info['rows'][0]['profile'] or any(p.parent!=root for p in a.records)):
        raise ValueError('invalid reference or study')
    records={(r['seed'],r['arm']):r for p in a.records for r in json.loads(p.read_bytes())['cases']}
    files=[ref];cases=[]
    arms=['base','seed3','seed3+shallow+launch=8','seed3+shallow+launch=8+gamma=3+beta=0.7+post=2']
    for path,r in select(root,a.records,[1.],256):
        if r['arm']not in arms:continue
        if r['config']!=info['control']:raise ValueError('mismatched game')
        case=records[r['seed'],r['arm']];points=[p for p in case['points']if p['seconds']+1<=r['limit']]
        last=points[-1]
        if len(points)<4 or any(x['t']!=32*i for i,x in enumerate(points,1)):raise ValueError('require four or more block boundaries')
        # Stable, predeclared choices; never select the cut from evaluation EVs.
        for n in (0,len(points)//2,len(points)-2,len(points)-1):
            if any(c['seed']==r['seed']and c['arm']==r['arm']and c['skip']==32*n for c in cases):
                continue
            if not n:
                file=path.parent/f"{last['t']}.json";extra=0.;empty=0
                if checksum(file)!=last['profile']:raise ValueError('wrong endpoint')
            else:
                file,extra,empty=suffix(a,folder,case,path.parent,points[n-1],last)
            files.append(file)
            cases.append(dict(arm=r['arm'],seed=r['seed'],endpoint=last['t'],skip=32*n,empty=empty,extra=extra,
                   limit=r['limit'],training=last['seconds'],profile=checksum(file),prefix=points[n-1]['profile']if n else None))
    if {(r['seed'],r['arm'])for r in cases}!={(s,k)for s in (140,141)for k in arms}:raise ValueError('missing candidate')
    report=dict(binary=checksum(a.binary),checkpoint=info['checkpoint'],sampler=checksum(a.sampler),cases=cases,boards=32,scores=[])
    for seed in [12311,12312]:
        grades=grade(a.binary,model,files,['--eval-boards','32','--seed',str(seed)])
        error=gap(*grades[:2]);rows=[]
        if error>1e-10:raise ValueError('replay error')
        for c,e in zip(cases,grades[2:],strict=True):
            row=dict(conv=e['nash_conv']/3,held=e['held_nash_conv']/3,worst=max(s['gain']for s in e['seats']),aux=e['auxiliary_nash_conv']/3)
            rows.append(row);print('TAIL_BANK',seed,c['seed'],c['arm'],c['skip'],c['endpoint'],round(row['conv'],6),round(row['held'],6),flush=True)
        report['scores'].append(dict(seed=seed,error=error,rows=rows))
    return report


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('sampler',type=Path);p.add_argument('bank',type=Path)
    p.add_argument('records',type=Path,nargs='+');p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    with TemporaryDirectory(dir=args.out.parent)as folder:
        report=study(args,Path(folder))
    with args.out.open('x',encoding='utf8')as f:
        json.dump(report,f,indent=2,allow_nan=False);f.write('\n')
