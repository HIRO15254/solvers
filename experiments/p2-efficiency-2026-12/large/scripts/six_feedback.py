"""230: record actual updates without writing a new solution or checkpoint."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

from six_pair_boards import STATE
from six_utg_factor import LARGE, RESULTS, inputs, read_object, sha, write_changed

ROOT = LARGE/'study230'
RAW = ROOT/'trace.jsonl'
PREVIOUS = LARGE/'study221/turns.jsonl'
STOP = 5064


def witness():
    assert sha(PREVIOUS)==read_object(RESULTS/'six-turn.json')['raw']
    reference={(r['turn'],r['p']):r for r in map(json.loads,PREVIOUS.read_bytes().splitlines()) if 'turn' in r}
    assert len(reference)==40
    return reference


def check_turn(ref,row):
    previous=ref[row['turn'],row['p']]
    error=max(float(abs(np.asarray(row[k])-previous[k]).max()) for k in ('ev','freq'))
    assert error<1e-8,(row['turn'],row['p'],error)
    return error


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--exe',type=Path,required=True)
    args=parser.parse_args()
    ROOT.mkdir(parents=True,exist_ok=True)
    rows,request,identity=inputs()
    ref=witness()
    cache=Path(os.environ['LOCALAPPDATA'])/'solvers'
    for line in (LARGE/'study219/payload.sha256').read_text().splitlines():
        digest,name=line.split()
        if name.startswith('cache/'):
            assert sha(cache/name.removeprefix('cache/'))==digest
    assert sha(STATE)==identity['checkpoint']
    identity.update(binary=sha(args.exe),previous=sha(PREVIOUS),stop=STOP)
    assert not RAW.exists() and not RAW.with_suffix('.partial').exists(), 'preserve earlier captures'
    write_changed(ROOT/'capture.json',json.dumps(identity,indent=1).encode())
    print('authenticated checkpoint, cache and prior turns',flush=True)
    start=time.monotonic()
    tmp=RAW.with_suffix('.partial')
    t=5000
    seen=set()
    err=0.
    done=False
    with subprocess.Popen([args.exe,STATE,cache],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          creationflags=getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0)) as proc:
        try:
            proc.stdin.write(request)
            proc.stdin.close()
            with tmp.open('wb') as f:
                for line in proc.stdout:
                    row=json.loads(line)
                    if 'turn' in row:
                        key=(row['turn'],row['p'])
                        assert key not in seen
                        seen.add(key)
                        err=max(err,check_turn(ref,row))
                    elif 'iteration' in row:
                        t+=1
                        assert t==row['iteration'] and len(row['rows'])==len(rows)
                        if t in (5001,5002,5010,STOP) or (t-5000)%8==0:
                            print('trace',t,'seconds',round(time.monotonic()-start,1),'witness',err,flush=True)
                    else:
                        assert row=={'complete':True} and t==STOP
                        done=True
                    f.write(line)
                    f.flush()
                    if 'iteration' in row and (t-5000)%16==0 and t<STOP:
                        subprocess.run([sys.executable,'-B',Path(__file__).with_name('six_feedback_report.py')],check=True)
            assert proc.wait()==0 and done and seen==set(ref)
        finally:
            if proc.poll() is None:
                proc.terminate()
    tmp.replace(RAW)
    print('captured',t,len(seen),'max witness error',err,flush=True)


if __name__=='__main__':
    main()
