"""Cross both preflop components on the independent high-count continuation."""
from argparse import ArgumentParser
from math import isclose
from pathlib import Path
from statistics import mean

from rfi_fit import HIGH, PLANS, METHODS, checksum, cohort, high_bank, load, panel, read_pair, replay, write
from seat_guard import hybrid


def split(v):
    a, ab, ba, b = v
    hero = ((ba-a)+(b-ab))/2
    blinds = ((ab-a)+(b-ba))/2
    if not isclose(hero+blinds,b-a,abs_tol=1e-12):
        raise ValueError('inconsistent component sum')
    return dict(values=v,hero=hero,blinds=blinds,interaction=b-ab-ba+a)


def contrast(group,method):
    scores = [r['scores'][method] for r in group]
    credit = split([s['signed'] for s in scores])
    hands = []
    for rows in zip(*(r['hands'] for r in group),strict=True):
        first = rows[0]
        if any(any(h[k]!=first[k] for k in ('seat','hand','weight')) for h in rows):
            raise ValueError('changed selection')
        values = [h['values'][method] for h in rows]
        hands.append(dict(hand=first['hand'], weight=first['weight'], **split(list(map(mean,values))),
                          draws=[split(list(run)) for run in zip(*values,strict=True)]))
    for key in ('hero','blinds','interaction'):
        if abs(credit[key]-sum(h['weight']*h[key] for h in hands)/sum(h['weight'] for h in hands))>1e-10:
            raise ValueError('inconsistent hand contribution')
    return dict(**credit,hands=hands,conv=[s['conv'] for s in scores],held=[s['held'] for s in scores],
                absolute=[s['absolute'] for s in scores])


def run(a):
    records = a.records/'rfi-fit.json'
    endpoints = [r for r in load(records) if r['code']=='U' and r['boards']==1024]
    if [x['seed'] for x in endpoints]!=[853,857] or any(x['bank']!=211 or x['draws']!=[HIGH,HIGH+1] for x in endpoints):
        raise ValueError('wrong endpoint scores')
    bank,_ = high_bank(a)
    base = load(a.records/'balance-deep-U.json')
    root = a.study/'study202'
    files = [a.study/PLANS['U'][0].format(g)/'pf-all.json' for g in 'ab']
    if [checksum(p) for p in files]!=[t['before'] for t in base['training']]:
        raise ValueError('different PF sources')
    crossed = [root/'ab.json',root/'ba.json']
    if a.generate:
        binary, cache = a.generate
        for i,path in enumerate(crossed):
            hybrid(files[i],files[1-i],[0],path)
        out=root/'cross'
        write(out/'prices.json',replay(binary,cache,bank,out,crossed,seed=HIGH))
    profiles = [load(f)['nodes'] for f in [*files,*crossed]]
    for x,y,ab,ba in zip(*profiles,strict=True):
        if (any(x[k]!=y[k] for k in ('actor','actions','path')) or
                (ab,ba)!=((x,y) if x['actor']==0 else (y,x))):
            raise ValueError('changed action or strategy')
    fixed = [cohort(f,'raise-to:3') for f in files]
    union = {0:([],fixed[0][0][1] | fixed[1][0][1])}
    pairs = [read_pair(a,'study202/cross',HIGH,'U',base,checksum(f),union) for f in crossed]
    result = dict(source=checksum(records),profiles=list(map(checksum,crossed)),files=[[q['file'] for q in pair] for pair in pairs],
                  order=['853/853','853/857','857/853','857/857'],groups={})
    for i,sel in enumerate(fixed):
        groups = [endpoints[0]['other' if i else 'own']]
        for pair in pairs:
            groups.append(panel(pair,[[pair[1]],[pair[0]]],sel))
        groups.append(endpoints[1]['own' if i else 'other'])
        key = str(endpoints[i]['seed'])
        result['groups'][key] = {k:contrast(groups,k) for k in METHODS}
        for k in ('unit','current'):
            r = result['groups'][key][k]
            print(key,k,[round(x,6) for x in r['values']],*(round(r[z],6) for z in ('hero','blinds','interaction')),
                  'NC',[round(x,5) for x in r['conv']],'Held',[round(x,5) for x in r['held']])
    dest = a.records/'rfi-fit-cross.json'
    if a.check:
        if load(dest)!=result:
            raise ValueError('different cross result')
    else:
        write(dest,result)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('--generate',nargs=2,type=Path,metavar=('BINARY','CACHE'))
    p.add_argument('--check',action='store_true')
    run(p.parse_args())
