"""Price only the additional export against frozen 146 continuations. Compare all same-seed actions."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from ahead_flow import DRAWS,paths
from bank_replay import replay
from holdout_transfer import CASES
from joint_export import checksum,load,write
from rebank import select
from sync_report import opener,rows as prices
from transfer_scores import measure,report


FIELDS=('conv','held','absolute','bias','signed')
BASES=('following','all','ahead','both')


def difference(new,old):
    if len(new)!=4 or len(old)!=4:
        raise ValueError('missing draw')
    for x,y in zip(new,old,strict=True):
        if any(x[k]!=y[k] for k in ('learner','draw')) or any(
                {str(i):q[k] for i,q in x['seat'].items()}!={str(i):q[k] for i,q in y['seat'].items()} for k in ('classes','weight')):
            raise ValueError('unpaired draw or hand cohort')
    return {k:[x[k]-y[k] for x,y in zip(new,old,strict=True)] for k in FIELDS}


def grade(a,c):
    ref=a.records/f'ahead-flow-{c}.json'
    data=load(ref)
    root=a.study/'study150'/c
    _,game,bank=paths(a.study,c)
    saved=data['bank']
    controls=[load(a.records/f'full-next-{c}-{g}.json') for g in 'ab']
    files=[root/g/'pf-combined.json' for g in 'ab']
    if (any(e['out']!=checksum(p) or e['seed']!=r['seed'] or any(e['profiles'][k]!=v for k,v in r['reference'].items())
            for p,e,r in zip(files,controls,data['training'],strict=True)) or checksum(bank/'pf-all.json')!=data['cohort']):
        raise ValueError('different trajectory or cohort')
    if c in CASES:
        # Already priced exactly this profile (different final decimal rounding) in 149.
        record=load(a.records/f'pending-amount-{c}-old.json')
        if any(t['check']['previous']>1e-10 for t in controls):
            raise ValueError('changed strategy')
        scores=record['prices']
        rows=[{**{k:v for k,v in x.items() if k not in ('old','new')},**x['old']} for x in record['samples']['full']]
        provenance='149'
    else:
        folder=root/'eval'
        if not a.saved:
            write(root/'eval.json',replay(a.binary,a.cache,bank,folder,files,seed=saved['eval_seed']))
        scores=load(root/'eval.json')
        if scores['profiles']!=[checksum(p) for p in files]:
            raise ValueError('wrong strategy')
        # As in 146, check the game and all seat gains on the original learners.
        # An empty independent cohort excludes that seat only from the RFI metrics.
        own=report(root,game,scores,modes=('full',),prices_dir=folder,
                   fixed_paths=[root/g/'pf-original.json' for g in 'ab'])
        fixed=select(bank,game)
        rows=[]
        for row in own['paired']['full']:
            path=folder/f'control{row["learner"]}-all-{row["draw"]}.jsonl.zst'
            price={x['actor']:x for x in prices(path) if x['actor'] in fixed and opener(x)}
            sample={k:row[k] for k in ('learner','draw','conv','held','worst','gains')}
            rows.append(dict(**sample,**measure(price,fixed)))
        scores.pop('scores')
        provenance='150'
    if checksum(a.binary)!=saved['binary'] or any(saved[k]!=scores[k] for k in ('binary','sha256','threads','eval_seed','eval_boards')):
        raise ValueError('different continuation or boards')
    deltas={k:difference(rows,data['paired'][k]) for k in BASES}
    result=dict(case=c,reference=checksum(ref),prices=scores,source=provenance,samples=rows,
                training=[checksum(a.records/f'full-next-{c}-{g}.json') for g in 'ab'],deltas=deltas)
    write(a.records/f'full-grade-{c}.json',result)
    print('FULL_GRADE',c,[(k,[round(mean(v),7) for v in deltas[k].values()]) for k in BASES],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('cases',nargs='+',choices=DRAWS)
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        grade(a,c)
