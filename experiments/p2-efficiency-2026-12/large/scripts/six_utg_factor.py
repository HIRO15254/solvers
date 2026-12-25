"""229. Fixed UTG 4bet vs Call panel; 2x2 replay without further training."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

import numpy as np

from six_pair_boards import BASE, LARGE, STATE, cohort, read_object, sha, write_changed
from six_pair_report import UTG_SEEDS as SEEDS, archived_utg

ROOT = LARGE/'study229'
ARMS = ('AA','CA','AC','CC')
RESULTS = Path(__file__).resolve().parents[1]


def inputs():
    rows = [r for r in cohort(BASE,5000).values() if r['seat']=='UTG' and r['pair']=='4bet-call']
    assert len(rows)==92 and len({r['query'][0] for r in rows})==13
    request = json.dumps([r['query'] for r in rows], separators=(',',':')).encode()
    meta = read_object(RESULTS/'six-pair-boards.json')['source']
    assert meta['solution']==sha(BASE/'solution.mwsol')
    identity = dict(checkpoint=meta['state'], solution=meta['solution'], archive=sha(RESULTS/'six-sc.json'),
                    query=hashlib.sha256(request).hexdigest())
    return rows, request, identity


def raw(seed):
    return ROOT/f'{seed}.jsonl'


def arms(seed):
    if seed==0:
        return ARMS[:1]
    return ARMS if seed==SEEDS[1] else ARMS[1:]


def decode(line, seed, arm):
    part = json.loads(line)
    assert (part['seed'],part['arm'],part['seat'])==(seed,arm,3)
    assert [q[0] for q in part['values']]==list(range(92))
    probs = np.array([q[1] for q in part['values']])
    own = np.array([q[2] for q in part['values']])
    ev = np.array([q[3] if q[3] is not None else [[np.nan]*2]*2 for q in part['values']])
    assert ev.shape==(92,2,2) and np.all((0<=probs)&(probs<=1)) and np.all((0<=own)&(own<=1))
    if arm[0]=='A':
        assert np.isfinite(ev).all() and (own>0).all()
    return ev.mean(axis=2),probs,own


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe', type=Path, required=True)
    args = parser.parse_args()
    ROOT.mkdir(parents=True,exist_ok=True)
    rows,request,identity = inputs()
    identity['binary']=sha(args.exe)
    manifest = ROOT/'capture.json'
    if manifest.exists():
        assert read_object(manifest)==identity
    write_changed(manifest,json.dumps(identity,indent=1).encode())
    missing=[s for s in SEEDS if not raw(s).is_file()]
    if not missing:
        return
    cache = Path(os.environ['LOCALAPPDATA'])/'solvers'
    for line in (LARGE/'study219/payload.sha256').read_text().splitlines():
        digest,name = line.split()
        if name.startswith('cache/'):
            assert sha(cache/name.removeprefix('cache/'))==digest
    assert sha(STATE)==identity['checkpoint']
    ref=archived_utg(rows,identity['checkpoint'])
    print('authenticated 92 pairs, saved EV and 8 independent panels',flush=True)
    start=time.monotonic()
    env=dict(os.environ,PAIR_SEEDS=','.join(map(str,missing)))
    with subprocess.Popen([args.exe,STATE,cache],env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0)) as proc:
        try:
            proc.stdin.write(request)
            proc.stdin.close()
            for seed in missing:
                payload=bytearray()
                for arm in arms(seed):
                    line=proc.stdout.readline()
                    if not line:
                        raise RuntimeError(f'incomplete {seed} {arm}, exit {proc.wait()}')
                    ev,p,own=decode(line,seed,arm)
                    if arm=='AA':
                        err=float(abs(ev-ref[SEEDS.index(seed)]).max())
                        assert err<1e-9,err
                        print('AA parity',seed,err,flush=True)
                    if arm=='CA' and seed==SEEDS[1]:
                        print('current PF: finite, positive own reach, mixed',np.isfinite(ev).all(1).sum(),
                              (own>0).sum(), ((p.min(1)>=.1)&(p.max(1)<=.9)&(own>0)).sum(),flush=True)
                    payload.extend(line)
                write_changed(raw(seed),bytes(payload))
                print('saved panel',seed,round(time.monotonic()-start,1),'s',flush=True)
            assert not proc.stdout.read() and proc.wait()==0
        finally:
            if proc.poll() is None:
                proc.terminate()


if __name__=='__main__':
    main()
