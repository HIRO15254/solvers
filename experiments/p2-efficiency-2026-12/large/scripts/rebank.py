"""Cross old and new postflop banks with old and new independent RFI hand lists."""
from argparse import ArgumentParser
from functools import partial
import os
from pathlib import Path
from statistics import mean

from ahead_flow import DRAWS,MODES,PATHS,load,write,checksum,paths
from holdout_transfer import make_plan
from ordered_train import inputs
from sync_report import opener,rows
from sync_run import trial
from transfer_game import build
from transfer_scores import COMBOS,measure


SEEDS={'N3':147003,'N4':147004}
LABELS=('old','new')


def select(bank,game):
    out={}
    ids=set()
    for x in load(bank/'pf-all.json')['nodes']:
        if not opener(x):
            continue
        s=x['actor']
        if x['actions']!=['fold',f'raise-to:{game.opening}'] or s in ids:
            raise ValueError('different opening')
        ids.add(s)
        weights={c:COMBOS[c]*p*q for c,(p,q) in enumerate(x['probabilities']) if .1<=q<=.9}
        if weights:
            out[s]=x['path'],weights
    if not out:
        raise ValueError('no independent fixed cohort')
    return out


def run(a,c):
    source,game,old=paths(a.study,c)
    root=a.study/'study147'/c
    new=root/'bank'
    ref=a.study/'study146'/c
    anchor=load(a.records/f'ahead-flow-{c}.json')
    prior=load(old/'trial.json')
    _,_,cfg,start=make_plan(c,source)
    draw=DRAWS[c]
    seed=SEEDS[c]
    if (seed in (start,start+10,draw,draw+1,prior['seed']) or prior['binary']!=checksum(a.binary) or
            anchor['bank']['eval_seed']!=draw):
        raise ValueError('seed collision or different reference')
    candidates=[]
    for g in 'ab':
        for mode in MODES:
            candidates.append(ref/f'{g}.json' if mode=='ahead' else source/g/PATHS[mode])
    if [checksum(p) for p in candidates]!=anchor['bank']['profiles']:
        raise ValueError('PF inputs changed')
    if not a.saved:
        root.mkdir(parents=True)
        for name in ('SYNC_PLANES','SYNC_MATCH','SYNC_INITIAL'):
            os.environ.pop(name,None)
        for i,path in enumerate(candidates):
            (root/f'pf-{i}.json').hardlink_to(path)
        trial(a.binary,root,'bank',game.seats,cfg['steps'],cfg['boards'],cfg['eval_boards'],cfg['first'],seed,
              cfg['window'],'single',arm='base',eval_seed=draw,make_fixture=partial(build,game=game),
              compare=[('.',str(i)) for i in range(len(candidates))])
    t=load(new/'trial.json')
    if (inputs(old)!=inputs(new) or t['binary']!=prior['binary'] or t['seed']!=seed or t['eval_seed']!=draw or
            t['config']!=checksum(new/'input.toml') or any(t[k]!=prior[k] for k in ('first','steps','boards','eval_boards','threads','arm')) or
            [checksum(root/f'pf-{i}.json') for i in range(len(candidates))]!=anchor['bank']['profiles'] or
            t['compare']!=[['.',str(i)] for i in range(len(candidates))]):
        raise ValueError('wrong training or replay conditions')
    fingerprints={k:checksum(new/k) for k in ('hu-all.bin.zst','frozen-tables.bin','pf-all.json',f'prefix-{t["first"]}.json')}
    if any(v==checksum(old/k) or checksum(old/k)!=anchor['bank']['sha256'][k] for k,v in fingerprints.items()):
        raise ValueError('wrong or unaltered bank')
    cohorts={k:select(p,game) for k,p in zip(LABELS,(old,new),strict=True)}
    panel={}
    for key,folder,run in [('old',ref/'prices',load(ref/'replay.json')),('new',new,t)]:
        summary={(s['name'],s['seed']):s['eval'] for s in run['scores']}
        by_mode={}
        for i,mode in enumerate(MODES):
            result=[]
            for j in range(2):
                name=f'control{j*len(MODES)+i}-all'
                for sample in (draw,draw+1):
                    score=summary[name,sample]
                    gains=[s['gain'] for s in score['seats']]
                    if len(gains)!=game.seats or abs(sum(gains)-score['nash_conv'])>1e-9:
                        raise ValueError('missing seat')
                    prices={r['actor']:r for r in rows(folder/f'{name}-{sample}.jsonl.zst') if opener(r)}
                    if any(x['actions']!=['fold',f'raise-to:{game.opening}'] for x in prices.values()):
                        raise ValueError('wrong action menu')
                    hand={k:measure({s:prices[s] for s in selected},selected) for k,selected in cohorts.items()}
                    row=dict(learner=j,draw=sample,conv=score['nash_conv']/game.seats,
                             held=score['held_nash_conv']/game.seats,worst=max(gains),**hand)
                    if key=='old':
                        orig=anchor['paired'][mode][len(result)]
                        if (any(row[f]!=orig[f] for f in ('learner','draw','conv','held','worst')) or
                                any(hand['old'][f]!=orig[f] for f in ('absolute','signed','bias'))):
                            raise ValueError('old comparison did not reproduce')
                    result.append(row)
            by_mode[mode]=result
        panel[key]=by_mode
    data=dict(case=c,seed=seed,draw=draw,control=checksum(a.records/f'ahead-flow-{c}.json'),config=t['config'],
              hashes=fingerprints,binary=t['binary'],seconds=t['wall'],eval_boards=t['eval_boards'],samples=panel,
              counts={k:{s:len(w) for s,(_,w) in values.items()} for k,values in cohorts.items()})
    write(a.records/f'rebank-{c}.json',data)
    print('BANK_MATCH',c,data['counts'],{k:mean(r['conv'] for r in v) for k,v in panel['new'].items()},flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('cases',nargs='+',choices=SEEDS)
    p.add_argument('--saved',action='store_true')
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
