"""Keep the original mixed-hand cohort, replace the continuation and draw new common boards."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from ahead_flow import paths
from bank_replay import replay
from ordered_train import inputs,load,write
from screen import checksum
from transfer_scores import report


SEEDS={'N3':(147003,164031),'N4':(147004,164041)}
FIELDS=('conv','held','absolute','bias','signed')


def measure(a,c):
    _,game,before=paths(a.study,c)
    bank=a.study/'study147'/c/'bank'
    original=a.records/f'ahead-flow-{c}.json'
    source=a.records/f'split-native-grade-{c}.json'
    ref=load(original)
    tested=load(source)
    cfg=load(bank/'trial.json')
    seed,draw=SEEDS[c]
    cohort=before/'pf-all.json'
    if (tested['ref']!=checksum(original) or ref['cohort']!=checksum(cohort) or
            cfg['seed']!=seed or inputs(bank)!=inputs(before) or cfg['eval_boards']!=ref['bank']['eval_boards'] or
            checksum(a.binary)!=ref['bank']['binary'] or any(checksum(bank/k)==ref['bank']['sha256'][k] for k in ('hu-all.bin.zst','frozen-tables.bin'))):
        raise ValueError('continuation is not an independent match')
    files=[]
    seeds=[seed,draw,draw+1,ref['bank']['eval_seed'],ref['bank']['eval_seed']+1,load(before/'trial.json')['seed']]
    for i,g in enumerate('ab'):
        path=a.records/f'split-native-{c}-{g}.json'
        t=load(path)
        seeds.append(t['seed'])
        if (tested['training'][i]!=checksum(path) or tested['prices']['profiles'][i]!=t['output'] or
                ref['training'][i]['reference']['following']!=t['control']):
            raise ValueError('not the same learner')
        folder=a.study/'study163'/c/g
        pair=[folder/'pf-all.json',folder/'pf-first.json']
        if [checksum(f) for f in pair]!=[t['control'],t['output']]:
            raise ValueError('changed PF')
        files.extend(pair)
    if len(set(seeds))!=len(seeds):
        raise ValueError('non-independent seeds')
    root=a.study/'study164'/c
    if a.stage=='grade':
        root.mkdir(parents=True)
        write(root/'prices.json',replay(a.binary,a.cache,bank,root/'prices',files,seed=draw))
    prices=load(root/'prices.json')
    if (prices['binary']!=checksum(a.binary) or prices['profiles']!=[checksum(p) for p in files] or
            prices['eval_seed']!=draw or prices['eval_boards']!=cfg['eval_boards'] or
            any(checksum(bank/k)!=v for k,v in prices['sha256'].items())):
        raise ValueError('wrong price set')
    rows=report(root,game,prices,modes=('control','first'),prices_dir=root/'prices',fixed_paths=[cohort,cohort])['paired']
    prices.pop('scores')
    for panel in rows.values():
        for cur,old in zip(panel,tested['rows'],strict=True):
            cur.pop('other')
            if (cur['learner']!=old['learner'] or cur['draw']-draw!=old['draw']-ref['bank']['eval_seed'] or
                    any({str(i):s[k] for i,s in cur['seat'].items()}!={i:s[k] for i,s in old['seat'].items()} for k in ('classes','weight'))):
                raise ValueError('different hand selector or ordering')
    write(a.records/f'split-rebank-{c}.json',dict(source=checksum(source),seed=seed,trial=checksum(bank/'trial.json'),
          cohort=checksum(cohort),case=c,bank=prices,paired=rows))
    for i in range(2):
        print('NEW_PRICE',c,seeds[-2+i],*[round(mean(x[k]-y[k] for x,y in zip(rows['first'],rows['control'],strict=True)
              if x['learner']==i),7) for k in FIELDS],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('grade','saved'))
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    for c in a.cases:
        measure(a,c)
