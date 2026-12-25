"""Split the joint policy into disjoint last and intermediate response adjustments."""
import argparse
import json
from pathlib import Path

from open_extract import grade
from screen import checksum


def run(binary,cache,banks,root,balance,joint,out,n):
    work=out/str(n)
    work.mkdir(parents=True)
    sources=[json.loads((src/str(n)/'result.json').read_bytes()) for src in (balance,joint)]
    changes={}
    paths=[]
    modes=('last','middle')
    for g in 'ab':
        files=[balance/str(n)/f'{g}-mass.json',joint/str(n)/f'{g}-joint.json']
        proof=[s['changes'][g+'-'+k] for s,k in zip(sources,('mass','joint'),strict=True)]
        if [p['after'] for p in proof]!=[checksum(f) for f in files]:
            raise ValueError('wrong candidate file')
        ref=root/f'{g}{n}-ref'
        if any(p['before']!=checksum(ref/'pf-all.json') or p['signals']!=checksum(ref/'training.jsonl.zst') for p in proof):
            raise ValueError('different training data')
        pf=[json.loads(f.read_bytes()) for f in files]
        counts=[0,0]
        for r,s in zip(pf[0]['nodes'],pf[1]['nodes'],strict=True):
            if any(r[k]!=s[k] for k in ('actor','actions','path')):
                raise ValueError('tree mismatch')
            if r['probabilities']==s['probabilities']:
                continue
            if '/'.join(r['path']) not in proof[1]['moves'] or 'raise-to:3' not in r['path']:
                raise ValueError('delta outside first response')
            last=r['actor']==2
            counts[0 if last else 1]+=1
            if last:
                r['probabilities'],s['probabilities']=s['probabilities'],r['probabilities']
        for mode,profile in zip(modes,pf,strict=True):
            dest=work/f'{g}-{mode}.json'
            dest.write_text(json.dumps(profile,allow_nan=False,separators=(',',':')),encoding='utf-8')
            paths.append(dest)
        changes[g]=dict(rows=counts,mass=proof[0]['after'],joint=proof[1]['after'],ref=proof[0]['before'])
    seed=sources[1]['banks']['frozen']['eval_seed']
    for kind,expected in [('frozen',seed),('dense',seed+100)]:
        left,right=[s['banks'][kind] for s in sources]
        if any(left[k]!=right[k] for k in ('binary','sha256','eval_seed','eval_boards','threads')):
            raise ValueError('unpaired prices')
        if expected!=right['eval_seed'] or checksum(binary)!=right['binary']:
            raise ValueError('different evaluator')
        folder=banks/right['bank']
        if any(checksum(folder/k)!=v for k,v in right['sha256'].items()):
            raise ValueError('different continuation')
    grade(binary,cache,banks,root,work,n,paths,modes,changes,seed)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('binary','cache','banks','root','balance','joint','out'):
        p.add_argument(key,type=Path)
    p.add_argument('n',type=int,choices=(3,4))
    run(**vars(p.parse_args()))
