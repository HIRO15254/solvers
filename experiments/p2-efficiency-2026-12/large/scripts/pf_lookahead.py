"""Use only the PF state at T, then let the real T+1 run and compare all output bytes."""
from argparse import ArgumentParser
from pathlib import Path

from holdout_transfer import CASES,make_plan
from joint_export import learn,load,write,checksum
from transfer_scores import report


def compare(a,c,g):
    root=a.study/'study145'/c
    root.mkdir(parents=True,exist_ok=True)
    old=a.study/'study131'/c
    ref=load(a.records/f'holdout-transfer-{c}.json')
    i='ab'.index(g)
    base=ref['training'][i]
    plan=make_plan(c,old)
    if not a.saved and not (root/f'{g}.json').exists():
        learn(a.binary,a.study,a.records,root,c,g,plan=plan)
    t=load(root/f'{g}.json')
    directory=root/g
    trial=load(directory/'trial.json')
    if (t['binary']!=checksum(a.binary) or any(t[k]!=base[k] for k in ('prefix','profiles','config','seed','steps','frozen')) or
            trial['config']!=checksum(directory/'input.toml') or trial['steps']!=base['steps']+1):
        raise ValueError('not the original trajectory')
    record,=[line.split() for line in (directory/'stderr.log').read_text(encoding='utf-8').splitlines() if line.startswith('NEXT_PROFILE ')]
    _,step,compute,save=record
    compute,save=float(compute),float(save)
    digest=checksum(directory/'pf-next.json')
    if (int(step)!=trial['steps'] or min(compute,save)<=0 or digest!=checksum(directory/'pf-all.json') or
            digest!=base['profiles']['following'] or digest!=ref['bank']['profiles'][3*i+2] or
            checksum(directory/'pf-original.json')!=base['profiles']['all'] or digest==base['profiles']['all']):
        raise ValueError('predicted PF did not exactly match the actual extra iteration')
    game,bank,cfg,start=plan
    prices=load(old/'prices.json')
    bank_seed=load(bank/'trial.json')['seed']
    if (bank_seed!=ref['bank']['seed'] or prices['profiles']!=ref['bank']['profiles'] or
            any(checksum(bank/k)!=v for k,v in ref['bank']['sha256'].items()) or
            len({start,start+10,bank_seed,prices['eval_seed'],prices['eval_seed']+1})!=5 or prices['eval_seed']!=cfg['eval_seed']):
        raise ValueError('different evaluation sources')
    grades=report(old,game,prices,modes=('all','both','following'),prices_dir=old/'prices',
                  fixed_paths=[old/h/'pf-original.json' for h in 'ab'])
    if grades['summary']!=ref['summary']:
        raise ValueError('different scores')
    pair={k:[x for x in rows if x['learner']==i] for k,rows in ref['paired'].items()}
    for rows in pair.values():
        if {r['draw'] for r in rows}!={prices['eval_seed'],prices['eval_seed']+1}:
            raise ValueError('missing independent score')
    # JOINT_STEP includes the tested export. Remove its measured compute + save,
    # keeping the (small) unmeasured diagnostic overhead in the reference.
    actual=t['next_seconds']-compute-save
    if actual<=0:
        raise ValueError('invalid timing')
    result=dict(case=c,learner=g,steps=base['steps'],seed=base['seed'],binary=t['binary'],config=trial['config'],
                original=t['profiles']['all'],next=digest,bytes=(directory/'pf-next.json').stat().st_size,
                compute=compute,save=save,full=actual,historical=base['next_seconds'],paired=pair,
                bank=bank_seed,eval_seed=prices['eval_seed'],eval_boards=prices['eval_boards'])
    write(a.records/f'pf-lookahead-{c}-{g}.json',result)
    print('AHEAD_MATCH',c,g,result['bytes'],compute,save,actual,base['next_seconds'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for f in ('binary','study','records'):
        p.add_argument(f,type=Path)
    p.add_argument('cases',nargs='+',choices=CASES)
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        for g in 'ab':
            compare(a,c,g)
