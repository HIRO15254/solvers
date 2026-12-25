"""Apply the same reach-balanced transform to next-step PF. Grade all arms on fresh common draws."""
from argparse import ArgumentParser
from dataclasses import asdict
from pathlib import Path
from statistics import mean
from time import perf_counter

from bank_replay import replay
from holdout_transfer import CASES
from joint_export import PATHS,setup
from ordered_train import load,write
from policy_curve import transform
from screen import checksum
from sync_report import opener,rows
from transfer_scores import COMBOS,measure,report


DRAWS={'N3':146100,'N4':146110,'B':146120,'F':146130,'I':146140,'A':146150}
MODES=(*PATHS,'ahead')


def paths(study,c):
    if c in CASES:
        source=study/'study131'/c
        return source,CASES[c][0],source/'bank'
    game,bank,_=setup(study,c)
    return study/'study108'/c,game,bank


def run(a,c):
    source,game,bank=paths(a.study,c)
    root=a.study/'study146'/c
    anchor=load(a.records/'fixed-bank-cohorts.json')[c]
    if checksum(a.records/anchor['source'])!=anchor['sha256'] or checksum(bank/'pf-all.json')!=anchor['cohort']:
        raise ValueError('fixed cohort changed')
    ref=load(a.records/anchor['source'])
    draw=DRAWS[c]
    before=ref['bank']
    if len({before['eval_seed'],before['eval_seed']+1,before['seed'],draw,draw+1,*(t['seed'] for t in ref['training'])})!=7:
        raise ValueError('overlapping samples')
    outputs=[]
    training=[]
    if not a.saved:
        root.mkdir(parents=True)
    for g,t in zip('ab',ref['training'],strict=True):
        files={k:source/g/v for k,v in PATHS.items()}
        if c in CASES:
            files['following']=a.study/'study145'/c/g/'pf-next.json'
        if {k:checksum(v) for k,v in files.items()}!=t['profiles']:
            raise ValueError('PF source mismatch')
        dest=root/f'{g}.json'
        if not a.saved:
            start=perf_counter()
            pf=load(files['following'])
            totals=transform(pf,'redistribute')
            write(dest,pf)
            training.append(dict(**totals,seed=t['seed'],reference=t['profiles'],result=checksum(dest),wall=perf_counter()-start))
        outputs.extend([*files.values(),dest])
    if not a.saved:
        write(root/'training.json',training)
        write(root/'replay.json',replay(a.binary,a.cache,bank,root/'prices',outputs,seed=draw))
    training=load(root/'training.json')
    scores=load(root/'replay.json')
    if (any(scores[k]!=before[k] for k in ('sha256','binary','threads','eval_boards')) or
            scores['eval_seed']!=draw or scores['binary']!=checksum(a.binary) or
            scores['profiles']!=[checksum(p) for p in outputs] or
            [v['result'] for v in training]!=scores['profiles'][3::4] or
            any(v['largest_shift']>1e-10 or v['changed']!=v['total'] for v in training)):
        raise ValueError('mismatched report or action totals')
    own=report(root,game,scores,modes=MODES,prices_dir=root/'prices',fixed_paths=[source/g/'pf-original.json' for g in 'ab'])
    # Use the same held-out class IDs as study 139. Empty seats remain outside
    # the RFI aggregate, never outside the NashConv and Held calculations.
    selected={}
    fixed=anchor['paired']['all'][0]['seat']
    for node in load(bank/'pf-all.json')['nodes']:
        if not opener(node):
            continue
        seat=node['actor']
        if not anchor['counts'][str(seat)]:
            continue
        ref_seat=fixed[str(seat)]
        weights={i:COMBOS[i]*f*p for i,(f,p) in enumerate(node['probabilities']) if .1<=p<=.9}
        if list(weights)!=ref_seat['classes'] or sum(weights.values())!=ref_seat['weight']:
            raise ValueError('changed hand list or weights')
        selected[seat]=(node['path'],weights)
    if {str(k) for k in selected}!=fixed.keys() or not selected:
        raise ValueError('missing independent RFI sample')
    results=dict(summary={},paired={},counts=anchor['counts'])
    for i,mode in enumerate(MODES):
        samples=[]
        for row in own['paired'][mode]:
            name=f'control{row["learner"]*len(MODES)+i}-all'
            prices={x['actor']:x for x in rows(root/'prices'/f'{name}-{row["draw"]}.jsonl.zst')
                    if x['actor'] in selected and opener(x)}
            sample={k:row[k] for k in ('learner','draw','conv','held','worst','gains')}
            samples.append(dict(**sample,**measure(prices,selected)))
        results['paired'][mode]=samples
        results['summary'][mode]={k:mean(row[k] for row in samples) for k in ('conv','held','worst','absolute','signed','bias')}
    scores.pop('scores')
    write(a.records/f'ahead-flow-{c}.json',dict(case=c,game=asdict(game),bank=scores,cohort=anchor['cohort'],
          training=training,own=own['summary'],**results))
    s=results['summary']
    print('FLOW_SCORE',c,[(k,round(s['ahead'][k]-s['following'][k],7)) for k in ('conv','held','absolute','signed','bias')],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('cases',nargs='+',choices=DRAWS)
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
