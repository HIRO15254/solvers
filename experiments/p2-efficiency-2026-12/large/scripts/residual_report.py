"""Grade learning cost separately from recurring fresh Ordered evaluation."""
import csv
import json
from collections import defaultdict
from statistics import mean
from pathlib import Path

import ordered_grade as grader
from rank_live_grade import Checkpoint
from residual_panel import ROOT, GRID, ARMS, SEEDS


def save(path,rows):
    with path.open('w',newline='',encoding='utf-8') as f:
        w = csv.DictWriter(f,fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)


def clocks(panel):
    groups = defaultdict(lambda:defaultdict(list))
    cost = defaultdict(float)
    with panel.open('rb') as f:
        for x in map(json.loads,f):
            if x['judge']!='ordered': continue
            key = x['game'],x['seed'],x['eval_seed']
            arm = x['arm']
            cost[key,arm] += x['evaluation_seconds']
            groups[key][arm].append(Checkpoint(x['t'],x['seconds']+cost[key,arm],x['nash'],x['held'],0,0))
    assert len(groups)==len(GRID)*len(SEEDS)
    out = []
    for (game,seed,ev),arms in groups.items():
        assert set(arms)==set(ARMS)
        for k in ARMS[1:]:
            for r,_ in grader.compare_times(arms['native'],arms[k]):
                if r['match']=='elapsed':
                    assert r['status']=='ok'
                    out.append(dict(game=game,seed=seed,eval_seed=ev,challenger=k,**r))
    return out


def summary(out,total):
    def load(kind):
        with (out/f'residual-{kind}.csv').open(encoding='utf-8') as f: return list(csv.DictReader(f))
    detail = load('time')
    ids = load('id')
    rows = []
    gains = {}
    for judge in ('native','ordered'):
        for arm in ARMS[1:]:
            for game in (*GRID,'grid'):
                def selected(r):
                    return (r['game']==game if game!='grid' else r['game']!='pad150') and r['challenger']==arm
                pairs = 8 if game=='grid' else 2
                rec = dict(game=game,judge=judge,challenger=arm,pairs=pairs)
                for which in ('iteration','elapsed','with_eval'):
                    if which=='with_eval' and judge=='native':
                        for field in ('baseline','trial','nash_pct','held_diff','wins'): rec[which+'_'+field]=''
                        continue
                    src = ([r for r in total if selected(r)] if which=='with_eval' else
                           [r for r in detail if selected(r) and r['judge']==judge and r['match']==which])
                    assert len(src)==pairs and all(r['status']=='ok' for r in src)
                    def avg(k): return mean(float(r[k]) for r in src)
                    b,v = avg('native_nash'),avg('challenger_nash')
                    if which=='iteration':
                        rec['train_pct']=100*(avg('challenger_seconds')/avg('native_seconds')-1)
                    if which=='with_eval':
                        rec['train_eval_pct']=100*(avg('challenger_final_seconds')/avg('native_final_seconds')-1)
                    if which=='elapsed':
                        rec['train_eval_pct']=''
                    rec.update({which+'_baseline':b,which+'_trial':v,which+'_nash_pct':100*(v/b-1),
                                which+'_held_diff':avg('challenger_minus_native_held'),
                                which+'_wins':sum(float(r['challenger_minus_native_nash'])<0 for r in src)})
                    if game!='grid':
                        for r in src:
                            gains[game,judge,arm,which,int(r['seed'])] = 100*float(r['challenger_minus_native_nash'])/float(r['native_nash'])
                for group in ('all','rfi','jam_call','jam_vs_call','call_vs_fold_facing_jam'):
                    sub = [r for r in ids if selected(r) and (r['judge'],r['match'],r['group'],r['weighting'])==(judge,'budget_score',group,'reach')]
                    assert len(sub)==pairs
                    usable = [r for r in sub if r['status']=='ok']
                    rec[group+'_valid']=len(usable)
                    for field in ('abs','signed','positive'):
                        for side in ('native','challenger'):
                            key = side+'_'+field
                            rec[group+'_'+key]=mean(float(r[key]) for r in usable) if usable else ''
                    rec[group+'_wins']=sum(float(r['challenger_abs'])<float(r['native_abs']) for r in usable)
                rows.append(rec)
                if judge=='ordered':
                    print(game,arm,*[round(rec[k],4) for k in ('train_pct','iteration_nash_pct','elapsed_nash_pct','with_eval_nash_pct','all_native_abs','all_challenger_abs')])
    save(out/'residual-summary.csv',rows)
    effects = []
    for judge in ('native','ordered'):
        for arm in ARMS[1:]:
            for match in ('iteration','elapsed','with_eval'):
                if judge=='native' and match=='with_eval': continue
                for seed,_ in SEEDS:
                    def pct(game): return gains[game,judge,arm,match,seed]
                    a,b,c,d,e = map(pct,('4x60','4x150','6x60','6x150','pad150'))
                    effects.append(dict(judge=judge,arm=arm,match=match,seed=seed,
                                        seats_at_60_pp=c-a,seats_at_150_pp=d-b,stack_at_4_pp=b-a,stack_at_6_pp=d-c,
                                        mean_seats_pp=(c-a+d-b)/2,mean_stack_pp=(b-a+d-c)/2,interaction_pp=d-c-b+a,
                                        padding_pp=e-b,active_instead_of_forced_pp=d-e))
    save(out/'residual-effects.csv',effects)


def main():
    panel=ROOT/'panel.jsonl'
    out=ROOT/'report'
    grader.grade(panel,out)
    for path in out.glob('ordered-*.csv'): path.replace(out/path.name.replace('ordered-','residual-',1))
    total=clocks(panel)
    save(out/'residual-with-eval.csv',total)
    summary(out,total)


if __name__=='__main__': main()
