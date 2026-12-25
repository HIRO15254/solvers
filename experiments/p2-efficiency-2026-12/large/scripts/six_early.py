"""Separate RFI support, end-of-training directional disagreement and held-out Open signs at six seats."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from compare import CLASSES,COMBOS
from ordered_train import load,write
from screen import checksum
from six_effect import ESTIMATORS,KEYS,parse
from sync_report import rows,opener
from transfer_scores import cohort
from transfer_loss import price_rows


def early(folder,root,profiles,seed,steps):
    starts={tuple(t['path']):t for t in load(folder/'prefix-4.json')['nodes'] if opener(t)}
    history={tuple(t['path']):t for t in rows(folder/'training.jsonl.zst') if opener(t)}
    policy=load(folder/'pf-all.json')
    pf={tuple(t['path']):t for t in policy['nodes'] if opener(t)}
    if not starts.keys()==history.keys()==pf.keys() or len(pf)!=4:
        raise ValueError('different opening sets')
    prices={k:[price_rows(root/k/f'prices/control0-all-{d}.jsonl.zst') for d in (seed,seed+1)] for k in profiles}
    total=steps*(steps+1)*(2*steps+1)/6
    data=[]
    for key,node in pf.items():
        t=history[key]
        seat=node['actor']
        if any(x['actor']!=seat or x['actions']!=['fold','raise-to:3'] for x in (node,t,starts[key])):
            raise ValueError('different learner paths')
        hands=[]
        prefix=key+('raise-to:3',)
        follow=[]
        for child in policy['nodes']:
            if child['actor']==seat and tuple(child['path'][:len(prefix)])==prefix and len(child['actions'])>1:
                end=tuple(child['path'])
                if not any(end[:len(p)]==p for p,_ in follow):
                    follow.append((end,child))
        if not follow:
            raise ValueError('missing downstream responses')
        for h,(label,w) in enumerate(zip(CLASSES,COMBOS,strict=True)):
            p=node['probabilities'][h][1]
            first=starts[key]['probabilities'][h][1]
            def gap(k):
                a,b=t[k][h]
                return b-a
            rg=t['dcfr'][h]
            denominator=sum(max(x,0) for x in rg)
            nxt=max(rg[1],0)/denominator if denominator else .5
            price={k:[q[seat]['ev'][h][1]-q[seat]['ev'][h][0] for q in pair] for k,pair in prices.items()}
            mass=p*total
            if mass<.5-1e-10 or not -1e-12<=nxt<=1+1e-12:
                raise ValueError('not the same support or averaging rule')
            one=abs(mass-.5)<1e-10
            if one and any(abs(p-1/len(n['actions']))>1e-10 for _,n in follow for p in n['probabilities'][h]):
                raise ValueError('first-sample-only response is not uniform')
            hands.append(dict(hand=label,weight=w,initial=first,open=p,next=nxt,one=one,all=gap('all_ev'),
                              tail=gap('recent_ev'),tail_positive=gap('recent_regret')>0,discount=gap('dcfr'),
                              **price))
        selected=[h for h in hands if h['open']<.1 and min(h['base'])>0]
        locked=[h for h in selected if h['next']==0 and h['tail_positive']]
        def average(k):
            return sum(h['weight']*h[k] for h in hands)/1326
        def cost(pick):
            return sum(h['weight']*(1-h['open'])*mean(h['base']) for h in pick)/1326
        out=dict(seat=seat,initial=average('initial'),opening=average('open'),next=average('next'),one=sum(t['one'] for t in hands),
                 tail=sum(t['tail_positive'] for t in hands),selected=len(selected),locked=len(locked),
                 stable=sum(min(t['both'])>0 for t in selected),only_initial=sum(t['one'] for t in selected),
                 cost=cost(selected),locked_cost=cost(locked))
        print('SIX_OPEN',out,flush=True)
        data.append(dict(summary=out,hands=hands))
    return data


def run(study,six,root,records):
    proof=records/'six-effect.json'
    baseline=load(proof)
    t=baseline['training'][0]
    src=study/'study69/G'
    folder=src/'a'
    bank=src/'bank'
    ref=baseline['bank']
    history=load(records/'transfer-G.json')['training'][0]
    if (t['seed']!=1603 or t['steps']!=32 or checksum(folder/'training.jsonl.zst')!=history['mass']['signals'] or
            checksum(folder/'prefix-4.json')!=history['training']['prefix']):
        raise ValueError('unexpected training')
    fixed=[cohort(src/g/'pf-all.json','raise-to:3') for g in 'ab']
    paths={'base':folder/'pf-all.json','both':six/'a/both.json'}
    paired={}
    seed=71400
    cfg=(bank/'input.toml').read_bytes()
    for k,path in paths.items():
        source=root/k
        new=source/'bank/input.toml'
        if (new.read_bytes()!=cfg.replace(b'eval_boards = 8\n',b'eval_boards = 24\n') or new.read_bytes()==cfg or checksum(path)!=t[k]):
            raise ValueError('unexpected PF or configuration')
        expected=dict(ref,eval_seed=seed,eval_boards=24,sha256={**ref['sha256'],'input.toml':checksum(new)})
        paired[k]=parse(source/'prices',source/'prices.json',expected,fixed,0,{k:t[k]})[k]
    summary={}
    for m in ESTIMATORS:
        aggregate={}
        for k,pair in paired.items():
            batch=[x[m] for x in pair]
            result={f:mean(t[f] for t in batch) for f in KEYS}
            result['outside']=sum(t['outside'] for t in batch)
            result['worst']=max(t['worst'] for t in batch)
            aggregate[k]=result
        print(m,[[round(t[f],7) for f in KEYS] for t in aggregate.values()])
        summary[m]=aggregate
    data=early(folder,root,paths,seed,t['steps'])
    write(records/'six-early.json',dict(reference=checksum(proof),trial=expected,summary=summary,paired=paired,openings=data))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for name in ('study','six','root','records'):
        p.add_argument(name,type=Path)
    run(**vars(p.parse_args()))
