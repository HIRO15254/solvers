"""One fixed cohort, three independent continuation sources. Only the frozen continuation changes."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean
from audit_prices import SEEDS, FRESH, load, write, checksum, root, inputs
from audit_swap import evaluate


def score(a):
    folder=a.study/'study201'
    arms=load(a.records/'audit-prices-arms.json')
    curve=load(a.records/'audit-prices-curve.json')
    a.groups=arms['cohorts']
    if a.groups!=curve['cohorts'] or checksum(a.reader)!=arms['bank']['binary']:
        raise ValueError('changed reader or hands')
    result=[]
    for seed in SEEDS:
        rows=[r for r in arms['records']+curve['records'] if r['seed']==seed and r['native']]
        files=[folder/r['name']/'pf-all.json' for r in rows]
        if len(files)!=8 or any(root(f)!=r['p'] for f,r in zip(files,rows,strict=True)):
            raise ValueError('missing or changed PF')
        other,=[x for x in SEEDS if x!=seed]
        for label in ('bank','t256','post-both'):
            source=folder/('bank' if label=='bank' else f'{other}-{label}')
            trial=load(source/'trial.json')
            if trial['seed']==seed or any(inputs(source)!=inputs(f.parent) for f in files):
                raise ValueError('not held out or mismatched game')
            pairs=[r['independent'] for r in rows] if label=='bank' else evaluate(a,source,source,files)
            summary=[]
            for r,pair in zip(rows,pairs,strict=True):
                if [s['draw']for s in pair]!=[FRESH,FRESH+1]:
                    raise ValueError('different evaluation boards')
                item=dict(name=r['name'],mode=r['mode'],step=r['step'],prices=[x['hash']for x in pair])
                for k in ('conv','held','worst','allLoss'):
                    item[k]=mean(s[k]for s in pair)
                item['fixed']={g:{k:mean(s['cohorts'][g][k]for s in pair) for k in ('absolute','signed','positive','loss')}for g in a.groups}
                summary.append(item)
            result.append(dict(seed=seed,bank=label,trial=checksum(source/'trial.json'),cases=summary))
            print(seed,label,[(r['name'].split('-',1)[1],round(r['conv'],4),round(r['fixed']['10']['absolute'],4)) for r in summary],flush=True)
    out=a.records/'audit-holdouts.json'
    if a.action=='grade':
        write(out,result)
    elif load(out)!=result:
        raise ValueError('different holdout results')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('reader','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('action',choices=('grade','check'))
    score(p.parse_args())
