"""Compare early and late clocks on identical continuations and original mix sets."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean
import tomllib

from planes_check import cohort, gaps
from screen import checksum, movement
from sync_report import compact, trial
from sync_validate import validate_hu


def same(root, before, after, paths):
    for path in paths:
        if checksum(root/before/path) != checksum(root/after/path):
            raise ValueError(f'{before} and {after} differ at {path}')


def verify(root, before, after, steps):
    a, b = [tomllib.loads((root/name/'input.toml').read_text(encoding='utf-8')) for name in (before, after)]
    if steps:
        for cfg, expected in ((a, 56), (b, 128)):
            for k in ('max_iterations', 'check_every'):
                if cfg['solver']['stop'].pop(k) != expected:
                    raise ValueError('incorrect training schedule')
    if a != b:
        raise ValueError('unexpected configuration difference')


def price(root, rec, bank, i, fixed, initial):
    labels = rec[bank]['compare']
    metric = rec[bank]['scores']['/'.join(labels[i])]
    native = json.loads((root/bank/'trial.json').read_bytes())
    result = []
    for j in range(2):
        seed = rec[bank]['eval_seed']+j
        name = f'control{i}-all'
        path = root/bank/f'{name}-{seed}.jsonl.zst'
        row, = [s['eval'] for s in native['scores'] if s['seed'] == seed and s['name'] == name]
        gains = {s['seat']: s['gain'] for s in row['seats']}
        if abs(mean(gains.values())-metric['conv'][j]) > 1e-7:
            raise ValueError('seat gains disagree with NashConv')
        result.append(dict(conv=metric['conv'][j], held=metric['held'][j], gains=gains,
                           initial=gaps(path, initial), **gaps(path, fixed)))
    return result


def check(root, saved):
    records = json.loads(saved.read_bytes())
    add = {}
    for name in ('a4-late', 'b4-late', 'frozen4-late', 'dense4-late'):
        rec = compact(trial(root/name))
        if rec['binary'] != records['a4-ref']['binary']:
            raise ValueError('different solver build')
        validate_hu(root/name, rec)
        if 'clock' in rec:
            orig = name[0]+'4-ref'
            verify(root, orig, name, True)
            if rec['prefix'] != records[orig]['prefix'] or rec['seed'] != records[orig]['seed']:
                raise ValueError('different training history')
            if rec['clock']['budget'] != records[orig]['time']['seconds']:
                raise ValueError('different training time budget')
            if not (rec['clock']['step']+1 == rec['over']['step'] and
                    rec['clock']['seconds'] <= rec['clock']['budget'] < rec['over']['seconds']):
                raise ValueError('unbracketed clock')
        else:
            orig = name.removesuffix('-late')
            verify(root, orig, name, False)
            for k in ('prefix','seed','eval_seed','threads','arm','dense'):
                if records[orig][k] != rec[k]:
                    raise ValueError(f'different {k}')
            same(root, orig, name, ['pf-all.json','hu-all.bin.zst','frozen-tables.bin',
                                    *(f'all-all-{rec["eval_seed"]+j}.jsonl.zst' for j in range(2))])
        rec['distance'] = {}
        add[name] = rec
    records.update(add)
    matched = {}
    for g in 'ab':
        ref = g+'4-ref'
        fast = g+'4-late'
        initial = cohort(root, ref)
        fixed = cohort(root, ref, 'all')
        clock = records[fast]['clock']
        print(g, clock, 'classes', {k:len(v[2]) for k,v in fixed.items()})
        for base in ('frozen4', 'dense4'):
            bank = base+'-late'
            for name, policy in ((ref, 'all'), (fast, 'clock')):
                i = records[bank]['compare'].index([name, policy])
                scores = price(root, records, bank, i, fixed, initial)
                row = dict(classes=sum(len(v[2]) for v in fixed.values()), boards=scores,
                           steps=56 if name == ref else clock['step'], budget=clock['budget'])
                matched.setdefault(bank, {})[name+'/'+policy] = row
                records[bank]['distance'][name+'/'+policy] = movement(root/ref/'pf-all.json', root/name/f'pf-{policy}.json')
                print(bank, name, [round(mean(s[k] for s in scores),5) for k in ('conv','held','absolute','signed','seat_bias')])
    return add, dict(matched=matched)


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('report', type=Path)
    p.add_argument('out', type=Path)
    args = p.parse_args()
    data, checked = check(args.root, args.report)
    for path, result in ((args.out, data), (args.out.with_name(args.out.stem+'-checked.json'),checked)):
        path.write_text(json.dumps(result, indent=1, allow_nan=False)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
