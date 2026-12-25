"""Compare packed HU storage or streamed update buffers against the dense solver on g3."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import time

import psutil

from bit_compare import compare
from screen import FIXTURES,checksum


def run(a, name, source, feature, enabled):
    target=a.dest/name;target.mkdir()
    env=dict(os.environ,LARGE_TELEMETRY=str(target))
    for flag in ('BITSTORE', 'STREAM_LEAF'):
        env.pop(flag, None)
    if enabled:
        env[feature]='1'
    cmd=[a.binary,'solve',source,'--out',target/'run','--threads','2']
    with (target/'log').open('wb')as f:
        start=time.perf_counter();peak=sample=0
        with subprocess.Popen(cmd,env=env,stderr=subprocess.STDOUT,stdout=f)as p:
            child=psutil.Process(p.pid)
            while p.poll() is None:
                try:
                    info=child.memory_info();peak=max(peak,getattr(info,'peak_wset',0));sample=max(sample,info.rss)
                except psutil.NoSuchProcess:break
                try:p.wait(timeout=.1)
                except subprocess.TimeoutExpired:pass
            if p.wait()!=0:raise subprocess.CalledProcessError(p.returncode,cmd)
    return dict(packed=enabled and feature=='BITSTORE',peak_working_set=peak or None,
                sampled_rss=sample,wall=time.perf_counter()-start)


def main(a):
    a.dest.mkdir(parents=True,exist_ok=False)
    source=FIXTURES/'g3.toml'
    feature='BITSTORE'
    label='packed'
    if a.stream_boards:
        feature='STREAM_LEAF'
        label='stream'
        marker='\nboards = 8\n'
        text=source.read_text(encoding='utf8')
        if text.count(marker)!=1:
            raise ValueError('unknown g3 board setting')
        source=a.dest/'input.toml'
        source.write_text(text.replace(marker,f'\nboards = {a.stream_boards}\n'),encoding='utf8',newline='\n')
    report=dict(binary=checksum(a.binary),source=checksum(source),threads=2,pairs=[])
    if a.stream_boards:
        report['stream_boards']=a.stream_boards
    for i,order in enumerate(((False,True),(True,False))):
        roots=[f'{i}-dense',f'{i}-{label}']
        measures=[run(a,roots[mode],source,feature,mode)for mode in order]
        result=compare(a.dest/roots[0],a.dest/roots[1])
        if a.stream_boards:
            for measure,mode in zip(measures,order,strict=True):
                measure['stream']=mode
            result['stream']=result.pop('packed')
            if any(r['retained']!=r['dense']for r in result['stream']):
                raise ValueError('expected uncompressed storage')
        if i and result['equality']!=report['pairs'][0]['result']['equality']:
            raise ValueError('reversing order changed the reference solution')
        report['pairs'].append(dict(measures=measures,result=result))
        tmp=a.dest/'sample.tmp';tmp.write_text(json.dumps(report,allow_nan=False),encoding='utf8');tmp.replace(a.dest/'sample.json')
        print('PAIRED_STORAGE',i,measures,flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__);p.add_argument('binary',type=Path);p.add_argument('dest',type=Path)
    p.add_argument('--stream-boards',type=int,choices=[24,32,64],help='change only chunk buffering at the specified board count')
    main(p.parse_args())
