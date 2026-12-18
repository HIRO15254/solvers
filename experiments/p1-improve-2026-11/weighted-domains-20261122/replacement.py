"""Reject two independently plausible hand relabelings if their new/new cell differs."""
import argparse
from itertools import combinations
import os
from pathlib import Path
from time import perf_counter

from measure import HERE, Native, previous, require, stop
from rectangle import Box
from certificate import rank5


def cards(s): return frozenset((s[:2],s[2:]))


def select(game):
    board=game['board']
    deck=[r+s for r in '23456789TJQKA' for s in 'cdhs' if r+s not in board]
    possible=[a+b for a,b in combinations(deck,2)]
    hands=[[cards(s) for s in seat] for seat in game['combos']]
    ranks={cards(s):max(map(rank5,combinations([*board,s[:2],s[2:]],5))) for s in possible}
    def cell(a,b):
        if not a.isdisjoint(b): return 'blocked'
        return (ranks[a]>ranks[b])-(ranks[a]<ranks[b])
    matches=[]
    for p in (0,1):
        other=hands[1-p]
        def signature(h):return tuple(cell(h,o) for o in other)
        by_sig={}
        for s in possible:
            h=cards(s)
            if h not in hands[p]:by_sig.setdefault(signature(h),[]).append(s)
        matches.append([by_sig.get(signature(h),[]) for h in hands[p]])
    picked={}
    for i,options in enumerate(matches[0]):
        stop()
        for a in options:
            for j,others in enumerate(matches[1]):
                before=cell(hands[0][i],hands[1][j])
                for b in others:
                    after=cell(cards(a),cards(b)); label='positive' if before==after else 'negative'
                    if label not in picked:picked[label]={'indices':[i,j],'new':[a,b],'old':[game['combos'][0][i],game['combos'][1][j]],'cell_before':before,'cell_after':after}
                    if len(picked)==2:return picked
    raise ValueError('missing positive or negative control')


def evaluate(box,spec,folder,native,label,source_score):
    import re
    np=box.np; donor=box.game
    text=box.cfg.read_text(encoding='utf-8')
    for p,seat in enumerate(('BB','BTN')):
        match=re.search(rf'^{seat} = "([^"\n]+)"$',text,re.M)
        tokens=match[1].split(',');old=cards(spec['old'][p]); hits=[]
        for k,tok in enumerate(tokens):
            h,sep,w=tok.partition(':')
            if cards(h)==old:hits.append(k);tokens[k]=spec['new'][p]+sep+w
        require(len(hits)==1,'wrong combo token');text=text[:match.start(1)]+','.join(tokens)+text[match.end(1):]
    conf=folder/f'{label}.toml';conf.write_text(text,encoding='utf-8')
    exp=native.run('export-'+label,'export',conf);g=exp.pop('game'); m=previous.Original(g,box.rake,np)
    for k in ('board','chip_scale','pot_chips','pot_bb','ev_offset_bb','engine_zero_sum'):require(g[k]==donor[k],k)
    strip=lambda nodes:[{k:v for k,v in n.items() if k!='raw_chips'} for n in nodes]
    require(strip(g['nodes'])==strip(donor['nodes']),'changed history')
    # Map each target stock column back to a donor index, regardless of canonical card spelling.
    ix=[]
    for p,(i,s) in enumerate(zip(spec['indices'],spec['new'],strict=True)):
        lifted=list(map(cards,donor['combos'][p])); lifted[i]=cards(s)
        ix.append([lifted.index(cards(h)) for h in g['combos'][p]])
        require(sorted(ix[p])==list(range(len(lifted))) and np.array_equal(m.weights[p],box.model.weights[p][ix[p]]),'weight/bijection mismatch')
    compat=np.array([[cards(a).isdisjoint(cards(b)) for b in g['combos'][1]] for a in g['combos'][0]])
    block_diff=int(np.count_nonzero(compat!=box.allowed[np.ix_(*ix)]))
    pay_diff=[sum(int(np.count_nonzero(m.raw[t][p]!=box.model.raw[t][p][np.ix_(*ix)])) for t in m.raw) for p in (0,1)]
    accept=block_diff==0 and pay_diff==[0,0];require(accept==(label=='positive'),'unexpected exhaustive verdict')
    rows=[{'node':n,'probabilities':probs[:,ix[g['nodes'][n]['actor']]].ravel().tolist()} for n,probs in box.probs.items()]
    score=m.score(rows);policy=folder/f'{label}-policy.json';previous.emit(policy,{'compatibility_hash':exp['compatibility_hash'],'policy':rows})
    stock=native.run('score-'+label,'score',conf,policy)
    require(stock['iterations']==0 and stock['compatibility_hash']==exp['compatibility_hash'],'wrong native replay')
    m.crosscheck(m.score(stock.pop('policy')),stock['metrics']);m.crosscheck(score,stock['metrics'])
    diff=max(abs(x-y) for k in ('ev_bb','br_bb','gain_bb') for x,y in zip(source_score[k],score[k],strict=True))
    if accept:require(diff<=1e-9,'accepted relabeling changed full BR/EV')
    return {**spec,'accepted':accept,'changed_compatibility_cells':block_diff,'changed_raw_cells_by_seat':pay_diff,'target_mass':m.normalizer,'config_sha256':previous.sha(conf),'delivered_policy_sha256':previous.sha(policy),'independent':score,'stock_score':stock,'stock_export':exp,'max_source_target_drift_bb':diff}


def main(folder,out):
    stop();start=perf_counter();previous.set_limits(4);box=Box();native=Native(box.bridge,folder);score=box.model.score(box.policy)
    at=perf_counter(); selections=select(box.game);chosen=perf_counter()
    results={k:evaluate(box,v,folder,native,k,score) for k,v in selections.items()}
    previous.emit(out,{'protocol_lf_sha256':previous.source_hash(HERE/'replacement-protocol.md'),'driver_lf_sha256':previous.source_hash(Path(__file__)),'bridge_sha256':previous.sha(box.bridge),'source_policy_digest':box.digest,'source_mass':box.model.normalizer,'source':score,'cases':results,'prepare_s':at-start,'enumerate_s':chosen-at,'through_both_checked_replays_s':perf_counter()-start,'python_peak_bytes':native.python_peak()})
    for k,r in results.items():print(k,r['old'],r['new'],r['cell_before'],r['cell_after'],r['changed_raw_cells_by_seat'],r['independent']['half_nashconv_pct_pot'])


if __name__=='__main__':
    for var in ('RAYON_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS'):os.environ[var]='1'
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('scratch',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args();stop();args.scratch.mkdir(parents=True,exist_ok=False);main(args.scratch.resolve(),args.output)
