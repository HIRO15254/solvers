"""Exact private twins under both original utilities; evaluate literal changed ranges."""
import argparse
from itertools import permutations
import os
from pathlib import Path
import random
import re
from time import perf_counter

from rectangle import Box
from measure import HERE, Native, previous, require, stop


def groups(box, p):
    m=box.model
    classes={}
    for i in range(m.dims[p]):
        signature=[(box.allowed[i,:] if p==0 else box.allowed[:,i]).tobytes()]
        for a in m.raw.values(): signature.append((a[:,i,:] if p==0 else a[:,:,i]).tobytes())
        classes.setdefault(tuple(signature),[]).append(i)
    return list(classes.values())


def updated_config(box, classes, cfg):
    weights=[w.copy() for w in box.model.weights]
    text=box.cfg.read_text(encoding='utf-8')
    moves=[]
    for p,gs in enumerate(classes):
        w=weights[p]
        i,j=next((i,j) for g in gs for i,j in permutations(g,2) if w[i]>.125 and w[j]<=.875
                 and all(float(box.np.float32(v))==v for v in (w[i]-.125,w[j]+.125)))
        w[i]-=.125; w[j]+=.125
        seat='BB' if p==0 else 'BTN'
        line=re.search(rf'^{seat} = "([^"\n]+)"$',text,re.M)
        combos=line[1].split(',')
        for h in (i,j):
            name=box.game['combos'][p][h]
            items=[k for k,v in enumerate(combos) if v.split(':')[0] in (name,name[2:]+name[:2])]
            require(len(items)==1,'expected one source combo')
            k,=items
            combos[k]=combos[k].split(':')[0]+':'+format(w[h],'.17g')
        text=text[:line.start(1)]+','.join(combos)+text[line.end(1):]
        moves.append([{'combo':box.game['combos'][p][h],'from':box.model.weights[p][h],'to':w[h]} for h in (i,j)])
    cfg.write_text(text,encoding='utf-8')
    return moves,weights


def project(box, rows, classes):
    m,np=box.model,box.np
    probs=m.columns(rows)
    output=[]
    def visit(n,reaches):
        node=m.nodes[n]
        if 'actor' not in node: return
        p=node['actor']; reach=reaches[p]; action=probs[n]
        flows=action*reach
        new=action.copy()
        for g in classes[p]:
            w=m.weights[p][g]
            denominator=w@reach[g]
            if denominator>0: new[:,g]=((flows[:,g]@w)/denominator)[:,None]
        output.append({'node':n,'probabilities':new.ravel().tolist()})
        for child,flow in zip(node['children'],flows,strict=True):
            nxt=list(reaches); nxt[p]=flow; visit(child,nxt)
    visit(0,[np.ones(d) for d in m.dims]);return sorted(output,key=lambda r:r['node'])


def main(folder,out):
    stop(); start=perf_counter()
    previous.set_limits(4)
    box=Box(); native=Native(box.bridge,folder)
    ready=perf_counter()
    classes=[groups(box,p) for p in (0,1)]
    cfg=folder/'changed.toml'; moves,weights=updated_config(box,classes,cfg)
    grouped=perf_counter()
    exp=native.run('export','export',cfg); game=exp.pop('game')
    require(game['root_ranges']==[w.tolist() for w in weights] and all(game[k]==v for k,v in box.game.items() if k not in ('root_ranges','normalizer')) and abs(game['normalizer']-box.model.normalizer)<1e-10,'wrong changed game')
    changed=previous.Original(game,box.rake,box.np)
    rng=random.Random(20261122)
    control=[]
    for row in box.policy:
        n=row['node']; node=box.model.nodes[n]; shape=(len(node['actions']),box.model.dims[node['actor']]); a=box.np.array([rng.randint(1,31) for _ in row['probabilities']]).reshape(shape)
        control.append({'node':n,'probabilities':(a/a.sum(axis=0)).ravel().tolist()})
    outputs={}
    for name,policy in [('repaired',box.policy),('heterogeneous',control)]:
        at=perf_counter(); lifted=project(box,policy,classes); projected=perf_counter()
        records={}
        for label,model,conf,identity,rows in [('source',box.model,box.cfg,box.donor['compatibility_hash'],policy),('copy',changed,cfg,exp['compatibility_hash'],policy),('realization',changed,cfg,exp['compatibility_hash'],lifted)]:
            score=model.score(rows); path=folder/f'{name}-{label}.json';previous.emit(path,{'compatibility_hash':identity,'policy':rows})
            replay=native.run(f'{name}-{label}','score',conf,path)
            require(replay['iterations']==0 and replay['compatibility_hash']==identity,'wrong replay')
            model.crosscheck(score,replay['metrics']);model.crosscheck(model.score(replay.pop('policy')),replay['metrics'])
            records[label]={'f64':score,'stock':replay,'policy_digest':previous.digest(rows)}
        drift=max(abs(x-y) for k in ('ev_bb','br_bb','gain_bb') for x,y in zip(records['source']['f64'][k],records['realization']['f64'][k],strict=True))
        require(drift<=1e-9,'class realization changed an original payoff or BR')
        outputs[name]={'profiles':records,'project_s':projected-at,'max_drift_bb':drift}
    result={'driver_lf_sha256':previous.source_hash(Path(__file__)),'protocol_lf_sha256':previous.source_hash(HERE/'class-protocol.md'), 'policy_digest':box.digest,'source_export_sha256':box.model.report['export_sha256'], 'bridge_sha256':previous.sha(box.bridge), 'target_config_sha256':previous.sha(cfg),'target_export':exp,'moves':moves,'classes':[[[game['combos'][p][i] for i in g] for g in gs] for p,gs in enumerate(classes)],'mass':changed.normalizer,'targets':outputs,'preparation_s':ready-start,'group_and_config_s':grouped-ready,'elapsed_through_checked_replays_s':perf_counter()-start,'python_peak_bytes':native.python_peak()}
    previous.emit(out,result)
    for name,x in outputs.items():print(name,x['max_drift_bb'],[(k,r['f64']['half_nashconv_pct_pot']) for k,r in x['profiles'].items()])


if __name__=='__main__':
    for var in ('RAYON_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):os.environ[var]='1'
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('scratch',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args();stop();args.scratch.mkdir(parents=True,exist_ok=False);main(args.scratch.resolve(),args.output)
