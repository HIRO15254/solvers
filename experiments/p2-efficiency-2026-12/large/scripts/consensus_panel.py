"""Restrict a one-step correction using two training opponents, grade on others."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile

from anchored_panel import fit, score
from extend_pair import WARM
from screen import checksum, movement


def checked(binary, checkpoint, source, paths, prior):
    result = score(binary, checkpoint, source, paths, prior['seed'])
    if any(result[k] != prior[k] for k in ('control', 'boards', 'checkpoint')):
        raise ValueError('different grading bank')
    for i in range(len(paths)//5):
        if result['scores'][5*i:5*i+2] != prior['scores'][3*i:3*i+2]:
            raise ValueError('base or unfiltered candidate changed')
    return result


def screen(a, banks, folder, paths, tmp):
    f = tmp/'banks.json'
    f.write_text(json.dumps(banks), encoding='utf8')
    sub = tmp/'plan'
    sub.mkdir()
    env = dict(os.environ, BANKS=str(f), FIT_COUNT='2', EQUITY_DIR=str(a.cache), FIT_OUT=str(sub),
               GAME_FILE=str(folder/'input.toml'), REFERENCE=str(paths['base']), CANDIDATE=str(paths['extra1']))
    subprocess.run([a.filter, 'screen_saved_banks', '--ignored', '--nocapture'], env=env, check=True)
    proof = json.loads((sub/'audit.json').read_bytes())
    more = {name: sub/f'{name}.json' for name in ('row', 'plan', 'hybrid')}
    if proof['fit'] != 2 or len(proof['banks']) != 4:
        raise ValueError('wrong number of fitting or reserved opponents')
    return proof, more


def main(a):
    previous = json.loads(a.previous.read_bytes())
    expected = dict(reader=checksum(a.reader), scorer=checksum(a.binary), native_scorer=checksum(a.native))
    if a.out.exists() or 'PANEL_TRAINING_SEEDS' in os.environ or any(previous[k] != v for k, v in expected.items()):
        raise ValueError('existing output, unexpected seed or different benchmark')
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    doc = dict(**expected, filter=checksum(a.filter), previous=checksum(a.previous), fits=[], independent=[])
    a.first_turn = a.adaptive = a.subsets = False
    a.repair = True
    with tempfile.TemporaryDirectory(dir=a.out.parent) as tmp:
        all_paths = []
        for src, held in zip(a.origins, reversed(a.origins), strict=True):
            banks = [[str(p/arm/'run'), str(p/arm/'512.json')] for p in (src, held) for arm in ('base', WARM)]
            for case in json.loads((src/'result.json').read_bytes())['cases']:
                i = len(doc['fits'])
                prior = previous['fits'][i]
                work = Path(tmp)/str(i)
                row, paths, state = fit(a, src, case, work)
                if any(row[k] != prior[k] for k in ('arm', 'seed', 'profiles', 'solution', 'config')):
                    raise ValueError('different correction input')
                proof, candidates = screen(a, banks, src/case['arm'], paths, work)
                files = [paths['base'], paths['extra1'], *candidates.values()]
                os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
                try:
                    native = checked(a.native, state, paths['base'], files, prior['own'])
                finally:
                    del os.environ['PANEL_TRAINING_SEEDS']
                doc['fits'].append(dict(seed=case['seed'], arm=case['arm'], proof=proof, own=native,
                                        profiles={k: checksum(v) for k, v in candidates.items()},
                                        tv={k: movement(paths['base'], v)['tv'] for k, v in candidates.items()}))
                all_paths.extend(files)
        if len(doc['fits']) != 4 or len({r['seed'] for r in doc['fits']}) != 2:
            raise ValueError('two distinct seeds with both variants required')
        for i, folder in enumerate((a.original, a.second)):
            doc['independent'].append(checked(a.binary, folder/'run/checkpoint.mwckpt', folder/'2-512.json',
                                              all_paths, previous['independent'][i]))
    with a.out.open('x', encoding='utf8') as out:
        json.dump(doc, out, indent=2, allow_nan=False)
        out.write('\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('binary', 'native', 'reader', 'filter', 'cache', 'original', 'second', 'previous'):
        parser.add_argument(key, type=Path)
    parser.add_argument('origins', nargs=2, type=Path)
    parser.add_argument('--out', type=Path, required=True)
    main(parser.parse_args())
