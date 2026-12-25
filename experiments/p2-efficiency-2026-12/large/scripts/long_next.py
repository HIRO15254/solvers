"""Triple the final phase without changing the first phase or independent prices used in study 150."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from bank_replay import replay
from full_grade import difference
from full_next import oracle
from joint_export import SEEDS,checksum,error,inputs,learn,load,prepare,setup,write
from transfer_scores import report


CASES=('B','I')
FILES={'all':'pf-original.json','following':'pf-all.json','full':'pf-combined.json'}


def extend(a,c,g):
    game,bank,_=setup(a.study,c)
    old=a.study/'study150'/c
    root=a.study/'study151'/c
    root.mkdir(parents=True,exist_ok=True)
    prior=load(old/f'{g}.json')
    transfer=load(a.records/f'full-next-{c}-{g}.json')
    trial=load(old/g/'trial.json')
    if (trial['steps']!=81 or prior['steps']!=80 or trial['binary']!=checksum(a.binary) or
            any(prior[k]!=transfer[k] for k in ('seed','config','prefix','binary','profiles'))):
        raise ValueError('different source')
    folder=root/g
    if a.stage=='learn':
        learn(a.binary,a.study,a.records,root,c,g,plan=(game,bank,{**trial,'steps':240},SEEDS[c][0]))
    cfg=load(folder/'trial.json')
    t=load(root/f'{g}.json')
    if (cfg['steps']!=241 or t['steps']!=240 or inputs(folder)!=inputs(old/g) or
            any(cfg[k]!=trial[k] for k in ('seed','prefix','first','boards','arm','seats','threads','window','binary','eval_seed','eval_boards')) or
            t['frozen']!=prior['frozen'] or t['frozen']!=checksum(folder/'frozen-tables.bin') or
            t['config']!=checksum(folder/'input.toml') or t['binary']!=checksum(a.binary)):
        raise ValueError('unmatched training run')
    hashes={k:checksum(folder/f) for k,f in FILES.items()}
    if any(t['profiles'][k]!=hashes[k] for k in ('all','following')) or len(set(hashes.values()))!=3:
        raise ValueError('invalid endpoint')
    proof=oracle(folder,t['steps'])
    nxt=prepare(load(folder/'pf-next.json'))[0]
    proof['following']=error(nxt,prepare(load(folder/'pf-all.json'))[0])
    entry,=[line.split() for line in (folder/'stderr.log').read_text(encoding='utf-8').splitlines() if line.startswith('COMBINED ')]
    _,step,n,*cost=entry
    head,adjust,save,aux=map(float,cost)
    total=head+adjust+save
    actual=t['next_seconds']-total-aux
    if int(step)!=241 or int(n)<=0 or proof['following']>1e-10 or min(actual,head,adjust,save,aux)<=0:
        raise ValueError('invalid projection')
    row=dict(case=c,seed=t['seed'],steps=t['steps'],prefix=t['prefix'],frozen=t['frozen'],binary=t['binary'],config=t['config'],
             source=checksum(a.records/f'full-next-{c}-{g}.json'),profiles=hashes,check=proof,head=head,adjust=adjust,save=save,
             total=total,actual=actual,ratio=total/actual,training=t['second'])
    write(a.records/f'long-next-{c}-{g}.json',row)
    print('LONG_MATCH',c,g,t['seed'],proof,round(total*1000,3),round(actual*1000,3),flush=True)


def grade(a,c):
    game,bank,_=setup(a.study,c)
    root=a.study/'study151'/c
    source=a.records/f'ahead-flow-{c}.json'
    control=load(source)
    early=a.records/f'full-grade-{c}.json'
    prior=load(early)
    expected=control['bank']
    files=[root/g/f for g in 'ab' for f in FILES.values()]
    training=[a.records/f'long-next-{c}-{g}.json' for g in 'ab']
    if (prior['reference']!=checksum(source) or control['cohort']!=checksum(bank/'pf-all.json') or
            [checksum(f) for f in files]!=[load(p)['profiles'][k] for p in training for k in FILES] or
            [load(p)['seed'] for p in training]!=[t['seed'] for t in control['training']] or checksum(a.binary)!=expected['binary']):
        raise ValueError('reference changed')
    if a.stage=='grade':
        write(root/'prices.json',replay(a.binary,a.cache,bank,root/'eval',files,seed=expected['eval_seed']))
    scores=load(root/'prices.json')
    if (any(scores[k]!=expected[k] for k in ('binary','sha256','threads','eval_seed','eval_boards')) or
            scores['profiles']!=[checksum(f) for f in files]):
        raise ValueError('different holdout')
    paired=report(root,game,scores,modes=tuple(FILES),prices_dir=root/'eval',fixed_paths=[bank/'pf-all.json']*2)['paired']
    for panel in paired.values():
        for row in panel:
            row.pop('other')
    scores.pop('scores')
    impact={k:difference(paired['full'],paired[k]) for k in ('all','following')}
    horizon={k:difference(paired[k],prior['samples'] if k=='full' else control['paired'][k]) for k in FILES}
    write(a.records/f'long-grade-{c}.json',dict(case=c,training=[checksum(p) for p in training],early=checksum(early),
              prices=scores,paired=paired,impact=impact,horizon=horizon))
    for name,rows in [('impact',impact),('horizon',horizon)]:
        print('LONG_SCORE',c,name,{k:[round(mean(x),7) for x in t.values()] for k,t in rows.items()},flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=['learn','verify','grade','saved'])
    p.add_argument('cases',nargs='+',choices=CASES)
    a=p.parse_args()
    for c in a.cases:
        if a.stage in ('learn','verify'):
            for g in 'ab':
                extend(a,c,g)
        else:
            grade(a,c)
