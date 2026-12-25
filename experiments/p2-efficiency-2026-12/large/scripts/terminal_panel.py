"""Grade terminal-flow projections on the same checkpoint and boards as the uniform control."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from anchored_panel import score
from opponent_history import variants as histories
from screen import checksum
from terminal_flow import variants


def run(a):
    if a.out.exists() or 'PANEL_TRAINING_SEEDS' in os.environ:
        raise ValueError('unexpected override or existing file')
    ref = json.loads(a.previous.read_bytes())
    if ref['order'][-1]!='uniform-overlap' or ref['baseline']!=checksum(a.baseline):
        raise ValueError('different reference')
    if json.loads(a.baseline.read_bytes())['native_scorer']!=checksum(a.native):
        raise ValueError('different scorer')
    os.environ.update(RAYON_NUM_THREADS='2',PANEL_VERIFY_FIRST='1')
    result = dict(previous=checksum(a.previous),order=['base','uniform','flop','rake'],cases=[])
    for directory in a.sources:
        for case in json.loads((directory/'result.json').read_bytes())['cases']:
            source = directory/case['arm']
            old,end = (source/f'{t}.json' for t in (384,512))
            prior, = [r for r in ref['cases'] if r['base']==checksum(end)]
            with TemporaryDirectory(dir=a.out.parent) as tmp:
                candidates,info = histories(old,end,384,512,3,Path(tmp),control=True)
                if checksum(old)!=prior['before'] or info['hashes']!=prior['stats']['hashes']:
                    raise ValueError('changed inputs')
                other,stats = variants(end,candidates[-1],3,150,Path(tmp))
                os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
                try:
                    own = score(a.native,source/'run/checkpoint.mwckpt',end,
                                [end,candidates[-1],*other],prior['own']['seed'])
                finally:
                    del os.environ['PANEL_TRAINING_SEEDS']
                if (any(own[k]!=prior['own'][k] for k in ('checkpoint','control','boards'))
                        or own['scores'][:2]!=prior['own']['scores'][::4]):
                    raise ValueError('nonidentical replay')
                result['cases'].append(dict(arm=case['arm'],seed=case['seed'],stats=stats,own=own))
                print('FLOW_SCORE',case['seed'],case['arm'],[s['conv'] for s in own['scores']],flush=True)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(result,f,allow_nan=False,indent=2)
        f.write('\n')


if __name__=='__main__':
    p = ArgumentParser(description=__doc__)
    for key in ('native','baseline','previous'):
        p.add_argument(key,type=Path)
    p.add_argument('sources',nargs=2,type=Path)
    p.add_argument('--out',required=True,type=Path)
    run(p.parse_args())
