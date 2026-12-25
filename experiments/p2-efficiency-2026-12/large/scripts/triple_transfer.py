"""Keep the small PFs. Replace just their HU menu with the published 8-player one."""
from argparse import ArgumentParser
import json
from pathlib import Path
import shutil
import subprocess
import tomllib

import psutil

from release_triple import PLANS,checksum,inspect,load,make,phase_time,solve,write


KEYS=('3a','3b','4a','4b')
HU='flop, turn, river when flop_players == 2 '
MW='flop, turn, river when flop_players == 3 '


def fixture(a,key):
    src=a.study/'shelter/part1000-run/run.toml'
    if checksum(src)!=load(a.records/'size-sample.json')['source']['run.toml']:
        raise ValueError('different Large script')
    script=tomllib.loads(src.read_text(encoding='utf8'))['tree']['script']
    old=make(key)
    text=old[:old.index(HU)]+script[script.index(HU):script.index(MW)]+old[old.index(MW):]
    text=(text.replace('buckets = 16','buckets = 4').replace('boards = 32','boards = 4')
          .replace('eval_boards = 16','eval_boards = 8').replace('max_iterations = 8','max_iterations = 4')
          .replace('threads = 2','threads = 3'))
    cfg=tomllib.loads(text)
    s=cfg['solver']
    if (cfg['table']['players']!=PLANS[key][0] or cfg['table']['players']==8 or
            s['leaves']['boards']!=4 or s['leaves']['eval_boards']!=8 or
            s['stop']['max_iterations']!=4 or s['leaves']['first_pass_iterations']!=2 or
            cfg['tree']['script'].split(HU)[0]!=tomllib.loads(old)['tree']['script'].split(HU)[0]):
        raise ValueError('fixture drift')
    return text


def admission(binary,cfg):
    result=subprocess.run([binary,'validate',cfg,'--resources','--format','json'],capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors='replace')[-1200:])
    shapes=[json.loads(line.partition('ARITY ')[2]) for line in result.stderr.decode().splitlines() if line.startswith('ARITY ')]
    if len(shapes)!=1:
        raise ValueError(('unexpected geometry reports',shapes))
    report=json.loads(result.stdout)['resources']
    return dict(shape=shapes[0],bytes=report['memoryEstimateBytes'],slots=report['slots'],config=checksum(cfg))


def prepare(a,root,key):
    text=fixture(a,key)
    path=root/'input.toml'
    if a.action=='prepare':
        root.mkdir(exist_ok=True,parents=True)
        path.write_bytes(text.encode())
    if path.read_bytes()!=text.encode():
        raise ValueError('changed input')
    control=a.study/'study176'/key/'input.toml'
    if control.read_bytes()!=make(key).encode():
        raise ValueError('changed negative control')
    base=admission(a.probe,control)
    active=admission(a.probe,path)
    b,r=base['shape'],active['shape']
    if (b['with_three']!=0 or set(b['arity'])!={'2'} or b['pf']!=r['pf'] or b['sites']!=r['sites']
            or r['with_three']<=0 or r['arity']['3']!=sum(r['triples']) or min(r['triples'])<=0):
        raise ValueError(('unexpected arity',b,r))
    coverage=dict(negative=base,positive=active,probe=checksum(a.probe))
    print('COVERAGE',key,b,r,round(active['bytes']/2**30,3),flush=True)
    if a.action=='prepare':
        write(root/'admission.json',coverage)
    elif load(root/'admission.json')!=coverage:
        raise ValueError('changed admission')
    return coverage


def checked_run(a,dest,binary,cfg,estimate):
    if a.action=='run':
        reserve=4*2**30
        if estimate+reserve>min(psutil.virtual_memory().available,shutil.disk_usage(dest.parent).free):
            raise RuntimeError('insufficient local reserve')
        solve(binary,cfg,dest)
    proof,time=inspect(a.reader,dest,cfg,binary)
    time['interval']=phase_time(dest,4)
    if a.action=='run':
        # Newly generated probe runs are not resumable artifacts. Keep saved PF, EV and logs.
        (dest/'checkpoint.mwckpt').unlink()
    return proof,time


def compare(a,key):
    root=a.study/'study177'/key
    coverage=prepare(a,root,key)
    if a.action=='prepare':
        return
    cfg=root/'input.toml'
    estimate=coverage['positive']['bytes']
    binaries={'A':a.base,'B':a.triple}
    hashes={k:checksum(v) for k,v in binaries.items()}
    if hashes!=load(a.records/f'release-triple-{key}.json')['binaries'] or checksum(a.probe) in hashes.values():
        raise ValueError('different timed executables')
    seats,seed,order=PLANS[key]
    proof=None
    times={}
    for tag in order:
        observed,times[tag]=checked_run(a,root/tag,binaries[tag],cfg,estimate)
        if proof is not None and proof!=observed:
            raise ValueError(('output mismatch',key,[k for k in proof if proof[k]!=observed[k]]))
        proof=observed
        print('CLOCK',key,tag,times[tag],flush=True)
    if key.endswith('a'):
        traced,_=checked_run(a,root/'trace',a.probe,cfg,estimate)
        if traced!=proof:
            raise ValueError('instrumented output differs')
    trace=root.with_name(key[0]+'a')/'trace.log'
    if trace.read_bytes().splitlines().count(b'TRIPLE_UPDATE_ENTERED')!=1:
        raise ValueError('optimized branch not entered')
    if coverage['positive']['shape']!=load(trace.parent/'admission.json')['positive']['shape']:
        raise ValueError('trace from another topology')
    delta={field:100*(times['B'][field]/times['A'][field]-1) for field in ('wall','interval','reported')}
    result=dict(case=key,coverage=coverage,trace=checksum(trace),binaries=hashes,order=order,seed=seed,
                seats=seats,proof=proof,time=times,delta=delta)
    out=a.records/f'triple-transfer-{key}.json'
    if a.action=='check':
        if result!=load(out):
            raise ValueError('receipt mismatch')
    else:
        write(out,result)
    print('MATCH',key,proof['values'],delta,flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('base','triple','probe','reader','study','records'):
        p.add_argument(name,type=Path)
    p.add_argument('action',choices=['prepare','run','collect','check'])
    p.add_argument('cases',nargs='+',choices=KEYS)
    args=p.parse_args()
    for case in args.cases:
        compare(args,case)
