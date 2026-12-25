"""Study 228. Normalize weights within each fixed group; never treat hands as independent samples."""
import csv
import hashlib
import io
import json
from pathlib import Path

import numpy as np

from six_pair_boards import BASE, OTHER, LARGE, ROOT, PAIRS, SEEDS, SEATS, cases, read_object, sha, write_changed
from six_sc import SEEDS as UTG_SEEDS, sample
from six_utg_reply import source


def load(seed, rows):
    raw = ROOT / f'{seed}.jsonl'
    values = np.full((len(rows), 2, 2), np.nan)
    parts = [json.loads(line) for line in raw.read_bytes().splitlines()]
    assert len(parts) == 6
    for seat, part in enumerate(parts):
        assert (part['seed'],part['seat']) == (seed,seat)
        ids = [i for i, row in enumerate(rows) if row['seat'] == SEATS[seat]]
        assert ids == [i for i,_ in part['values']]
        values[ids] = [v for _,v in part['values']]
    assert np.isfinite(values).all()
    return values


def metrics(gap, w):
    return dict(mean=float(gap @ w), mae=float(abs(gap) @ w), positive=float((gap > 0) @ w),
                within_point_one=float((abs(gap) <= .1) @ w), rms=float(np.sqrt((gap**2) @ w)))


def analyze(rows, idx, saved, independent):
    # Each replicate: same boards for both actions; independent 512-board halves with separate fits.
    w = np.array([rows[i]['weight'] for i in idx])
    total = float(w.sum())
    w /= total
    raw = independent[:, idx]
    x = raw[:,:,0,:] - raw[:,:,1,:]
    panels = x.mean(axis=-1)
    halves = x.transpose(0,2,1).reshape(-1,len(idx))
    y = panels.mean(axis=0)
    prev = saved[idx,0] - saved[idx,1]
    assert np.allclose(y, halves.mean(0), rtol=0, atol=1e-12)
    out = dict(n=len(idx),weight=total,saved=metrics(prev,w),pooled=metrics(y,w),
               panels=[metrics(v,w) for v in panels],sign_match_saved=float(((y*prev)>0) @ w),
               change_mae=float(abs(y-prev) @ w),half_means=(halves@w).tolist(),
               same_sign_all_halves=float(((halves*y>0).all(axis=0))@w))
    # E[weighted product of distinct panels] = weighted squared underlying gap.
    # Retain negative estimates, including for the residual MSE; do not clip or take sqrt of them.
    if len(panels)>1:
        assert len(panels)==2
        mse = float(((panels**2).mean(axis=0))@w)
        noise = float((((panels[0]-panels[1])**2)/2)@w)
        cross = float((panels[0]*panels[1])@w)
        assert abs(mse-noise-cross) < 1e-10
        components = raw.mean(axis=-1)
        a,b = (components[0]-components[1]).T
        out.update(panel_mse=mse,noise_mse=noise,cross_moment=cross,noise_share=noise/mse,
                   rms_raise_noise=float(np.sqrt(a*a@w/2)),rms_call_noise=float(np.sqrt(b*b@w/2)),
                   sign_match_panels=float(((panels[0]*panels[1])>0)@w))
    if all('other' in rows[i] for i in idx):
        other = np.array([rows[i]['other'] for i in idx])
        out.update(other_7500_same_weights=metrics(other,w), sign_match_other=float(((y*other)>0)@w))
    return out


def archived_utg(target, checkpoint):
    """Reconstruct both action prices for each UTG query on archived terminal panels."""
    ref = read_object(Path(__file__).resolve().parents[1]/'six-sc.json')
    assert ref['sources']['checkpoint'] == checkpoint
    assert ref['independent_seeds'] == UTG_SEEDS[1:]
    assert all(r['seat']=='UTG' for r in target)
    panels = []
    for seed in UTG_SEEDS:
        assert sha(sample(seed)) == ref['sources'][str(seed)]
        tree, slab, _ = source(sample(seed))
        values = {}
        for z in reversed(range(len(tree))):
            actor, kids, _, path, policy = tree[z]
            if not kids:
                continue
            if actor == 3:
                slab[z] = (slab[kids]*policy[:,None,:]).sum(axis=0)
                values[path] = np.divide(slab[kids,1:].mean(axis=1),slab[kids,0],
                                         out=np.full_like(slab[kids,0],np.nan),where=slab[kids,0]!=0)
            else:
                slab[z] = slab[kids].sum(axis=0)
        panels.append([values[tuple(h)][[a,b],c] for h,_,c,a,b in (r['query'] for r in target)])
    x = np.array(panels)
    assert np.isfinite(x).all() and np.array_equal(x[0].astype('f4'), [r['saved'] for r in target])
    return x


def utg_check(rows, manifest):
    """Separate archived full terminal replays, not pooled into the six-seat results."""
    target = [r for r in rows if r['seat']=='UTG']
    x = archived_utg(target, manifest['state'])
    result = dict(seeds=UTG_SEEDS[1:],control_actions=2*len(target),samples={})
    for pair in PAIRS[1:]:
        mask = np.array([r['pair']==pair for r in target])
        weights = np.array([r['weight'] for r in target])[mask]
        weights /= weights.sum()
        y = x[1:,mask]
        gaps = y[:,:,0]-y[:,:,1]
        signed = gaps @ weights
        half = float(2.3646242516 * signed.std(ddof=1)/np.sqrt(len(signed)))
        result['samples'][pair] = dict(n=int(mask.sum()), means=signed.tolist(),
            pooled=metrics(gaps.mean(axis=0),weights), t95=[signed.mean()-half,signed.mean()+half],
            rms_board_sd_raise_call=np.sqrt(weights @ y.var(axis=0,ddof=1)).tolist())
    return result


def detail(rows, independent):
    stream = io.StringIO()
    w = csv.writer(stream)
    w.writerow(['pair','history','seat','hand','raise_to','pot','weight','p_raise','p_call',
                'saved_raise','saved_call','saved_gap','independent_raise','independent_call',
                'independent_gap','other_7500_saved_gap_if_common'] +
               [f'gap_{s}_{h}' for s in SEEDS[1:1+len(independent)] for h in ('even','odd')])
    for i,r in enumerate(rows):
        point = independent[:,i]
        a,b = point.mean(axis=(0,2))
        w.writerow([r['pair'],'/'.join(r['query'][0]),r['seat'],r['hand'],r['raise_to'],r['pot'],
                    r['weight'],r['p_raise'],r['p_call'],*r['saved'],r['saved'][0]-r['saved'][1],
                    a,b,a-b,r.get('other'),*(point[:,0,:]-point[:,1,:]).flatten()])
    return stream.getvalue().encode('utf-8-sig')


def main():
    manifest = read_object(ROOT/'capture.json')
    rows = cases()
    query = json.dumps([r['query'] for r in rows],separators=(',',':')).encode()
    assert hashlib.sha256(query).hexdigest() == manifest['query']
    assert manifest['solution']==sha(BASE/'solution.mwsol') and manifest['other']==sha(OTHER/'solution.mwsol')
    assert manifest['state']==read_object(LARGE/'study220/capture.json')['sha256']
    seeds = [s for s in SEEDS if (ROOT/f'{s}.jsonl').exists()]
    assert seeds==list(SEEDS[:len(seeds)]) and seeds
    control = load(0,rows).mean(axis=-1).astype('f4')
    saved = np.array([r['saved'] for r in rows])
    error = float(abs(control-saved).max())
    assert error<1e-6
    complete = len(seeds)==len(SEEDS)
    manifest['panels']={str(s):sha(ROOT/f'{s}.jsonl') for s in seeds}
    data = dict(complete=complete,study=219,pass2=5000,control_max_error=error,source=manifest,
                independent_seeds=seeds[1:],boards_per_seed=1024,unit='bb',comparison='raise minus call',
                fixed='PF and HU averages, cached three-way values; only HU evaluation boards vary',
                weights='combos * own reach * product of other seat reaches * p_raise * p_call (no removal in weights)',
                other='study223/7500 separate training run; stored seed 0 only',pairs={})
    if len(seeds)>1:
        x = np.stack([load(s,rows) for s in seeds[1:]])
        for pair in PAIRS:
            ids = [i for i,r in enumerate(rows) if r['pair']==pair]
            groups = dict(all=ids,common=[i for i in ids if 'other' in rows[i]],
                          central=[i for i in ids if min(rows[i]['p_raise'],rows[i]['p_call']) >= .2],
                          no_flats=[i for i in ids if not any(t.startswith('call:') for t in rows[i]['query'][0])])
            for seat in SEATS:
                groups[seat]=[i for i in ids if rows[i]['seat']==seat]
            data['pairs'][pair]={k:analyze(rows,g,saved,x) for k,g in groups.items() if g}
        write_changed(LARGE/'public/six-pair-boards.csv',detail(rows,x))
    if complete:
        data['additional_utg'] = utg_check(rows, manifest)
    payload=(json.dumps(data,indent=1,allow_nan=False)+'\n').encode()
    write_changed(LARGE/'public/six-pair-boards.json',payload)
    if complete:
        write_changed(Path(__file__).resolve().parents[1]/'six-pair-boards.json',payload)
    print('max control error',error,'independent',seeds[1:])
    for k,g in data['pairs'].items():
        a=g['all']
        print(k, a['n'], 'mean/MAE', [(round(v['mean'],5),round(v['mae'],5)) for v in [a['saved'],*a['panels'],a['pooled']]],'noise MSE share',a.get('noise_share'))


if __name__=='__main__':
    main()
