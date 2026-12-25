"""Continue the training comparison beyond the initial PF movement.

Re-run from the start (no implicit state import), reduce *only* intermediate
scoring, and prove the first two overlapping saves are byte-identical.
"""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import tomllib

from screen import checksum

WARM='seed3+shallow+launch=8'


def materialize(a,folder):
    src=a.study/f'{a.seed}-base'
    old=tomllib.loads((src/'input.toml').read_text(encoding='utf8'))
    text=(src/'input.toml').read_text(encoding='utf8').replace('max_iterations = 256','max_iterations = 512').replace('check_every = 32','check_every = 128')
    if old['solver']['values']['solve']['refresh_until']!=192 or old['solver']['stop']!={'max_iterations':256,'check_every':32}:
        raise ValueError('wrong schedule')
    old['solver']['stop'].update(max_iterations=512,check_every=128)
    if tomllib.loads(text)!=old:raise ValueError('other input changed')
    cfg=folder/'input.toml';cfg.write_text(text,encoding='utf8',newline='\n')
    tables=folder/'tables';tables.mkdir()
    if checksum(src/'refresh-192.bin')!=checksum(src/'refresh-256.bin'):
        raise ValueError('3-player table did not freeze')
    for t in (128,256,384,512):
        shutil.copyfile(src/f'refresh-{min(256,t)}.bin',tables/f'refresh-{t}.bin')
    return cfg


def measure(e):
    if len(e['seats'])!=3:raise ValueError('expected three seats')
    return dict(conv=e['nash_conv']/3,held=e['held_nash_conv']/3,worst=max(x['gain']for x in e['seats']),aux=e['auxiliary_nash_conv']/3)


def one(a,arm,original):
    root=a.dest/arm;root.mkdir();cfg=materialize(a,root);out=root/'run';log=root/'train.log'
    if checksum(a.study/f'{a.seed}-{arm}/input.toml')!=original['config']:
        raise ValueError('input hash changed')
    env=dict(os.environ,PROBE_ARM=arm,PROBE_SEED=str(a.seed),PROBE_EVAL_SEED=str(original['eval_seed']),
             PROBE_DIR=str(root),STANDARD_TABLES=str(root/'tables'),FIRST_PROFILE=str(out/'pass1.profile.json'),RAYON_NUM_THREADS='2')
    start=time.perf_counter()
    with log.open('xb')as f:
        subprocess.run([a.binary,'solve',cfg,'--out',out,'--threads','2'],env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
    wall=time.perf_counter()-start
    lines=log.read_bytes().splitlines();probes=[json.loads(x[6:])for x in lines if x.startswith(b'PROBE ')]
    tables=[x.split()[1].decode()for x in lines if x.startswith(b'SOURCE ')]
    common=[json.loads(x[7:])for x in lines if x.startswith(b'COMMON ')]
    if [p['iteration']for p in probes]!=[32,128,256,384,512] or len(common)!=(0 if arm=='base'else 4):
        raise ValueError('unexpected evaluation schedule')
    if checksum(out/'pass1.profile.json')!=original['prefix'] or len(set(tables[1:]))!=1:
        raise ValueError('pass 1 or frozen continuation changed')
    prefix=probes.pop(0)['seconds'];points=[]
    for i,(p,table)in enumerate(zip(probes,tables,strict=True)):
        t=p['iteration'];profile=checksum(root/f'{t}.json');prev=next(q for q in original['points']if q['t']==min(t,256))
        if t<=256 and profile!=prev['profile']:raise ValueError('different PF strategy before extension')
        if table!=prev['table']:raise ValueError('different native table')
        r=dict(t=t,profile=profile,table=table,native=measure(p['evaluation']),seconds=prefix+p['seconds'])
        if common:
            q=common[i]
            if q['iteration']!=t or q['hash']!=prev['common_table']:raise ValueError('different common table')
            r.update(common=measure(q['evaluation']),common_table=q['hash'])
        for name in ['native','common']:
            if t<=256 and name in r and max(abs(v-prev[name][k])for k,v in r[name].items())>1e-10:
                raise ValueError('different overlapping grade')
        points.append(r)
    return dict(seed=a.seed,arm=arm,wall=wall,prefix=original['prefix'],config=checksum(cfg),eval_seed=original['eval_seed'],points=points)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('study',type=Path);p.add_argument('dest',type=Path);p.add_argument('seed',type=int,choices=[140,141]);a=p.parse_args()
    control=json.loads((a.study/f'added-{WARM}.json').read_bytes());cases={r['arm']:r for r in control['cases']if r['seed']==a.seed}
    if checksum(a.binary)!=control['binary'] or any(cases['base'][k]!=cases[WARM][k]for k in ('prefix','config','eval_seed')):
        raise ValueError('expected matching archived trial')
    data=dict(binary=control['binary'],threads=2,cases=[]);a.dest.mkdir(parents=True,exist_ok=False)
    for arm in (['base',WARM]if a.seed==140 else [WARM,'base']):
        if (a.dest/'STOP').exists():raise SystemExit('stopped between solves')
        r=one(a,arm,cases[arm]);data['cases'].append(r)
        part=a.dest/'result.part';part.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n',encoding='utf8');part.replace(a.dest/'result.json')
        print('EXTENDED',a.seed,arm,[(q['t'],round(q['seconds'],1),round(q['native']['conv'],6),round(q.get('common',q['native'])['conv'],6))for q in r['points']],flush=True)


if __name__=='__main__':main()
