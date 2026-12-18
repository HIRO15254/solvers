"""Recompute BB L1 corrections and check against the Step 2 mode-on export."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path('E:/solvers-data/p2-verify')
sys.path.insert(0, str(ROOT / 'leaf3'))
import tau_range as tau


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--directory', type=Path, default=ROOT / 'self3')
    parser.add_argument('--export', type=Path, default=ROOT / 'leaf3/cloud/w-leaf3/gate/C.nodeev.json')
    args = parser.parse_args()
    manifest = json.loads((args.directory / 'manifest.json').read_text(encoding='utf-8'))
    dump = json.loads(args.export.read_text(encoding='utf-8'))
    nodes = {tuple(n['path']): n for n in dump['nodes']}
    rows = {(r['path'], r['seat']): r['g'] for r in dump['leaf3_transfer']}
    t2 = tau.load_t2()
    result = {}
    print('Mode-on Step 2 export:', args.export)
    for opener, name in manifest['calibration'].items():
        path = manifest['files'][name]['path']
        node = nodes[tuple(path[:-1])]
        call = node['actions'].index(path[-1])
        hand = tau.Hand(nodes, path)
        raiser = next(s for s in hand.live if s != 2)
        (index,) = [i for i in range(len(path) - 1) if nodes[tuple(path[:i])]['actor'] == raiser]
        rnode = nodes[tuple(path[:index])]
        j = rnode['actions'].index(path[index])
        raiser_range = [row[j] for row in rnode['strategy']]
        showdown = tau.showdown_value(t2, hand.heads_up(2), raiser_range)
        fold = tau.Hand(nodes, path[:-1] + ['fold']).uncontested(raiser, 2)
        values = []
        for c in range(169):
            value = node['ev'][c][call]
            if value is not None and showdown[c] is not None:
                weight = node['w'][c] * node['strategy'][c][call]
                values.append((weight, value - (showdown[c] - fold)))
        mean = sum(w * d for w, d in values) / sum(w for w, _ in values)
        exported = rows[('/'.join(path), 2)]
        result[name] = mean
        print(f'{opener} {name}: g={mean:+.8f} export={exported:+.8f} difference={mean-exported:+.3g}')
    (args.directory / 'l1_calibration.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
