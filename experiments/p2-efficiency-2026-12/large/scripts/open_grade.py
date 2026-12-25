"""Reprice PF openings under independent continuations, retaining control and cross-seed hands."""
import argparse
import json
from pathlib import Path
from statistics import mean

from bank_replay import replay
from open_run import CLOCKS, schedule, treatments
from planes_check import cohort, gaps
from sync_report import compact, rfi_rows, trial, weighted


def accuracy(path,fixed):
    rows=rfi_rows(path)
    result={}
    for s,(p,a,w) in fixed.items():
        row=rows[s]
        if tuple(row['path'])!=p or row['actions'][a]!='raise-to:3':
            raise ValueError('different RFI menu')
        delta=[row['ev'][c][a]-row['ev'][c][1-a] for c in w]
        raised=[row['probabilities'][c][a] for c in w]
        result[s]=dict(classes=len(w),mass=sum(w.values()),signed=weighted(delta,w.values()),
                       absolute=weighted(list(map(abs,delta)),w.values()),raise_rate=weighted(raised,w.values()),
                       loss=weighted([max(d,0)-d*q for d,q in zip(delta,raised,strict=True)],w.values()))
    return result


def run(binary,cache,banks,root,out,n,revisit,holdout):
    arms=treatments(revisit)
    steps,seconds,seeds=schedule(n,holdout)
    records={}
    sets={}
    for g in 'ab':
        name=f'{g}{n}-ref'
        for policy in ('all','clock'):
            sets[g,policy]=cohort(root,name,policy)
        for arm,code in arms.items():
            key=f'{g}{n}-{arm}'
            r=compact(trial(root/key))
            records[key]=r
            if (r['arm']!=code or r['seed']!=seeds[g=='b'] or r['steps']!=steps or
                    not r['clock']['seconds']<=seconds==r['clock']['budget']<r['over']['seconds'] or
                    r['clock']['step']+1!=r['over']['step'] or
                    any(r[k]!=records[name][k] for k in ('config','binary','prefix','threads'))):
                raise ValueError('mismatched runs')
            if arm!='ref':
                r['hits']=json.loads((root/key/'hits.json').read_bytes())
            r['own']=[accuracy(root/key/f'all-all-{j}.jsonl.zst',sets[g,'all']) for j in (20171,20172)]
    result=dict(training=records,banks={})
    cases=[(g,arm,policy) for policy in ('all','clock') for g in 'ab' for arm in arms]
    paths=[root/f'{g}{n}-{arm}'/f'pf-{policy}.json' for g,arm,policy in cases]
    for kind,seed in [('frozen',36251),('dense',36351)]:
        if holdout:
            seed+=1000
        dest=out/str(n)/kind
        report=replay(binary,cache,banks/f'{kind}{n}-handoff',dest,paths,seed=seed)
        scores=report.pop('scores')
        if report['eval_boards']!=32:
            raise ValueError('wrong independent sample size')
        pairs={}
        for i,(g,arm,policy) in enumerate(cases):
            rows=[]
            fixed=sets[g,policy]
            cross=sets['b' if g=='a' else 'a','all']
            for score in scores[2*i:2*i+2]:
                e=score['eval']
                price=dest/f"{score['name']}-{score['seed']}.jsonl.zst"
                gains={p['seat']:p['gain'] for p in e['seats']}
                if len(gains)!=n or abs(sum(gains.values())-e['nash_conv'])>1e-10:
                    raise ValueError('invalid NashConv')
                seat=accuracy(price,fixed)
                measure=gaps(price,fixed)
                if any(seat[s]['signed']!=x for s,x in measure['by_seat'].items()):
                    raise ValueError('inconsistent price')
                rows.append(dict(seed=score['seed'],conv=e['nash_conv']/n,held=e['held_nash_conv']/n,
                                 worst=max(gains.values()),gains=gains,seat=seat,other=accuracy(price,cross),
                                 independent=gaps(price,cross),**measure))
            pairs[f'{g}-{arm}/{policy}']=rows
        report['paired']=pairs
        result['banks'][kind]=report
        for policy in ('all','clock'):
            for arm in arms:
                samples=[item for g in 'ab' for item in pairs[f'{g}-{arm}/{policy}']]
                print(n,kind,arm,policy,[round(mean(t[k] for t in samples),5)
                      for k in ('conv','held','worst','absolute','signed','seat_bias')],flush=True)
    (out/str(n)/'result.json').write_text(json.dumps(result,indent=1,allow_nan=False)+'\n',encoding='utf-8')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('binary','cache','banks','root','out'):
        p.add_argument(name,type=Path)
    p.add_argument('n',type=int,choices=CLOCKS)
    p.add_argument('--revisit',action='store_true')
    p.add_argument('--holdout',action='store_true')
    run(**vars(p.parse_args()))


if __name__=='__main__':
    main()
