"""Re-evaluate BB fold-to-call candidates with actual trained continuations."""
from argparse import ArgumentParser, Namespace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from defend_call import prepare
from extend_pair import WARM, measure
from panel import grade, gap
from screen import checksum


def run(a):
    baseline = json.loads(a.baseline.read_bytes())
    if (a.out.exists() or checksum(a.native) != baseline['native_scorer']
            or 'PANEL_TRAINING_SEEDS' in os.environ):
        raise ValueError('changed scorer, external seeds or output exists')
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    result = dict(baseline=checksum(a.baseline), pairs=[])
    for folder in a.folders:
        cases = json.loads((folder/'result.json').read_bytes())['cases']
        pair = [(folder/k/'run', folder/k/'512.json') for k in ('base', WARM)]
        with TemporaryDirectory(dir=a.out.parent) as temp:
            out = Path(temp)/'candidates'
            if a.closing:
                from closing_exchange import candidates
                record = dict(reader=checksum(a.reader), cases=[])
            else:
                prepare(Namespace(n=3, reader=a.reader, pair=pair, actions=['raise-to:2']*2,
                                  fit=2, seed=62003, count=1326, out=out))
                record = json.loads((out/'report.json').read_bytes())
            for i, (game,profile) in enumerate(pair):
                src, = [c for c in cases if c['arm'] == game.parent.name]
                ref, = [f for f in baseline['fits'] if f['profiles']['base'] == checksum(profile)]
                checkpoint = game/'checkpoint.mwckpt'
                if ref['own']['checkpoint'] != checksum(checkpoint) or ref['seed'] != src['seed']:
                    raise ValueError('different trained state')
                seed = ref['own']['seed']
                if a.closing:
                    dest = out/str(i)
                    dest.mkdir(parents=True)
                    record['cases'].append(candidates(a.reader,game,profile,3,dest))
                    paths = [profile, dest/'cards.json', dest/'free.json']
                else:
                    paths = [profile, out/f'{i}-common.json', out/f'{i}-own.json']
                os.environ['PANEL_TRAINING_SEEDS'] = f"{src['seed']}:{src['eval_seed']}"
                try:
                    sample = grade(a.native, checkpoint, paths, ['--seed',str(seed),'--eval-boards','32'])
                finally:
                    del os.environ['PANEL_TRAINING_SEEDS']
                if gap(*sample[:2]) or measure(sample[0]) != ref['own']['control']:
                    raise ValueError('native replay mismatch')
                scored = []
                for val in sample[1:]:
                    if [r['seat'] for r in val['seats']] != [0,1,2]:
                        raise ValueError('unexpected seat order')
                    scored.append(dict(**measure(val), by_seat=[r['gain'] for r in val['seats']],
                                       bb_value=val['seats'][2]['value']))
                record['cases'][i].update(seed=src['seed'], arm=src['arm'], evaluation=seed, scores=scored)
                print('DEFEND_RESULT', src['seed'], src['arm'], [r['conv'] for r in scored], flush=True)
            result['pairs'].append(record)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(result,f,allow_nan=False,indent=2)
        f.write('\n')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for name in ('reader', 'native', 'baseline'):
        p.add_argument(name,type=Path)
    p.add_argument('folders',nargs=2,type=Path)
    p.add_argument('--closing',action='store_true',help='BB facing a raise and a call, preserving card marginals or unrestricted')
    p.add_argument('--out',type=Path,required=True)
    run(p.parse_args())
