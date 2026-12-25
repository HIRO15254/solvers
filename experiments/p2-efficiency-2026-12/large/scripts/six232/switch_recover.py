"""Collect verified final checkpoints from S3. Bound all data-out, including early downloads."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import shutil
import threading
from itertools import batched
import archive_run as archive
import host as h
import storage
import switch_store as st


def recover(plan, arms='ABC'):
    import msvcrt
    with (st.OUT/'download.lock').open('a+b') as handle:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        _download(plan, arms)


def _download(plan, arms):
    c,bucket=storage.storage()
    marker=st.OUT/'egress.json';lock=threading.Lock()
    charged=h.load(marker) if marker.exists() else {'bytes':0}
    for a in arms:
        assert a in 'ABC' and (st.OUT/a/'verified.json').is_file()
        dest=st.OUT/a/'active';doc=h.load(st.OUT/a/'proof-8000.json')
        assert doc['arm']==a and doc['phase']==2 and doc['t']==8000
        if (dest/'verified.json').exists():
            assert h.sha(dest/'checkpoint.mwckpt')==doc['sha256'];continue
        assert shutil.disk_usage(dest).free>doc['size']+doc['bytes']+2*1024**3
        def fetch(item):
            i,p=item;assert p['key']==st.key(plan['name'],f'{a}/8000/{i}')
            path=dest/f'chunk-{i}'
            if path.is_file() and h.sha(path)==p['sha256']:return path
            offset=path.stat().st_size if path.is_file() else 0
            assert 0<=offset<p['size']<=st.CHUNK
            with lock:
                charged['bytes']+=p['size']-offset
                if charged['bytes']>23*10**9:raise RuntimeError('transfer envelope exhausted')
                h.save(marker,charged)
            data=c.get_object(Bucket=bucket,Key=p['key'],Range=f'bytes={offset}-')['Body']
            with path.open('ab') as f,data:shutil.copyfileobj(data,f,1024**2)
            assert h.sha(path)==p['sha256'];return path
        packed=dest/'checkpoint.mwckpt.zst';tmp=dest/'checkpoint.download'
        if not packed.exists():
            with ThreadPoolExecutor(max_workers=6) as pool:
                for group in batched(enumerate(doc['parts']),6):list(pool.map(fetch,group))
            with tmp.open('wb') as out:
                for i in range(len(doc['parts'])):
                    with (dest/f'chunk-{i}').open('rb') as f:shutil.copyfileobj(f,out,1024**2)
            assert h.sha(tmp)==doc['compressed'];tmp.replace(packed)
            for i in range(len(doc['parts'])):(dest/f'chunk-{i}').unlink()
        archive.restore(doc,dest);h.save(dest/'verified.json',doc)
        print('RESTORED',a,doc['t'],doc['sha256'],flush=True)
