"""Check saved-price BB gains on other continuations against full native replays."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from time import perf_counter

from extend_pair import WARM, measure
from panel import gap, grade
from screen import checksum


def run(a):
    proof = json.loads((a.input/'prices.json').read_bytes())
    guide = json.loads(a.baseline.read_bytes())
    if 'PANEL_TRAINING_SEEDS' in os.environ or checksum(a.binary)!=guide['scorer']:
        raise ValueError('unexpected seed or scorer')
    os.environ.update(PANEL_VERIFY_FIRST='1',RAYON_NUM_THREADS='2')
    modes = ['free','agree']
    paths = []
    original = [d/k/'512.json' for d in a.origins for k in ('base',WARM)]
    for j,(case,path) in enumerate(zip(proof['cases'],original,strict=True)):
        if checksum(path)!=case['profile']:
            raise ValueError('changed strategy')
        paths.append(path)
        for name in modes:
            dest = a.input/f'{j}-{name}.json'
            if checksum(dest)!=case['trades'][name]['profile']:
                raise ValueError('different closing policy')
            paths.append(dest)
    result = dict(prices=checksum(a.input/'prices.json'),scorer=guide['scorer'],banks=[])
    for src,bank,gold in zip(a.banks,proof['banks'],guide['independent'],strict=True):
        cp = src/'run/checkpoint.mwckpt'
        if checksum(cp)!=bank['checkpoint'] or bank['checkpoint']!=gold['checkpoint']:
            raise ValueError('different bank')
        start = perf_counter()
        values = grade(a.binary,cp,[src/'2-512.json',*paths],
                       ['--seed',str(gold['seed']),'--eval-boards',str(gold['boards'])])
        wall = perf_counter()-start
        if gap(*values[:2]) or measure(values[0])!=gold['control']:
            raise ValueError('bank replay mismatch')
        rows = []
        for j,expected in enumerate(bank['gains']):
            base,free,agree = values[2+3*j:5+3*j]
            if any(e['seats'][2]['seat']!=2 for e in (base,free,agree)):
                raise ValueError('wrong seat')
            row = dict(control=measure(base))
            for mode,e in zip(modes,(free,agree),strict=True):
                diff = e['seats'][2]['value']-base['seats'][2]['value']
                err = abs(diff-expected[mode])
                if err>1e-7 or abs(diff+e['seats'][2]['gain']-base['seats'][2]['gain'])>1e-10:
                    raise ValueError((mode,j,expected[mode],diff,err))
                row[mode] = dict(**measure(e),bb=diff,error=err)
            rows.append(row)
        print('PRICE_CHECKED',gold['seed'],max(r[k]['error'] for r in rows for k in modes),wall,flush=True)
        result['banks'].append(dict(seed=gold['seed'],boards=gold['boards'],seconds=wall,rows=rows))
    with a.out.open('x',encoding='utf8') as f:
        json.dump(result,f,allow_nan=False,indent=2)
        f.write('\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for k in ('binary','baseline','input'):
        parser.add_argument(k,type=Path)
    for k in ('origins','banks'):
        parser.add_argument('--'+k,type=Path,nargs=2,required=True)
    parser.add_argument('--out',type=Path,required=True)
    run(parser.parse_args())
