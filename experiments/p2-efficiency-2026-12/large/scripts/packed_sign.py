"""Reuse both held-out evaluation draws; fix RFI hands with a separate longer solve."""
from argparse import ArgumentParser
import math
from pathlib import Path
from statistics import mean

from holdout_transfer import CASES
from ordered_train import inputs,load,write
from screen import checksum
from sync_report import rows,opener
from transfer_scores import cohort,measure


def score(root,records,case):
    key='N'+case[1]
    game,steps,_,_,_,start,draw=CASES[key]
    opening=f'raise-to:{game.opening}'
    bank=root/'study131'/key/'bank'
    anchor=load(bank/'trial.json')
    expected=load(records/f'holdout-transfer-{key}.json')['bank_settings']
    if (any(anchor[k]!=v for k,v in expected.items()) or anchor['steps']!=steps or anchor['seed']!=start+20 or
            anchor['config']!=checksum(bank/'input.toml') or checksum(bank/'pf-all.json')!=checksum(bank/f'{steps}.json')):
        raise ValueError('wrong cohort source')
    fixed=cohort(bank/'pf-all.json',opening)
    data=[]
    for learner in 'ab':
        info=load(records/f'packed-train-{case}-{learner}.json')
        if info['seed']==anchor['seed'] or info['eval_seed']!=draw:
            raise ValueError('not independent of the fixed cohort')
        arms=[root/'study137'/case/f'{learner}-{k}' for k in ('base','packed')]
        if not all(inputs(d)==inputs(bank) for d in arms):
            raise ValueError('different game or action tree')
        for seed,ev in zip((draw,draw+1),info['proof']['scores'],strict=True):
            name=f'all-all-{seed}.jsonl.zst'
            if any(checksum(d/name)!=info['proof']['sha256'][name] for d in arms):
                raise ValueError('EV streams not identical')
            prices={}
            checked=False
            for r in rows(arms[0]/name):
                if r['path']==['fold']*(game.seats-3)+[opening] and r['actor']==1:
                    checked=r['actions'][0]=='fold' and all(e and math.isclose(e[0],-1/game.bb,abs_tol=1e-8) for e in r['ev'])
                if opener(r):
                    if r['actions']!=['fold',opening] or r['actor'] in prices:
                        raise ValueError('unexpected opener')
                    prices[r['actor']]=r
            if not checked or abs(sum(s['gain'] for s in ev['seats'])-ev['nash_conv'])>1e-9:
                raise ValueError('wrong unit or incomplete seats')
            data.append(dict(learner=learner,seed=seed,conv=ev['nash_conv']/game.seats,
                             held=ev['held_nash_conv']/game.seats,**measure(prices,fixed)))
    avg={k:mean(x[k] for x in data) for k in ('conv','held','absolute','signed','bias')}
    print('PACKED_SIGN',case,avg,flush=True)
    return dict(case=case,source=checksum(bank/'pf-all.json'),seed=anchor['seed'],steps=steps,
                classes=sum(len(w) for _,w in fixed.values()),samples=data,mean=avg)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('cases',nargs='+')
    a=p.parse_args()
    for case in a.cases:
        write(a.records/f'packed-sign-{case}.json',score(a.study,a.records,case))
