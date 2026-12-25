"""Guest: concatenate 25 LE f64 (training EV, cumulative regret) arrays, then zstd."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def store(links, path, checksum):
    # Single-part SSE-S3: compare the independent HEAD ETag to our local MD5.
    # A lost PUT response or a replay after interruption is safe (HTTP 412).
    for attempt in range(4):
        try:
            with path.open('rb') as stream:
                req=Request(links['put'],method='PUT',data=stream,headers={
                    'Content-Length':str(path.stat().st_size),'If-None-Match':'*'})
                try:
                    with urlopen(req,timeout=90) as response:
                        if response.status!=200:raise ValueError('PUT failed')
                except HTTPError as exc:
                    if exc.code!=412:raise
            with urlopen(Request(links['head'],method='HEAD'),timeout=30) as response:
                if response.headers['ETag'].strip('"')!=checksum or int(response.headers['Content-Length'])!=path.stat().st_size:
                    raise ValueError('S3 object conflicts with replay; retained local data')
                return
        except (URLError,TimeoutError,ConnectionError) as exc:
            if attempt==3:raise RuntimeError(f'trace storage failed: {getattr(exc,"code",type(exc).__name__)}') from None
            time.sleep(2**attempt)


def batch(folder,end,links):
    if end<25 or end%25:raise ValueError('invalid boundary')
    folder=Path(folder)
    tree=(folder/'tree.json').read_bytes()
    slots=sum(len(row[2])*169 for row in json.loads(tree))
    paths=[folder/f'feedback-{t}.bin' for t in range(end-24,end+1)]
    receipt=folder/f'trace-{end}.json'
    if not receipt.exists():
        if any(p.stat().st_size!=16*slots for p in paths):raise ValueError('incomplete feedback record')
        packed=folder/'batch.zst'
        with packed.open('wb') as out:
            subprocess.run(['zstd','-q','-1','-T2','-c',*paths],stdout=out,check=True)
        with packed.open('rb') as src:md5=hashlib.file_digest(src,'md5').hexdigest()
        with packed.open('rb') as src:sha=hashlib.file_digest(src,'sha256').hexdigest()
        store(links,packed,md5)
        proof=dict(start=end-24,end=end,slots=slots,tree=hashlib.sha256(tree).hexdigest(),
                   size=packed.stat().st_size,md5=md5,sha256=sha,key=links['key'])
        tmp=receipt.with_suffix('.pending')
        with tmp.open('w') as out:
            json.dump(proof,out);out.flush();os.fsync(out.fileno())
        tmp.replace(receipt)
        fd=os.open(folder,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
        packed.unlink()
        print('TRACE VERIFIED',end,proof['size'],flush=True)
    # Retain the 25-step public/diagnostic samples and every focus trace.
    for p in paths[:-1]:
        p.unlink(missing_ok=True)
        p.with_name(p.name.replace('feedback-','range-')).unlink(missing_ok=True)


if __name__=='__main__':
    end=int(sys.argv[1])
    batch('monitor',end,json.loads(Path('upload.json').read_bytes())[str(end)])
