"""BB vs lone SB open: one-step decisions priced on the opposite board draw, fixed class weights."""
from argparse import ArgumentParser
from math import fsum,isclose
from pathlib import Path

from compare import COMBOS,TOTAL_COMBOS
from rank_grade import load,write,checksum,MODES,DRAWS
from sync_report import rows


def spot(path,c):
    seq=['fold','raise-to:5'] if c=='N3' else ['fold','fold','raise-to:3']
    r,=[r for r in rows(path) if r['actor']==2 and r['path']==seq]
    if (r['actions'][0]!='fold' or not r['actions'][1].startswith('call:') or len(r['actions'])!=3 or
            len(r['ev'])!=169 or any(not e or e[0]!=(-1 if c=='N3' else -2) for e in r['ev'])):
        raise ValueError('missing class, unit or menu mismatch')
    return r


def direction(select,price):
    if any(select[k]!=price[k] for k in ('actions','path','probabilities','reach')):
        raise ValueError('inconsistent draw pair')
    targets=[0,0,0]
    gains=[0.,0.,0.]
    baseline=0.
    chosen=0.
    for w,p,x,y in zip(COMBOS,price['probabilities'],select['ev'],price['ev'],strict=True):
        best=max(range(3),key=x.__getitem__)
        v=fsum(a*b for a,b in zip(p,y,strict=True))
        targets[best]+=w
        gains[best]+=(y[best]-v)*w/TOTAL_COMBOS
        baseline+=v*w/TOTAL_COMBOS
        chosen+=y[best]*w/TOTAL_COMBOS
    if sum(targets)!=TOTAL_COMBOS or not isclose(sum(gains),chosen-baseline,abs_tol=1e-10):
        raise ValueError('wrong local price decomposition')
    return dict(target=[w/TOTAL_COMBOS for w in targets],gains=gains,total=sum(gains))


def collect(a,c):
    ref=a.records/f'rank-grade-{c}.json'
    grade=load(ref)
    result={}
    for j,m in enumerate(MODES):
        result[m]=[]
        for i,g in enumerate('ab'):
            pair=[]
            for row in grade['paired'][m][2*i:2*i+2]:
                file=a.study/'study184'/c/'prices'/f"control{2*i+j}-all-{row['draw']}.jsonl.zst"
                if row['learner']!=i or checksum(file)!=row['prices']:
                    raise ValueError('incorrect score source')
                pair.append(spot(file,c))
            rec=a.records/f'rank-train-{c}-{g}-{m}.json'
            freq=[fsum(w*p for w,p in zip(COMBOS,col,strict=True))/TOTAL_COMBOS for col in zip(*pair[0]['probabilities'],strict=True)]
            if grade['training'][2*i+j]!=checksum(rec) or max(abs(x-y) for x,y in zip(freq,load(rec)['bb'][1],strict=True))>1e-12:
                raise ValueError('training profile mismatch')
            for d in range(2):
                result[m].append(direction(pair[1-d],pair[d]))
            print(c,g,m,'Call %',round(freq[1]*100,2),'opposite-draw gains',
                  [[round(x,5) for x in r['gains']] for r in result[m][-2:]])
    dest=a.records/f'rank-response-{c}.json'
    out=dict(source=checksum(ref),paired=result)
    if a.stage=='check':
        if out!=load(dest):
            raise ValueError('local decomposition mismatch')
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
        collect(a,c)
