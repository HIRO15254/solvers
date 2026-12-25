"""Grade time-matched training PFs on a common independent multi-size HU source."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from menu_grade import FIELDS,SEEDS,paths,load,write,checksum,replay,report,rfi_rows,cohort,measure
from rank_train import MODES,LIMITS

DRAWS={'N3':184031,'N4':184041}


def own_prices(folder,t,common,other,game):
    trial=load(folder/'trial.json')
    table_steps=[int(line.split()[2]) for line in trial['tables'] if line.startswith('TABLE 2 ')]
    if table_steps!=[1,8,16] or trial['eval_boards']!=8:
        raise ValueError('different refresh sequence or sample')
    fixed=cohort(common,f'raise-to:{game.opening}')
    rows=[]
    for j,s in enumerate(trial['scores']):
        d=trial['eval_seed']+j
        if s['name']!='all-all' or s['seed']!=d:
            raise ValueError('wrong endpoint or draw')
        path=folder/f'all-all-{d}.jsonl.zst'
        prices=rfi_rows(path)
        ev=s['eval']
        gains={v['seat']:v['gain'] for v in ev['seats']}
        if len(gains)!=game.seats or abs(sum(gains.values())-ev['nash_conv'])>1e-9:
            raise ValueError('inconsistent native gains')
        rows.append(dict(draw=d,conv=ev['nash_conv']/game.seats,held=ev['held_nash_conv']/game.seats,
                         gains=gains,prices=checksum(path),cross=measure(prices,other),**measure(prices,fixed)))
    if len(rows)!=2:
        raise ValueError('missing native evaluation')
    return dict(timed=[x for x in table_steps if x<=t['step']],end=table_steps,rows=rows)


def score(a,c):
    _,game,selector=paths(a.study,c)
    fixed=selector/'pf-all.json'
    bank=a.study/'study178'/c/'bank'
    root=a.study/'study184'/c
    prices_dir=root/('end-prices' if a.end else 'prices')
    data_file=prices_dir.with_suffix('.json')
    native=[]
    src=a.records/f'menu-transfer-{c}.json'
    ref=load(src)
    cfg=load(bank/'trial.json')
    draw=DRAWS[c]
    if (checksum(bank/'trial.json')!=ref['trial'] or cfg['seed']!=SEEDS[c][0] or checksum(fixed)!=ref['cohort'] or
            any(checksum(bank/k)!=v for k,v in ref['bank'].items()) or
            checksum(a.binary)!=load(a.records/f'split-rebank-{c}.json')['bank']['binary']):
        raise ValueError('changed independent continuation, selector or replay')
    seeds=[draw,draw+1,cfg['seed'],cfg['eval_seed'],cfg['eval_seed']+1,load(selector/'trial.json')['seed']]
    sources=[]
    files=[]
    cross=[]
    for g in 'ab':
        control=load(a.records/f'menu-train-{c}-{g}.json')
        seeds.append(control['seed'])
        other=a.study/'study181'/c/g/'pf-original.json'
        if checksum(other)!=control['files']['original']:
            raise ValueError('changed second selector')
        cross.append(cohort(other,f'raise-to:{game.opening}'))
        for m in MODES:
            rec=a.records/f'rank-train-{c}-{g}-{m}.json'
            t=load(rec)
            file=root/g/m/('pf-all.json' if a.end else 'pf-clock.json')
            if (t['mode']!=m or t['seed']!=control['seed'] or t['limit']!=LIMITS[c][0] or
                    checksum(file)!=t['files'][file.name] or checksum(file.parent/'trial.json')!=t['trial']):
                raise ValueError('wrong timed profile')
            sources.append(checksum(rec))
            files.append(file)
    if len(seeds)!=len(set(seeds)):
        raise ValueError('not independent')
    if a.stage=='grade':
        write(data_file,replay(a.binary,a.cache,bank,prices_dir,files,seed=draw))
    prices=load(data_file)
    if (prices['eval_seed']!=draw or prices['profiles']!=[checksum(f) for f in files] or
            prices['sha256']!=ref['bank'] or prices['binary']!=checksum(a.binary) or
            prices['eval_boards']!=cfg['eval_boards'] or prices['threads']!=cfg['threads']):
        raise ValueError('different grade protocol')
    panel=report(root,game,prices,modes=MODES,prices_dir=prices_dir,fixed_paths=[fixed,fixed])['paired']
    prices.pop('scores')
    for k,m in enumerate(MODES):
        for row,old in zip(panel[m],ref['paired']['control'],strict=True):
            i=row['learner']
            row.pop('other')
            if (old['learner']!=i or row['draw']-draw!=old['draw']-ref['draw'] or
                    any({str(s):v[key] for s,v in row['seat'].items()}!={s:v[key] for s,v in old['seat'].items()}
                        for key in ('classes','weight'))):
                raise ValueError('inconsistent fixed hands or draw order')
            path=prices_dir/f"control{i*len(MODES)+k}-all-{row['draw']}.jsonl.zst"
            row.update(cross=measure(rfi_rows(path),cross[1-i]),prices=checksum(path))
    out=dict(case=c,training=sources,source=checksum(src),draw=draw,bank=prices,paired=panel)
    dest=a.records/f'rank-grade-{c}.json'
    if a.end:
        for i,g in enumerate('ab'):
            for m in MODES:
                t=load(a.records/f'rank-train-{c}-{g}-{m}.json')
                native.append(own_prices(root/g/m,t,fixed,cross[1-i],game))
        out.update(native=native)
        dest=a.records/f'rank-end-{c}.json'
    if a.stage=='check':
        if load(dest)!=json.loads(json.dumps(out,allow_nan=False)):
            raise ValueError('grade receipt mismatch')
    else:
        write(dest,out)
    for i in range(2):
        pair=list(zip(panel['average'][2*i:2*i+2],panel['current'][2*i:2*i+2],strict=True))
        print('GRADE',c,i,'delta',[round(mean(x[k]-y[k] for x,y in pair),7) for k in FIELDS],
              'cross',[round(mean(x['cross'][k]-y['cross'][k] for x,y in pair),7) for k in FIELDS[2:]],
              'seats',[round(mean(x['gains'][s]-y['gains'][s] for x,y in pair),7) for s in range(game.seats)],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    p.add_argument('cases',nargs='+',choices=DRAWS)
    p.add_argument('--end',action='store_true',help='Also compare native grades, using equal final-pass counts')
    a=p.parse_args()
    for c in a.cases:
        score(a,c)
