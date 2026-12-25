"""Hold PF fixed. Swap HU (with its own flop grouping) and the three-player table independently."""
from argparse import ArgumentParser
from math import isclose
import json
import os
from pathlib import Path
import shutil
import subprocess
from statistics import mean

from audit_prices import FRESH, load, write, checksum, inputs, price, root


def evaluate(a,hu,three,profiles):
    folder=a.study/'study201'
    dst=folder/'swaps'/f'{hu.name}--{three.name}'
    t=load(hu/'trial.json')
    if (t['eval_boards']!=16 or t['first']!=8 or t['prefix']!=checksum(hu/'prefix-8.json')
            or t['config']!=checksum(hu/'input.toml') or inputs(hu)!=inputs(three)):
        raise ValueError('incompatible continuation')
    sources=[hu/'input.toml',hu/'hu-all.bin.zst',hu/'prefix-8.json',three/'frozen-tables.bin']
    if a.action=='grade' and not (dst/'inputs.json').is_file():
        if dst.exists():
            dst.rename(dst.with_name(dst.name+'.interrupted'))
        dst.mkdir(parents=True)
        for src in sources:
            shutil.copyfile(src,dst/src.name)
        env=dict(os.environ,BANK=str(dst),CACHE_ROOT=str(a.cache),PROBE_DIR=str(dst),PROBE_ARM=t['arm'],
                 PROBE_SEED=str(t['seed']),PROBE_EVAL_SEED=str(FRESH),SYNC_VARIANT='native',SYNC_MODE='single',
                 SYNC_WINDOW=str(t['window']),RAYON_NUM_THREADS='2',SYNC_COMPARE=os.pathsep.join(map(str,profiles)))
        for k in ('SYNC_SECONDS','SYNC_COMPLETE','SYNC_PLANES'):
            env.pop(k,None)
        with (dst/'stderr.log').open('xb') as log:
            subprocess.run([a.reader,'replay_saved_continuation','--ignored','--nocapture'],env=env,stdout=log,
                           stderr=subprocess.STDOUT,check=True)
        write(dst/'inputs.json',dict(binary=checksum(a.reader),profiles=[checksum(x) for x in profiles]))
    if any(checksum(src)!=checksum(dst/src.name) for src in sources):
        raise ValueError('changed continuation')
    meta=load(dst/'inputs.json')
    if meta!=dict(binary=checksum(a.reader),profiles=[checksum(x) for x in profiles]):
        raise ValueError('different scorer or PF')
    log=(dst/'stderr.log').read_text(encoding='utf8')
    scores=[json.loads(x.split('SYNC_SCORE ',1)[1]) for x in log.splitlines() if 'SYNC_SCORE ' in x]
    if ('test result: ok. 1 passed;' not in log or [(s['name'],s['seed']) for s in scores]!=
            [(f'control{i}-all',FRESH+j) for i in range(len(profiles)) for j in range(2)]):
        raise ValueError('incomplete replay')
    return [[price(dst/f"{s['name']}-{s['seed']}.jsonl.zst",root(p),s,a.groups) for s in scores[2*i:2*i+2]]
            for i,p in enumerate(profiles)]


def decomposition(native,cells,group):
    # Shapley attribution of *signed* price changes, not of the absolute-value target.
    # Repeat for the absolute error to avoid cancellation masking a shift in an individual hand.
    result={}
    for key in ('signed','absolute','loss','conv','held','allLoss','worst'):
        def value(xs):
            return mean(x[key] if key in x else x['cohorts'][group][key] for x in xs)
        prior=value(native)
        own,hu,three,both=map(value,cells)
        h=((hu-own)+(both-three))/2
        m=((three-own)+(both-hu))/2
        if not isclose(prior+(own-prior)+h+m,both,abs_tol=1e-11):
            raise ValueError('attribution residual')
        result[key]=dict(native=prior,draw=own-prior,own=own,onlyHU=hu,onlyThree=three,both=both,
                         HU=h,three=m,interaction=both-hu-three+own)
    return result


def main(a):
    folder=a.study/'study201'
    base=folder/'bank'
    rec=load(a.records/'audit-prices-arms.json')
    a.groups=rec['cohorts']
    if checksum(a.reader)!=rec['bank']['binary']:
        raise ValueError('wrong scorer')
    result=[]
    for r in rec['records']:
        if not r['native']:
            continue
        case=folder/r['name']
        pf=case/'pf-all.json'
        if checksum(case/'trial.json')!=r['source'] or root(pf)!=r['p'] or inputs(case)!=inputs(base):
            raise ValueError('changed PF')
        cells=[evaluate(a,u,t,[pf])[0] for u,t in [(case,case),(base,case),(case,base)]]+[r['independent']]
        for block in range(2):
            for y in cells:
                if y[block]['draw']!=FRESH+block:
                    raise ValueError('board mismatch')
            for v,w,x,z in zip(*(c[block]['ev'] for c in cells),strict=True):
                if not isclose(v+z,w+x,abs_tol=1e-5):
                    raise ValueError('non-additive hand price at fixed PF')
        effects={k:decomposition(r['native']['all-all'],cells,k) for k in a.groups}
        print(r['name'],[tuple(round(effects['10'][metric][k],5) for k in ('native','draw','HU','three','both'))
                         for metric in ('signed','absolute','conv')],flush=True)
        result.append(dict(name=r['name'],prices=[[x['hash'] for x in c] for c in cells],effects=effects,
                           tables=checksum(case/'frozen-tables.bin'),hu=checksum(case/'hu-all.bin.zst')))
    output=a.records/'audit-swaps.json'
    if a.action=='check':
        if load(output)!=result:
            raise ValueError('different effects')
    else:
        write(output,result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('reader','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('action',choices=('grade','collect','check'))
    main(p.parse_args())
