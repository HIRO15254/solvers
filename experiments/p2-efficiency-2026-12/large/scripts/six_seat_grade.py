"""Study 222: compare six independent board streams with one shared stream."""
import argparse
import json
import statistics

import numpy as np
from six_live import LARGE, CLASSES, mixed_cohort, read_object, write_changed
from six_rfi_grade import RECORDS, SEATS, endpoint, sha, sum2

RUN = LARGE / 'study222'
START = 5500
END = 5518
ARMS = ('separate', 'shared')
TRIALS = range(START + 1, END + 1, 3)
PUBLIC = LARGE / 'public/six-seat-progress.json'
RECORD = RECORDS / 'six-seat.json'


def measure(partial):
    point, ev, proof = endpoint(START)
    pos = {x['seat']: x['position'] for x in ev['seats']}
    assert pos[0] == 'BTN'
    keys = [(s, i, w) for s, group in mixed_cohort(point, 10).items() for i, w in group]
    assert len(keys) == 41 and set(s for s, _, _ in keys) == set(SEATS)
    weights = np.array([w for _, _, w in keys])
    weights /= weights.sum()
    masks = {'all': slice(None), **{seat: [s == seat for s, _, _ in keys] for seat in SEATS}}
    masks['central'] = [.3 <= point['nodes'][s]['cells'][i][0] <= .7 for s, i, _ in keys]

    def select(mat):
        return np.array([mat[s][i] for s, i, _ in keys])

    def average(arr, mask=slice(None)):
        return float(np.average(arr[mask], weights=weights[mask]))

    def metrics(x):
        return dict(signed=average(x), absolute=average(abs(x)), positive=average((x>0) + .5*(x==0)),
                    higher=int(sum(x>0)), near=int(sum(abs(x)<=.01)))

    raw = RUN / 'arms.jsonl'
    arms = {}
    for line in raw.read_bytes().splitlines(keepends=True):
        if not line.endswith(b'\n'):
            assert partial
            break
        r = json.loads(line)
        if 'arm' in r:
            assert r['sampling'] == 'Stratified' and r['arm'] == ARMS[len(arms)]
            arm = arms[r['arm']] = []
        else:
            arm.append(r)
    if not partial:
        assert tuple(arms) == ARMS
    report = dict(start=START, end=END, solution=proof['solution.mwsol'],
                  update_weight=1-sum2(START)/sum2(END), control_seed=22210, eval_seed=22220,
                  boards_per_seat=32, eval_boards=256, seeds=[0,22201,22202,22203,22204,22205],
                  hands=[dict(seat=s, hand=CLASSES[i], weight=w) for (s,i,_), w in zip(keys,weights)], arms={})
    starts, finals, first = {}, {}, {}
    for name, rows in arms.items():
        ticks = [x for x in rows if 'step' in x]
        steps = [x['step'] for x in ticks]
        assert steps == list(range(START+1, START+len(ticks)+1)) and len(ticks) <= END-START
        assert all(x['shadow'] == (x['step'] in TRIALS) and x['seconds'] > x['deal'] > 0 for x in ticks)
        turns = {(r['turn'],pos[r['p']]):r for r in rows if 'turn' in r}
        shadows = {(r['sweep'],pos[r['p']],r['before']):np.array(r['prices']) for r in rows if 'sweep' in r}
        result = report['arms'][name] = dict(steps=len(ticks), probes=[])
        if not ticks:
            assert partial
            continue
        times = [x['seconds'] for x in ticks if not x['shadow']]
        if times:
            result['timing'] = dict(count=len(times), median=statistics.median(times), mean=statistics.mean(times),
                                    board_mean=statistics.mean(x['deal'] for x in ticks if not x['shadow']))
        first[name] = (turns[START+1,'BTN'], shadows[START+1,'BTN',True])
        max_error = 0.
        for t in steps:
            if t not in TRIALS:
                continue
            for s in SEATS:
                a, b = shadows[t,s,True], shadows[t,s,False]
                assert a.shape == b.shape == (2,169) and np.isfinite([a,b]).all()
                max_error = max(max_error,float(abs(b[0]-turns[t,s]['ev']).max()))
                if s == 'BTN':
                    assert np.array_equal(a,b)
            prices = np.array([[shadows[t,s,b][:,i] for s,i,_ in keys] for b in (True,False)])
            train, control = (prices[1]-prices[0]).T
            result['probes'].append(dict(t=t, train=average(train), control=average(control),
                net={s:average(train-control,m) for s,m in masks.items()}))
        assert max_error < 1e-9
        result['max_replay_error'] = max_error
        result['means'] = {}
        for s in masks:
            values = [x['net'][s] for x in result['probes']]
            result['means'][s] = dict(mean=statistics.mean(values), negative=sum(x<0 for x in values))
        if not rows or rows[-1].get('complete') != name:
            assert partial
            continue
        assert steps[-1] == END and len(turns) == 4*len(ticks) and len(shadows) == 8*len(TRIALS)
        assert len(rows) == 5*len(steps) + 8*len(TRIALS) + 5
        out = {pos[r['p']]:r for r in rows if r.get('endpoint') == END}
        score = rows[-1]['score']
        prices = select({s:out[s]['ev'] for s in SEATS})
        freq = {s:np.array(out[s]['freq']) for s in SEATS}
        # First-in decisions have unit own reach. Undo exactly the added t²-weighted rows.
        total = {s:sum(t*t*np.array(turns[t,s]['freq']) for t in steps) for s in SEATS}
        starts[name] = np.array([(sum2(END)*freq[s]-total[s])/sum2(START) for s in SEATS])
        original = np.array([[v[0] for v in point['nodes'][s]['cells']] for s in SEATS])
        assert abs(starts[name]-original).max() < 1/65535
        recent = select(total)/(sum2(END)-sum2(START))
        finals[name] = (prices,select(freq),recent)
        result['evaluation'] = dict(nash=score['nash_conv']/6, held=score['held_nash_conv']/6,
                                    seconds=score['evaluation_seconds'], **metrics(prices))
        result['by_seat'] = {s:dict(signed=average(prices,masks[s]), absolute=average(abs(prices),masks[s]),
                                    recent=average(recent,masks[s])) for s in SEATS}
        for hand, x, f, r in zip(report['hands'],prices,select(freq),recent):
            hand[name] = dict(ev=x, frequency=f, recent=r)
    if len(first) == 2:
        a, b = [first[n] for n in ARMS]
        assert a[0] == b[0] and np.array_equal(a[1], b[1])
        x,y = [report['arms'][n] for n in ARMS]
        diff = [a['net']['all']-b['net']['all'] for a,b in zip(x['probes'],y['probes'])]
        report['paired'] = dict(net=statistics.mean(diff), differences=diff, higher=sum(v>0 for v in diff))
    if len(finals) == 2:
        assert np.max(abs(starts['shared']-starts['separate'])) < 1e-13
        (a,fa,ra),(b,fb,rb) = [finals[n] for n in ARMS]
        report['paired'].update(signed=average(a-b), absolute=average(abs(a)-abs(b)),
            abs_ev_change=average(abs(a-b)), recent_open=average(ra-rb), recent_shift=average(abs(ra-rb)),
            avg_shift=average(abs(fa-fb)), time_ratio=x['timing']['median']/y['timing']['median'])
        report['paired']['both_mixed'] = int(sum((fa>=.1)&(fa<=.9)&(fb>=.1)&(fb<=.9)))
        report['paired']['open_higher'] = int(sum(ra>rb))
        report['paired']['price_lower'] = int(sum(a<b))
        report['raw'] = sha(raw)
        report['patch'] = sha(RECORDS/'scripts/six-seat.patch')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['progress','collect','check'])
    action = parser.parse_args().action
    result = measure(action=='progress')
    if action=='check':
        assert read_object(RECORD) == result == read_object(PUBLIC)
    else:
        payload = (json.dumps(result,indent=2,allow_nan=False)+'\n').encode()
        if action=='collect':
            write_changed(RECORD,payload)
        write_changed(PUBLIC,payload)
    for arm, data in result['arms'].items():
        print(arm, {k:v for k,v in data.items() if k!='probes'})
    print('separate - shared',result.get('paired'))
