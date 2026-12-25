"""Grade last-block forecasts on the frozen tail_bank cohort. No new training."""
from argparse import ArgumentParser
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from extend_pair import measure
from panel import gap,grade
from repeat_window import project
from screen import checksum,movement
from tail_bank import suffix


def study(a,tmp):
    source=json.loads(a.selection.read_bytes());ref=a.bank/'2-512.json';model=a.bank/'run/checkpoint.mwckpt'
    if source['checkpoint']!=checksum(model) or source['binary']!=checksum(a.binary) or source['sampler']!=checksum(a.sampler):
        raise ValueError('changed grading tools or bank')
    paths=[ref];cases=[]
    for case in source['cases']:
        if case['skip']:continue
        seed=case['seed'];arm=case['arm'];t=case['endpoint'];cubic='gamma=3'in arm.split('+')
        folder=a.study/f'{seed}-{arm}';current=folder/f'{t}.json'
        if checksum(current)!=case['profile']:raise ValueError('updated PF history')
        for width in (0,32,64):
            path=current;extra=0.;error=None
            if width:
                prior,=[r for r in source['cases']if r['seed']==seed and r['arm']==arm and r['skip']==t-width]
                if prior['endpoint']!=t or prior['profile']==case['profile']:raise ValueError('wrong window')
                window,seconds,empty=suffix(a,tmp,case,folder,dict(t=t-width,profile=prior['prefix']),dict(t=t,profile=case['profile']))
                if checksum(window)!=prior['profile'] or empty!=prior['empty']:raise ValueError('changed tail calculation')
                path=tmp/f'forecast-{len(cases)}.json';start=time.perf_counter()
                project(current,window,path,t,width,cubic);extra=seconds+time.perf_counter()-start
                if case['training']+extra>case['limit']:raise ValueError('forecast outside original time budget')
                # Verify that adding the actual window to its prefix reconstructs
                # the observed solution in realization space. Not a model fit.
                replay=tmp/f'replay-{len(cases)}.json'
                project(folder/f'{t-width}.json',window,replay,t-width,width,cubic)
                error=movement(current,replay)['tv']
                if not 0<=error<1e-10:raise ValueError('failed historical replay')
            paths.append(path)
            cases.append(dict(seed=seed,arm=arm,t=t,width=width,training=case['training'],limit=case['limit'],
                              overhead=extra,replay=error,profile=checksum(path)))
    if len(cases)!=24:raise ValueError('incomplete cohort')
    report=dict(checkpoint=source['checkpoint'],binary=source['binary'],sampler=source['sampler'],selection=checksum(a.selection),
                cases=cases,boards=32,scores=[])
    for seed in (12351,12352):
        grades=grade(a.binary,model,paths,['--eval-boards','32','--seed',str(seed)])
        error=gap(*grades[:2]);rows=[measure(e)for e in grades[2:]]
        if error>1e-10 or len(rows)!=len(cases):raise ValueError('changed replay or incomplete panel')
        report['scores'].append(dict(seed=seed,error=error,rows=rows))
        for i in range(0,len(rows),3):
            print('REPEAT_PANEL',seed,cases[i]['seed'],cases[i]['arm'],[round(q['conv'],6)for q in rows[i:i+3]],flush=True)
    return report


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for field in ('binary','sampler','bank','selection','study','out'):p.add_argument(field,type=Path)
    a=p.parse_args()
    with TemporaryDirectory(dir=a.out.parent)as folder:
        report=study(a,Path(folder))
    with a.out.open('x',encoding='utf8')as f:json.dump(report,f,allow_nan=False);f.write('\n')
