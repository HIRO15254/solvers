"""Compare at 256,512,768,1024 to the two controls already solved by reference.py.

Same iteration, same boards. The desired endpoint is not a constraint on
same-iteration drift. Measure distance to the OTHER seed, never to self.
"""
import argparse
import json
import os
from pathlib import Path

from reference import control
from screen import checksum, movement, run
from separate import metrics


def pair(binary, source, dest, arms, prefix=None):
    controls = json.loads((source/'reference.json').read_bytes())
    build = checksum(binary)
    if prefix is None and build != controls['binary']:
        raise ValueError('use the same build as the long control')
    if prefix is not None:
        history = json.loads((prefix/'long_pair.json').read_bytes())
        if history['binary'] != controls['binary']:
            raise ValueError('inconsistent prefix build')
        prior = {r['seed']:r for r in history['cases'] if r['arm']=='gamma=3+beta=0.7+post=2'}
        if len(prior) != 2:
            raise ValueError('both seeds must have a PF-only control')
    if len(controls['controls'])!=2:
        raise ValueError('expected paired long controls')
    result=dict(binary=build,control_binary=controls['binary'],threads=controls['threads'],cases=[])
    dest.mkdir(parents=True,exist_ok=False)
    for i, standard in enumerate(controls['controls']):
        seed=standard['seed']
        other=controls['controls'][1-i]
        peer=source/f"cash-{other['seed']}-base-1024"/'1024.json'
        if checksum(peer)!=other['points'][-1]['sha256']:
            raise ValueError('inconsistent control hash')
        base=source/f'cash-{seed}-base-1024'
        os.environ['PROBE_EVAL_SEED']=str(standard['eval_seed'])
        for arm in (arms if i==0 else arms[::-1]):
            if (dest/'STOP').exists():
                raise SystemExit('stopped between arms')
            record,folder=run(binary,dest,'cash',seed,arm,1024,text=control(1024,256),threads=controls['threads'])
            if record['config']!=standard['config']:
                raise ValueError('control configuration differs')
            if prefix is not None:
                first = record['points'][0]
                old = prior[seed]['points'][0]
                if first['t']!=256 or any(first[k]!=old[k] for k in ['sha256','conv','held','values']):
                    raise ValueError('trajectory mismatch before switch')
            for p,b in zip(record['points'],standard['points'],strict=True):
                t=p['t']
                if b['t']!=t or checksum(base/f'{t}.json')!=b['sha256']:
                    raise ValueError('different baseline')
                p['vs_control']=movement(base/f'{t}.json',folder/f'{t}.json')
                p['to_peer']=movement(peer,folder/f'{t}.json')
                p['base_to_peer']=movement(peer,base/f'{t}.json')
                p['baseline']=metrics(base,t)
                p['score']=metrics(folder,t)
                p['time_ratio']=p['seconds']/b['seconds']
            record['eval_seed']=standard['eval_seed']
            result['cases'].append(record)
            temp=dest/'long_pair.part'
            temp.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            temp.replace(dest/'long_pair.json')
            print('LONG',seed,arm,[(x['t'],round(x['conv']/x['baseline']['conv'],3),round(x['held']-x['baseline']['held'],6),round(x['to_peer']['tv'],5))for x in record['points']],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('source',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--arms',nargs='+',default=['gamma=3+beta=0.7','gamma=3+beta=0.7+post=2'])
    p.add_argument('--prefix',type=Path,help='compare a switch build to a completed PF-only long_pair folder')
    args=p.parse_args()
    if args.prefix and not all('restore' in a or 'tail=' in a for a in args.arms):
        p.error('use --prefix only with restore or tail variants')
    pair(args.binary,args.source,args.dest,args.arms,args.prefix)
