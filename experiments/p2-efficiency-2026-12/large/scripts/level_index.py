"""Test three level conversions with the original 175 update kernel held fixed."""
from argparse import ArgumentParser
import json
from pathlib import Path

from triple_pass import checksum, load, verify, write


NAMES = ('quarters', 'signed', 'percentiles')


def collect(a):
    public = a.tag == 'public'
    prior = a.records / f'triple-pass-{a.tag}.json'
    baseline = load(prior)
    shape = a.records / 'size-sample.json'
    files = a.study / ('shelter' if public else 'protected') / 'part1000-run'
    pf = a.study / ('shelter' if public else 'steady') / '2-1000.json'
    source = {p.name: checksum(p) for p in (files / 'run.toml', files / 'pass1.profile.json', pf)}
    if source != baseline['source'] or checksum(shape) != baseline['previous']:
        raise ValueError('wrong tree or training inputs')
    log = a.study / 'study198' / ('walk.log' if public else 'standard.log')
    result = verify(log, load(a.records / 'real-sibling.json'), load(shape), public)
    for t, b in zip(result['samples'], baseline['samples'], strict=True):
        if any(t[k] != v for k, v in b.items() if k != 'ns'):
            raise ValueError(('175 traversal mismatch', t['z'], t['seed']))
    result['arms'] = dict(zip(NAMES, result['arms'].values(), strict=True))
    result.update(patch=checksum(a.records / 'scripts/level-index.patch'), source=source,
                  binary=checksum(a.binary), log=checksum(log), reference=checksum(prior))
    dest = a.records / f'level-index-{a.tag}.json'
    if a.action == 'check':
        if load(dest) != json.loads(json.dumps(result, allow_nan=False)):
            raise ValueError('level conversion replay changed')
    else:
        write(dest, result)
    for mode, scores in result['arms'].items():
        print(mode, round(scores['weighted']['delta'], 3), round(scores['raw']['delta'], 3), scores['quicker'])


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('binary', 'study', 'records'):
        parser.add_argument(key, type=Path)
    parser.add_argument('tag', choices=('public', 'standard'))
    parser.add_argument('action', choices=('collect', 'check'))
    collect(parser.parse_args())
