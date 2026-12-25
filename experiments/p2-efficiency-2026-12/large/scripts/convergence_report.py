"""Postprocess the isolated panel; keep all train seeds separate in physical.csv."""
import json
from statistics import mean
from convergence_panel import ROOT, ARMS, GAMES, SEEDS, STEPS
from residual_gauge import CLASS, compact, read_csv, write_csv


def run():
    out=ROOT/'report'
    timing=read_csv(out/'dcfr-time.csv')
    ids=read_csv(out/'dcfr-id.csv')
    physical=read_csv(out/'dcfr-physical.csv')
    assert len(physical)==len(GAMES)*len(ARMS)*len(SEEDS)
    records=[]
    for arm in ARMS[1:]:
        for game in ('ALL',*GAMES):
            def pick(rows,col):
                return [r for r in rows if r[col]==arm and game in ('ALL',r['game'])]
            deals=pick(physical,'arm')
            row=dict(game=game,arm=arm,pairs=len(deals))
            def add(name,rows,col):
                assert len(rows)==len(deals) and all(r.get('status','ok')=='ok' for r in rows)
                x=[float(r[col]) for r in rows]
                row[name]=mean(x);row[name+'_lower']=sum(d<0 for d in x)
            for match in ('iteration','elapsed'):
                scores=[r for r in pick(timing,'challenger') if r['match']==match]
                for metric in ('nash','held'):
                    add(f'{match}_{metric}',scores,'challenger_minus_native_'+metric)
                if match=='iteration':
                    row['time_ratio']=mean(float(r['challenger_seconds'])/float(r['native_seconds']) for r in scores)
                for group in ('all','rfi'):
                    subset=[r for r in pick(ids,'challenger') if r['weighting']=='reach' and r['group']==group and
                            r['match']==('budget_score' if match=='elapsed' else match)]
                    assert all(r['seed']!=r['cohort_seed'] and float(r['paired_weight_coverage'])>.99999 for r in subset)
                    for metric in ('abs','sign_bias'):
                        add(f'{match}_{group}_{metric}',subset,'challenger_minus_native_'+metric)
            add('physical_delta',deals,'paired_delta')
            row['physical_below_minus_2se']=sum(float(r['paired_delta']) < -2*float(r['paired_se']) for r in deals)
            row['physical_above_plus_2se']=sum(float(r['paired_delta']) > 2*float(r['paired_se']) for r in deals)
            records.append(row)
            if game=='ALL':print({k:round(v,6) if isinstance(v,float) else v for k,v in row.items()})
    write_csv(out/'dcfr-summary.csv',records)
    # A change of research features/evaluation boards must not affect training.
    with (ROOT.parent/'residual-live/panel.jsonl').open('rb') as f:
        old={(r['game'],r['seed']):r['nodes'] for r in map(json.loads,f)
             if r['game'] in GAMES and r['arm']==r['judge']=='native' and r['t']==STEPS}
    assert len(old)==4
    focus=[]
    with (ROOT/'panel.jsonl').open('rb') as f:
        for r in map(json.loads,f):
            if r['t']!=STEPS: continue
            if r['game']!='btn12':
                if r['arm']=='native':
                    original=old.pop((r['game'],r['seed']))
                    assert all(a['id']==b['id'] and a['strategy']==b['strategy'] for a,b in zip(original,r['nodes'],strict=True))
                continue
            for n in r['nodes']:
                path=compact(n['path'])
                if path not in ('r3ffr12ff','fr3fr12ff'):continue
                for hand in ('66','77','88'):
                    k=3*CLASS[hand]
                    fold,call,raise36=n['strategy'][k:k+3]
                    fe,ce,re=n['ev'][k:k+3]
                    focus.append(dict(seed=r['seed'],arm=r['arm'],history=path,hand=hand,fold=fold,call=call,
                                      raise36=raise36,call_fold=ce-fe,raise_call=re-ce))
    assert not old and len(focus)==60
    write_csv(out/'dcfr-btn.csv',focus)
    print('Native PF profiles identical to archived solver: 4/4. BTN diagnostic hands:',len(focus))


if __name__=='__main__':run()
