"""Analyze a selected PF decision on a running Stockholm Spot, never pull raw batches home.

python trace_stats.py --node 0 --first 1 --last 100
The node index refers to monitor/tree.json; output rows use its action order, class-major.
"""
from array import array
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
from urllib.request import urlopen


def aggregate(job):
    width=job['width']
    stats=[[0,0.,0.,0,0] for _ in range(2*width)]
    if sys.byteorder!='little':raise ValueError('little-endian guest required')
    with tempfile.TemporaryDirectory() as td:
        packed=Path(td)/'part.zst'
        for block in job['blocks']:
            with urlopen(block['url'],timeout=90) as src,packed.open('wb') as dst:
                shutil.copyfileobj(src,dst,1024**2)
            with packed.open('rb') as src:
                if hashlib.file_digest(src,'sha256').hexdigest()!=block['sha256']:
                    raise ValueError('object digest mismatch')
            with sp.Popen(['zstd','-dcq',packed],stdout=sp.PIPE) as decoder:
                for t in range(block['start'],block['end']+1):
                    for side in range(2):
                        raw=decoder.stdout.read(job['slots']*8)
                        if len(raw)!=job['slots']*8:raise ValueError('short trace')
                        if not job['first']<=t<=job['last']:continue
                        start=job['offset']*8
                        values=array('d',raw[start:start+width*8])
                        for i,x in enumerate(values,side*width):
                            row=stats[i]
                            if not math.isfinite(x):
                                row[4]=0
                                continue
                            row[0]+=1
                            delta=x-row[1]
                            row[1]+=delta/row[0]
                            row[2]+=delta*(x-row[1])
                            sign=(x>0)-(x<0)
                            if sign*row[4]<0:row[3]+=1
                            if sign:row[4]=sign
                if decoder.stdout.read(1) or decoder.wait():raise ValueError('invalid trace length')
    rows=[[n,mean if n else None,math.sqrt(max(m2,0.)/n) if n else None,flips] for n,mean,m2,flips,_ in stats]
    return dict(columns=['count','mean','population_std','sign_reversals_ignoring_zero'],ev=rows[:width],regret=rows[width:])


def run(vm,node,first,last):
    import host as h
    import storage
    if not vm['zone'].startswith(h.REGION) or not vm.get('staged') or vm.get('ended') or h.instance(vm)['State']['Name']!='running':
        raise ValueError('a running Stockholm Spot is required')
    folder=h.VAULT/'monitor'
    tree=h.load(folder/'tree.json')
    if not (0<=node<len(tree) and 1<=first<=last<=h.load(h.VAULT/'uploaded.json')['end']):
        raise ValueError('select a published node and archived iterations')
    widths=[len(r[2])*169 for r in tree]
    job=dict(offset=sum(widths[:node]),width=widths[node],slots=sum(widths),first=first,last=last,blocks=[])
    s,bucket=storage.storage()
    for end in range(((first-1)//25+1)*25,((last-1)//25+1)*25+1,25):
        record=h.load(folder/f'trace-{end}.json')
        if record['key']!=storage.key(end) or record['slots']!=job['slots'] or record['tree']!=h.sha(folder/'tree.json'):
            raise ValueError('trace identity mismatch')
        record['url']=s.generate_presigned_url('get_object',Params=dict(Bucket=bucket,Key=record['key']),ExpiresIn=3600)
        job['blocks'].append(record)
    remote=Path(__file__).read_bytes()
    with tempfile.TemporaryFile() as f:
        f.write(remote);f.seek(0)
        h.remote(vm,'cat > trace_stats.py',stdin=f)
    out=sp.run(h.ssh(vm,'nice -n 15 python3 trace_stats.py --guest'),input=json.dumps(job).encode(),
               stdout=sp.PIPE,timeout=3600,check=True)
    result=dict(node=node,decision=tree[node],first=first,last=last,**json.loads(out.stdout))
    dest=h.VAULT/f'stats-{node}-{first}-{last}.json'
    h.save(dest,result)
    print(dest)


if __name__=='__main__':
    if sys.argv[1:]==['--guest']:
        print(json.dumps(aggregate(json.load(sys.stdin)),allow_nan=False))
    else:
        import argparse
        import host as h
        parser=argparse.ArgumentParser(description=__doc__)
        parser.add_argument('--plan',type=Path,default=h.PLAN,help='running Stockholm Spot plan; defaults to the training guest')
        parser.add_argument('--node',type=int,required=True)
        parser.add_argument('--first',type=int,required=True)
        parser.add_argument('--last',type=int,required=True)
        args=parser.parse_args()
        run(h.load(args.plan)['attempts'][-1],args.node,args.first,args.last)
