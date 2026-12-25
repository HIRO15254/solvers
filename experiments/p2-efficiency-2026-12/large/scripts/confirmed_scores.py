"""Check the direction-only training rule on the matched six-seat bank and smaller games."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import mean

from compare import COMBOS,CLASSES
from confirmed_rfi import DRAWS
from ordered_train import load,write
from pure_horizon import comparison
from screen import checksum
from six_effect import ESTIMATORS,parse
from transfer_scores import cohort


FIELDS=('conv','held','absolute','signed','bias','other_abs','other_bias')
MODES=('both','confirmed')


def checked_rule(t):
    n=t['steps']
    if t['share']!=4*n*n/(4*n*n+n*(n+1)*(2*n+1)/6) or t['seconds']<=0 or t['both']==t['after']:
        raise ValueError('different rule or empty update')
    for v in t['seats'].values():
        positive=negative=0.
        for h in v['changes']:
            shift=h['new']-h['old']
            if (not 0<h['new']<1 or shift*h['late']<=0 or abs(shift-t['share']*(h['initial']-h['old']))>1e-14):
                raise ValueError('wrong size or direction')
            m=COMBOS[CLASSES.index(h['hand'])]*shift
            positive+=max(0,m)
            negative+=max(0,-m)
        if max(abs(v['up']-positive),abs(v['down']-negative))>1e-10:
            raise ValueError('incorrect change total')


def six(study,root,records):
    older=records/'six-early.json'
    ref=load(older)
    source=study/'study69/G'
    cohorts=[cohort(source/g/'pf-all.json','raise-to:3') for g in 'ab']
    panels=[]
    training=[]
    prior=load(records/'six-effect.json')['training']
    for i,g in enumerate('ab'):
        src=root/'G'/g
        t=load(src/'training.json')
        checked_rule(t)
        training.append(t)
        frozen=prior[i]
        if (any(t[k]!=frozen[k] for k in ('seed','base','both','steps')) or checksum(src/'confirmed.json')!=t['after'] or
                t['history']!=checksum(source/g/'training.jsonl.zst') or t['prefix']!=checksum(source/g/'prefix-4.json')):
            raise ValueError('unmatched six-player source')
        expected=dict(ref['trial'],eval_seed=71510 if i else 71400)
        modes={'confirmed':t['after']} if not i else {'both':t['both'],'confirmed':t['after']}
        x=parse(src/'prices',src/'prices.json',expected,cohorts,i,modes)
        if not i:
            x['both']=ref['paired']['both']
            for sample in x['both']:
                for estimate in sample.values():
                    estimate['seat']={int(s):v for s,v in estimate['seat'].items()}
        panels.append(x)
    summary={}
    for k in ESTIMATORS:
        paired={m:[] for m in MODES}
        for i,panel in enumerate(panels):
            for m in MODES:
                for j,block in enumerate(panel[m]):
                    z=block[k]
                    if any((t['classes'],t['weight'])!=(panel['both'][j][k]['seat'][s]['classes'],panel['both'][j][k]['seat'][s]['weight'])
                           for s,t in z['seat'].items()):
                        raise ValueError('different locked hands')
                    paired[m].append(dict(learner=i,draw=(71510 if i else 71400)+j,**z))
        summary[k]=dict(paired=paired,summary={m:{f:mean(x[f] for x in p) for f in FIELDS} for m,p in paired.items()})
        for i in range(2):
            print('SIX',k,training[i]['seed'],[[round(mean(p[j][f] for j in (2*i,2*i+1)),7) for f in FIELDS] for p in paired.values()])
    write(records/'confirmed-rfi-G.json',dict(reference=checksum(older),case='G',training=training,methods=summary))


def aggregate(records):
    data=[]
    for c in 'GBIAD':
        result=load(records/f'confirmed-rfi-{c}.json')
        if c!=result['case'] or len(result['training'])!=2:
            raise ValueError('changed audit')
        for t in result['training']:
            checked_rule(t)
        if c=='G':
            if checksum(records/'six-early.json')!=result['reference']:
                raise ValueError('different baseline')
            bank=load(records/'six-early.json')['trial']
            panels=result['methods']
        else:
            bank=result['bank']
            if (bank['profiles']!=[t[k] for t in result['training'] for k in ('both','after')] or
                    bank['eval_seed']!=DRAWS[c] or result['fail']!=comparison(result,'both','confirmed')):
                raise ValueError('different evaluation')
            panels={'main':result}
        if len({bank['seed'],*(t['seed'] for t in result['training'])})!=3:
            raise ValueError('shared training seed')
        sets={}
        for k,panel in panels.items():
            sets[k]={}
            for m in MODES:
                rows=[]
                for ix,row in enumerate(panel['paired'][m]):
                    expected=71510 if c=='G' and ix>=2 else DRAWS[c]
                    if row['learner']!=ix//2 or row['draw']!=expected+ix%2:
                        raise ValueError('inconsistent draw order')
                    vals={f:row[f] for f in FIELDS[:5]}
                    if c=='G':
                        vals.update(other_abs=row['other_abs'],other_bias=row['other_bias'],outside=row['outside'],gains=row['gains'])
                    else:
                        vals.update(other_abs=row['other']['absolute'],other_bias=row['other']['bias'],gains=[row['gains'][str(i)] for i in range(len(row['gains']))])
                    if abs(mean(vals['gains'])-vals['conv'])>1e-10:
                        raise ValueError('seat gain mismatch')
                    for group in (['seat'] if c=='G' else ['seat','other']):
                        def classes(t):
                            q=t['seat'] if group=='seat' else t['other']['seat']
                            return {s:(x['classes'],x['weight']) for s,x in q.items()}
                        if classes(row)!=classes(panel['paired']['both'][ix]):
                            raise ValueError('different mixed-hand definition')
                    rows.append(vals)
                if len(rows)!=4 or any(abs(mean(x[f] for x in rows)-panel['summary'][m][f])>1e-12 for f in FIELDS):
                    raise ValueError('average mismatch')
                sets[k][m]=rows
        data.append(dict(case=c,bank=bank['seed'],boards=bank['eval_boards'],seed=DRAWS[c],training=result['training'],sets=sets))
        print(c,[(m,[round(mean(z[f] for z in p),7) for f in FIELDS]) for m,p in sets['current' if c=='G' else 'main'].items()])
    return data


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for f in ('study','root','records'):
        p.add_argument(f,type=Path)
    a=p.parse_args()
    six(a.study,a.root,a.records)
    aggregate(a.records)
