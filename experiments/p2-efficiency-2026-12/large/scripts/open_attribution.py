"""Split change in the mixed RFI one-step loss between strategy and EV effects."""
from argparse import ArgumentParser
import json
from pathlib import Path

import numpy as np

from planes_check import cohort
from screen import checksum
from sync_report import rfi_rows


def decompose(before,after,fixed,seat):
    path,raise_action,weights=fixed[seat]
    w=np.array(list(weights.values()))
    w/=w.sum()
    def prices(row):
        if tuple(row['path'])!=path or row['actions'][raise_action]!='raise-to:3':
            raise ValueError('incompatible opening decision')
        v=np.array(row['ev'])[list(weights)]
        return np.array(row['probabilities'])[list(weights),raise_action],v[:,raise_action]-v[:,1-raise_action]
    p,x=prices(before[seat]);q,y=prices(after[seat])
    def loss(rate,price):
        return float(w@(np.maximum(0,price)-price*rate))
    old,new=loss(p,x),loss(q,y)
    decision=float(w@((p-q)*(x+y)/2))
    value=float(w@((abs(y)-abs(x)+(1-p-q)*(y-x))*.5))
    if not np.isclose(new-old,decision+value,rtol=1e-12,atol=1e-12):
        raise ValueError('decomposition failed')
    return dict(old=old,new=new,decision=decision,value=value,old_price=loss(q,x)-old,
                new_price=new-loss(p,y),rate=float(w@(q-p)),sign_flip=float(w@((x*y)<0)))


def run(training,scores,n,arm):
    root=scores/str(n)
    report=json.loads((root/'result.json').read_bytes())
    out=[]
    for group,i in [('a',0),('b',2)]:
        fixed=cohort(training,f'{group}{n}-ref','all')
        for bank,meta in report['banks'].items():
            for k,code in enumerate(('ref',arm),i):
                if checksum(training/f'{group}{n}-{code}'/'pf-all.json')!=meta['profiles'][k]:
                    raise ValueError('changed profile')
            for j in range(2):
                seed=meta['eval_seed']+j
                old,new=[rfi_rows(root/bank/f'control{k}-all-{seed}.jsonl.zst') for k in (i,i+1)]
                for s in fixed:
                    effect=decompose(old,new,fixed,s)
                    for key,code in [('old','ref'),('new',arm)]:
                        price=meta['paired'][f'{group}-{code}/all'][j]
                        if price['seed']!=seed or abs(effect[key]-price['seat'][str(s)]['loss'])>1e-12:
                            raise ValueError('different recorded loss')
                    out.append(dict(group=group,bank=bank,seed=seed,seat=s,**effect))
    return out


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('training',type=Path)
    p.add_argument('scores',type=Path)
    p.add_argument('arm',choices=('bound','revisit'))
    p.add_argument('output',type=Path)
    a=p.parse_args()
    result={n:run(a.training,a.scores,n,a.arm) for n in (3,4)}
    a.output.write_text(json.dumps(result,allow_nan=False,indent=1)+'\n',encoding='utf-8')
