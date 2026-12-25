"""Study 226: fixed first-in cohort, repeated HU evaluation on an immutable 5,000 checkpoint."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time

import numpy as np

from six_live import CLASSES, LARGE, mixed_cohort, read_object, write_changed
from six_rfi_grade import endpoint, sha
from six_sc import SEEDS as PREVIOUS, sample
from six_utg_reply import propagate, source

ROOT = LARGE/'study226'
STATE = LARGE/'study220/5000.mwckpt'
REFERENCE = STATE.parent/'observed.jsonl'
SEEDS = list(range(22601,22609))
CONTROL = 22001
SEATS = ['UTG','HJ','CO','BTN']
ARMS = ['AA','CA','AC','CC']
EST = ['fit','history','constant','cross']
NAME = 'six-variance.json'


def tags(seed):
    return [f'{seed}/random/{a}' for a in ARMS] + ([] if seed==CONTROL else [f'{seed}/stratified/AA'])


def raw(seed):
    return ROOT/f'{seed}.jsonl'


def collect(exe, missing, *, panels=tags, output=raw):
    cache = Path(os.environ['LOCALAPPDATA'])/'solvers'
    for row in (LARGE/'study219/payload.sha256').read_text().splitlines():
        digest,name = row.split()
        if name.startswith('cache/'):
            assert sha(cache/name.removeprefix('cache/')) == digest
    env = dict(os.environ,RFI_SEEDS=','.join(map(str,missing)))
    with subprocess.Popen([exe,STATE,cache],stdout=subprocess.PIPE,env=env,
                          creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0)) as proc:
        try:
            for seed in missing:
                dest = output(seed)
                tmp = dest.with_suffix('.partial')
                with tmp.open('wb') as out:
                    for tag in panels(seed):
                        for seat in (3,4,5,0):
                            line = proc.stdout.readline()
                            if not line:
                                raise RuntimeError(f'Incomplete {tag} {seat}: exit {proc.wait()}')
                            r = json.loads(line)
                            assert (r['panel'],r['p'],r['n']) == (tag,seat,256)
                            out.write(line)
                tmp.replace(dest)
                yield seed
            assert not proc.stdout.read() and proc.wait()==0
        finally:
            if proc.poll() is None:
                proc.terminate()


def load(seed, *, panels=tags, output=raw):
    rows = [json.loads(line) for line in output(seed).read_bytes().splitlines()]
    expected = [(t,p) for t in panels(seed) for p in (3,4,5,0)]
    assert [(r['panel'],r['p']) for r in rows]==expected and all(r['n']==256 for r in rows)
    data = np.array([r['values'] for r in rows])
    assert data.shape==(len(expected),8,169) and np.isfinite(data).all()
    return data.reshape(-1,4,4,2,169)


def describe(x):
    stats = dict(mean=float(x.mean()),positive=int((x>0).sum()),samples=x.tolist())
    if len(x)>1:
        stats['sd'] = float(x.std(ddof=1))
    if len(x)==8:
        half = 2.3646242516*stats['sd']/np.sqrt(len(x))
        stats['t95'] = [stats['mean']-half,stats['mean']+half]
    return stats


def metrics(x,w):
    # x: replicates x hands. Absolute values are taken after averaging each hand.
    y = x.mean(axis=0)
    z = dict(signed=describe(x@w),absolute=float(abs(y)@w),positive=int((y>0).sum()),
             abs_per_sample=float((abs(x)@w).mean()))
    if len(x)>1:
        z['rms_sd'] = float(np.sqrt(x.var(axis=0,ddof=1)@w))
    return z


def validate_utg(x, hands, weights, sc, provenance):
    # Different 1,024-board panels, not the seed-0 board used to select the hands.
    previous = read_object(Path(__file__).resolve().parents[1]/'six-sc.json')
    assert previous['sources']['checkpoint'] == provenance['checkpoint']
    assert previous['independent_seeds'] == PREVIOUS[1:]
    values = []
    for seed in PREVIOUS[1:]:
        assert sha(sample(seed)) == previous['sources'][str(seed)]
        tree, leaves, _ = source(sample(seed))
        values.append(propagate(tree,leaves,'original')[0].mean(axis=0))
    reference = np.array(values)
    mask = np.array([s==0 for s,_,_ in hands])
    utg = [i for s,i,_ in hands if s==0]
    comparison = dict(seeds=PREVIOUS[1:],boards=1024)
    for name,idx,w in [('mixed',utg,weights[mask]/weights[mask].sum()),
                       ('SC',sc,np.ones(len(sc))/len(sc))]:
        ref = reference[:,idx]
        group = comparison[name] = dict(reference=describe(ref@w))
        for method,j in [('random',0),('stratified',4)]:
            delta = x[:,j,0,0][:,idx]-ref.mean(axis=0)
            group[method] = dict(panel_rmse=float(np.sqrt((delta**2@w).mean())),
                                 pooled_rmse=float(np.sqrt(delta.mean(axis=0)**2@w)),
                                 by_hand={CLASSES[i]:float(v) for i,v in zip(idx,np.sqrt((delta**2).mean(axis=0)))})
    return comparison


def aggregate(samples, hands, point, provenance):
    # samples: seed x panel x position x estimator x hand
    x = np.stack(samples)
    w = np.array([v for _,_,v in hands]); w /= w.sum()
    cut = np.stack([x[:,:,s,:,i] for s,i,_ in hands],axis=-1)
    data = dict(sources=provenance,study=219,iterations=5000,boards=256,seeds=SEEDS[:len(x)],
                complete=len(x)==len(SEEDS),unit='bb',evaluation={},strategy={},by_hand={})
    groups = {'mixed':(cut,w)}
    sc = [CLASSES.index(h) for h in ('T9s','98s','87s','76s','65s','54s','43s')]
    groups['UTG_SC'] = (x[:,:,0][:,:,:,sc],np.ones(len(sc))/len(sc))
    if data['complete']:
        data['external_utg'] = validate_utg(x,hands,w,sc,provenance)
        data['lower_sd'] = int((cut[:,4,0].std(axis=0)<cut[:,0,0].std(axis=0)).sum())
    for group,(vals,weights) in groups.items():
        out = data['evaluation'][group] = {}
        for method,arm in [('random',0),('stratified',4)]:
            for k,est in enumerate(EST):
                series = vals[:,arm,k]
                m = metrics(series,weights)
                if len(x)==8:
                    m['split_rms_sd'] = [metrics(block,weights)['rms_sd'] for block in np.split(series,2)]
                out[method+'/'+est] = m
    strategy_metrics(data,cut,w,hands)
    publish(data,x,hands,point,sc,NAME,ARMS+['stratified'])


def strategy_metrics(data,cut,w,hands):
    for k,est in enumerate(EST):
        aa,ca,ac,cc = cut[:,:4,k].transpose(1,0,2)
        pf = ((ca-aa)+(cc-ac))/2
        hu = ((ac-aa)+(cc-ca))/2
        np.testing.assert_allclose(pf+hu,cc-aa,atol=1e-12,rtol=0)
        out = data['strategy'][est] = {arm:metrics(v,w) for arm,v in zip(ARMS,[aa,ca,ac,cc])}
        if data['complete']:
            for arm,v in zip(ARMS,[aa,ca,ac,cc]):
                out[arm]['split_absolute'] = [float(abs(block.mean(0))@w) for block in np.split(v,2)]
                out[arm]['loo_reductions'] = sum(int(abs(np.delete(v,i,0).mean(0))@w <
                                                     abs(np.delete(aa,i,0).mean(0))@w) for i in range(len(v)))
        for label,delta in [('PF',pf),('HU',hu),('joint',cc-aa)]:
            out[label] = describe(delta@w)
        out['seats'] = {}
        for s,name in enumerate(SEATS):
            mask = np.array([q==s for q,_,_ in hands]); local = w[mask]/w[mask].sum()
            out['seats'][name] = {a:metrics(v[:,mask],local) for a,v in [('AA',aa),('CC',cc)]}


def publish(data,x,hands,point,sc,filename,labels):
    for s,i in sorted({(s,i) for s,i,_ in hands} | {(0,i) for i in sc}):
        name = SEATS[s]
        freq = point['nodes'][name]['cells'][i][0]
        data['by_hand'][name+' '+CLASSES[i]] = dict(open=freq,**{
            a:describe(x[:,j,s,0,i]) for j,a in enumerate(labels)})
    payload = (json.dumps(data,allow_nan=False,indent=1)+'\n').encode()
    write_changed(LARGE/'public'/filename,payload)
    if data['complete']:
        write_changed(Path(__file__).resolve().parents[1]/filename,payload)
    print('groups',len(x),'fit: signed, absolute, positive',
          [(a,round(m['signed']['mean'],6),round(m['absolute'],6),m['positive'])
           for a,m in data['strategy']['fit'].items() if a in ARMS],flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe',type=Path)
    args = parser.parse_args()
    capture = read_object(STATE.parent/'capture.json')
    assert STATE.stat().st_size==capture['bytes'] and sha(STATE)==capture['sha256']
    point,_,proof = endpoint(5000)
    hands = [(SEATS.index(s),i,v) for s,rows in mixed_cohort(point,10).items() for i,v in rows]
    assert len(hands)==43
    provenance = dict(checkpoint=capture['sha256'],solution=proof['solution.mwsol'],
                      engine=sha(LARGE/'study219/src.tar.gz'),reference=sha(REFERENCE))
    missing = [s for s in [CONTROL,*SEEDS] if not raw(s).is_file()]
    if missing and not args.exe:
        parser.error(f'missing measurements: {missing}')
    stream = collect(args.exe,missing) if missing else iter(())
    samples = []
    start = time.monotonic()
    for seed in [CONTROL,*SEEDS]:
        if seed in missing:
            assert next(stream)==seed
        values = load(seed)
        provenance[str(seed)] = sha(raw(seed))
        if seed==CONTROL:
            ref = [json.loads(r) for r in REFERENCE.read_bytes().splitlines()]
            expected = np.array([r['values'] for r in ref if r['panel'] in ARMS]).reshape(4,4,3,2,169)
            err = np.max(abs(values[:,:,:3]-expected))
            print('control max error',err,flush=True)
            assert err<1e-9
            provenance['control_max_error'] = float(err)
        else:
            samples.append(values.mean(axis=3))
            if missing or seed==SEEDS[-1]:
                aggregate(samples,hands,point,provenance)
        print('verified',seed,round(time.monotonic()-start,1),'s',flush=True)
    assert next(stream,None) is None


if __name__=='__main__':
    main()
