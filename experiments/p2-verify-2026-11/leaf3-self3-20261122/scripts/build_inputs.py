"""Build local self3 inputs from the Step 2 profile and exported tree."""
import argparse
import itertools
import json
import random
import sys
import tomllib
from pathlib import Path

W = Path('E:/solvers-data/p2-verify/w')
OUT = Path('E:/solvers-data/p2-verify/self3')
SCRIPTS = Path(__file__).resolve().parents[2] / 'w-wizard-icm-20261119' / 'scripts'
sys.path.insert(0, str(SCRIPTS))
from w_game import ORDER, SEAT_INDEX, Preflop


def kind(label):
    if label.startswith('raise-to'):
        return 'all-in-raise' if label.endswith(':all-in') else 'raise'
    return label.split(':')[0]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=OUT)
    parser.add_argument('--iterations', type=int, default=100000)
    parser.add_argument('--threads', type=int, default=8)
    args = parser.parse_args()
    def load(path):
        return json.loads(path.read_text(encoding='utf-8'))
    profile = {tuple(n['path']): n for n in load(W / 'cloud/w-main/outputs/W/B.profile.json')['nodes']}
    ev = {tuple(n['path']): n for n in load(W / 'cloud/w-main/outputs/W/B.nodeev.json')['nodes']}
    entries = {tuple(n['tokens']): n for n in load(W / 'tree/nodes.json')['nodes']}
    dump = {tuple(n['path']): n for n in load(W / 'tree/tree-dump.json')['nodes']}
    ends = {tuple(n['tokens']): n['kind'] for n in load(W / 'tree-ends/ends.json')['ends']}
    assert len(profile) == len(entries) == len(dump)
    config = tomllib.loads((W / 'condition.toml').read_text(encoding='utf-8'))
    stacks, ante = config['table']['stacks'], config['table']['ante']
    def details(tokens):
        state = Preflop(stacks, ante)
        ranges = [[1.0] * 169 for _ in ORDER]
        labels = []
        for i, token in enumerate(tokens):
            entry = entries[tokens[:i]]
            node = profile[tuple(entry['path'])]
            assert node['actor'] == SEAT_INDEX[state.to_act] and node['actions'] == entry['labels']
            j = entry['label_tokens'].index(token)
            seat = node['actor']
            ranges[seat] = [v * row[j] for v, row in zip(ranges[seat], node['probabilities'])]
            labels.append(node['actions'][j])
            state = state.apply(token)
        return state, ranges, labels
    def reach(tokens):
        parent = entries[tokens[:-1]]
        n = ev[tuple(parent['path'])]
        j = parent['label_tokens'].index(tokens[-1])
        assert n['actions'] == parent['labels']
        return sum(w * row[j] for w, row in zip(n['w'], n['strategy']))
    def partner(tokens, active, x, y):
        actions = [[] for _ in ORDER]
        for i, token in enumerate(tokens):
            e = entries[tokens[:i]]
            j = e['label_tokens'].index(token)
            actions[SEAT_INDEX[e['actor']]].append((j, kind(e['labels'][j])))
        used = [0] * 6
        dropped = set(active) - {x, y}
        path = ()
        raises = sum(k in ('raise', 'all-in-raise') for a in actions for _, k in a)
        replay = 0
        while path in entries:
            e = entries[path]
            s = SEAT_INDEX[e['actor']]
            if s in dropped:
                if 'fold' not in e['labels']:
                    return None, 'no-fold'
                j = e['labels'].index('fold')
            else:
                if used[s] == len(actions[s]):
                    return None, 'no-path'
                j, k = actions[s][used[s]]
                used[s] += 1
                if j >= len(e['labels']) or kind(e['labels'][j]) != k:
                    return None, 'no-path'
            replay += e['labels'][j].startswith('raise-to')
            path += (e['label_tokens'][j],)
        if ends.get(path) != 'flop with two players (L1 leaf)':
            return None, 'not-l1'
        state, _, _ = details(path)
        if {SEAT_INDEX[s] for s in state.live()} != {x, y}:
            return None, 'not-l1'
        if any(used[s] != len(actions[s]) for s in range(6) if s not in dropped):
            return None, 'no-path'
        if replay != raises:
            return None, 'raise-count'
        return path, None
    candidates = []
    for tokens, category in ends.items():
        if category != 'flop with three or more players':
            continue
        state, _, labels = details(tokens)
        active = [SEAT_INDEX[s] for s in state.live()]
        if len(active) != 3:
            continue
        raisers = [profile[tuple(entries[tokens[:i]]['path'])]['actor'] for i, l in enumerate(labels) if l.startswith('raise-to')]
        candidates.append((reach(tokens), tokens, active, raisers[-1] if raisers else None))
    candidates.sort(reverse=True)
    selected, failures = [], {}
    for prob, tokens, active, x in candidates:
        if x is None or x not in active:
            failures['no-active-raiser'] = failures.get('no-active-raiser', 0) + 1
            continue
        partners = {}
        for y in active:
            if y != x:
                h, error = partner(tokens, active, x, y)
                if error:
                    failures[error] = failures.get(error, 0) + 1
                    break
                partners[str(y)] = h
        else:
            selected.append((prob, tokens, x, partners))
            if len(selected) == 4:
                break
    if len(selected) != 4:
        raise RuntimeError(f'only {len(selected)} matched leaves: {failures}')
    calibration = {}
    for opener in ('UTG', 'HJ', 'CO', 'BTN'):
        calibration[opener] = tuple('R2' if s == opener else 'C' if s == 'BB' else 'F' for s in ORDER)
        assert ends[calibration[opener]] == 'flop with two players (L1 leaf)'
    cards = [r + s for r in '23456789TJQKA' for s in 'cdhs']
    flops = [''.join(f) for f in random.Random(20261122).sample(list(itertools.combinations(cards, 3)), 16)]
    args.output.mkdir(parents=True, exist_ok=True)
    all_paths = {t for _, t, _, _ in selected} | {h for _, _, _, ps in selected for h in ps.values()} | set(calibration.values())
    files = {}
    for tokens in sorted(all_paths):
        state, ranges, labels = details(tokens)
        name = '-'.join(tokens)
        active = []
        folded = []
        for s in ORDER:
            seat = SEAT_INDEX[s]
            row = {'seat': seat, 'stack_start': stacks[s], 'invested': ante + state.wager[s]}
            if s in state.folded:
                folded.append(row)
            else:
                row['range'] = ranges[seat]
                active.append(row)
        data = {'version': 'self3-input-v1', 'name': name, 'mode': 'icm', 'active': active, 'folded': folded, 'payouts': config['economics']['payouts'], 'flops': flops, 'bet_fraction': 0.5, 'buckets': 16, 'iterations': args.iterations, 'seed': 20261122, 'threads': args.threads}
        filename = name + '.input.json'
        (args.output / filename).write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
        files[name] = {'input': filename, 'output': name + '.output.json', 'path': labels, 'reach': reach(tokens)}
        print(f"{name}: ranges {[round(sum(a['range']), 4) for a in active]} pot {sum(a['invested'] for a in active + folded):.3f} stacks {[(a['seat'], round(a['stack_start'] - a['invested'], 3)) for a in active]}")
    leaves = []
    for prob, tokens, x, partners in selected:
        name = '-'.join(tokens)
        row = {'name': name, 'path': files[name]['path'], 'reach': prob, 'raiser': x, 'partners': {y: '-'.join(h) for y, h in partners.items()}}
        leaves.append(row)
        print(f"L {name} reach {prob:.9g} raiser {x} partners {row['partners']}")
    manifest = {'version': 'self3-manifest-v1', 'leaves': leaves, 'files': files, 'calibration': {s: '-'.join(t) for s, t in calibration.items()}, 'matching_failures_before_selection': failures}
    (args.output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print('Matching failures before selection:', failures)


if __name__ == '__main__':
    main()
