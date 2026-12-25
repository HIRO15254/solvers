"""Distinguish actual root decisions from zero-gap tests, without selecting hands on the treatment."""
from argparse import ArgumentParser
from collections import defaultdict
from math import fsum
from pathlib import Path
from statistics import mean

from paired_bank import original_price,load,write,checksum,cohort,paths,rfi_rows,MODES,DRAWS


def read_prices(a,c,source,original,label,i,m):
    rows=[]
    for j in range(2):
        draw=source['draw']+j
        if label=='regular':
            p=original_price(a.study,c,original,m,i,draw)
        else:
            p=a.study/'study187'/c/'bank'/f'control{3*i+MODES.index(m)}-all-{draw}.jsonl.zst'
        rec=source[label][m][2*i+j]
        if rec['learner']!=i or rec['draw']!=draw or rec['prices']!=checksum(p):
            raise ValueError('different decision input')
        rows.append(rfi_rows(p))
    return rows


def samples(rows,s,h,path,opening):
    a,b=[r[s] for r in rows]
    if (a['path']!=path or a['actions']!=['fold',opening] or a['reach'][h]<=0 or
            any(a[k]!=b[k] for k in ('actions','path','reach','probabilities'))):
        raise ValueError('different RFI or unreachable hand')
    p=a['probabilities'][h][1]
    return p,[row['ev'][h][1]-row['ev'][h][0] for row in (a,b)]


def pair(p,x,q,y):
    # Compare on the other draw. Use the same two training-independent draws in both arms.
    def evaluate(gap,base,new_price):
        return mean(((1. if gap[1-j]>0 else 0. if gap[1-j]<0 else .5)-base)*new_price[j] for j in range(2))
    left=evaluate(x,p,x)
    right=evaluate(y,q,y)
    return dict(before=p,after=q,abs0=mean(map(abs,x)),abs1=mean(map(abs,y)),signed0=mean(x),signed1=mean(y),
                held0=left,held1=right,policy=evaluate(x,q,x)-left,price=evaluate(x,q,y)-evaluate(x,q,x),
                switch=right-evaluate(x,q,y),agreement0=float(x[0]*x[1]>0),agreement1=float(y[0]*y[1]>0))


def group(items,total):
    w=fsum(t for t,_ in items)
    row={k:fsum(t*values[k] for t,values in items)/w for k in items[0][1]}
    row.update(mass=w/total,count=len(items),gap=row['abs1']-row['abs0'],loss=row['held1']-row['held0'])
    if abs(row['loss']-row['policy']-row['price']-row['switch'])>1e-10:
        raise ValueError('loss identity')
    return row


def compare(selected,base,candidate,opening):
    cells=defaultdict(list)
    for s,(path,weights) in selected.items():
        for h,w in weights.items():
            p,x=samples(base,s,h,path,opening)
            q,y=samples(candidate,s,h,path,opening)
            kind=('retained' if .1<=q<=.9 else 'left') if .1<=p<=.9 else ('entered' if .1<=q<=.9 else 'outside')
            item=w,pair(p,x,q,y)
            for k in ('all',kind,str(s)):
                cells[k].append(item)
    total=fsum(w for w,_ in cells['all'])
    stats={key:group(data,total) for key,data in cells.items()}
    for k in ('mass','gap','loss'):
        if abs(stats['all'][k]-fsum(v[k]*(1 if k=='mass' else v['mass']) for name,v in stats.items()
                                    if name!='all' and not name.isdecimal()))>1e-10:
            raise ValueError('group identity')
    return stats


def run(a,c):
    _,game,selector=paths(a.study,c)
    opening=f'raise-to:{game.opening}'
    src=a.records/f'paired-bank-{c}.json'
    ref=load(src)
    original=a.records/f'paired-end-{c}.json'
    if ref['reference']!=checksum(original) or checksum(selector/'pf-all.json')!=load(a.records/f'menu-transfer-{c}.json')['cohort']:
        raise ValueError('changed holdout')
    saved=load(original)
    result=[]
    for i,g in enumerate('ab'):
        other=a.study/'study181'/c/'ba'[i]/'pf-original.json'
        if checksum(other)!=load(a.records/f"menu-train-{c}-{'ba'[i]}.json")['files']['original']:
            raise ValueError('wrong other cohort')
        selections=dict(fixed=cohort(selector/'pf-all.json',opening),cross=cohort(other,opening))
        for name in ('regular','separated'):
            base=read_prices(a,c,ref,saved,name,i,'shared')
            for m in MODES[1:]:
                cand=read_prices(a,c,ref,saved,name,i,m)
                stats={k:compare(v,base,cand,opening) for k,v in selections.items()}
                for k,groups in stats.items():
                    for j,arm in enumerate(('shared',m)):
                        prices=ref[name][arm][2*i:2*i+2]
                        for out,metric in [('abs','absolute'),('signed','signed')]:
                            expected=mean((r if k=='fixed' else r[k])[metric] for r in prices)
                            if abs(groups['all'][out+str(j)]-expected)>1e-10:
                                raise ValueError('different fixed cohort or EVs')
                result.append(dict(learner=g,bank=name,mode=m,**stats))
                v=stats['fixed']
                print('CHOICE',c,g,name,m,[round(v['all'][k],5) for k in ('gap','loss','policy','price','switch')],
                      'still mixed',[round(v['retained'][k],5) for k in ('mass','gap','loss')] if 'retained' in v else None)
    out=dict(reference=checksum(src),case=c,panels=result)
    dest=a.records/f'paired-decision-{c}.json'
    if a.stage=='check':
        if load(dest)!=out:
            raise ValueError('decision receipt changed')
    else:
        write(dest,out)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('stage',choices=('collect','check'))
    p.add_argument('cases',nargs='+',choices=DRAWS)
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
