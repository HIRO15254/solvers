"""Measure a PF trajectory on two frozen continuations, independent of training.

Choose by training clock or iteration *before* scoring. Report both neighbors
of a time budget: snapshots do not establish what would happen between them.
"""
from argparse import ArgumentParser
import json
import os
from pathlib import Path

from extend_pair import WARM, measure
from panel import grade, gap
from screen import checksum, movement
from time_panel import matched_short


def select(records, short, *, medium=False, clock_arm=None):
    warm = short or medium
    ts = list(range(16, 97, 16) if short else range(32, 257, 32) if medium else range(128, 513, 128))
    groups = {}
    for file in records:
        for case in json.loads(file.read_bytes())['cases']:
            arm, seed = case['arm'], case['seed']
            if warm and arm == 'base':
                continue
            folder = file.parent / (f'{seed}-{arm}' if warm else arm)
            if groups.setdefault(seed, {}).setdefault(arm, (case, folder)) != (case, folder):
                raise ValueError('ambiguous trajectory')
    if len(groups) != 2:
        raise ValueError('expected two paired seeds')
    arms = set(next(iter(groups.values())))
    for seed, cases in sorted(groups.items()):
        if len(cases) < 2 or set(cases) != arms:
            raise ValueError('missing a paired trial')
        clock = clock_arm or (WARM if warm else 'base')
        if clock not in cases:
            raise ValueError('missing clock control arm')
        base = cases[clock][0]
        for arm, (case, folder) in cases.items():
            if any(case[k] != base[k] for k in ('config', 'prefix', 'eval_seed')):
                raise ValueError('different input, first pass or board sequence')
            if checksum(folder/'input.toml') != case['config']:
                raise ValueError('changed input')
            points = case['points']
            if [p['t'] for p in points] != ts or any(x['seconds'] >= y['seconds'] for x, y in zip(points, points[1:])):
                raise ValueError('wrong horizon or unordered clock')
            for fraction in ((1.0,) if clock_arm else (0.75, 1.0)):
                limit = base['points'][-1]['seconds'] * fraction
                before = [p for p in points if p['seconds'] <= limit]
                after = [p for p in points if p['seconds'] >= limit]
                if not before:
                    raise ValueError('no completed save')
                fixed = points[ts.index(int(ts[-1] * fraction))] if not short or fraction == 1 else None
                for point in points:
                    labels = [key for key, p in [('completed', before[-1]), ('ceiling', after[0] if after else None),
                                                  ('horizon', fixed)] if point is p]
                    if not labels or (clock_arm and labels == ['ceiling']):
                        continue
                    path = folder / f"{point['t']}.json"
                    if checksum(path) != point['profile']:
                        raise ValueError('changed profile')
                    yield path, dict(seed=seed, arm=arm, t=point['t'], seconds=point['seconds'],
                                     limit=limit, fraction=fraction, labels=labels, profile=point['profile'],
                                     config=case['config'], native=point['native'])


def paid_work(file, study):
    """Choose the last completed save under a measured CPU or elapsed budget."""
    data = json.loads(file.read_bytes())
    pairs = {(r['seed'], r['arm']): r for r in data['runs']}
    staged = any(a == 'early' for _, a in pairs)
    arms = ('full', 'early', 'late') if staged else ('full', 'variable')
    if len(data['runs']) != 2 * len(arms) or set(pairs) != {(s, a) for s in (136, 137) for a in arms}:
        raise ValueError('expected two complete CPU pairs')
    for seed in (136, 137):
        base = pairs[seed, 'full']
        original = study / f'{seed}-base/input.toml'
        if checksum(original) != base['original']:
            raise ValueError('different CPU study')
        for arm in arms:
            row = pairs[seed, arm]
            times = [16, 32, 48, 64, 80, 96] if staged else [32, 64, 96]
            prefix = len(times)
            if arm != 'full':
                times.extend([112, 118] if staged else [128, 144])
            if row['times'] != times or any(row[k] != base[k] for k in ('prefix', 'original')):
                raise ValueError('unmatched CPU trajectory')
            if row['common'][:prefix] != base['common'] or any(len(set(row[k][prefix-1:])) != 1 for k in ('tables', 'common')):
                raise ValueError('continuation did not freeze')
            points = []
            clocks = dict(cpu=0., wall=0.)
            for t, span, sha in zip(times, row['spans'], row['profiles'], strict=True):
                for key in clocks:
                    if not span[key] > 0:
                        raise ValueError('invalid clock')
                    clocks[key] += span[key]
                points.append(dict(t=t, profile=sha, **clocks))
            if any(row['total'][k] != clocks[k] for k in clocks):
                raise ValueError('wrong cumulative cost')
            last = {k: max(p['t'] for p in points if p[k] <= base['total'][k]) for k in clocks}
            for point in points:
                t = point['t']
                labels = [k for k in clocks if last[k] == t]
                if t < 96 and not labels:
                    continue
                path = file.with_suffix('') / f'{seed}-{arm}-{t}.json'
                if checksum(path) != point['profile']:
                    raise ValueError('changed training output')
                yield path, dict(seed=seed, arm=arm, labels=labels, config=base['original'],
                                 cpu_limit=base['total']['cpu'], wall_limit=base['total']['wall'], **point)


def main():
    p = ArgumentParser(description=__doc__)
    p.add_argument('binary', type=Path)
    p.add_argument('original', type=Path)
    p.add_argument('second', type=Path)
    p.add_argument('records', nargs='+', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--seed', type=int, default=12381)
    p.add_argument('--clock-arm', help='use a freshly measured control arm, score its budget and the endpoint only')
    p.add_argument('--screen', choices=('original', 'second'),
                   help='grade only the last affordable save and endpoint, both training seeds on one bank')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--short', action='store_true')
    mode.add_argument('--medium', action='store_true', help='32+256 study; compare against the warm-start arm')
    mode.add_argument('--paid-work', type=Path, metavar='STUDY', help='original study for a cpu_windows --horizon record')
    a = p.parse_args()
    if a.screen and not (a.short or a.medium):
        p.error('--screen needs --short or --medium')
    if a.paid_work:
        if a.clock_arm:
            p.error('--paid-work already has a measured control')
        if len(a.records) != 1:
            p.error('expected one CPU horizon record')
        picks = list(paid_work(a.records[0], a.paid_work))
        sources = [a.paid_work / f'{seed}-base/input.toml' for seed in (136, 137)]
    else:
        picks = list(select(a.records, a.short, medium=a.medium, clock_arm=a.clock_arm))
        if a.screen:
            picks = [(path, row) for path, row in picks if row['fraction'] == 1
                     and ('completed' in row['labels'] or 'horizon' in row['labels'])]
        sources = set(path.parent/'input.toml' for path, _ in picks)
    # Different variants can produce identical serialized profiles. Preserve
    # all their labels and clocks, but run evaluation only once per digest.
    profiles = {row['profile']: path for path, row in picks}
    for src in sources:
        if not matched_short(src, a.original/'input.toml'):
            raise ValueError('different underlying game')
    proof = json.loads((a.original/'scores.json').read_bytes())
    other = json.loads((a.second/'second.json').read_bytes())
    if proof['checkpoint'] != other['original'] or other['reference'] == proof['rows'][0]['profile']:
        raise ValueError('unmatched or identical banks')
    # The original second-bank report predates exact round-trip parsing.
    # Require the newer scorer, and verify both stored PF exports again.
    os.environ['PANEL_VERIFY_FIRST'] = '1'
    report = dict(seed=a.seed, boards=64, binary=checksum(a.binary), banks=[])
    if a.clock_arm:
        report['clock_arm'] = a.clock_arm
    banks = {'original': (a.original, proof, proof['rows'][0]['profile']),
             'second': (a.second, other, other['reference'])}
    if a.screen:
        report['screen'] = a.screen
    for name, (bank, manifest, ref) in banks.items():
        if a.screen and name != a.screen:
            continue
        checkpoint = bank/'run/checkpoint.mwckpt'
        reference = bank/'2-512.json'
        if any(checksum(f) != h for f, h in [(checkpoint, manifest['checkpoint']), (reference, ref),
                                              (bank/'input.toml', manifest['input'])]):
            raise ValueError('bank content changed')
        results = grade(a.binary, checkpoint, [reference, *profiles.values()], ['--seed', str(a.seed), '--eval-boards', '64'])
        error = gap(*results[:2])
        if error != 0:
            raise ValueError('checkpoint replay error')
        lookup = {key: dict(**measure(e), tv=movement(reference, path)['tv'])
                  for (key, path), e in zip(profiles.items(), results[2:], strict=True)}
        rows = [dict(row, **lookup[row['profile']]) for _, row in picks]
        report['banks'].append(dict(checkpoint=manifest['checkpoint'], reference=measure(results[0]),
                                    replay_error=error, rows=rows))
        print('TRAJECTORY_BANK', len(report['banks']), len(profiles), error, flush=True)
    with a.out.open('x', encoding='utf8') as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
