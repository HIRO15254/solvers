"""Measure only the research settlement cache. Same binary, identical matched conditions."""
import argparse
from functools import partial
import json
import os
from pathlib import Path
import tempfile

from screen import checksum
from sync_run import trial
from transfer_game import GAMES,build


def minimum_probe(binary,out):
    # Reproduce the observed 4-board failure with and without the speedup.
    # Keep all output before the failure, and never treat it as a scored run.
    root=out/'probe'
    root.mkdir(parents=True)
    result={}
    for mode in ('plain','reuse'):
        if mode=='reuse':
            os.environ['SYNC_PLANES']='1'
        else:
            os.environ.pop('SYNC_PLANES',None)
        try:
            trial(binary,root,mode,3,24,4,4,4,1741,6,'single',make_fixture=partial(build,game=GAMES['C']),eval_seed=51007)
        except RuntimeError as e:
            if 'L1 BR below profile value for seat 0' not in str(e):
                raise
            result[mode]={'status':'L1 BR below profile value for seat 0'}
        else:
            result[mode]={'status':'completed'}
        result[mode]['files']={f.name:checksum(f) for f in sorted((root/mode).iterdir()) if f.name!='stderr.log'}
    path=out/'probe.json'
    path.write_text(json.dumps(result,indent=1)+'\n',encoding='utf-8')
    print('PROBE',result['plain']['status'],result['reuse']['status'],result['plain']==result['reuse'],flush=True)


def run(binary,out,code):
    out.mkdir(parents=True,exist_ok=True)
    game=GAMES[code]
    cases=[]
    for seed,order in ((1733,('plain','reuse')),(1741,('reuse','plain'))):
        item=dict(order=order,seed=seed,seconds={},wall={})
        for mode in order:
            if mode=='reuse':
                os.environ['SYNC_PLANES']='1'
            else:
                os.environ.pop('SYNC_PLANES',None)
            with tempfile.TemporaryDirectory(dir=out) as tmp:
                root=Path(tmp)
                record=trial(binary,root,mode,3,24,4,16,4,seed,6,'single',make_fixture=partial(build,game=game),eval_seed=51007)
                d=root/mode
                hashes={f:checksum(d/f) for f in ('input.toml','prefix-4.json','pf-all.json','hu-all.bin.zst',
                        'frozen-tables.bin','training.jsonl.zst','all-all-51007.jsonl.zst','all-all-51008.jsonl.zst')}
                numerical=[{k:s['eval'][k] for k in ('nash_conv','held_nash_conv','seats')} for s in record['scores']]
                for key,value in [('sha256',hashes),('metrics',numerical)]:
                    if item.setdefault(key,value)!=value:
                        raise ValueError(f'{code} {seed}: {key} changed')
                item['seconds'][mode]=record['prefix_seconds']+record['time']['seconds']
                item['wall'][mode]=record['wall']
        print('MATCH',code,seed,item['seconds'],item['wall'],flush=True)
        cases.append(item)
    (out/f'exact-{code}.json').write_text(json.dumps(dict(code=code,binary=checksum(binary),eval_boards=16,cases=cases),indent=1,allow_nan=False)+'\n',encoding='utf-8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('codes',nargs='+',choices=[k for k,v in GAMES.items() if v.seats==3]+['probe'])
    args=parser.parse_args()
    for code in args.codes:
        if code=='probe':
            minimum_probe(args.binary,args.out)
        else:
            run(args.binary,args.out,code)
