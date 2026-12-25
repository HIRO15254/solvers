"""Check mirrored timing blocks from leaf-scale.patch, including full table hashes."""
from argparse import ArgumentParser
import json
import math
from pathlib import Path
import re
from statistics import median

from screen import checksum


GAMES = ('regular', 'narrow', 'asymmetric', 'response', 'forced')
SEEDS = (21, 22, 23)
LAYOUTS = {'control': (), 'direct': ('compact-walk', 'direct-award'),
           'borrow': ('borrow-walk',), 'fused': ('compact-walk', 'direct-award', 'pack-sums')}


def parse(text, order):
    blocks = re.split(r'^variant (\w+)\s*$', text, flags=re.MULTILINE)
    if blocks[1::2] != order:
        raise ValueError('missing or reordered timing blocks')
    data = {name: dict(hashes={}, timings={}) for name in GAMES}
    expected = [(g, seed) for g in GAMES for seed in SEEDS]
    for arm, block in zip(blocks[1::2], blocks[2::2], strict=True):
        if block.count('test result: ok. 1 passed;') != 1:
            raise ValueError(f'incomplete solver test: {arm}')
        matches = re.findall(r'three_case (\w+) (\d+) (\S+) ([a-f0-9]{64})\s*$', block, re.MULTILINE)
        if [(g, int(s)) for g, s, _, _ in matches] != expected:
            raise ValueError('unexpected case or seed sequence')
        for game, seed, seconds, table in matches:
            item = data[game]
            if item['hashes'].setdefault(seed, table) != table:
                raise ValueError(f'changed value table: {arm} {game} {seed}')
            elapsed = float(seconds)
            if not math.isfinite(elapsed) or elapsed <= 0:
                raise ValueError('bad duration')
            item['timings'].setdefault(arm, []).append(elapsed)
    for item in data.values():
        times = item['timings']
        item['median'] = {arm: median(rows) for arm, rows in times.items()}
        item['speed'] = {arm: item['median']['control'] / duration
                         for arm, duration in item['median'].items() if arm != 'control'}
        # Each half of the mirrored order contains one run of every arm.
        item['paired_wins'] = {
            arm: sum(a < b for a, b in zip(rows, times['control'], strict=True))
            for arm, rows in times.items() if arm != 'control'
        }
    return data


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('log', type=Path)
    p.add_argument('--fused', type=Path, help='separate mirrored fused/control run')
    p.add_argument('--out', required=True, type=Path)
    args = p.parse_args()
    order = ['control', 'direct', 'borrow']
    study = parse(args.log.read_text(encoding='utf8'), order + order[::-1])
    result = dict(cases=study)
    if args.fused:
        _, mark, body = args.fused.read_text(encoding='utf8').partition('DENSE_FUSED\n')
        if not mark or 'DENSE_FUSED_FINISHED' not in body:
            raise ValueError('missing fused study')
        second = parse(body, ['fused', 'control', 'control', 'fused'])
        if any(second[g]['hashes'] != study[g]['hashes'] for g in GAMES):
            raise ValueError('different reference value tables')
        result['fused'] = second
        order.append('fused')
    changes = ['three-sample', 'spread', 'leaf-scale', *(name for arm in order for name in LAYOUTS[arm])]
    result['changes'] = {name: checksum(Path(__file__).with_name(name + '.patch')) for name in dict.fromkeys(changes)}
    with args.out.open('x', encoding='utf8') as f:
        json.dump(result, f, indent=2, allow_nan=False)
        f.write('\n')
    for group in (study, result.get('fused', {})):
        for game, item in group.items():
            print(game, item['speed'], item['paired_wins'])


if __name__ == '__main__':
    main()
