"""Keep the 64-step PF, classification and T3 frozen while changing HU age or board count."""
import argparse
from pathlib import Path
import os
import shutil
import subprocess
import json
import tomllib
from statistics import mean
from audit_prices import FRESH, SEEDS, load, write, checksum, root, price, inputs


def run(a,seed,age,count):
    home=a.study/'study201'
    case=f'{seed}-standard'
    base=home/case
    hu=base if age==64 else home/f'{seed}-t{age}'
    pf=base/'pf-all.json'
    saved=home/'swaps'/f'{case}--{case}'
    folder=home/'precision'/f'{seed}-{age}-{count}'
    if age==64 and count==16:
        folder=saved
    sources=(base/'prefix-8.json',base/'frozen-tables.bin',hu/'hu-all.bin.zst')
    if (inputs(hu)!=inputs(base) or any(checksum(hu/k)!=checksum(base/k) for k in ['prefix-8.json','frozen-tables.bin'])
            or load(hu/'trial.json')['seed']!=seed or load(hu/'trial.json')['steps']!=age):
        raise ValueError('continuation classification or T3 changed')
    if a.action=='grade' and folder!=saved and not (folder/'inputs.json').is_file():
        folder.mkdir(parents=True)
        for path in sources:
            shutil.copyfile(path,folder/path.name)
        cfg=(base/'input.toml').read_bytes().replace(b'eval_boards = 16',f'eval_boards = {count}'.encode())
        (folder/'input.toml').write_bytes(cfg)
        env=dict(os.environ,BANK=str(folder),CACHE_ROOT=str(a.cache),PROBE_DIR=str(folder),PROBE_ARM='base',
                 PROBE_SEED=str(seed),PROBE_EVAL_SEED=str(FRESH),SYNC_VARIANT='native',SYNC_MODE='single',
                 SYNC_WINDOW='32',RAYON_NUM_THREADS='2',SYNC_COMPARE=str(pf))
        for key in ('SYNC_SECONDS','SYNC_COMPLETE','SYNC_PLANES','AUDIT_LEAVES'):
            env.pop(key,None)
        with (folder/'stderr.log').open('xb') as log:
            subprocess.run([a.reader,'replay_saved_continuation','--ignored','--nocapture'],env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        write(folder/'inputs.json',dict(binary=checksum(a.reader),profiles=[checksum(pf)]))
    control=tomllib.loads((base/'input.toml').read_text(encoding='utf8'))
    control['solver']['leaves']['eval_boards']=count
    if (tomllib.loads((folder/'input.toml').read_text(encoding='utf8'))!=control
            or any(checksum(f)!=checksum(folder/f.name) for f in sources)
            or load(folder/'inputs.json')!=dict(binary=checksum(a.reader),profiles=[checksum(pf)])):
        raise ValueError('unmatched PF, HU, table or controller')
    log=(folder/'stderr.log').read_text(encoding='utf8')
    scores=[json.loads(x.split('SYNC_SCORE ',1)[1]) for x in log.splitlines() if 'SYNC_SCORE ' in x]
    if 'test result: ok. 1 passed;' not in log or [(x['name'],x['seed']) for x in scores]!=[('control0-all',FRESH+i) for i in (0,1)]:
        raise ValueError('incomplete replay')
    results=[price(folder/f"control0-all-{s['seed']}.jsonl.zst",root(pf),s,a.groups) for s in scores]
    print(seed,age,count,[round(mean(x[k] for x in results),6) for k in ('conv','held','allLoss')],
          [round(mean(x['cohorts']['10'][k] for x in results),6) for k in ('absolute','signed')],flush=True)
    return dict(seed=seed,huSteps=age,boards=count,scores=results,source={p.name:checksum(p) for p in (*sources,pf,folder/'input.toml')})


def main(a):
    a.groups=load(a.records/'audit-prices-arms.json')['cohorts']
    pairs=[run(a,seed,age,n) for seed in SEEDS for age,n in [(64,16),(128,16),(256,16),(64,64),(256,64)]]
    result=a.records/'audit-precision.json'
    if a.action=='check':
        if load(result)!=pairs:
            raise ValueError('different prices')
    else:
        write(result,pairs)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for k in ('reader','cache','study','records'):
        parser.add_argument(k,type=Path)
    parser.add_argument('action',choices=('grade','check'))
    main(parser.parse_args())
