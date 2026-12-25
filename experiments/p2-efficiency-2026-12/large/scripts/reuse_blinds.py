"""Cross conditional blind strategies without changing any leading fold or legal action."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from extend_reuse import measure
from panel import gap, grade
from screen import checksum


def swap(a, b, players):
    if any(a[k] != b[k] for k in ('format', 'version')):
        raise ValueError('different profile format')
    keys = ('path','actor','actions')
    root = ['fold'] * (players-2)
    count = 0
    for i, (left, right) in enumerate(zip(a['nodes'], b['nodes'], strict=True)):
        if any(left[k] != right[k] for k in keys):
            raise ValueError('different tree')
        if left['path'][:len(root)] == root:
            if left['actor'] not in (1,2):
                raise ValueError('not a blind decision')
            a['nodes'][i], b['nodes'][i] = right, left
            count += 1
    if not 0 < count < len(a['nodes']):
        raise ValueError('blind partition missing')
    return count


def run(a, dest):
    proof = json.loads(a.proof.read_bytes())
    chk = a.bank / 'run/checkpoint.mwckpt'
    ref = a.bank / '2-96.json'
    if any(checksum(p) != proof[k] for p,k in ((chk,'checkpoint'),(ref,'reference'),(a.binary,'binary'))):
        raise ValueError('different grading setup')
    paths = [ref]
    keys = []
    for expected, control, extra in zip(proof['extensions'], a.controls, a.extensions, strict=True):
        if json.loads((extra/'result.json').read_bytes()) != expected:
            raise ValueError('different extension')
        seed = expected['seed']
        pair = [p for p in proof['rows'] if p['seed'] == seed and p['matched']]
        if [p['control'] for p in pair] != [True,False]:
            raise ValueError('missing paired budgets')
        files = [d / f"{p['t']}.json" for d, p in zip((control,extra), pair, strict=True)]
        if any(checksum(f) != p['profile'] for f,p in zip(files,pair,strict=True)):
            raise ValueError('different input PF')
        left, right = [json.loads(f.read_bytes()) for f in files]
        count = swap(left, right, 4)
        if count != 8:
            raise ValueError('expected the matched 4-player game')
        for name,doc in [('only_blinds',left),('only_earlier',right)]:
            path = dest / f'{seed}-{name}.json'
            path.write_text(json.dumps(doc, separators=(',', ':'), allow_nan=False), encoding='utf8')
            paths.append(path)
            keys.append(dict(seed=seed, mode=name, swapped=count, hash=checksum(path)))
        if swap(left, right, 4) != count or any(doc != json.loads(f.read_bytes()) for doc, f in zip((left,right), files, strict=True)):
            raise ValueError('swap round trip failed')
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    r = grade(a.binary,chk,paths,['--seed',str(proof['seed']),'--eval-boards',str(proof['boards'])])
    if gap(*r[:2]) != 0 or measure(r[0], 4) != proof['stored']:
        raise ValueError('replay differs')
    return dict(proof=checksum(a.proof), rows=[dict(**key, **measure(x,4), gains=[s['gain'] for s in x['seats']])
                                             for key,x in zip(keys,r[2:],strict=True)])


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('bank', type=Path)
    p.add_argument('proof', type=Path)
    p.add_argument('--controls', type=Path, nargs=2, required=True)
    p.add_argument('--extensions', type=Path, nargs=2, required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    with TemporaryDirectory(dir=args.out.parent) as temp:
        result=run(args,Path(temp))
    with args.out.open('x',encoding='utf8') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')
    print('CROSSOVER', [(r['seed'],r['mode'],r['conv'],r['worst']) for r in result['rows']])
