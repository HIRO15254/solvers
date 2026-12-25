"""Compare blind-only early discount vs its own control at equal time and equal iterations."""
import argparse
import json
from pathlib import Path
from statistics import mean

from bank_replay import replay
from blind_run import ARMS, variants
from compare import COMBOS
from handoff_run import CLOCKS, SEEDS
from planes_check import cohort, gaps
from sync_report import compact, rows, trial, weighted


def checks(path, n):
    start = ('fold',)*(n-2)
    expected = {start:1, start+('check',):2}
    result = {}
    for r in rows(path):
        key = tuple(r['path'])
        if key not in expected:
            continue
        if expected[key]!=r['actor'] or r['actions']!=['check','raise-to:3'] or r['actor'] in result:
            raise ValueError('unexpected blind menu')
        result[r['actor']] = r
    if result.keys()!={1,2}:
        raise ValueError('missing check option')
    return result


def blind_metrics(fixed, current):
    result = {}
    for p,r in fixed.items():
        other = current[p]
        weights, delta = [], []
        for i,hands in enumerate(COMBOS):
            check,raise_ = r['probabilities'][i]
            if .1<=raise_<=.9 and r['reach'][i]>0:
                if other['reach'][i]<=0 or other['ev'][i] is None:
                    raise ValueError('undefined fixed blind action EV')
                weights.append(hands*r['reach'][i]*check*raise_)
                delta.append(other['ev'][i][1]-other['ev'][i][0])
        if not weights:
            raise ValueError('empty blind mix')
        result[p] = dict(count=len(weights),signed=weighted(delta,weights),absolute=weighted(list(map(abs,delta)),weights))
    return result


def grade(binary,cache,original,root,out,n,split):
    arms = variants(split)
    cases = [(policy,g,arm) for policy in ('all','clock') for g in 'ab' for arm in arms]
    control = {(policy,g):i for i,(policy,g,arm) in enumerate(cases) if arm=='ref'}
    sources = [root/f'{g}{n}-{arm}' for _,g,arm in cases]
    records = {p.name:compact(trial(p)) for p in dict.fromkeys(sources)}
    steps,budget = CLOCKS[n]
    for name,r in records.items():
        base = records[name[0]+str(n)+'-ref']
        cut, over = r['clock'],r['over']
        if (r['steps']!=steps or r['seed']!=SEEDS[n][name[0]=='b'] or
                r['arm']!=ARMS[name.split('-')[1]] or
                not cut['seconds']<=cut['budget']==budget<over['seconds'] or cut['step']+1!=over['step'] or
                any(r[k]!=base[k] for k in ('binary','prefix','config','threads'))):
            raise ValueError('unpaired inputs or invalid clock')
    paths = [p/f'pf-{policy}.json' for p,(policy,_,_) in zip(sources,cases,strict=True)]
    output = dict(training=records, banks={})
    for kind,seed in [('frozen',35251),('dense',35351)]:
        bank = original/f'{kind}{n}-handoff'
        dest = out/str(n)/kind
        data = replay(binary,cache,bank,dest,paths,seed=seed)
        scores = data.pop('scores')
        paired = {}
        def price(i,j):
            return dest/f'control{i}-all-{seed+j}.jsonl.zst'
        anchors = {(policy,g,j):checks(price(idx,j),n)
                   for (policy,g),idx in control.items() for j in range(2)}
        for i,(policy,g,arm) in enumerate(cases):
            ref = f'{g}{n}-ref'
            fixed = cohort(root,ref,policy)
            prices = []
            for j,s in enumerate(scores[2*i:2*i+2]):
                e = s['eval']
                file = price(i,j)
                if s['name']!=f'control{i}-all' or s['seed']!=seed+j:
                    raise ValueError('misaligned board price')
                gaps_rfi = gaps(file,fixed)
                if policy=='all' and arm!='ref':
                    reference = paired[g+'-ref/all'][j]
                    if any(reference[key]!=value for key,value in gaps_rfi.items()):
                        raise ValueError('RFI price drift at equal iterations')
                current = checks(file,n) if arm!='ref' else anchors[policy,g,j]
                blinds = blind_metrics(anchors[policy,g,j],current)
                gains = {x['seat']:x['gain'] for x in e['seats']}
                if len(gains)!=n or abs(sum(gains.values())-e['nash_conv'])>1e-10:
                    raise ValueError('inconsistent seat gains')
                prices.append(dict(conv=e['nash_conv']/n,held=e['held_nash_conv']/n,worst=max(gains.values()),
                                   gains=gains,blinds=blinds,**gaps_rfi))
                if split:
                    other = 'a' if g=='b' else 'b'
                    prices[-1]['other_blinds']=blind_metrics(anchors['all',other,j],current)
            paired[f'{g}-{arm}/{policy}'] = prices
        data['paired']=paired
        output['banks'][kind]=data
        for policy in ('all','clock'):
            for arm in arms:
                parts = [s for g in 'ab' for s in paired[f'{g}-{arm}/{policy}']]
                print(n,kind,policy,arm,[round(mean(s[k] for s in parts),5) for k in ('conv','held','absolute','signed')],
                      [round(mean(s['blinds'][p]['absolute'] for s in parts),5) for p in (1,2)],flush=True)
    (out/str(n)/'result.json').write_text(json.dumps(output,indent=1,allow_nan=False)+'\n',encoding='utf-8')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('binary','cache','original','root','out'):
        p.add_argument(key,type=Path)
    p.add_argument('n',type=int,choices=CLOCKS)
    p.add_argument('--split',action='store_true')
    grade(**vars(p.parse_args()))


if __name__=='__main__':
    main()
