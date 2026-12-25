"""Compare training's Call price with the two evaluations at the same iteration count."""
from argparse import ArgumentParser
from pathlib import Path
from math import fsum,isfinite

from rank_response import COMBOS,TOTAL_COMBOS,rows,spot,load,write,checksum,MODES,DRAWS


def summary(prices):
    if len(prices)!=169 or not all(v and len(v)==3 and all(x is not None and isfinite(x) for x in v) for v in prices):
        raise ValueError('unpriced BB action')
    return dict(call_fold=fsum(w*(c-f) for w,(f,c,r) in zip(COMBOS,prices,strict=True))/TOTAL_COMBOS,
                call_raise=fsum(w*(c-r) for w,(f,c,r) in zip(COMBOS,prices,strict=True))/TOTAL_COMBOS,
                preferred=sum(w for w,(f,c,r) in zip(COMBOS,prices,strict=True) if c>max(f,r))/TOTAL_COMBOS)


def scan(a,c):
    root=a.study/'study184'/c
    src=a.records/f'rank-end-{c}.json'
    end=load(src)
    results=[]
    for i,g in enumerate('ab'):
        for j,m in enumerate(MODES):
            idx=2*i+j
            folder=root/g/m
            evidence=a.records/f'rank-train-{c}-{g}-{m}.json'
            t=load(evidence)
            trial=load(folder/'trial.json')
            if checksum(evidence)!=end['training'][idx] or checksum(folder/'trial.json')!=t['trial']:
                raise ValueError('unmatched endpoint')
            files=folder/'training.jsonl.zst'
            def evaluate(directory,tag,records):
                pair=[]
                for r in records:
                    file=directory/f"{tag}-all-{r['draw']}.jsonl.zst"
                    if checksum(file)!=r['prices']:
                        raise ValueError('different price draw')
                    pair.append(spot(file,c))
                x,y=pair
                if any(x[k]!=y[k] for k in ('path','actions','probabilities','reach')):
                    raise ValueError('nonmatching strategy')
                return x,dict(draws=[summary(r['ev']) for r in pair],
                              pooled=summary([[(p+q)/2 for p,q in zip(a,b,strict=True)] for a,b in zip(x['ev'],y['ev'],strict=True)]))
            ref,native=evaluate(folder,'all',end['native'][idx]['rows'])
            fixed,bank=evaluate(root/'end-prices',f'control{idx}',end['paired'][m][2*i:2*i+2])
            train,=[r for r in rows(files) if r['actor']==2 and r['path']==ref['path']]
            if (train['actions']!=ref['actions'] or ref['actions']!=fixed['actions'] or
                    max(abs(p-q) for v,w in zip(ref['probabilities'],fixed['probabilities'],strict=True)
                        for p,q in zip(v,w,strict=True))>1e-12):
                raise ValueError('different endpoint actions')
            item=dict(seed=t['seed'],mode=m,training=checksum(files),window=trial['window'],
                      all=summary(train['all_ev']),recent=summary(train['recent_ev']),native=native,bank=bank)
            results.append(item)
            print(c,t['seed'],m,'C-F / Call best',[(round(x['call_fold'],5),round(100*x['preferred'],2))
                  for x in (item['all'],item['recent'],native['pooled'],bank['pooled'])])
    out=dict(source=checksum(src),data=results)
    dest=a.records/f'rank-signal-{c}.json'
    if a.stage=='check':
        if load(dest)!=out:
            raise ValueError('changed training signal')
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
        scan(a,c)
