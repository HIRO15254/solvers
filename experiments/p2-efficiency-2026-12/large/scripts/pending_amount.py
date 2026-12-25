"""Contrast a fixed four-iteration response allowance with overlap removal and zero-live-reach-only."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from bank_replay import replay
from compare import COMBOS
from joint_export import error
from pending_grade import SEEDS,LABELS,load,write,checksum,paths
from policy_curve import prepare,transform
from reply_match import balance
from transfer_scores import report


MODES=('full','zero')


def plan(folder,record,out,g):
    source=folder/'pf-next.json'
    live=folder/'pf-live.json'
    if (checksum(source)!=record['control']['following'] or checksum(live)!=record['live'] or
            checksum(folder/'pf-residual.json')!=record['out']):
        raise ValueError('different live or average strategy')
    t=record['steps']
    total=(t+1)*(t+2)*(2*t+3)/6
    budget=4*t*t
    doc=load(source)
    p,w,_=prepare(doc)
    by_path={tuple(x['path']):x for x in load(live)['nodes']}
    reach={():{}}
    pending={}
    for n in sorted(doc['nodes'],key=lambda n:len(n['path'])):
        path=tuple(n['path'])
        actor=n['actor']
        seen=reach.pop(path)
        if any(by_path[path][k]!=n[k] for k in ('actor','actions')):
            raise ValueError('invalid live strategy')
        now=np.asarray(by_path[path]['probabilities'])
        prior=seen.get(actor,np.ones(169))
        if actor in seen and len(n['actions'])>1 and sum(x.startswith('raise-to:') for x in path)<=2:
            pending[path]=(now,prior)
        for i,act in enumerate(n['actions']):
            child=path+(act,)
            if child in p:
                reach[child]={**seen,actor:prior*now[:,i]}
    if reach or not pending:
        raise ValueError('incomplete traversal')
    results={}
    for mode in ('residual',*MODES):
        target=load(source)
        touched=0
        for n in target['nodes']:
            key=tuple(n['path'])
            if key not in pending:
                continue
            now,prior=pending[key]
            ok=(now>0).sum(axis=1)==1
            if mode=='zero':
                ok&=prior==0
            touched+=int(ok.sum())
            top=budget-(t+1)**2*prior if mode=='residual' else budget
            rate=np.where(ok,top/(top+total*w[key]/COMBOS),0.)
            n['probabilities']=(p[key]+rate[:,None]*(now-p[key])).tolist()
        with TemporaryDirectory(dir=out) as tmp:
            raw,matched=Path(tmp)/'raw.json',Path(tmp)/'balanced.json'
            write(raw,target)
            stats=balance(source,raw,matched,False)
            result=load(matched)
        shift=transform(result,'redistribute')
        q=prepare(result)[0]
        diff=error(q,prepare(load(folder/'pf-residual.json'))[0])
        if mode=='residual':
            if diff>1e-10 or abs(stats['retained']-record['proof']['matched'])>1e-10:
                raise ValueError('independent live reaches did not reproduce native correction')
            digest=record['out']
        else:
            if diff<1e-9 or not stats['retained']:
                raise ValueError('no independent comparison')
            dest=out/f'{g}-{mode}.json'
            write(dest,result)
            digest=checksum(dest)
        results[mode]=dict(eligible=touched,changed=stats['changed'],retained=stats['retained'],
                           balance=stats['local'],shift=shift['largest_shift'],max_diff=diff,profile=digest)
    if not 0<results['zero']['eligible']<results['full']['eligible']:
        raise ValueError('missing reach strata')
    return results


def run(a,c):
    _,game,old=paths(a.study,c)
    new=a.study/'study147'/c/'bank'
    source=a.study/'study148'/c
    out=a.study/'study149'/c
    reference=load(a.records/f'rebank-{c}.json')
    estimates=[load(a.records/f'pending-residual-{c}-{g}.json') for g in 'ab']
    if a.stage=='make':
        out.mkdir(parents=True)
        values=[plan(source/g,t,out,g) for g,t in zip('ab',estimates,strict=True)]
        write(out/'trials.json',values)
        print('AMOUNT',c,[{k:(v['eligible'],v['retained']) for k,v in t.items()} for t in values],flush=True)
        return
    values=load(out/'trials.json')
    files=[out/f'{g}-{m}.json' for g in 'ab' for m in MODES]
    if ([checksum(p) for p in files]!=[t[m]['profile'] for t in values for m in MODES] or
            [t['out'] for t in estimates]!=[t['residual']['profile'] for t in values]):
        raise ValueError('wrong training export')
    for name,bank in zip(LABELS,(old,new),strict=True):
        anchor=load(a.records/f'pending-grade-{c}-{name}.json')
        folder=out/name
        if a.stage=='grade':
            write(out/f'{name}.json',replay(a.binary,a.cache,bank,folder,files,seed=reference['draw']))
        scores=load(out/f'{name}.json')
        if (scores['profiles']!=[checksum(p) for p in files] or scores['binary']!=checksum(a.binary) or
                any(scores[k]!=anchor['replay'][k] for k in ('binary','sha256','threads','eval_seed','eval_boards')) or
                anchor['source']!=checksum(a.records/f'rebank-{c}.json')):
            raise ValueError('different grading protocol')
        grade=report(out,game,scores,modes=MODES,prices_dir=folder,fixed_paths=[p/'pf-all.json' for p in (old,new)])
        panels={}
        for mode in MODES:
            panel=[]
            for row,ref in zip(grade['paired'][mode],anchor['samples'],strict=True):
                result={k:row[k] for k in ('learner','draw','conv','held','worst','gains')}
                if any(ref[k]!=result[k] for k in ('learner','draw')):
                    raise ValueError('wrong scoring order')
                for i,key in enumerate(LABELS):
                    score=row if i==row['learner'] else row['other']
                    result[key]={k:score[k] for k in ('absolute','signed','bias','seat')}
                    if any({str(s):v[f] for s,v in score['seat'].items()}!={s:v[f] for s,v in ref[key]['seat'].items()}
                           for f in ('classes','weight')):
                        raise ValueError('changed fixed hands')
                panel.append(result)
            panels[mode]=panel
        scores.pop('scores')
        write(a.records/f'pending-amount-{c}-{name}.json',dict(case=c,bank=name,training=values,prices=scores,
               control=checksum(a.records/f'pending-grade-{c}-{name}.json'),samples=panels))
        print('AMOUNT_SCORE',c,name,[(k,r['conv'],r['held']) for k,r in grade['summary'].items()],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=['make','grade','saved'])
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
