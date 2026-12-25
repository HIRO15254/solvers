"""Validate study220's read-only probe and compare a single fixed endpoint cohort."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct

import numpy as np
from six_live import CLASSES, POSITIONS, LARGE, mixed_cohort, read_object, stamp, write_changed

ROOT = LARGE / 'study219'
RUN = LARGE / 'study220'
RECORDS = Path(__file__).resolve().parents[1]
STEPS = range(3000, 5001, 500)
SEATS = POSITIONS[:4]


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def endpoint(t):
    folder = ROOT / f'part{t}-run'
    files = ['run.json', 'run.toml', 'progress.jsonl', 'solution.mwsol']
    cache = read_object(ROOT / f'six-live-cache/part{t}.json')
    proof = read_object(folder / 'proof.json')
    assert cache['inputs'] == [stamp(folder / f) for f in files]
    assert all(sha(folder / f) == proof[f] for f in files)
    summary = read_object(folder / 'run.json')
    point = cache['point']
    assert point['t'] == t and point['nash'] == summary['evaluation']['nash_conv']
    return point, summary['evaluation'], proof


def sum2(t):
    return t * (t + 1) * (2 * t + 1) // 6


def prefix(data, t):
    assert data[:8] == b'P2L1STA1' and struct.unpack_from('<Q', data, 76)[0] == t
    f, r, a = np.frombuffer(data[92:], dtype='<f8').reshape(3, 5, 169, 2)
    assert np.allclose(a.sum(axis=2), sum2(t), rtol=1e-12)
    pos = np.maximum(r, 0)
    assert np.allclose(f, pos / pos.sum(axis=2, keepdims=True), rtol=1e-12)
    return f[:, :, 1], a[:, :, 1]


def first_rows(path):
    with path.open('rb') as f:
        assert f.read(10) == b'SLVRMWCP\x0b\x00'
        start = 50 + struct.unpack('<Q', f.read(8))[0]
        f.seek(start)
        raw = f.read(92)
        # DFS starts with five consecutive first-in decisions, two actions each.
        for i in range(3):
            f.seek(start + 92 + i * 5718 * 169 * 8)
            raw += f.read(5 * 2 * 169 * 8)
    return raw


def evaluate(partial):
    source = {t: endpoint(t) for t in STEPS}
    end, evaluation, proof = source[5000]
    seats = {x['seat']: x['position'] for x in evaluation['seats']}
    order = [s for s in seats if seats[s] in SEATS]
    assert len(order) == 4
    points = {t: x[0] for t, x in source.items()}
    def matrix(t, field):
        return np.array([[r[field] for r in points[t]['nodes'][s]['cells']] for s in POSITIONS[:-1]])
    freq = {t: matrix(t, 0) for t in STEPS}
    ev = {t: matrix(t, 1) for t in STEPS}
    snapshot = RUN / '5000.mwckpt'
    if partial and not snapshot.exists():
        snapshot = RUN / '5000.incomplete'
    raw = first_rows(snapshot)
    current, sums = prefix(raw, 5000)
    assert np.max(np.abs(freq[5000] - sums/sum2(5000))) < 1/65535
    later = (RUN / 'pf5185.bin').read_bytes()
    assert hashlib.sha256(later[:-32]).digest() == later[-32:]
    assert raw[12:76] == later[12:76]
    after, totals = prefix(later[:-32], 5185)
    window = (totals - sums) / (sum2(5185) - sum2(5000))
    assert window.min() >= -1e-10 and window.max() <= 1+1e-10
    def group(t):
        return [(s, i, w) for s, rows in mixed_cohort(points[t], 10).items() for i, w in rows]
    hands = group(5000)
    assert len(hands) == 43 and all(s in SEATS for s, _, _ in hands)
    def select(mat, sample=hands):
        return np.array([mat[POSITIONS.index(s), i] for s, i, _ in sample])
    def mix(x):
        return (x >= .1) & (x <= .9)
    def metrics(prices, sample=hands, mask=None):
        w = np.array([a[2] for a in sample])
        if mask is not None:
            prices, w = prices[mask], w[mask]
        w /= w.sum()
        assert np.isfinite(prices).all()
        return dict(n=len(w), signed=float(w@prices), absolute=float(w@abs(prices)),
                    positive=float(w@(prices>0) + .5*w@(prices==0)), higher=int(sum(prices>0)),
                    near=int(sum(abs(prices)<=.01)))
    price = select(ev[5000])
    assert math.isclose(metrics(price)['signed'], .02619710351480483, abs_tol=1e-12)
    stable = np.ones(len(hands), dtype=bool)
    for t in (4000,4500,5000):
        f = sum2(t-500)/sum2(t)
        tail = select((freq[t]-f*freq[t-500])/(1-f))
        err = (1+f)/(1-f)/65535
        assert min(abs(tail-.1).min(), abs(tail-.9).min()) > err
        stable &= mix(tail)
    masks = dict(last_three_windows=stable, current=mix(select(current)),
                 next185=mix(select(window)), central=(abs(select(freq[5000])-.5)<=.2))
    fixed = group(3000)
    curve = {str(t): dict(dynamic=metrics(select(ev[t], group(t)), group(t)),
                          fixed3000=metrics(select(ev[t],fixed),fixed),
                          nash=source[t][1]['nash_conv']/6, held=source[t][1]['held_nash_conv']/6,
                          solution=source[t][2]['solution.mwsol']) for t in STEPS}
    data = dict(curve=curve, saved=metrics(price), config=proof['run.toml'],
                source=sha(ROOT/'src.tar.gz'), first=proof['pass1.profile.json'],
                endpoint_prefix=hashlib.sha256(raw).hexdigest(), later=sha(RUN/'pf5185.bin'),
                next185_decrease_among_positive=int(sum((price>0)&(select(window)<select(freq[5000])))),
                persistence={k:metrics(price,mask=v) for k,v in masks.items()},
                simultaneous=int(sum(stable & mix(select(current)) & mix(select(window)))))
    if not partial or (ROOT/'part5500-run').is_dir():
        later_point, e, later_proof = endpoint(5500)
        future = np.array([[c[1] for c in later_point['nodes'][s]['cells']] for s in POSITIONS[:-1]])
        future_hands = [(s,i,w) for s,rows in mixed_cohort(later_point,10).items() for i,w in rows]
        data['next_save'] = dict(t=5500, nash=e['nash_conv']/6, held=e['held_nash_conv']/6,
                                 fixed5000=metrics(select(future)),
                                 dynamic=metrics(select(future,future_hands),future_hands),
                                 solution=later_proof['solution.mwsol'])
    log = RUN/'observed.jsonl'
    records = [json.loads(row) for row in log.read_bytes().splitlines(keepends=True) if row.endswith(b'\n')]
    frozen_log = RUN/'frozen.jsonl'
    frozen = []
    if frozen_log.exists():
        frozen = [json.loads(row) for row in frozen_log.read_bytes().splitlines(keepends=True) if row.endswith(b'\n')]
    seen = {}
    for r in records + frozen:
        if 'p' in r:
            key = (r.get('panel',r.get('turn')),seats[r['p']])
            assert key not in seen and key[1] in SEATS
            seen[key] = r
    detail = {}
    panels = {}
    def series(tag, k):
        return np.array([seen[tag,s][k][i] for s,i,_ in hands])
    for tag, n in [('next',32),('AA',256),('CA',256),('AC',256),('CC',256),('saved',1024),
                   ('current1024',1024),('rotated1024',1024)]:
        if partial and not all((tag,s) in seen for s in SEATS):
            continue
        assert all(seen[tag,s]['n']==n for s in SEATS)
        vals = np.array([seen[tag,s]['values'] for s in SEATS])
        assert vals.shape == (4,6,169) and np.isfinite(vals).all()
        if tag == 'saved':
            assert np.array_equal(vals[:,:2].mean(axis=1).astype('f4'),ev[5000][:4].astype('f4'))
        cut = np.array([vals[SEATS.index(s),:,i] for s,i,_ in hands]).T
        panels[tag] = {}
        for k, label in enumerate(('evaluation','history','checkdown_control')):
            a,b = cut[k*2:k*2+2]; m = (a+b)/2
            panels[tag][label] = dict(**metrics(m),half_signed=[metrics(x)['signed'] for x in (a,b)],
                                      persistent=metrics(m,mask=stable),changed_sign=int(sum(price*m<0)))
            detail[tag+'_'+label] = m
    data['panels'] = panels
    if all(tag in panels for tag in ('AA','CA','AC','CC')):
        data['paired'] = {}
        for label in ('evaluation','history','checkdown_control'):
            aa,ca,ac,cc = [detail[k+'_'+label] for k in ('AA','CA','AC','CC')]
            pf = ((ca-aa)+(cc-ac))/2
            hu = ((ac-aa)+(cc-ca))/2
            assert np.allclose(aa+pf+hu,cc,rtol=0,atol=1e-12)
            data['paired'][label] = dict(pf=metrics(pf),hu=metrics(hu),joint=metrics(cc-aa))
    if 'rotated1024' in panels and 'saved' in panels:
        start = detail['saved_evaluation']
        move = detail['current1024_evaluation']
        estimator = detail['current1024_history']
        stream = detail['rotated1024_history']
        data['bridge'] = dict(policy=metrics(move-start), estimator=metrics(estimator-move),
                              board_stream=metrics(stream-estimator), total=metrics(stream-start))
    turns = range(5001,5005)
    if not partial or all((t,s) in seen for t in turns for s in SEATS):
        assert np.allclose(series(5001,'freq'), select(current), atol=1e-12,rtol=0)
        replay = np.array([series(t,'ev') for t in turns]); mean = replay.mean(axis=0)
        # BTN is first to update, so its price must match the frozen pre-sweep estimator.
        assert seats[0]=='BTN'
        btn = np.array([s=='BTN' for s,_,_ in hands]); err = replay[0]-detail['next_history']
        assert max(abs(err[btn])) < 1e-9
        data['feedback'] = dict(single=[metrics(row) for row in replay],avg=metrics(mean),
                                first_seat_max_error=float(max(abs(err[btn]))),turn_change=metrics(err))
        detail['training_4'] = mean
    tables = {r['three']:r for r in frozen if 'three' in r}
    if not partial or 'fresh' in tables:
        def overlay(key):
            r = tables[key]
            assert [seats[p] for p in r['heroes']] == list(SEATS)
            return select(np.array(r['value']))
        old_overlay = overlay('old')
        shift = overlay('fresh') - old_overlay
        data['refresh'] = dict(change=metrics(shift), repriced=metrics(price+shift),
                               checkdown=metrics(price-old_overlay), stats=tables['fresh']['stats'],
                               independent=metrics(detail['AA_evaluation']+shift))
        detail['new_minus_old_three'] = shift
    data['hands'] = [dict(seat=s,hand=CLASSES[i],weight=w,stored=price[j],avg=freq[5000][POSITIONS.index(s),i],
                          current=current[POSITIONS.index(s),i],next185=window[POSITIONS.index(s),i],
                          at5185=after[POSITIONS.index(s),i],**{k:v[j] for k,v in detail.items()})
                     for j,(s,i,w) in enumerate(hands)]
    if not partial:
        assert len(records)==20
        data['raw']=sha(log)
        assert frozen[-1]=={'complete':True} and len(frozen)==31
        data['frozen']=sha(frozen_log)
        receipt = read_object(RUN/'capture.json')
        assert receipt['bytes']==snapshot.stat().st_size and receipt['sha256']==sha(snapshot)
        data['checkpoint']=dict(path=snapshot.as_posix(), **receipt)
    return data


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['progress','collect','check'])
    args = parser.parse_args()
    result = evaluate(args.action=='progress')
    dest = RECORDS/'six-rfi.json'
    if args.action=='progress':
        dest = LARGE/'public/six-rfi-progress.json'
    if args.action=='check':
        assert read_object(dest)==result
    else:
        write_changed(dest, (json.dumps(result,indent=2,allow_nan=False)+'\n').encode())
    print(dest, result['persistence'])
    for name, values in result['panels'].items():
        print(name,[(k,round(v['signed'],6),round(v['absolute'],6)) for k,v in values.items()])
    for name in ('paired','feedback','refresh','bridge'):
        if name in result:
            print(name,result[name])
