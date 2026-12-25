"""Seed the first three-way refresh, without reusing PF regrets or average weights."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import tomllib

from combined import fixture
from screen import checksum, movement


def trial(args,seed,arm,*,source=fixture,endpoint_only=False):
    dest=args.dest/f'{seed}-{arm}'
    dest.mkdir()
    first,limit,interval,until=(32,256,64,192) if args.confirm else (16,96,32,96)
    text=source(limit).replace('leaf_groups = "none"',f'leaf_groups = "own"\nfirst_pass_iterations = {first}')
    seats=tomllib.loads(text)['table']['players']
    text=text.replace('check_every = 32',f'check_every = {first}')
    if args.confirm:
        text=(text.replace('training_deals = 20000','training_deals = 200000')
              .replace('value_deals = 100','value_deals = 1000')
              .replace('refresh_every = 32',f'refresh_every = {interval}')
              .replace('refresh_until = 96',f'refresh_until = {until}')
              .replace('eval_boards = 128','eval_boards = 256'))
    cfg=dest/'input.toml'
    cfg.write_text(text,encoding='utf-8',newline='\n')
    common=args.dest/f'{seed}-base'
    log=dest/'stderr.log'
    eval_seed=9700+seed
    with tempfile.TemporaryDirectory(dir=dest) as temp, log.open('wb')as output:
        out=Path(temp)/'run'
        profile=out/'pass1.profile.json'
        env=dict(os.environ,PROBE_SEED=str(seed),PROBE_EVAL_SEED=str(eval_seed),PROBE_ARM=arm,
                 STANDARD_TABLES=str(common),FIRST_PROFILE=str(profile),PROBE_DIR=str(dest),RAYON_NUM_THREADS=str(args.threads))
        if endpoint_only:
            env['PROBE_ENDPOINT_ONLY']='1'
        else:
            env.pop('PROBE_ENDPOINT_ONLY',None)
        start=time.perf_counter()
        subprocess.run([args.binary,'solve',cfg,'--out',out,'--threads',str(args.threads)],
                       env=env,stdout=output,stderr=subprocess.STDOUT,check=True)
        elapsed=time.perf_counter()-start
        prefix=checksum(profile)
    if prefix!=checksum(dest/f'prefix-{first}.json'):
        raise ValueError('unexpected first pass')
    lines=log.read_text(encoding='utf-8').splitlines()
    probes=[json.loads(line[6:])for line in lines if line.startswith('PROBE ')]
    checks=[json.loads(line[7:])for line in lines if line.startswith('COMMON ')]
    sources=[line.split()[1]for line in lines if line.startswith('SOURCE ')]
    tables=[line.split()[1:]for line in lines if line.startswith('TABLE ')]
    omit,=[int(s[5:])for s in arm.split('+')if s.startswith('omit=')] or [0]
    expected=[1]+[t for i,t in enumerate(range(interval,until+1,interval)) if not omit & (1<<i)]
    if omit not in range(4) or expected[-1]!=until or [int(t[1])for t in tables if t[0]=='2']!=expected:
        raise ValueError('unexpected refresh schedule')
    snapshots=[json.loads(line[9:])for line in lines if line.startswith('SNAPSHOT ')]
    scheduled=list(range(first,limit+1,first))
    expected_probes=[limit] if endpoint_only else scheduled
    if ([r['iteration']for r in probes]!=[first,*expected_probes]
            or [r['iteration']for r in snapshots]!=(scheduled[:-1] if endpoint_only else [])
            or len(sources)!=len(expected_probes)
            or [r['iteration']for r in checks]!=(expected_probes if arm!='base' else [])):
        raise ValueError('unexpected evaluation or snapshot schedule')
    prefix_seconds=probes.pop(0)['seconds']
    points=[]
    def score(row):
        e=row['evaluation']
        if len(e['seats'])!=seats:
            raise ValueError('unexpected utility normalization')
        return dict(conv=e['nash_conv']/seats,held=e['held_nash_conv']/seats,
                    worst=max(s['gain']for s in e['seats']),aux=e['auxiliary_nash_conv']/seats)
    for snapshot in snapshots:
        t=snapshot['iteration']
        points.append(dict(t=t,table=snapshot['source'],profile=checksum(dest/f'{t}.json'),
                           seconds=snapshot['seconds']+prefix_seconds,native=None,
                           common_table=snapshot['reference']))
    for i,(probe,sha)in enumerate(zip(probes,sources,strict=True)):
        t=probe['iteration']
        r=dict(t=t,table=sha,profile=checksum(dest/f'{t}.json'),seconds=probe['seconds']+prefix_seconds,native=score(probe))
        if arm!='base':
            shared=checks[i]
            if shared['iteration']!=t:
                raise ValueError('wrong evaluation timestamp')
            r.update(common=score(shared),common_table=shared['hash'],
                     distance=movement(common/f'{t}.json',dest/f'{t}.json'),
                     to_standard=movement(common/f'{limit}.json',dest/f'{t}.json')['tv'])
        points.append(r)
    if omit:
        for p in points:
            if p['t']<until and p['t'] not in expected and p['t']%interval==0:
                before=next(q for q in points if q['t']==p['t']-first)
                if p['table']!=before['table']:
                    raise ValueError('a skipped refresh changed the table')
    return dict(seed=seed,eval_seed=eval_seed,arm=arm,prefix=prefix,config=checksum(cfg),wall=elapsed,
                tables=tables,points=points)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--threads',type=int,default=2)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--residual',action='store_true',help='use the residual build instead of first-table')
    mode.add_argument('--cross',action='store_true',help='combine prior, residual and final-pass-only PF discounts')
    p.add_argument('--confirm',action='store_true',help='new seeds, 32+256 iterations, 10x the three-player deals')
    args=p.parse_args()
    args.dest.mkdir(parents=True,exist_ok=False)
    doc=dict(binary=checksum(args.binary),threads=args.threads,cases=[])
    seeds=[138,139] if args.confirm else [136,137]
    for seed in ([140,141] if args.cross else seeds):
        pair={}
        variants=['excess','shallow','half'] if args.residual else ['seed3']
        if args.cross:
            variants=['seed3','seed3+excess','seed3+excess+gamma=3+beta=0.7+post=2']
        if seed%2:
            variants.reverse()
        for arm in ['base',*variants]:
            if (args.dest/'STOP').exists():
                raise SystemExit('stopped between games')
            record=trial(args,seed,arm)
            pair[arm]=record
            if arm!='base':
                if any(pair['base'][k]!=record[k]for k in ['config','prefix']):
                    raise ValueError('input or first pass changed')
                for r,s in zip(record['points'],pair['base']['points'],strict=True):
                    if s['table']!=r['common_table']:
                        raise ValueError('different tables for the control')
                if record['points'][0]['table']==pair['base']['points'][0]['table']:
                    raise ValueError('unused prior')
                if args.cross:
                    for name,other in pair.items():
                        if name in ('base',arm):
                            continue
                        same=('excess' in arm)==('excess' in name)
                        if (record['points'][0]['table']==other['points'][0]['table'])!=same:
                            raise ValueError('unexpected initial table for factorial comparison')
            doc['cases'].append(record)
            part=args.dest/'first-table.part'
            part.write_text(json.dumps(doc,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            part.replace(args.dest/'first-table.json')
            print('FIRST_TABLE',seed,arm,[round(r['native']['conv'],6)for r in record['points']],flush=True)


if __name__=='__main__':
    main()
