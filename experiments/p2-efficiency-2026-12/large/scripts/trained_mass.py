"""Check and collect an ABBA HU-pass probe on a saved, trusted checkpoint."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
from statistics import median

from panel import gap
from screen import checksum


def collect(folder, log):
    panels, blocks, current = [], [], {}
    for line in log.read_bytes().splitlines():
        if line.startswith(b'TRAINED '):
            _, z, p, size, mapping, terminal, a, b, c, d, digest = line.split()
            key = int(z), int(p)
            elapsed = list(map(int, [a, b, c, d]))
            n = int(size)
            hits = [int(mapping), int(terminal)]
            if key in current or min(elapsed) <= 0 or min(hits) < 0 or sum(hits) > 8*n:
                raise ValueError('unexpected timing or geometry')
            if len(bytes.fromhex(digest.decode())) != 32:
                raise ValueError('bad output hash')
            current[key] = dict(leaf=key[0], seat=key[1], nodes=n, hits=hits,
                                digest=digest.decode(), ns=elapsed)
        if line.startswith(b'PANEL '):
            panels.append(json.loads(line[6:])['evaluation'])
            blocks.append(current)
            current = {}
    if current or len(panels) != 2 or not blocks[0] or gap(*panels) != 0:
        raise ValueError('incomplete evaluation or checkpoint replay mismatch')
    first, second = blocks
    if first.keys() != second.keys():
        raise ValueError('different HU leaves on replay')
    results = []
    for key, item in sorted(first.items()):
        other = second[key]
        durations = [item.pop('ns'), other.pop('ns')]
        if item != other:
            raise ValueError('replay changed the strategy, output or empty-mass decisions')
        results.append(dict(**item, ns=durations))
    if max(Counter(x['leaf'] for x in results).values()) > 2:
        raise ValueError('non-HU row')
    elapsed = [[sum(r['ns'][i][j] for r in results) for j in range(4)] for i in range(2)]
    ratios = [(a+d)/(b+c) for a, b, c, d in elapsed]
    return dict(checkpoint=checksum(folder/'run/checkpoint.mwckpt'), profile=checksum(folder/'2-512.json'),
                chances=sum(r['nodes']*8 for r in results), hits=[sum(r['hits'][j] for r in results) for j in (0,1)],
                elapsed=elapsed, ratios=ratios, median_leaf_ratio=median((a+d)/(b+c) for r in results
                                                                         for a,b,c,d in r['ns']), rows=results)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--pair', nargs=2, type=Path, action='append', required=True, metavar=('RUN', 'LOG'))
    args = p.parse_args()
    entries = [collect(*pair) for pair in args.pair]
    if len(set(r['checkpoint'] for r in entries)) != len(entries):
        raise ValueError('duplicate checkpoint')
    for item in entries:
        print('TRAINED_MASS', len(item['rows']), item['chances'], item['hits'], item['ratios'], item['median_leaf_ratio'])
    with args.out.open('x', encoding='utf8') as f:
        json.dump(dict(binary=checksum(args.binary), entries=entries), f, allow_nan=False, indent=2)
        f.write('\n')
