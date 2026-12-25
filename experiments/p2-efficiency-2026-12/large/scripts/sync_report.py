"""Read completed local experiments; no solver calls and no Wizard data."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
from statistics import mean, median

import zstandard
from compare import COMBOS
from id_pairs import SPOTS, summarize
from screen import checksum, movement


def rows(path):
    with zstandard.open(path, 'rt', encoding='utf-8') as f:
        for line in f:
            yield json.loads(line)


def opener(row):
    return all(x == 'fold' for x in row['path']) and 'fold' in row['actions']


def rfi_rows(path):
    return {r['actor']: r for r in rows(path) if opener(r)}


def weighted(xs, w):
    total = sum(w)
    return sum(x * y for x, y in zip(xs, w, strict=True)) / total if total else None


def rfi(tracked, baseline, current):
    # The fixed rows and the current expression must never quietly select different classes.
    if not tracked.keys() == baseline.keys() == current.keys():
        raise ValueError('missing first-in judgment')
    result = defaultdict(list)
    for p, row in current.items():
        actions = row['actions']
        if actions != baseline[p]['actions'] or actions != tracked[p]['actions'] or sorted(actions) != ['fold', 'raise-to:3']:
            raise ValueError('not the matched one-size open')
        a = actions.index('raise-to:3')
        b = 1 - a
        for c, combos in enumerate(COMBOS):
            freq = row['probabilities'][c][a]
            orig = baseline[p]['probabilities'][c][a]
            result['weight'].append(combos * freq * (1 - freq))
            result['fixed'].append(combos * orig * (1 - orig))
            prices = row['ev'][c]
            if prices is None or row['reach'][c] <= 0:
                raise ValueError('undefined RFI EV; do not impute it')
            gap = prices[a] - prices[b]
            result['gap'].append(gap)
            if 0.1 <= freq <= 0.9:
                result['mixed'].append(abs(gap))
            if 0.1 <= orig <= 0.9:
                result['fixed_mixed'].append(abs(gap))
            for key in ('all_ev', 'recent_ev', 'all_regret', 'recent_regret', 'dcfr'):
                v = tracked[p][key][c]
                if key.endswith('ev') and (v[a] is None or v[b] is None):
                    raise ValueError('undefined training price')
                result[key].append(v[a] - v[b])
    return result


def measure(source, current, other, seats, by_pair):
    info = summarize(rows(source), seats)
    if by_pair:
        by_pair.write(json.dumps(info, allow_nan=False) + '\n')
    flat = {k: {m:v for m,v in info[k].items() if m != 'by_size'} for k in SPOTS}
    gap = current['gap']
    fixed = current['fixed']
    for k, vals in [('signed', gap), ('absolute', list(map(abs,gap)))]:
        v = weighted(vals, current['weight'])
        if not (v == flat['rfi'][k] or math.isclose(v,flat['rfi'][k],abs_tol=1e-11)):
            raise ValueError('independent RFI tally disagrees')
    flat['rfi'].update(median=median(current['mixed']) if current['mixed'] else None,
                       fixed_median=median(current['fixed_mixed']) if current['fixed_mixed'] else None,
                       fixed_signed=weighted(gap, fixed), fixed_absolute=weighted(list(map(abs,gap)),fixed),
                       fixed_board_delta=weighted([abs(x-y) for x,y in zip(gap,other['gap'],strict=True)], fixed))
    return flat, {seat: {k:spot[k] for k in ('signed','absolute','mixed','positive')} for seat, group in info['by_seat'].items()
                  if (spot := group['rfi'])['weight']}


def trial(directory, by_pair=None):
    case = json.loads((directory / 'trial.json').read_text(encoding='utf-8'))
    if case['config'] != checksum(directory / 'input.toml') or case['case'] != directory.name:
        raise ValueError('wrong trial source')
    trained = rfi_rows(directory / 'training.jsonl.zst')
    ordered = {}
    for s in case.pop('scores'):
        ordered.setdefault(s['name'], []).append(s)
    baseline = rfi_rows(directory / f"all-all-{case['eval_seed']}.jsonl.zst")
    if len(baseline) != case['seats']-2:
        raise ValueError('incomplete first-in coverage')
    results = {}
    for name, scores in ordered.items():
        sources = [directory / f"{name}-{s['seed']}.jsonl.zst" for s in scores]
        active = [rfi(trained, baseline, rfi_rows(path)) for path in sources]
        if len(active) != 2 or active[0]['weight'] != active[1]['weight']:
            raise ValueError('not a matched pair')
        if name == 'all-all':
            a = active[0]
            case['training'] = {k:weighted(a[k], a['fixed']) for k in ('all_ev','recent_ev')}
            for k in ('all_regret', 'recent_regret', 'dcfr'):
                case['training'][k+'_positive_mass'] = weighted([x>0 for x in a[k]],a['fixed'])
        values = []
        for i,s in enumerate(scores):
            info, seats = measure(sources[i], active[i], active[1-i], case['seats'], by_pair)
            e = s['eval']
            values.append(dict(conv=e['nash_conv']/case['seats'],held=e['held_nash_conv']/case['seats'],
                               worst=max(p['gain'] for p in e['seats']),pairs=info,by_seat=seats))
        label = name
        if name.startswith('control'):
            index = int(name.split('-')[0][7:])
            label = '/'.join(case['compare'][index])
        results[label] = values
    case['scores'] = results
    case['hu_coverage'] = {}
    for line in (directory/'stderr.log').read_text(encoding='utf-8').splitlines():
        if line.startswith('SYNC_VISITS '):
            _,kind,empty,total=line.split()
            case['hu_coverage'][kind]=[int(empty),int(total)]
        elif line.startswith('SYNC_CLOCK '):
            _,step,t,budget=line.split()
            case['clock']=dict(step=int(step),seconds=float(t),budget=float(budget))
        elif line.startswith('SYNC_OVER '):
            _,step,t=line.split()
            case['over']=dict(step=int(step),seconds=float(t))
    return case


def compact(case):
    scores = {}
    for name, values in case['scores'].items():
        def pair(fn):
            return [round(x,7) if (x:=fn(s)) is not None else None for s in values]
        r = {k:pair(lambda s:s[k]) for k in ('conv','held','worst')}
        for k in ('signed','absolute','median','fixed_signed','fixed_absolute','fixed_median','fixed_board_delta','positive','noise'):
            r[k] = pair(lambda s:s['pairs']['rfi'][k])
        r['mixed'] = values[0]['pairs']['rfi']['mixed']
        r['by_seat'] = {p:pair(lambda s:s['by_seat'][p]['signed']) for p in values[0]['by_seat']}
        r['other'] = {spot:{k:pair(lambda s:s['pairs'][spot][k]) for k in ('signed','absolute','pure_reversals')}
                      for spot in SPOTS if spot != 'rfi'}
        scores[name] = r
    return {**case, 'scores':scores}


def report(root, cases, details):
    result = {}
    for name in cases:
        folder=root/name
        if details:
            with zstandard.open(folder/'pairs.jsonl.zst','wt',encoding='utf-8') as out:
                rec=trial(folder,out)
        else:
            rec=trial(folder)
        summary=compact(rec)
        reference=folder/'pf-all.json'
        summary['distance']={}
        for label in rec['compare']:
            arm, policy=label
            summary['distance']['/'.join(label)]=movement(reference,root/arm/f'pf-{policy}.json')
        for policy in ('recent','adaptive','stable'):
            if (folder/f'pf-{policy}.json').is_file():
                summary['distance'][policy]=movement(reference,folder/f'pf-{policy}.json')
        result[name]=summary
        for key,r in summary['scores'].items():
            def m(k):
                return f'{mean(r[k]):+.5f}' if None not in r[k] else 'n/a'
            print(name,key,*map(m,('conv','held','signed','absolute','median','fixed_signed','fixed_board_delta')),r['mixed'],flush=True)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('cases',nargs='+')
    parser.add_argument('--details',action='store_true')
    args=parser.parse_args()
    data=report(args.root,args.cases,args.details)
    args.out.write_text(json.dumps(data,allow_nan=False,indent=1)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
