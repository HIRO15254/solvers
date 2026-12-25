"""Post-process the residual panel without fitting a strategy or a new ID band."""
import csv
from itertools import groupby
from operator import itemgetter
from statistics import mean

import ordered_grade as grade
import rank_live_grade as live
from residual_panel import ROOT, GRID, ARMS, SEEDS
from residual_report import save


def rfi(game, nodes):
    n,_,pad = GRID[game]
    seats = ('BTN','SB','BB',*(('UTG','HJ','CO') if n==6 else ('CO',)))
    out = {}
    for node in nodes.values():
        if len(node.actions)==1: continue
        if node.path != ('fold',)*(n-2)+('check',) and any(x!='fold' for x in node.path): continue
        assert node.actions==('check' if node.seat in (1,2) else 'fold','raise-to:3')
        out[seats[node.seat]] = node.strategy[1::2]
    assert len(out)==n-pad
    return out


def average(v): return sum(c*x for c,x in zip(live.COMBOS,v,strict=True))/live.NCOMBO


def main():
    out = ROOT/'report'
    moves, prices, opened = [],[],{}
    with (ROOT/'panel.jsonl').open('rb') as f:
        series, pairs = grade.index(f)
        for game,judges in series.items():
            ids, paths = {},{}
            def final(judge,pair,arm):
                point = judges[judge][pair][arm][-1]
                assert point.t==64
                return live.load_nodes(f,point,ids,paths)
            for pair in sorted(pairs[game]):
                other, = pairs[game]-{pair}
                cohort = list(live.frozen_cohort(final('native',other,'native'),paths))
                for arm in ARMS:
                    x,y = [final(j,pair,arm) for j in ('native','ordered')]
                    assert all(n.strategy==y[k].strategy for k,n in x.items())
                    key = dict(game=game,seed=pair[0],eval_seed=pair[1],arm=arm)
                    for stat in live.compare_id(cohort,x,y):
                        if stat['weighting']!='reach': continue
                        prices.append(dict(**key,**{k.replace('rank_','ordered_'):v for k,v in stat.items()}))
                    for seat,v in rfi(game,x).items():
                        opened[game,pair,arm,seat] = v
                        b = opened[game,pair,'native',seat]
                        moves.append(dict(**key,position=seat,alternative='check' if seat in ('SB','BB') else 'fold',native_open=average(b),open=average(v),
                                          shift_pp=100*(average(v)-average(b)),tv_pp=100*average(abs(a-c) for a,c in zip(v,b,strict=True))))
    pad = []
    for pair in SEEDS:
        for arm in ARMS:
            for seat in ('CO','BTN','SB','BB'):
                b,z = (opened[g,pair,arm,seat] for g in ('4x150','pad150'))
                pad.append(dict(seed=pair[0],arm=arm,position=seat,four_open=average(b),padded_open=average(z),
                                shift_pp=100*(average(z)-average(b)),tv_pp=100*average(abs(a-c) for a,c in zip(z,b,strict=True))))
    save(out/'residual-rfi.csv',moves)
    save(out/'residual-padding.csv',pad)
    save(out/'residual-reprice.csv',prices)
    costs=[]
    with (ROOT/'residual-cost.csv').open(newline='') as f:
        for arm,rows in groupby(sorted(csv.DictReader(f),key=itemgetter('arm')),key=itemgetter('arm')):
            rs = [r for r in rows if r['game']!='pad150']
            assert len(rs)==8
            def total(k): return sum(float(r[k] or 0) for r in rs)
            count = sum(2*64*GRID[r['game']][0] for r in rs)
            rfi_rows = [r for r in moves if r['arm']==arm and r['game']!='pad150' and r['alternative']=='fold']
            costs.append(dict(arm=arm,runs=len(rs),mean_train=total('seconds')/len(rs),
                              native_ms_per_grade=1000*total('native_eval_seconds')/(4*len(rs)),
                              ordered_ms_per_grade=1000*total('ordered_eval_seconds')/(4*len(rs)),
                              ordered_every16_vs_no_eval_pct=100*total('ordered_eval_seconds')/total('seconds'),
                              ordered_every16_vs_native16_pct=100*(total('train_plus_ordered')/(total('seconds')+total('native_eval_seconds'))-1),
                              contractions_saved_pct=100*total('skipped')/count,
                              unscheduled_refreshes=total('unsupported'),rfi_mean_abs_pp=mean(abs(r['shift_pp']) for r in rfi_rows),
                              rfi_mean_tv_pp=mean(r['tv_pp'] for r in rfi_rows)))
    save(out/'residual-cadence.csv',costs)


if __name__=='__main__': main()
