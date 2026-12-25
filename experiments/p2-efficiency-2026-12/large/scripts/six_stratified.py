"""Study 227: complete the stratified 2x2 PF/HU comparison without retraining."""
import argparse
from pathlib import Path
import time

import numpy as np

import six_variance as experiment
from six_live import CLASSES, LARGE, mixed_cohort, read_object
from six_rfi_grade import endpoint, first_rows, prefix, sha
from six_variance import ARMS, SEATS, SEEDS, STATE, describe, metrics, publish, strategy_metrics

ROOT = LARGE/'study227'
NAME = 'six-stratified.json'


def panels(seed):
    return [f'{seed}/stratified/{arm}' for arm in (ARMS if seed == SEEDS[0] else ARMS[1:])]


def output(seed):
    return ROOT/f'{seed}.jsonl'


def aggregate(samples, hands, point, provenance, reference):
    x = np.stack(samples)
    w = np.array([v for _,_,v in hands]); w /= w.sum()
    cut = np.stack([x[:,:,s,:,i] for s,i,_ in hands],axis=-1)
    data = dict(sources=provenance,study=219,iterations=5000,boards=256,seeds=SEEDS[:len(x)],
                complete=len(x)==len(SEEDS),unit='bb',sampling='stratified',strategy={},by_hand={})
    strategy_metrics(data,cut,w,hands)
    # Only the distribution of evaluation boards changed from 226. For the
    # signed EV, subtract within each deal set before estimating uncertainty.
    fit = cut[:,:,0]
    data['paired'] = {arm:describe((fit[:,k]-fit[:,0])@w) for k,arm in enumerate(ARMS[1:],1)}
    data['seats'] = {}
    for j,name in enumerate(SEATS):
        mask = np.array([s==j for s,_,_ in hands])
        ws = w[mask]/w[mask].sum()
        data['seats'][name] = {a:metrics(fit[:,k,mask],ws) for k,a in enumerate(ARMS)}
    if data['complete']:
        previous = reference['evaluation']['mixed']['stratified/fit']
        np.testing.assert_allclose(previous['signed']['samples'],fit[:,0]@w,rtol=0,atol=1e-12)
        # Recheck the same comparison without hands that left the mixing band.
        current,_ = prefix(first_rows(STATE),5000)
        common = np.array([.1 <= current[s,i] <= .9 for s,i,_ in hands])
        assert common.sum()==34
        data['common'] = [f'{SEATS[s]} {CLASSES[i]}' for (s,i,_),keep in zip(hands,common) if keep]
        random = np.stack([np.array([reference['by_hand'][f'{SEATS[s]} {CLASSES[i]}'][a]['samples']
                                    for s,i,_ in hands]).T for a in ARMS],axis=1)
        data['sensitivity'] = {}
        for label,mask in [('fixed',np.ones(len(hands),dtype=bool)),('common',common)]:
            weights = w[mask]/w[mask].sum()
            out = data['sensitivity'][label] = {}
            for method,panels_ev in [('random',random),('stratified',fit)]:
                values = panels_ev[:,:,mask]
                absolute = abs(values)@weights
                out[method] = {a:dict(**metrics(values[:,k],weights),
                                      seeds_lower_absolute=int((absolute[:,k]<absolute[:,0]).sum()))
                               for k,a in enumerate(ARMS)}
        data['random_vs_stratified'] = {}
        for a in ARMS:
            data['random_vs_stratified'][a] = {
                sampler:dict(signed=m['signed']['mean'],absolute=m['absolute'],positive=m['positive'])
                for sampler,m in [('random',reference['strategy']['fit'][a]),('stratified',data['strategy']['fit'][a])]}
    sc = [CLASSES.index(h) for h in ('T9s','98s','87s','76s','65s','54s','43s')]
    publish(data,x,hands,point,sc,NAME,ARMS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe',type=Path)
    args = parser.parse_args()
    previous = Path(__file__).resolve().parents[1]/experiment.NAME
    reference = read_object(previous)
    assert reference['complete'] and reference['seeds']==SEEDS and reference['boards']==256
    point,_,proof = endpoint(5000)
    hands = [(SEATS.index(s),i,v) for s,rows in mixed_cohort(point,10).items() for i,v in rows]
    assert len(hands)==43
    provenance = dict(checkpoint=sha(STATE),solution=proof['solution.mwsol'],
                      engine=sha(LARGE/'study219/src.tar.gz'),comparison=sha(previous))
    for key in ('checkpoint','solution','engine'):
        assert provenance[key]==reference['sources'][key]
    for seed in SEEDS:
        assert sha(experiment.raw(seed))==reference['sources'][str(seed)]
    print('verified checkpoint, profile, 8 prior panels and 43 fixed hands',flush=True)
    missing = [s for s in SEEDS if not output(s).is_file()]
    if missing and not args.exe:
        parser.error(f'missing measurements: {missing}')
    stream = experiment.collect(args.exe,missing,panels=panels,output=output) if missing else iter(())
    samples = []
    start = time.monotonic()
    for seed in SEEDS:
        if seed in missing:
            assert next(stream)==seed
        aa = experiment.load(seed)[4]
        values = experiment.load(seed,panels=panels,output=output)
        if seed==SEEDS[0]:
            np.testing.assert_array_equal(values[0],aa)
            provenance['baseline_max_difference'] = float(np.max(abs(values[0]-aa)))
        provenance[str(seed)] = sha(output(seed))
        samples.append(np.concatenate((aa[None],values[-3:])).mean(axis=3))
        if missing or seed==SEEDS[-1]:
            aggregate(samples,hands,point,provenance,reference)
        print('verified',seed,round(time.monotonic()-start,1),'s',flush=True)
    assert next(stream,None) is None


if __name__ == '__main__':
    main()
