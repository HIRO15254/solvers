"""Compare old, still-mixed and newly mixed RFI hands at the longer clock."""
import argparse
from math import fsum, isclose
from pathlib import Path
from statistics import mean

from ordered_train import GAMES_TRAIN, load, write
from screen import checksum
from transfer_loss import price_rows
from transfer_scores import cohort, measure


def split(before, after, prices):
    old, new = prices
    out = []
    weight = fsum(w for _, weights in before.values() for w in weights.values())
    for seat, (path, weights) in before.items():
        a, b = old[seat], new[seat]
        if after[seat][0] != path or a['actions'] != b['actions']:
            raise ValueError('different RFI menu')
        for i, w in weights.items():
            p, q = a['probabilities'][i][1], b['probabilities'][i][1]
            d, e = (r['ev'][i][1]-r['ev'][i][0] for r in (a,b))
            # Symmetric attribution: average over changing probability or quote first.
            policy = (p-q)*(d+e)/2
            first, last = max(d,0)-p*d, max(e,0)-q*e
            quote = max(e,0)-max(d,0)-(p+q)*(e-d)/2
            if not isclose(first+policy+quote,last,abs_tol=1e-12):
                raise ValueError('unbalanced attribution')
            stays = i in after[seat][1]
            out.append((w/weight, stays, abs(d), abs(e), first, policy, quote, last, q-p, e-d))
    def total(j, keep=None):
        return fsum(r[0]*r[j] for r in out if keep is None or r[1] == keep)
    return dict(retained=total(1), stayed=total(3,True)-total(2,True), exited=total(3,False)-total(2,False),
                old_loss=total(4), policy=total(5), quote=total(6), loss=total(7),
                open_shift=total(8), sign_shift=total(9))


def panel(early,late,code,tag):
    source = late/code/f'{tag}.json'
    result = load(source)
    opening = f'raise-to:{GAMES_TRAIN[code].opening}'
    data = []
    for idx,g in enumerate('ab'):
        files = [early/code/f'{g}-all'/'pf-all.json',late/code/g/'pf-clock.json']
        if [checksum(p) for p in files] != result['bank']['profiles'][2*idx:2*idx+2]:
            raise ValueError('profile changed')
        fixed, current = (cohort(p,opening) for p in files)
        for draw in range(result['bank']['eval_seed'],result['bank']['eval_seed']+2):
            prices = [price_rows(late/code/tag/f'control{idx*2+k}-all-{draw}.jsonl.zst') for k in range(2)]
            old, new = (measure(p,fixed) for p in prices)
            for mode, rec in zip(('all','expand'),(old,new),strict=True):
                ref, = (r for r in result['paired'][mode] if r['learner']==idx and r['draw']==draw)
                if any(ref[k] != rec[k] for k in ('absolute','signed','bias')):
                    raise ValueError('fixed prices changed')
            parts = split(fixed,current,prices)
            if not isclose(parts['stayed']+parts['exited'],new['absolute']-old['absolute'],abs_tol=1e-12):
                raise ValueError('incomplete partition')
            if not isclose(parts['sign_shift'],new['signed']-old['signed'],abs_tol=1e-12):
                raise ValueError('changed weighting')
            for key,p in zip(('new_on_old','new_on_new'),prices,strict=True):
                row = measure(p,current)
                parts.update({key+'_'+k:row[k] for k in ('absolute','signed','bias')})
            seat = {s:split({s:fixed[s]},current,prices) for s in fixed}
            data.append(dict(learner=idx,draw=draw,seat=seat,values=parts))
    summary = {k:mean(r['values'][k] for r in data) for k in data[0]['values']}
    print(code,tag,{k:round(v,6) for k,v in summary.items()})
    return dict(source=checksum(source),summary=summary,paired=data)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('early','late','output'):
        p.add_argument(k,type=Path)
    a=p.parse_args()
    write(a.output,{f'{c}-{t}':panel(a.early,a.late,c,t) for c,t in [('A','base'),('A','dense'),('B','base')]})
