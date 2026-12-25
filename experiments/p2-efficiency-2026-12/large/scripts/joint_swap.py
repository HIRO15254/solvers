"""Independent PF learner vs a peer's frozen continuations. No new learning, no re-bucketing HU without its matching prefix."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from bank_replay import replay
from joint_export import PATHS,setup
from joint_rfi import summarize,one
from ordered_train import inputs,load,write
from pure_horizon import comparison
from screen import checksum
from transfer_loss import price_rows
from transfer_scores import cohort,report


def make_bank(external,peer,to,t,ref,kind):
    # Keep the evaluation configuration identical, including RNG keys and board counts.
    cfg=load(external/'trial.json')
    source=load(peer/'trial.json')
    if (inputs(external)!=inputs(peer) or cfg['first']!=source['first'] or source['seed']!=t['seed'] or
            source['config']!=t['config'] or source['binary']!=t['binary'] or checksum(peer/'input.toml')!=t['config'] or
            source['steps']!=t['steps']+1 or source['mode']!='single' or source['arm']!='seed3+shallow'):
        raise ValueError('different peer')
    to.mkdir(parents=True)
    prefix=f"prefix-{cfg['first']}.json"
    changed={'frozen-tables.bin'}
    if kind=='peer':
        changed.update((prefix,'hu-all.bin.zst'))
    if (checksum(peer/prefix)!=t['prefix'] or checksum(peer/'frozen-tables.bin')!=t['frozen'] or
            checksum(peer/'pf-all.json')!=t['profiles']['following']):
        raise ValueError('different frozen state')
    for name,old in ref['sha256'].items():
        if checksum(external/name)!=old:
            raise ValueError('changed external state')
        path=(peer if name in changed else external)/name
        if name in changed and checksum(path)==old:
            raise ValueError('no intervention')
        (to/name).hardlink_to(path)
    # New replay-only manifest, not a training log. Preserve the true production arm for provenance.
    meta={k:cfg[k] for k in ('first','config','mode','threads','window','arm','eval_seed','eval_boards','seed')}
    meta.update(case=to.name,prefix=checksum(to/prefix),peer_seed=t['seed'],peer_arm=source['arm'],
                peer_trial=checksum(peer/'trial.json'),peer_steps=source['steps'],changed=sorted(changed))
    write(to/'trial.json',meta)
    return meta


def play(binary,cache,study,src,ref,root,c,kind):
    game,external,_=setup(study,c)
    b=ref['bank']
    fixed=[src/g/PATHS['all'] for g in 'ab']
    draws=[b['eval_seed'],b['eval_seed']+1]
    prices=root/'prices'
    prices.mkdir(parents=True)
    scores=[]
    audits=[]
    for i,g in enumerate('ab'):
        peer='ba'[i]
        folder=root/g
        bank=folder/'bank'
        meta=make_bank(external,src/peer,bank,ref['training'][1-i],b,kind)
        paths=[src/g/name for name in PATHS.values()]
        if len({meta['peer_seed'],b['seed'],ref['training'][i]['seed'],*draws})!=5:
            raise ValueError('overlapping training and evaluation')
        r=replay(binary,cache,bank,folder/'scored',paths,seed=draws[0])
        if (any(r[k]!=b[k] for k in ('binary','eval_seed','threads','eval_boards')) or
                r['profiles']!=[ref['training'][i]['profiles'][k] for k in PATHS]):
            raise ValueError('incompatible comparisons')
        write(folder/'scores.json',r)
        for s in r.pop('scores'):
            k=s['name']
            idx=int(k.split('-')[0].removeprefix('control'))
            name=f'control{i*len(PATHS)+idx}-all'
            (prices/f"{name}-{s['seed']}.jsonl.zst").hardlink_to(folder/'scored'/f"{k}-{s['seed']}.jsonl.zst")
            scores.append(dict(s,name=name))
        audits.append(dict(manifest=meta,receipt=r))
    data=report(root,game,dict(eval_seed=draws[0],scores=scores),modes=tuple(PATHS),prices_dir=prices,fixed_paths=fixed)
    data['fail']={m:comparison(data,m,'both') for m in ('all','following')}
    data['audit']=audits
    write(root/'result.json',data)
    print('PEER',c,kind,[round(data['summary'][k]['conv'],7) for k in PATHS],data['fail'],flush=True)
    return data


def split(src,old,root,ref,data,c,game):
    packed=[]
    for i,g in enumerate('ab'):
        cohorts=[cohort(src/h/PATHS['all'],f'raise-to:{game.opening}') for h in (g,'ba'[i])]
        trial=[]
        for name,record,folder in [('base',ref,src),*((k,d,root/k) for k,d in data.items())]:
            seed=ref['bank']['eval_seed']
            block={k:[price_rows(folder/f'prices/control{i*len(PATHS)+j}-all-{d}.jsonl.zst') for d in (seed,seed+1)]
                   for j,k in enumerate(PATHS)}
            raw=[]
            for j,fixed in enumerate(cohorts):
                hands=[dict(hand=h,seat=s,weight=w,**one(block,s,p,h)) for s,(p,weights) in fixed.items() for h,w in weights.items()]
                summary=summarize(hands)
                for k in PATHS:
                    rows=[x if not j else x['other'] for x in record['paired'][k] if x['learner']==i]
                    if any(abs(mean(r[t] for r in rows)-summary[k][t])>1e-12 for t in ('absolute','signed')):
                        raise ValueError('hand prices do not recover summary')
                if not j:
                    raw=hands
                    if name=='base' and old[c]['learners'][i]['same']['summary']!=summary:
                        raise ValueError('mismatched baseline')
            trial.append((name,raw))
        rows=[]
        for parts in zip(*(p[1] for p in trial),strict=True):
            row={k:parts[0][k] for k in ('seat','hand','weight')}
            for (name,_),p in zip(trial,parts,strict=True):
                if any(p[k]!=row[k] for k in ('seat','hand','weight')) or any(p[k]['open']!=parts[0][k]['open'] for k in PATHS):
                    raise ValueError('continuation changed initial strategy')
                row[name]={k:[p[k]['first'],p[k]['second']] for k in PATHS}
            rows.append(row)
        packed.append(rows)
    return packed


def run(a,c):
    src=a.src/c
    root=a.out/c
    old=load(a.records/'joint-rfi.json')
    path=a.records/f'joint-export-{c}.json'
    ref=load(path)
    if old[c]['source']!=checksum(path):
        raise ValueError('different baseline')
    data={k:play(a.binary,a.cache,a.study,src,ref,root/k,c,k) for k in ('peer','three')}
    hands=split(src,old,root,ref,data,c,setup(a.study,c)[0])
    write(root/'result.json',dict(case=c,source=checksum(path),hands=hands,arms=data))
    print('PEER_DONE',c,flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for field in ('binary','cache','study','src','records','out'):
        p.add_argument(field,type=Path)
    p.add_argument('cases',choices=('I','B','A'),nargs='+')
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
