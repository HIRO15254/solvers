"""Spend throughput savings on a stricter full-game stopping target (32 CPU threads)."""
import argparse
import json
import statistics
import tempfile
from pathlib import Path

from bench import WORK, digest, measure

POTS = {'turn': 5.5, 'flop': 48.5}  # spot starting pot in BB, including the folded SB
HOLDOUT = {
    'flop': ['6s 4h 2d', 'Td Tc 9h', 'As Qd Js', 'Qh Jh 8h'],
    'turn': ['6s 4h 2d 5c', 'Td Tc 9h 9s', 'As Qd Js Kc', 'Qh Jh 8h 2h'],
}


def run(repo, binary, out, holdout):
    result = {'binarySha256': digest(binary), 'driverSha256': digest(Path(__file__)), 'cases': {}}
    if out.exists():
        raise FileExistsError(out)
    for family, (source, original_boards) in WORK.items():
        boards = HOLDOUT[family] if holdout else original_boards
        base = (repo / source).read_text(encoding='utf-8')
        marker = 'target = "0.1%pot"'
        if base.count(marker) != 1 or '[run]' in base:
            raise ValueError(source)
        data = {'startingPotBB': POTS[family], 'boards': boards, 'pairs': [], 'configs': {}}
        result['cases'][family] = data
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            inputs = {}
            for arm, target, jobs in [('control', 0.1, 1), ('tighter', 0.075, 2 if family == 'turn' else 4)]:
                d = scratch / arm
                d.mkdir()
                inputs[arm] = (target, jobs, [])
                data['configs'][arm] = {}
                for i, board in enumerate(boards):
                    old = f'board = "{original_boards[0]}"'
                    if base.count(old) != 1:
                        raise ValueError(source)
                    text = base.replace(old, f'board = "{board}"').replace(marker, f'target = "{target}%pot"')
                    p = d / f'{family}{i}.toml'
                    p.write_bytes((text + '\n[run]\nfinal_checkpoint = false\n').encode())
                    data['configs'][arm][p.stem] = digest(p)
                    inputs[arm][2].append(p)
            for rep in range(4):
                pair = {}
                for arm in (('control', 'tighter') if rep % 2 == 0 else ('tighter', 'control')):
                    target, jobs, configs = inputs[arm]
                    with tempfile.TemporaryDirectory(dir=scratch) as output:
                        seconds, rows = measure(binary, configs, Path(output), jobs, 32)
                    for row in rows.values():
                        half = 50 * row['nashConv'] / POTS[family]
                        if not 0 <= half <= target:
                            raise ValueError((arm, family, target, row))
                    pair[arm] = {'seconds': seconds, 'jobs': jobs, 'targetPercent': target, 'boards': rows}
                data['pairs'].append(pair)
                print(f'{family} pair {rep}: {pair["control"]["seconds"]:.3f} -> {pair["tighter"]["seconds"]:.3f} s', flush=True)
                out.write_text(json.dumps(result, indent=2) + '\n')
        print(f'{family} median paired ratio: {statistics.median(p["tighter"]["seconds"] / p["control"]["seconds"] for p in data["pairs"]):.4f}', flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--repo', type=Path, default=Path.cwd())
    p.add_argument('--holdout', action='store_true', help='use disjoint boards without retuning the process counts')
    args = p.parse_args()
    run(args.repo, args.binary.resolve(strict=True), args.out, args.holdout)
