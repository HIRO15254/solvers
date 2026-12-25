"""Allow only opposing action-pair transfers supported by the training-only continuation proposal."""
from argparse import ArgumentParser
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from bank_replay import replay
from ordered_train import GAMES_TRAIN,load,write
from policy_curve import prepare
from reply_replay import PLAN
from screen import checksum
from transfer_report import check
from transfer_scores import report


VARIANTS=('matched','closing')


def balance(source,raw,output,closing):
    start=perf_counter()
    pf=load(source)
    p,weight,_=prepare(pf)
    proposal=load(raw)
    seen={}
    def visit(path):
        if path not in nodes:
            return 0
        node=nodes[path]
        mask=1<<node['actor']
        downstream=[visit(path+(a,)) for a in node['actions']]
        seen[path]=np.array([not v&mask for v in downstream])
        for v in downstream:
            mask|=v
        return mask
    nodes={tuple(n['path']):n for n in pf['nodes']}
    visit(())
    unpaired=retained=before=after=0.
    rows=changed=0
    for n,r in zip(pf['nodes'],proposal['nodes'],strict=True):
        if any(n[key]!=r[key] for key in ('path','actions','actor')):
            raise ValueError('menu changed')
        path=tuple(n['path'])
        w=weight[path]
        src=p[path]
        d=np.asarray(r['probabilities'])-src
        if not d.any():
            continue
        if (d>0).sum(axis=1).max()>1:
            raise ValueError('expected at most one recipient per hand')
        before=max(before,float(abs(w@d).max()))
        target=d.argmax(axis=1)
        debit=np.maximum(-d,0.)
        unpaired+=float(w@debit.sum(axis=1))
        flows=np.zeros((src.shape[1],src.shape[1]))
        np.add.at(flows,target,w[:,None]*debit)
        limit=np.minimum(flows,flows.T)
        if closing:
            eligible=seen[path]
            limit[~eligible,:]=0
            limit[:,~eligible]=0
        rate=np.divide(limit,flows,out=np.zeros_like(limit),where=flows>0)
        move=debit*rate[target]
        q=src-move
        q[np.arange(len(q)),target]+=move.sum(axis=1)
        delta=q-src
        if (not np.isfinite(q).all() or np.min(q)<=0 or np.max(abs(q.sum(axis=1)-1))>1e-12 or
                (delta*d < -1e-14).any() or (abs(delta)>abs(d)+1e-14).any()):
            raise ValueError('violated probability or directional bound')
        if closing and delta[:,~seen[path]].any():
            raise ValueError('changed path to a later decision')
        retained+=float(w@move.sum(axis=1))
        after=max(after,float(abs(w@delta).max()))
        changed+=int(np.count_nonzero(delta.any(axis=1)))
        rows+=int(np.count_nonzero(d.any(axis=1)))
        n['probabilities']=q.tolist()
    output.write_text(json.dumps(pf,separators=(',',':'),allow_nan=False),encoding='utf-8')
    seconds=perf_counter()-start
    # Validation only: recompute the actor's ranges after every earlier change.
    q,new_weight,_=prepare(pf)
    drift=max(float(abs(new_weight[k]@q[k]-weight[k]@p[k]).max()) for k in p)
    if after>1e-10 or (closing and drift>1e-10) or retained>unpaired+1e-10 or not unpaired:
        raise ValueError('unbalanced flow')
    return dict(source=checksum(source),raw=checksum(raw),after=checksum(output),proposed=unpaired,retained=retained,
                rows=rows,changed=changed,before=before,local=after,drift=drift,seconds=seconds)


def run(binary,cache,study,records,out,case,stage):
    code,seed=PLAN[case]
    base=study/('study86' if code=='A' else 'study101')/code
    bank=study/('study37/dense4' if code=='A' else f'study69/{code}/bank')
    path=records/f'reply-{case}.json'
    ref=load(path)
    root=out/case
    root.mkdir(parents=True,exist_ok=True)
    mode='blinds' if case=='X' else 'all'
    training=[]
    fixed=[]
    files=[]
    for g,t in zip('ab',ref['training'],strict=True):
        fixed.append(base/f'{g}-all/pf-all.json')
        f=base/f'{g}-{mode}/pf-all.json'
        raw=study/f'study102/{case}/{g}-last.json'
        if checksum(f)!=t['source'] or checksum(raw)!=t['after'] or checksum(fixed[-1])!=t['fixed']:
            raise ValueError('changed starting policy')
        row={}
        for variant in VARIANTS:
            dest=root/f'{g}-{variant}.json'
            if stage=='prepare':
                row[variant]=balance(f,raw,dest,variant=='closing')
                x=row[variant]
                print('FLOW',case,g,variant,x['changed'],x['rows'],round(x['retained']/x['proposed'],5),x['before'],x['local'],x['drift'])
            files.append(dest)
        training.append(row)
    if stage=='prepare':
        write(root/'flow.json',training)
        return
    training=load(root/'flow.json')
    if [checksum(f) for f in files]!=[t[m]['after'] for t in training for m in VARIANTS]:
        raise ValueError('wrong matched candidate')
    dest=root/'prices'
    data=replay(binary,cache,bank,dest,files,seed=seed)
    if any(data[k]!=ref['bank'][k] for k in ('binary','sha256','threads','eval_seed','eval_boards')):
        raise ValueError('different held-out bank')
    write(root/'prices.json',data)
    result=report(root,GAMES_TRAIN[code],data,modes=VARIANTS,prices_dir=dest,fixed_paths=fixed)
    data.pop('scores')
    for k in ('paired','summary'):
        result[k].update(ref[k])
    result.update(source=checksum(path),case=case,code=code,bank=data,training=training,
                  fail={m:check(result,m) for m in VARIANTS})
    write(root/'result.json',result)
    print('MATCHED',case,result['fail'],[x['conv'] for x in result['summary'].values()],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records','out'):
        p.add_argument(k,type=Path)
    p.add_argument('case',choices=PLAN)
    p.add_argument('stage',choices=('prepare','replay'))
    run(**vars(p.parse_args()))
