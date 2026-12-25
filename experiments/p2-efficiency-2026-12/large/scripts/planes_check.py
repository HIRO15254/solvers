"""Check exact replay and grade both policies on fixed baseline RFI cohorts."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from compare import COMBOS
from continuation_check import profiles
from planes_run import LIMITS, SEEDS
from screen import checksum, movement
from sync_report import rfi_rows, weighted


def cohort(root, ref, policy='clock'):
    rows = profiles(root / ref, policy)
    out = {}
    for path, row in rows.items():
        if any(x != 'fold' for x in path) or 'fold' not in row['actions']:
            continue
        if sorted(row['actions']) != ['fold', 'raise-to:3']:
            raise ValueError('unexpected RFI actions')
        a = row['actions'].index('raise-to:3')
        weights = {i: COMBOS[i]*p*(1-p) for i, r in enumerate(row['probabilities']) if .1 <= (p := r[a]) <= .9}
        if not weights or row['actor'] in out:
            raise ValueError('missing or duplicated seat')
        out[row['actor']] = (path, a, weights)
    return out


def gaps(path, fixed):
    rows = rfi_rows(path)
    if rows.keys() != fixed.keys():
        raise ValueError('incomplete evaluation')
    offsets, mass, by_seat = [], [], {}
    for seat, (path, a, weights) in fixed.items():
        row = rows[seat]
        if tuple(row['path']) != path or row['actions'][a] != 'raise-to:3':
            raise ValueError('misaligned actions')
        delta = [row['ev'][i][a]-row['ev'][i][1-a] for i in weights]
        offsets.extend(delta)
        mass.extend(weights.values())
        by_seat[seat] = weighted(delta, weights.values())
    return dict(absolute=weighted(list(map(abs, offsets)), mass), signed=weighted(offsets, mass),
                seat_bias=weighted([abs(by_seat[p]) for p in fixed], [sum(v[2].values()) for v in fixed.values()]),
                by_seat=by_seat)


def paired(root, rec, seats, group):
    ref, fast = [f'{group}{seats}-{k}' for k in ('ref', 'planes')]
    x, y = rec[ref], rec[fast]
    if x['seed'] != SEEDS[seats][group == 'b'] or x['clock']['budget'] != LIMITS[seats][-1]:
        raise ValueError('unexpected training case')
    for k in ('seed', 'seats', 'config', 'binary', 'prefix', 'scores', 'eval_seed', 'threads', 'steps'):
        if x[k] != y[k]:
            raise ValueError(f'{group}{seats}: different {k}')
    artifacts = ['pf-all.json', 'training.jsonl.zst', 'hu-all.bin.zst', 'frozen-tables.bin',
                 *(f'all-all-{x["eval_seed"]+i}.jsonl.zst' for i in (0, 1))]
    hashes = {f: checksum(root/ref/f) for f in artifacts}
    for f, expected in hashes.items():
        if checksum(root/fast/f) != expected:
            raise ValueError(f'{group}{seats}: unequal {f}')
    def profile(key):
        logs = (root/key/'stderr.log').read_text(encoding='utf-8').splitlines()
        start, end = [json.loads(s[6:])['timings'] for s in logs if s.startswith('PROBE ')]
        return {'first_t3': start['t3'], 'last_t3': end['t3'], 'last_reaches': end['reaches'],
                'last_postflop': end['postflop']}
    def loads(k):
        return [line.split()[1:] for line in (root/k/'stderr.log').read_text(encoding='utf-8').splitlines()
                if line.startswith('PLANES ')]
    packed = loads(fast)
    if loads(ref) or {int(c) for c, _, _ in packed} != set(range(169)):
        raise ValueError('unexercised or contaminated cache comparison')
    fixed = cohort(root, ref)
    if len(fixed) != seats-2:
        raise ValueError('missing source seats')
    result = dict(sha256=hashes, classes={p: len(v[2]) for p, v in fixed.items()},
                  allocated_bytes=sum(int(b) for _, _, b in packed),
                  components=[profile(ref), profile(fast)],
                  clock_move=movement(root/ref/'pf-clock.json', root/fast/'pf-clock.json'),
                  training_seconds=[r['time']['seconds'] for r in (x, y)],
                  two_pass_seconds=[r['time']['seconds']+r['prefix_seconds'] for r in (x, y)],
                  clock_steps=[r['clock']['step'] for r in (x, y)], scores={})
    for name in ('frozen', 'dense'):
        bank = f'{name}{seats}'
        r = rec[bank]
        if (r['dense'] != (name == 'dense') or r['arm'] != 'base' or loads(bank)
                or r['seed'] != (211 if name == 'dense' else 199)
                or r['eval_seed'] != (32251 if name == 'dense' else 32151)):
            raise ValueError('incorrect independent continuation')
        values = []
        for arm in (ref, fast):
            i = r['compare'].index([arm, 'clock'])
            metrics = r['scores'][arm+'/clock']
            boards = []
            for j in range(2):
                gap = gaps(root/bank/f'control{i}-all-{r["eval_seed"]+j}.jsonl.zst', fixed)
                boards.append(dict(conv=metrics['conv'][j], held=metrics['held'][j], **gap))
            values.append(boards)
        result['scores'][bank] = values
    return result


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('report', type=Path)
    p.add_argument('out', type=Path)
    args = p.parse_args()
    rec = json.loads(args.report.read_text(encoding='utf-8'))
    result = {}
    for n in LIMITS:
        for g in 'ab':
            r = paired(args.root, rec, n, g)
            result[f'{g}{n}'] = r
            print(g, n, r['clock_steps'], r['classes'], r['allocated_bytes'])
            for bank, arms in r['scores'].items():
                print(bank, [[round(mean(row[k] for row in rows), 5) for k in
                              ('conv', 'held', 'absolute', 'signed', 'seat_bias')] for rows in arms])
    args.out.write_text(json.dumps(result, indent=1, allow_nan=False)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
