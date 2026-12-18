#!/usr/bin/env python3
"""The firm estimate from the first measured steps of a Step 4 stage (B1, B2, SA) and the ceiling check.

Reads the stage's steps.tsv (what make_b1_specs.py expected, in 4-thread step seconds) and a (partial) downloaded
results folder, compares the measured seconds of the finished steps with the expected ones, projects the steps still
to run, and prints "spent so far + estimate of the rest" against the ceiling. Exit status 1 when it is above.

Results folder: either the launcher's download (RESULTS/COND/out/BAND/own-VARIANT/trainI/{train,diag}.time, the
layout job_b1.sh mirrors) or a recorded run (RESULTS/out/..., pass --cond COND). Each time file is GNU time -v
output: line 1 'Command being timed: "..."', then 'Elapsed (wall clock) time' and 'Maximum resident set size'.

Measured (read from files): finished steps, their seconds, their memory, the instance time from the progress stamps.
Projected: the seconds of the steps not finished yet (expected x measured ratio), the machine hours of the rest
(core hours / cores x overhead, the records' rule; and the longest condition run at its share of the cores), the cost.
Spent so far = the money of the earlier stages given with --spent-before + the measured instance hours x price
(progress stamps; without them the finished steps by the rule, marked projected).

Usage: python b1_estimate.py --steps STAGE/steps.tsv --results DIR --price 0.417 --cores 32 --ceiling 3.4
         [--spent-before 0] [--overhead 1.3] [--setup-hours 0.25] [--split "K1:20 K3:8 K6:4"] [--cond K1] [--mem-gib 64]
"""
import argparse
import datetime
import re
import shlex
import statistics
import sys
from pathlib import Path


def seconds(text):
    m = re.search(r'Elapsed \(wall clock\) time \(h:mm:ss or m:ss\): ([0-9:.]+)', text)
    if not m:
        return None
    t = 0.0
    for part in m.group(1).split(':'):
        t = t * 60 + float(part)
    return t


def rss_gib(text):
    m = re.search(r'Maximum resident set size \(kbytes\): (\d+)', text)
    return int(m.group(1)) / 1048576 if m else None


def threads(text):
    m = re.search(r'Command being timed: "(.*)"', text)
    if m:
        try:
            toks = shlex.split(m.group(1))
            if '--threads' in toks:
                return int(toks[toks.index('--threads') + 1])
        except ValueError:
            pass
    return None


def read_time(path):
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return None
    s = seconds(text)
    if s is None:
        return None
    return {'s': s, 'gib': rss_gib(text), 'threads': threads(text)}


def instance_hours(progress_files):
    """Hours from the first JOB_START stamp to the last stamp of the downloaded progress files (measured)."""
    stamps = []
    for pf in progress_files:
        try:
            for line in pf.read_text(encoding='utf-8', errors='replace').splitlines():
                m = re.match(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)?)\s+(\S+)', line)
                if m:
                    t = datetime.datetime.fromisoformat(m.group(1).replace('Z', '+00:00'))
                    if t.tzinfo is None:
                        t = t.replace(tzinfo=datetime.timezone.utc)
                    stamps.append((t, m.group(2)))
        except OSError:
            pass
    starts = [t for t, w in stamps if w == 'JOB_START']
    if not starts or not stamps:
        return None
    return (max(t for t, _ in stamps) - min(starts)).total_seconds() / 3600


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--steps', type=Path, required=True)
    p.add_argument('--results', type=Path, required=True)
    p.add_argument('--cond', help='results folder of one recorded run (RESULTS/out): the condition its steps belong to')
    p.add_argument('--price', type=float, required=True, help='USD per instance hour')
    p.add_argument('--cores', type=int, default=32, help='cores of the machine')
    p.add_argument('--ceiling', type=float, required=True, help='USD; exit 1 if spent so far + the rest is above')
    p.add_argument('--spent-before', type=float, default=0.0, help='USD spent by earlier stages / launches')
    p.add_argument('--overhead', type=float, default=1.3, help='machine hours = core hours / cores x this')
    p.add_argument('--setup-hours', type=float, default=0.25, help='setup and build of an instance not yet started (added to the rest only when no progress stamp exists)')
    p.add_argument('--split', help='"K1:20 K3:8 K6:4": cores per condition run (stage.json / split.env), for the longest-run bound')
    p.add_argument('--mem-gib', type=float, default=64.0)
    p.add_argument('--verbose', action='store_true')
    a = p.parse_args()

    rows = []
    for line in a.steps.read_text(encoding='utf-8').splitlines()[1:]:
        f = line.split('\t')
        rows.append({'cond': f[0], 'band': f[1], 'index': f[2], 'line': f[3], 'variant': f[4], 'kind': f[5],
                     'expected': float(f[7]), 'threads': int(f[8])})
    if a.cond:
        rows = [r for r in rows if r['cond'] == a.cond]
        roots = {a.cond: a.results / 'out'}
    else:
        roots = {c: a.results / c / 'out' for c in {r['cond'] for r in rows}}
    for r in rows:
        f = roots[r['cond']] / r['band'] / f"own-{r['variant']}" / f"train{r['index']}" / f"{r['kind']}.time"
        r['m'] = read_time(f)

    done = [r for r in rows if r['m']]
    todo = [r for r in rows if not r['m']]
    print(f'steps in {a.steps.name}: {len(rows)} ({sum(r["kind"] == "train" for r in rows)} train + {sum(r["kind"] == "diag" for r in rows)} diag); '
          f'finished and read: {len(done)}; not finished: {len(todo)}')
    if not done:
        print('no finished step yet: nothing measured; the estimate is the table value only (expected seconds x 1.0)')
    ratios = {}
    for kind in ('train', 'diag'):
        d = [r for r in done if r['kind'] == kind]
        if d:
            tot_m, tot_e = sum(r['m']['s'] for r in d), sum(r['expected'] for r in d)
            per = [r['m']['s'] / r['expected'] for r in d if r['expected'] > 0]
            ratios[kind] = tot_m / tot_e
            print(f'MEASURED {kind}: {len(d)} steps, {tot_m:.0f} s measured vs {tot_e:.0f} s expected: ratio {ratios[kind]:.2f} '
                  f'(per step: median {statistics.median(per):.2f}, min {min(per):.2f}, max {max(per):.2f})')
            mem = [(r['m']['gib'], r) for r in d if r['m']['gib'] is not None]
            if mem:
                top = sorted((g for g, _ in mem), reverse=True)
                worst = max(mem, key=lambda x: x[0])
                print(f'MEASURED {kind} memory: largest {worst[0]:.2f} GiB ({worst[1]["line"]} {worst[1]["variant"]}); '
                      f'the 8 largest side by side: {sum(top[:8]):.1f} GiB of {a.mem_gib:.0f} GiB')
        else:
            ratios[kind] = ratios.get('train', 1.0) if kind == 'diag' else 1.0
            print(f'no finished {kind} step: ratio taken as {ratios[kind]:.2f} (the train ratio for diag, else 1.0)')
    if a.verbose:
        for r in done:
            print(f"  {r['line']:7s} {r['variant']:18s} {r['kind']:5s} {r['m']['s']:8.0f} s  expected {r['expected']:7.0f}  x{r['m']['s'] / r['expected']:.2f}")

    # projection of the rest
    rest_core_s = sum(r['expected'] * ratios[r['kind']] * r['threads'] for r in todo)
    rest_h = rest_core_s / 3600 / a.cores * a.overhead
    print(f'PROJECTED rest: {len(todo)} steps, {rest_core_s / 3600:.2f} core hours -> {rest_h:.2f} machine hours '
          f'(core hours / {a.cores} x {a.overhead})')
    if a.split:
        alloc = {e.split(':')[0]: int(e.split(':')[1]) for e in a.split.split()}
        longest = 0.0
        for c, cpus in alloc.items():
            core_s = sum(r['expected'] * ratios[r['kind']] * r['threads'] for r in todo if r['cond'] == c)
            h = core_s / cpus / 3600
            longest = max(longest, h)
            print(f'  condition {c}: {core_s / 3600:.2f} core hours left on {cpus} cores -> {h:.2f} h if the cores stay full')
        print(f'PROJECTED longest condition run: {longest:.2f} h; the larger of the two bounds is used')
        rest_h = max(rest_h, longest)

    progress = sorted(a.results.glob('progress.txt')) + sorted(a.results.glob('*/progress.txt'))
    elapsed = instance_hours(progress)
    done_core_h = sum(r['m']['s'] * (r['m']['threads'] or r['threads']) for r in done) / 3600
    if elapsed is not None:
        spent_h, tag = elapsed, 'MEASURED (progress stamps, JOB_START to the last stamp)'
        setup = 0.0
    else:
        spent_h, tag = done_core_h / a.cores * a.overhead, 'PROJECTED from the finished steps by the rule (no progress stamps)'
        setup = a.setup_hours if not done else 0.0
        if done:
            spent_h += a.setup_hours
    spent = a.spent_before + spent_h * a.price
    rest = (rest_h + setup) * a.price
    total = spent + rest
    print(f'spent so far: {a.spent_before:.2f} USD before + {spent_h:.2f} h x {a.price} = {spent:.2f} USD   [{tag}]')
    print(f'rest        : ({rest_h:.2f} + {setup:.2f} setup) h x {a.price} = {rest:.2f} USD   [PROJECTED]')
    print(f'total       : {spent:.2f} + {rest:.2f} = {total:.2f} USD against the ceiling {a.ceiling:.2f} USD: '
          f'{"ABOVE the ceiling: stop and report" if total > a.ceiling else "below the ceiling"}')
    sys.exit(1 if total > a.ceiling else 0)


if __name__ == '__main__':
    main()
