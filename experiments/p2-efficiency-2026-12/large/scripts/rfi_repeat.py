"""Separate board noise from persistent action-EV gaps without running more training."""
import argparse
import json
from pathlib import Path

import numpy as np

from planes_check import cohort
from screen import checksum
from sync_report import rfi_rows


def measures(x,w):
    # Rows are disjoint draws, columns the same fixed hands. Products always
    # use different draws. Never truncate a negative cross estimate to zero.
    w=w/w.sum()
    k=len(x)
    m=x.mean(axis=0)
    mse=float((x*x@w).mean())
    repeat=float(((x.sum(axis=0)**2-(x*x).sum(axis=0))@w)/(k*(k-1)))
    noise=float(x.var(axis=0,ddof=1)@w)
    if not np.isclose(mse,repeat+noise,rtol=1e-12,atol=1e-14):
        raise ValueError('inconsistent board decomposition')
    return dict(classes=len(w), signed=float(m@w),absolute=float((abs(x)@w).mean()),
                pooled_absolute=float(abs(m)@w),ms=mse,repeat=repeat,noise=noise,
                signed_per_draw=(x@w).tolist())


def run(root,end,joint,n,g):
    name=f'{g}{n}-ref'
    fixed=cohort(root,name,'all')
    pf=checksum(root/name/'pf-all.json')
    i=2*int(g=='b')
    hands=[(seat,a,c,w) for seat,(_,a,weights) in fixed.items() for c,w in weights.items()]
    weights=np.array([w for *_,w in hands])
    training=rfi_rows(root/name/'training.jsonl.zst')
    trend={}
    for s,(path,a,cards) in fixed.items():
        row=training[s]
        if tuple(row['path'])!=path or row['actions'][a]!='raise-to:3':
            raise ValueError('misaligned training records')
        w=np.array(list(cards.values()))
        w/=w.sum()
        def prices(key):
            x=np.array(row[key])[list(cards)]
            return x[:,a]-x[:,1-a]
        recent=prices('recent_ev')
        trend[s]=dict(all=float(w@prices('all_ev')),recent=float(w@recent),
                      positive_recent=float(w@(recent>0)),ahead=float(w@(prices('dcfr')>0)))
    panels={}
    means=[]
    for bank in ('frozen','dense'):
        first=end/f'{bank}{n}-handoff'
        second=joint/str(n)/bank
        before=json.loads((first/'result.json').read_bytes())
        after=json.loads((second.parent/'result.json').read_bytes())['banks'][bank]
        if any(before[key]!=after[key] for key in ('binary','sha256','eval_boards','threads','bank')):
            raise ValueError('changed bank')
        prices={}
        for source,meta in ((first,before),(second,after)):
            if meta['profiles'][i]!=pf or meta['eval_boards']!=32:
                raise ValueError('different PF or sample size')
            for seed in (meta['eval_seed'],meta['eval_seed']+1):
                file=source/f'control{i}-all-{seed}.jsonl.zst'
                r=rfi_rows(file)
                if seed in prices or set(r)!=set(fixed):
                    raise ValueError('repeated draw or missing seat')
                for seat,(path,a,_) in fixed.items():
                    if tuple(r[seat]['path'])!=path or r[seat]['actions'][a]!='raise-to:3':
                        raise ValueError('changed RFI decision')
                prices[seed]=[r[s]['ev'][c][a]-r[s]['ev'][c][1-a] for s,a,c,_ in hands]
        x=np.array(list(prices.values()))
        seats={}
        for seat in fixed:
            mask=np.array([s==seat for s,*_ in hands]); seats[seat]=measures(x[:,mask],weights[mask])
        panels[bank]=dict(seeds=list(prices),continuation=before['sha256'],seats=seats,all=measures(x,weights))
        means.append(x.mean(axis=0))
    return dict(profile=pf,training=trend,panels=panels,
                cross_bank_product=float((means[0]*means[1])@weights/weights.sum()))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('root','end','joint','out'):
        p.add_argument(key,type=Path)
    a=p.parse_args()
    data={f'{g}{n}':run(a.root,a.end,a.joint,n,g) for n in (3,4) for g in 'ab'}
    a.out.write_text(json.dumps(data,indent=1,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':
    main()
