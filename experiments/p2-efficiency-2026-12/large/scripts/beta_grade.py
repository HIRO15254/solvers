"""Grade the PF beta experiment without re-solving. Optional argument: completed game only.

Fixed population per game and test seed: the other seed's beta=1 policy at 1,000.
The earlier 64-iteration population is also reported as a sensitivity check. Reach
and pair weights never change with candidate or checkpoint. At matched training
time interpolate only scalar scores; physical comparisons are at exact iterations.
"""
from bisect import bisect_left
from collections import defaultdict
from contextlib import ExitStack
import hashlib
import json
import math
from statistics import mean, stdev
import sys

import rank_live_grade as live
from beta_panel import ROOT, WORK, MILESTONES, OBSERVATIONS, ARMS, SEEDS, GAMES, save
from residual_gauge import compact, CLASS


OUT=WORK/'report'
COHORTS=(1000,64)
BASE='native'
METRICS=('nash','held','all_abs','all_signed','all_positive','all_sign_distance',
         'rfi_abs','rfi_signed','rfi_positive','rfi_sign_distance')


def score(cp, nodes, cohort):
    scores=dict(nash=cp.nash,held=cp.held)
    # Identical sides select only one hypothesis on this fixed support.
    for r in live.compare_id(cohort,nodes,nodes):
        g=r['group']
        if r['weighting']!='reach' or g not in ('all','rfi'):continue
        assert r['paired_count']==r['mixed_count']>0 and r['paired_weight_coverage']==1
        for m in ('abs','signed','positive'):scores[g+'_'+m]=r['native_'+m]
        scores[g+'_sign_distance']=abs(r['native_sign_bias'])
    assert tuple(scores)==METRICS
    return scores


def matched(curve,budget):
    j=bisect_left(curve,budget,key=lambda p:p[0].seconds)
    hi,b=curve[j]
    if hi.seconds==budget:return hi.t,hi.t,b
    assert j>0
    lo,a=curve[j-1]
    f=(budget-lo.seconds)/(hi.seconds-lo.seconds)
    assert 0<f<1
    return lo.t,hi.t,{k:a[k]+f*(b[k]-a[k]) for k in METRICS}


def focus_rows(key,point,nodes):
    for node in nodes.values():
        path=compact(node.path)
        if path not in ('r3ffr12ff','fr3fr12ff'):continue
        assert node.actions==('fold','call:9','raise-to:36')
        for hand in ('66','77','88'):
            k=3*CLASS[hand]
            f,c,r=node.strategy[k:k+3]
            ef,ec,er=node.ev[k:k+3]
            yield dict(**key,t=point.t,history=path,seat='UTG' if path=='r3ffr12ff' else 'HJ',hand=hand,
                       fold=f,call=c,raise36=r,call_fold=ec-ef,raise_call=er-ec)


def load(key, ids, paths, expected):
    game,seed,ev,arm=key
    root=WORK/f'{game}-{seed}-{arm}'
    saved=json.loads(root.with_suffix('.json').read_bytes())
    with root.with_suffix('.jsonl').open('rb') as f:
        assert hashlib.file_digest(f,'sha256').hexdigest()==saved['sha256']
        f.seek(0)
        data={}
        last=0.
        for line,t in enumerate(OBSERVATIONS,1):
            offset=f.tell()
            r=json.loads(f.readline())
            assert (r['game'],r['seed'],r['eval_seed'],r['arm'])==key
            assert r['judge']=='native' and r['t']==t and r['seconds']>last
            assert all(math.isfinite(r[k]) for k in ('seconds','nash','held'))
            last=r['seconds']
            cp=live.Checkpoint(t,last,r['nash'],r['held'],offset,line)
            data[t]=cp,live.load_nodes(f,cp,ids,paths)
        assert not f.read(1)
    if key in expected:
        original=expected.pop(key)
        assert len(original)==len(data[64][1])
        assert all(n['strategy']==list(data[64][1][n['id']].strategy) for n in original)
    return data,{int(t):x for t,x in saved['samples'].items()}


def grade_game(game, expected, ranges, cohorts):
    ids,paths={},{}
    tests=[]; physical=[]; focus=[]
    runs={}
    for seed,ev in SEEDS:
        for arm in ARMS:
            key=(game,seed,ev,arm)
            runs[seed,arm]=load(key,ids,paths,expected)
    assert len(SEEDS)==2 and all(len(set(col))==2 for col in zip(*SEEDS))
    for (seed,ev),(other,_) in (SEEDS,SEEDS[::-1]):
        key=dict(game=game,seed=seed,eval_seed=ev)
        fixed={}
        for endpoint in COHORTS:
            fixed[endpoint]=list(live.frozen_cohort(runs[other,BASE][0][endpoint][1],paths))
            cohorts.writerows(dict(cohort_seed=other,**r) for r in live.cohort_rows(key,endpoint,fixed[endpoint]))
        curves={}
        for arm,beta in ARMS.items():
            data,samples=runs[seed,arm]
            for end,cohort in fixed.items():
                curves[arm,end]=[(p,score(p,nodes,cohort)) for p,nodes in data.values()]
            for t in MILESTONES:
                cp,nodes=data[t]
                ranges.writerows(live.range_rows(key,arm,cp,1000,nodes))
                if game=='btn12':focus.extend(focus_rows(dict(**key,beta=beta),cp,nodes))
                base=runs[seed,BASE][1][t]
                x=samples[t]
                assert x['accepted']==base['accepted'] and len(x['gains'])==128
                differences=[a-b for a,b in zip(x['gains'],base['gains'],strict=True)]
                d=mean(differences); se=stdev(differences)/math.sqrt(len(differences))
                physical.append(dict(**key,beta=beta,t=t,board_seed=ev+900001,deal_seed=ev+900002,
                                     accepted=x['accepted'],gain=mean(x['gains']),delta=d,paired_se=se,
                                     low=d-1.979931*se,high=d+1.979931*se))
        for t in MILESTONES:
            budget=min(runs[seed,arm][0][t][0].seconds for arm in ARMS)
            for end in COHORTS:
                for arm,beta in ARMS.items():
                    curve=curves[arm,end]
                    point,scores=curve[OBSERVATIONS.index(t)]
                    meta=dict(**key,beta=beta,t=t,cohort_seed=other,cohort_t=end)
                    tests.append(dict(**meta,match='iterations',seconds=point.seconds,lo=t,hi=t,**scores))
                    if t!=64:
                        lo,hi,aligned=matched(curve,budget)
                        assert hi<=t
                        tests.append(dict(**meta,match='time',seconds=budget,lo=lo,hi=hi,**aligned))
    if game=='btn12':assert len(focus)==len(SEEDS)*len(ARMS)*len(MILESTONES)*6
    return tests,physical,focus


def aggregate(tests,deals,games):
    physical={(x['game'],x['seed'],x['beta'],x['t']):x for x in deals}
    by_group=defaultdict(list)
    for r in tests:
        for g in ('ALL',r['game']):
            by_group[g,r['t'],r['match'],r['cohort_t'],r['beta']].append(r)
    summary=[]
    for (game,t,match,end,beta),rows in by_group.items():
        baseline=by_group[game,t,match,end,1.]
        assert len(rows)==2*(len(games) if game=='ALL' else 1)
        assert all((x['game'],x['seed'])==(y['game'],y['seed']) for x,y in zip(rows,baseline,strict=True))
        result=dict(game=game,t=t,match=match,cohort_t=end,beta=beta,pairs=len(rows),seconds=mean(x['seconds'] for x in rows))
        for m in METRICS:
            result[m]=mean(x[m] for x in rows)
            d=[x[m]-y[m] for x,y in zip(rows,baseline)]
            result[m+'_delta']=mean(d); result[m+'_lower']=sum(v<0 for v in d)
        paired=[physical[r['game'],r['seed'],beta,t] for r in rows] if match=='iterations' else []
        result['physical']=mean(p['gain'] for p in paired) if paired else ''
        result['physical_delta']=mean(p['delta'] for p in paired) if paired else ''
        result['physical_lower']=sum(p['delta']<0 for p in paired) if paired else ''
        summary.append(result)
        if game=='ALL' and end==1000 and t!=64:
            print(t,match,beta,*(round(result[k],6) for k in ('nash','held','all_abs','rfi_abs','rfi_signed','rfi_positive')),result['physical_delta'])
    return summary


def physical_intervals(games,deals):
    # The three games reuse board/deal seeds. Average their matched differences
    # WITHIN each board index, then combine independent seed banks. Intervals
    # condition on training and fitted responses, not on a population of solves.
    raw={}
    for game in games:
        for seed,_ in SEEDS:
            for arm,beta in ARMS.items():
                path=WORK/f'{game}-{seed}-{arm}.json'
                raw[game,seed,beta]=json.loads(path.read_bytes())['samples']
    rows=[]
    for group in (['ALL',*games] if len(games)>1 else games):
        selected=games if group=='ALL' else [group]
        for t in MILESTONES:
            for beta in ARMS.values():
                if beta==1.:continue
                banks=[]
                for seed,_ in SEEDS:
                    paired=[]
                    for game in selected:
                        def draw(b):return raw[game,seed,b][str(t)]['gains']
                        paired.append([x-y for x,y in zip(draw(beta),draw(1.),strict=True)])
                    banks.append([mean(xs) for xs in zip(*paired,strict=True)])
                d=mean(map(mean,banks))
                se=math.sqrt(sum(stdev(x)**2/len(x) for x in banks))/len(banks)
                subset=[r for r in deals if r['game'] in selected and r['beta']==beta and r['t']==t]
                assert abs(d-mean(r['delta'] for r in subset))<1e-12
                rows.append(dict(game=group,t=t,beta=beta,delta=d,paired_se=se,
                                 low=d-1.979931*se,high=d+1.979931*se,
                                 lower=sum(r['delta']<0 for r in subset),pairs=len(subset)))
    return rows


def hand_summary(focus):
    for t in MILESTONES:
        for beta in ARMS.values():
            for seat in ('ALL','UTG','HJ'):
                for hand in ('all','66','77','88'):
                    group=[r for r in focus if r['t']==t and r['beta']==beta
                           and seat in ('ALL',r['seat']) and hand in ('all',r['hand'])]
                    assert len(group)==2*(2 if seat=='ALL' else 1)*(3 if hand=='all' else 1)
                    yield dict(t=t,beta=beta,seat=seat,hand=hand,n=len(group),
                               **{k:mean(x[k] for x in group) for k in ('fold','call','raise36','call_fold','raise_call')},
                               abs_call_fold=mean(abs(x['call_fold']) for x in group),
                               abs_raise_call=mean(abs(x['raise_call']) for x in group))


def run(games):
    tag='beta' if len(games)>1 else 'beta-'+games[0]
    OUT.mkdir(exist_ok=True)
    with (ROOT/'panel.jsonl').open('rb') as f:
        expected={(x['game'],x['seed'],x['eval_seed'],x['arm']):x['nodes'] for x in map(json.loads,f)
                  if x['t']==64 and x['game'] in games and x['arm'] in ARMS}
    assert len(expected)==4*len(games)
    tests=[]; deals=[]; focus=[]
    with ExitStack() as stack:
        ranges=live.writer(stack,OUT/(tag+'-ranges.csv'),live.RANGE_FIELDS)
        cohorts=live.writer(stack,OUT/(tag+'-cohorts.csv'),('cohort_seed',*live.COHORT_FIELDS))
        for game in games:
            rows,paired,hands=grade_game(game,expected,ranges,cohorts)
            tests.extend(rows);deals.extend(paired);focus.extend(hands)
    assert not expected
    save(OUT/(tag+'-scores.csv'),tests)
    save(OUT/(tag+'-physical.csv'),deals)
    save(OUT/(tag+'-intervals.csv'),physical_intervals(games,deals))
    if focus:
        save(OUT/(tag+'-btn.csv'),focus)
        save(OUT/(tag+'-btn-summary.csv'),list(hand_summary(focus)))
    save(OUT/(tag+'-summary.csv'),aggregate(tests,deals,games))
    print('Verified 64-iteration profiles:',4*len(games),'Physical evaluations:',len(deals))


if __name__=='__main__':
    run(sys.argv[1:] or list(GAMES))
