"""Reprice only priority. Read previous controls on both banks and split out newly selected RFI hands."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from bank_replay import replay
from common_transfer_report import KEYS
from ordered_train import inputs
from rebank import LABELS,MODES,SEEDS,checksum,load,measure,opener,paths,rows,select,write


COHORTS=(*LABELS,'fresh')


def quote(path,fixed,game):
    prices={r['actor']:r for r in rows(path) if opener(r)}
    if any(v['actions']!=['fold',f'raise-to:{game.opening}'] for v in prices.values()):
        raise ValueError('different decision menu')
    return {k:measure({s:prices[s] for s in v},v) for k,v in fixed.items()}


def check(out,ref):
    if (any(out[k]!=ref[k] for k in ('absolute','signed','bias')) or
            {str(s):v for s,v in out['seat'].items()}!=ref['seat']):
        raise ValueError('different prices or hand weights')


def sources(a,c):
    _,game,old=paths(a.study,c)
    new=a.study/'study147'/c/'bank'
    control=a.records/f'ahead-flow-{c}.json'
    grade=a.records/f'priority-grade-{c}.json'
    rep=a.records/f'rebank-{c}.json'
    ref=load(control)
    initial=load(grade)
    cross=load(rep)
    old_price=a.study/'study168'/c
    files=[old_price/f'{g}.json' for g in 'ab']
    archive=load(old_price/'scores.json')
    steps=load(new/'trial.json')
    if (cross['control']!=checksum(control) or steps['seed']!=cross['seed'] or steps['seed']!=SEEDS[c] or
            steps['eval_seed']!=cross['draw'] or inputs(old)!=inputs(new) or checksum(a.binary)!=ref['bank']['binary'] or
            any(ref['bank'][k]!=archive[k] or initial['prices'][k]!=archive[k] for k in KEYS) or
            any(checksum(new/k)!=v or checksum(old/k)==v for k,v in cross['hashes'].items()) or
            [checksum(f) for f in files]!=archive['profiles'] or archive['profiles']!=initial['prices']['profiles'] or
            [checksum(new.parent/f'pf-{i}.json') for i in range(8)]!=ref['bank']['profiles']):
        raise ValueError('incorrect historical controls or prices')
    cohorts={k:select(bank,game) for k,bank in zip(LABELS,(old,new),strict=True)}
    cohorts['fresh']={s:(path,{i:w for i,w in weights.items() if i not in cohorts['old'][s][1]})
                      for s,(path,weights) in cohorts['new'].items()}
    counts={k:{str(s):len(v[1]) for s,v in groups.items()} for k,groups in cohorts.items()}
    if any(counts[k]!=cross['counts'][k] for k in LABELS) or not all(counts['fresh'].values()):
        raise ValueError('empty holdout seat or different selector')
    result={}
    for key,prices in zip(LABELS,(a.study/'study146'/c/'prices',new),strict=True):
        result[key]={}
        for m in ('following','ahead'):
            output=[]
            for i,sample in enumerate(cross['samples'][key][m]):
                file=prices/f"control{i//2*len(MODES)+MODES.index(m)}-all-{sample['draw']}.jsonl.zst"
                common=quote(file,cohorts,game)
                for which in LABELS:
                    check(common[which],sample[which])
                if sample['learner']!=i//2 or sample['draw']!=cross['draw']+i%2:
                    raise ValueError('different order')
                output.append(dict(sample,fresh=common['fresh']))
            result[key][m]=output
    meta=dict(case=c,sources={k.name:checksum(k) for k in (control,grade,rep)},counts=counts,draw=cross['draw'],
              learners=[v['seed'] for v in ref['training']],banks=[load(old/'trial.json')['seed'],steps['seed']],boards=cross['eval_boards'])
    return game,new,files,cohorts,result,meta,initial


def run(a,c):
    game,bank,files,fixed,panel,meta,initial=sources(a,c)
    print('RECONCILED',c,meta['counts'],flush=True)
    dest=a.study/'study169'/c
    if a.stage=='grade':
        dest.mkdir(parents=True)
        write(dest/'scores.json',replay(a.binary,a.cache,bank,dest/'prices',files,seed=meta['draw']))
    for k,folder in zip(LABELS,(a.study/'study168'/c,dest),strict=True):
        prices=load(folder/'scores.json')
        if (any(prices[f]!=initial['prices'][f] for f in (*KEYS,'profiles') if f!='sha256') or
                (k=='new' and any(checksum(bank/name)!=v for name,v in prices['sha256'].items()))):
            raise ValueError('different priority scoring')
        scores=prices.pop('scores')
        if len(scores)!=4:
            raise ValueError('incomplete prices')
        batch=[]
        for i,s in enumerate(scores):
            label=f'control{i//2}-all'
            draw=meta['draw']+i%2
            ev=s['eval']
            gains=[x['gain'] for x in ev['seats']]
            if (s['name']!=label or s['seed']!=draw or len(gains)!=game.seats or abs(sum(gains)-ev['nash_conv'])>1e-9):
                raise ValueError('mismatched priority or gains')
            hands=quote(folder/'prices'/f'{label}-{draw}.jsonl.zst',fixed,game)
            row=dict(learner=i//2,draw=draw,conv=ev['nash_conv']/game.seats,held=ev['held_nash_conv']/game.seats,worst=max(gains),**hands)
            if k=='old':
                check(hands['old'],initial['rows'][i])
                if any(row[h]!=initial['rows'][i][h] for h in ('learner','draw','conv','held','worst')):
                    raise ValueError('old bank did not reproduce')
            batch.append(row)
        panel[k]['priority']=batch
        if k=='new':
            meta['prices']=prices
        for m in ('following','ahead'):
            pairs=list(zip(batch,panel[k][m],strict=True))
            def stat(h,cohort=None):
                v=[(r[cohort][h]-b[cohort][h] if cohort else r[h]-b[h]) for r,b in pairs]
                return round(mean(v),7),sum(t<0 for t in v)
            print('HOLDOUT',c,k,m,stat('conv'),stat('held'),{sel:[stat(h,sel) for h in ('absolute','bias')] for sel in COHORTS},flush=True)
    write(a.records/f'priority-holdout-{c}.json',dict(meta,panel=panel))


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('grade','saved'))
    p.add_argument('cases',nargs='+',choices=SEEDS)
    a=p.parse_args()
    for c in a.cases:
        run(a,c)
