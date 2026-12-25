"""Difference in differences for board sharing at one fixed 6-max endpoint."""
import argparse
import json
import numpy as np
from six_live import LARGE, CLASSES, write_changed, read_object
from six_rfi_grade import RECORDS, ROOT, RUN, SEATS, sha


def grade(partial):
    ref = read_object(LARGE/'public/six-rfi-progress.json' if partial else RECORDS/'six-rfi.json')
    report = read_object(ROOT/'part5000-run/run.json')
    players = {x['seat']:x['position'] for x in report['evaluation']['seats']}
    keys = [(h['seat'], CLASSES.index(h['hand'])) for h in ref['hands']]
    weights = np.array([h['weight'] for h in ref['hands']]); weights /= weights.sum()
    assert len(keys)==len(set(keys))==43 and players[0]=='BTN'
    path = LARGE/'study221/turns.jsonl'
    records = [json.loads(line) for line in path.read_bytes().splitlines(keepends=True) if line.endswith(b'\n')]
    if not partial:
        assert len(records)==121 and records[-1]=={'complete':True}
    old = {(r['turn'],players[r['p']]):r for r in map(json.loads,(RUN/'frozen.jsonl').read_bytes().splitlines()) if 'turn' in r}
    assert len(old)==16
    seen = {}
    for r in records:
        if 'p' not in r:
            continue
        s=players[r['p']]
        key=(r.get('turn',r.get('sweep')),s,r.get('before'))
        assert key not in seen and s in SEATS and 5001<=key[0]<=5010
        seen[key]=r
    rows=[]
    maxerr=0.
    for t in range(5001,5011):
        if partial and not all((t,s,None) in seen for s in SEATS):
            break
        before,turn = [{s:np.array(seen[t,s,b]['prices']) for s in SEATS} for b in (True,False)]
        for s in SEATS:
            r=seen[t,s,None]
            assert before[s].shape==turn[s].shape==(2,169)
            assert np.isfinite(before[s]).all() and np.isfinite(turn[s]).all()
            maxerr=max(maxerr,float(np.abs(turn[s][0]-r['ev']).max()))
            if (t,s) in old:
                assert r==old[t,s]
        assert maxerr < 1e-9 and np.array_equal(before['BTN'],turn['BTN'])
        start=np.array([before[s][:,i] for s,i in keys])
        end=np.array([turn[s][:,i] for s,i in keys])
        def pair(mask):
            a,b = [np.average(v[mask],axis=0,weights=weights[mask]) for v in (start,end)]
            same,other=b-a
            return dict(same=float(same),other=float(other),net=float(same-other),
                        first_train=float(a[0]),first_control=float(a[1]),
                        turn_train=float(b[0]),turn_control=float(b[1]))
        central=[.3<=h['avg']<=.7 for h in ref['hands']]
        rows.append(dict(t=t,all=pair(slice(None)),central=pair(central),
                         **{s:pair([k[0]==s for k in keys]) for s in SEATS}))
    assert rows
    result=dict(discovery=rows[0],replications=rows[1:],max_replay_error=maxerr)
    if len(rows)>1:
        result['means']={}
        for s in ('all','central',*SEATS):
            values=[x[s] for x in rows[1:]]
            result['means'][s]={k:float(np.mean([v[k] for v in values])) for k in values[0]}
            result['means'][s]['negative']=sum(v['net']<0 for v in values)
    if not partial:
        result['raw']=sha(path)
        result['endpoint']=ref['checkpoint']['sha256']
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['progress','collect','check'])
    action=parser.parse_args().action
    result=grade(action=='progress')
    dest=RECORDS/'six-turn.json' if action!='progress' else LARGE/'public/six-turn-progress.json'
    if action=='check':
        assert read_object(dest)==result
    else:
        write_changed(dest,(json.dumps(result,indent=2,allow_nan=False)+'\n').encode())
    print(dest,'turns',len(result['replications'])+1,'error',result['max_replay_error'])
    print('first', result['discovery']['all'])
    print('subsequent',result.get('means'))
