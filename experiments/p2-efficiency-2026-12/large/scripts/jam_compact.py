"""Compare the compact and dense third-hand rank operators on identical cases."""
import argparse
from pathlib import Path
import subprocess
from time import perf_counter

import numpy as np

import jam_consistency as jc
from jam_transfer import plain, rank_apply, rank_matrix


def check(a):
    jc.VALID,jc.WON = jc.equity_table(a.cache/'t2-v1.bin')
    jc.EQUITY,jc.TIE_GAIN,jc.TIES = jc.rank_slope(a.cache/'t2-v1.bin',a.cache/'t2-ranks-v1.bin')
    nodes,actors,pairs = jc.load(a.public,a.sums)
    histories = list(dict.fromkeys(x['history'] for x in pairs))
    folds = [np.array(jc.site(nodes,actors,key)[-1]) for key in histories]
    # Upper triangle only. For the reverse orientation, mass and ties are
    # unchanged and the win probability is one minus wins and ties.
    start = perf_counter()
    c,d = np.triu_indices(169)
    valid = jc.VALID[c,d,None]
    free = 4-jc.HELD[c]-jc.HELD[d]
    factor = np.divide(-48*47/(46*43),free*valid,out=np.zeros_like(free),where=free>0)
    tie = jc.TIE_GAIN[c,d,::-1]
    base = np.vstack([plain(i,np.arange(i,169)) for i in range(169)])
    features = np.hstack((base, (jc.EQUITY[c,d,::-1]-.5*tie)*factor,tie*factor))
    feature_time = perf_counter()-start
    dense = np.concatenate([rank_matrix(i,np.arange(i,169)) for i in range(169)])
    tests = [np.ones((4,169)),folds[0][::-1],*folds]
    payload = features.astype('<f8',copy=False).tobytes()+np.stack(tests).transpose(0,2,1).astype('<f8',copy=False).tobytes()
    result = subprocess.run([str(a.binary)],input=payload,capture_output=True,check=True)
    setup,update,size = map(float,result.stderr.split())
    out = np.frombuffer(result.stdout,dtype='<f8').reshape(len(tests),len(c),3)
    assert np.isfinite(out).all() and (out[:,:,0]>0.).all()
    np.testing.assert_allclose(out[0,:,0],1.,atol=1e-13,rtol=0)
    np.testing.assert_allclose(out[0,:,1:],base,atol=1e-13,rtol=0)
    np.testing.assert_allclose(out[1],out[2],atol=1e-13,rtol=0)
    # Full output is checked on every site; no downsampling to top ranges.
    worst = np.zeros(3)
    times = []
    reports = []
    for key,f,y in zip(['uniform','reversed',*histories],tests,out,strict=True):
        now = perf_counter()
        p,wt = rank_apply(dense,f,base)
        times.append(perf_counter()-now)
        err = abs(y-np.column_stack((p,wt))).max(0)
        worst = np.maximum(err,worst)
        invalid = (wt.min(1)<-1e-12)|(wt.sum(1)>1+1e-12)
        reports.append(dict(history=key,bad_pairs=invalid.sum(),min_win=wt[:,0].min(),min_tie=wt[:,1].min(),
                            min_loss=(1-wt.sum(1)).min(),mass_err=err[0],win_err=err[1],tie_err=err[2]))
    assert worst.max()<1e-10, worst
    stats = dict(conditions=len(tests),cells=len(c),dense_mib=dense.nbytes/2**20,
                 compact_mib=size/2**20,compact_setup_ms=(setup+feature_time)*1000,
                 dense_ms=np.median(times)*1000,compact_ms=update*1000,max_difference=worst.max(),
                 invalid=sum(int(r['bad_pairs']) for r in reports))
    print(stats)
    jc.output(a.out/'third-hand-compact.csv',[stats])
    jc.output(a.out/'third-hand-probabilities.csv',reports)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['public','sums','cache','binary','out']:
        parser.add_argument(name,type=Path)
    check(parser.parse_args())
