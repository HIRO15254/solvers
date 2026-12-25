"""Compare saved updates at identical prices; select hands without either learner."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from holdout_transfer import CASES
from joint_export import PATHS,setup
from ordered_train import load,write
from screen import checksum
from sync_report import opener,rows
from transfer_scores import COMBOS,cohort,measure


LABELS={'B':'3人100bb・3x','F':'3人100bb・2.5x','I':'3人80bb・Ante','A':'4人150bb・Ante',
        'N3':'3人60bb・レーキなし','N4':'4人120bb・Ante'}
FIELDS=('conv','held','absolute','signed','bias')


def evaluate(study,records,c):
    if c in CASES:
        root=study/'study131'/c
        bank=root/'bank'
        game=CASES[c][0]
        src=records/f'holdout-transfer-{c}.json'
    else:
        root=study/'study108'/c
        game,bank,_=setup(study,c)
        src=records/f'joint-export-{c}.json'
    d=load(src)
    ref=d['bank']
    fixed=bank/'pf-all.json'
    if (ref['seed']!=load(bank/'trial.json')['seed'] or any(checksum(bank/f)!=v for f,v in ref['sha256'].items()) or
            len({ref['seed'],ref['eval_seed'],ref['eval_seed']+1,*(t['seed'] for t in d['training'])})!=5):
        raise ValueError('changed or non-independent source')
    opening=f'raise-to:{game.opening}'
    # The 150bb reference has no qualifying hand at BTN. Preserve zero coverage;
    # never relax the cutoff or impute zero error to this seat.
    sizes={}
    selected={}
    for row in load(fixed)['nodes']:
        if not opener(row):
            continue
        seat=row['actor']
        if row['actions']!=['fold',opening] or seat in sizes:
            raise ValueError('wrong opening menu')
        w={i:COMBOS[i]*f*p for i,(f,p) in enumerate(row['probabilities']) if .1<=p<=.9}
        sizes[seat]=len(w)
        if w:
            selected[seat]=(row['path'],w)
    own=[cohort(root/g/PATHS['all'],opening) for g in 'ab']
    if not selected or any(x.keys()!=sizes.keys() for x in own):
        raise ValueError('incomplete reference')
    sources=[(root,tuple(PATHS))]
    if c=='F':
        # The direct exporter reproduced the original and extra-step PFs byte-for-byte.
        sources=[(study/'study95'/c,('all','adjusted','following')),(root,('both',))]
    samples={}
    for folder,order in sources:
        r=load(folder/'prices.json')
        if any(r[k]!=ref[k] for k in ('binary','eval_seed','eval_boards','sha256','threads')):
            raise ValueError('continuation or prices changed')
        scores={(s['name'],s['seed']):s['eval'] for s in r['scores']}
        for j,k in enumerate(order):
            if k not in PATHS:
                continue
            if r['profiles'][j::len(order)]!=[t['profiles'][k] for t in d['training']]:
                raise ValueError('strategy order mismatch')
            samples[k]=[]
            for old in d['paired'][k]:
                learner,draw=old['learner'],old['draw']
                name=f'control{learner*len(order)+j}-all'
                ev=scores[name,draw]
                prices={x['actor']:x for x in rows(folder/'prices'/f'{name}-{draw}.jsonl.zst') if opener(x)}
                if (ev['nash_conv']/game.seats!=old['conv'] or ev['held_nash_conv']/game.seats!=old['held'] or
                        any(x['actions']!=['fold',opening] for x in prices.values()) or
                        any(old[f]!=v for f,v in measure(prices,own[learner]).items() if f!='seat')):
                    raise ValueError('different independent price')
                value=measure({s:prices[s] for s in selected},selected)
                samples[k].append(dict(learner=learner,draw=draw,conv=old['conv'],held=old['held'],**value))
    if set(samples)!=set(PATHS):
        raise ValueError('missing comparisons')
    summary={k:{f:mean(row[f] for row in samples[k]) for f in FIELDS} for k in PATHS}
    for k in PATHS:
        values=d['paired'][k]
        for source,panel in [('own',values),('other',[t['other'] for t in values])]:
            for f in ('absolute','signed','bias'):
                summary[k][source+'_'+f]=mean(x[f] for x in panel)
    costs=[sum(t['times']['both'].values())/t['next_seconds'] for t in d['training']]
    return dict(source=src.name,sha256=checksum(src),cohort=checksum(fixed),seed=ref['seed'],counts=sizes,
                learners=[t['seed'] for t in d['training']],relative_cost=costs,paired=samples,summary=summary)


def diagnostics(cases):
    for control in ('all','following'):
        for field in ('conv','held','absolute','bias','other_absolute','other_bias','own_absolute','own_bias'):
            changes={c:d['summary']['both'][field]-d['summary'][control][field] for c,d in cases.items()}
            print(control,field,sum(v<0 for v in changes.values()),{c:round(v,6) for c,v in changes.items()})
    print('cost range',min(min(x['relative_cost']) for x in cases.values()),max(max(x['relative_cost']) for x in cases.values()))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    a=p.parse_args()
    data={c:evaluate(a.study,a.records,c) for c in LABELS}
    diagnostics(data)
    write(a.records/'fixed-bank-cohorts.json',data)
