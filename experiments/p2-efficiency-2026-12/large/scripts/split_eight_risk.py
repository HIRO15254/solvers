"""Screen 8-max simultaneous-profile risk. Calibrated forecasts, not a held-out solve."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

import numpy as np

from compare import CLASSES, COMBOS
from ordered_train import load, write
from screen import checksum
from split_eight import SOURCES, sources
from sync_report import weighted


SEATS = (3,4,5,6,7,0)
MODES = ('base','fixed','bounded','split','all','predicted')


def panel(raw):
    result = {}
    for seat, opens, _ in raw['stored']:
        if seat in result or len(opens)!=169 or not all(0<=p<=1 for p in opens):
            raise ValueError('bad selector')
        w = {c:COMBOS[c]*p*(1-p) for c,p in enumerate(opens) if .1<=p<=.9}
        if not w:
            raise ValueError('empty fixed seat')
        result[seat] = w
    if set(result)!=set(SEATS):
        raise ValueError('missing non-blind')
    return result


def metric(data,cohort):
    seats = {}
    for seat,row in cohort.items():
        gaps = [data[seat][i] for i in row]
        seats[seat] = dict(weight=sum(row.values()),absolute=weighted(map(abs,gaps),row.values()),
                           signed=weighted(gaps,row.values()))
    mass = [v['weight'] for v in seats.values()]
    summary = dict(seat=seats,absolute=weighted([v['absolute'] for v in seats.values()],mass),
                   signed=weighted([v['signed'] for v in seats.values()],mass),
                   bias=weighted([abs(v['signed']) for v in seats.values()],mass))
    weights = [(w,data[s][i]) for s,row in cohort.items() for i,w in row.items()]
    total = sum(w for w,_ in weights)
    summary['positive'] = sum(w for w,gap in weights if gap>0)/total
    for name, op in [('absolute',abs),('signed',float)]:
        direct = sum(w*op(gap) for w,gap in weights)/total
        if abs(summary[name]-direct)>1e-12:
            raise ValueError('class and seat totals disagree')
    return summary


def collect(d,records):
    previous = records/'split-eight.json'
    prior = load(previous)
    inputs = {t:d/'study172'/t/'predicted.json' for t in SOURCES}
    raw = {t:load(f) for t,f in inputs.items()}
    selectors = {t:panel(v) for t,v in raw.items()}
    hands = {t:{s:{CLASSES[i]:w for i,w in row.items()} for s,row in sel.items()} for t,sel in selectors.items()}
    result = {}
    for t,r in raw.items():
        _,ref,bank = sources(d,t)
        src = prior['source'][t]
        prices = prior['banks'][t]
        if checksum(ref)!=src['end'] or checksum(d/'study171'/f'{t}.json')!=src['corrected'] or checksum(bank/'solution.mwsol')!=prices['evidence']['solution']:
            raise ValueError('changed archived input')
        target, = r['targets']
        old = np.asarray(r['gaps'])
        if r['error']>1e-10 or old.shape!=(8,) or not np.isfinite(old).all():
            raise ValueError('unverified anchor')
        np.testing.assert_allclose(old,[v['stored'] for v in prices['checks']],rtol=0,atol=1e-8)
        np.testing.assert_allclose(old-target['fixed'],prices['pairs'][t]['seat'],rtol=0,atol=1e-9)
        original = np.array([row[2] for row in r['stored']])
        if original.shape!=(6,169):
            raise ValueError('wrong RFI panel size')
        error = float(abs(original-np.asarray(r['original'])).max())
        if error>1e-9:
            raise ValueError('unmatched action values')
        modes = {}
        for mode in MODES:
            gains = old if mode=='base' else np.asarray(target[mode])
            gap = original if mode=='base' else np.asarray(target['rfi'][mode])
            if gap.shape!=original.shape or not np.isfinite(gap).all() or gains.shape!=(8,) or not np.isfinite(gains).all() or gains.min() < -1e-9:
                raise ValueError('invalid calibrated prices')
            data = {s:gap[i].tolist() for i,(s,_,_) in enumerate(r['stored'])}
            fixed = {k:metric(data,sel) for k,sel in selectors.items()}
            modes[mode] = dict(conv=mean(gains),delta=mean(gains-old),changed=(gains-old).tolist(),
                               lower=int((gains<old).sum()),cohorts=fixed)
            print(t,mode,*(round(x,8) for x in (mean(gains),mean(gains-old))),int((gains<old).sum()),
                  [[round(c[k],7) for k in ('absolute','bias','signed','positive')] for c in fixed.values()])
        result[t] = dict(source=checksum(inputs[t]),rfi_error=error,edge_error=r['error'],seconds=target['seconds'],
                         seats=prices['seats'],modes=modes)
    return dict(previous=checksum(previous),reader=checksum(d/'split172.exe'),hands=hands,profiles=result)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('--check',action='store_true')
    a = p.parse_args()
    obj = collect(a.study,a.records)
    path = a.records/'split-eight-risk.json'
    if not a.check:
        write(path,obj)
    else:
        import json
        if load(path)!=json.loads(json.dumps(obj,allow_nan=False)):
            raise ValueError('inconsistent receipt')
