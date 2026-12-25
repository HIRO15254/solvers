"""Pull completed files, never an in-progress checkpoint. Publish the index last."""
from concurrent.futures import ThreadPoolExecutor
from itertools import batched
import json
from pathlib import Path
import shutil
import subprocess
import tarfile

import zstandard
import host as h

FILES=('run.toml','run.json','manifest.json','progress.jsonl','events.jsonl','solution.mwsol','pass1.profile.json')


STREAMS=5


def _receive(vm,path,command):
    # Preserve even a partial SSH transfer. Stop on a stalled connection so
    # the supervisor can check for Spot interruption or a replacement guest.
    while True:
        offset=path.stat().st_size if path.exists() else 0
        with path.open('ab') as out:
            try:
                subprocess.run(h.ssh(vm,command(offset)),stdout=out,check=True,timeout=300)
                return
            except subprocess.TimeoutExpired:
                if out.tell()<=offset:raise
                print('RESUMING',path.name,out.tell(),flush=True)


def fetch(vm,base,names,dest):
    dest.mkdir(parents=True,exist_ok=True)
    part=dest/(names[0]+'.part')
    args=' '.join(names)
    def command(offset):
        pack=f'sha256sum {args}; tar --mtime=@0 -cf - {args} | zstd -1qc'
        cmd=f'set -eo pipefail; cd /mnt/large/{base}; '
        if not offset:return cmd+pack
        # Verify the prefix before appending, even after a guest replacement.
        return cmd+f'''tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT
{{ {pack}; }} > "$tmp"
test "$(head -c {offset} "$tmp" | sha256sum | cut -d' ' -f1)" = {h.sha(part)} || exit 42
tail -c +{offset+1} "$tmp"'''
    try:
        _receive(vm,part,command)
    except subprocess.CalledProcessError as exc:
        if exc.returncode==42:part.unlink()
        raise
    with part.open('rb') as buf:
        hashes=_unpack(buf,names,dest)
    part.unlink()
    return hashes


def _unpack(buf,names,dest):
    hashes={}
    for name in names:
        digest,received=buf.readline(512).decode().strip().split()
        assert name==received
        hashes[name]=digest
    with zstandard.ZstdDecompressor().stream_reader(buf) as stream, tarfile.open(fileobj=stream,mode='r|') as tar:
        for name in names:
            member=tar.next()
            assert member.name==name and member.isfile() and 0<member.size<256*1024**2
            path=dest/name
            tmp=path.with_suffix('.download')
            with tar.extractfile(member) as src,tmp.open('wb') as out:
                shutil.copyfileobj(src,out,1024**2)
            if h.sha(tmp)!=hashes[name]:raise ValueError('transfer mismatch: '+name)
            tmp.replace(path)
    return hashes


def public_copy(src):
    dest=h.PUBLIC/src.name
    tmp=dest.with_suffix('.writing')
    shutil.copyfile(src,tmp)
    if h.sha(tmp)!=h.sha(src):raise ValueError('publication mismatch')
    tmp.replace(dest)


def publish_roots():
    # Only publish the six seat summaries, never the private run or its checkpoint.
    roots={}
    for n in range(500,7501,500):
        folder=h.VAULT/f'part{n}-run'
        if not (folder/'proof.json').is_file():break
        path=folder/'run.json'
        if h.sha(path)!=h.load(folder/'proof.json')['run.json']:
            raise ValueError('unverified seat evaluation')
        evaluation=h.load(path)['evaluation']
        if evaluation['nash_conv']!=h.load(h.PUBLIC/f'eval-{n}.json')['nash']:
            raise ValueError('evaluation snapshot mismatch')
        roots[n]=[dict(seat=s['position'],profile_ev=s['value'],gain=s['gain']) for s in evaluation['seats']]
    h.save(h.PUBLIC/'roots.json',roots)


def install():
    h.PUBLIC.mkdir(parents=True,exist_ok=True)
    page=h.VAULT/'index.html'
    # Reconnect to a running solve using its saved GUI, even without the build toolchain.
    sources=[h.HERE.parent/name for name in ('six_monitor.mjs','six_monitor.html','six_matrix.jsx')]
    if not page.exists() or any(src.stat().st_mtime>page.stat().st_mtime for src in sources):
        subprocess.run(['node',sources[0],page],check=True)
    publish_roots()
    public_copy(page)
    if not (h.PUBLIC/'status.json').exists():
        h.save(h.PUBLIC/'status.json',dict(phase=1,t=0,target=500,saved=0,state='準備中',ranges=[],evals=[]))


def publish(s,upto):
    status=dict(phase=s['phase'],t=s['t'],target=500 if s['phase']==1 else 7500,saved=s.get('saved_t',0),
                saved_phase=s.get('saved_phase'),state=s['state'],ranges=list(range(25,upto+1,25)),evals=list(range(100,upto+1,100)))
    h.save(h.VAULT/'status.json',status)
    h.save(h.PUBLIC/'status.json',status)


def sync(vm,s):
    folder=h.VAULT/'monitor'
    marker=h.VAULT/'through.json'
    upto=h.load(marker)['iteration'] if marker.exists() else 0
    if s['phase']==2:
        def pull(end):
            names=[f'focus-{t}.bin' for t in range(end-24,end+1)]+[f'feedback-{end}.bin']
            public=[f'range-{end}.bin']
            if end==25:public.extend(['tree.json','focus.json'])
            if end%100==0:public.extend([f'eval-{end}.json',f'values-{end}.bin'])
            proof=folder/f'sha256-{end}.json'
            if proof.exists():
                inventory=h.load(proof)
                if list(inventory)==names+public and all(h.sha(folder/k)==v for k,v in inventory.items()):
                    return end,public
            h.save(proof,fetch(vm,'monitor',names+public,folder))
            return end,public
        # Downloads can finish out of order. Publish only a verified, gap-free prefix.
        with ThreadPoolExecutor(STREAMS) as pool:
            for group in batched(range(upto+25,s['t']+1,25),STREAMS):
                for end,public in pool.map(pull,group):
                    for name in public:public_copy(folder/name)
                    h.save(marker,dict(iteration=end))
                    upto=end
                    publish(s,end)
    marker=h.VAULT/'uploaded.json'
    verified=h.load(marker)['end'] if marker.exists() else 0
    for end in range(verified+25,min(upto,s.get('traced',0))+1,25):
        from storage import confirm
        fetch(vm,'monitor',[f'trace-{end}.json'],folder)
        expiry=confirm(folder,end)
        h.save(marker,dict(end=end,expiry=expiry))
        print('S3 VERIFIED',end,flush=True)
    for n in s['completed']:
        assert n in range(500,7501,500)
        name=f'part{n}-run'
        dest=h.VAULT/name
        if (dest/'proof.json').is_file():continue
        hashes=fetch(vm,name,[*FILES,'proof.json'],dest)
        hashes.pop('proof.json')
        if h.load(dest/'proof.json')!=hashes:raise ValueError('solution integrity mismatch')
        ev=h.load(dest/'run.json')['evaluation']
        reported=h.load(folder/f'eval-{n}.json')
        assert reported['formal'] and reported['nash']==ev['nash_conv'] and reported['held']==ev['held_nash_conv']
        publish_roots()
        print('ARCHIVED',n,ev['nash_conv']/6,flush=True)
    publish(s,upto)


def restore(proof,dest):
    packed=dest/'checkpoint.mwckpt.zst'
    if packed.stat().st_size!=proof['size'] or h.sha(packed)!=proof['compressed']:
        raise ValueError('compressed checkpoint mismatch')
    tmp=dest/'checkpoint.partial'
    with packed.open('rb') as src,tmp.open('wb') as out:
        zstandard.ZstdDecompressor().copy_stream(src,out)
        out.flush();h.os.fsync(out.fileno())
    if tmp.stat().st_size!=proof['bytes'] or h.sha(tmp)!=proof['sha256']:
        raise ValueError('uncompressed checkpoint mismatch')
    tmp.replace(dest/'checkpoint.mwckpt')


def _download_ranges(vm,source,tmp,offset,size,block=64*1024**2):
    # Absolute byte ranges survive a reconnect and the merge resumes from tmp.
    def pull(start):
        end=min(start+block,size)
        path=tmp.with_name(f'final-{start}.part')
        def command(n):
            assert 0<=n<=end-start
            return (f'dd if=/mnt/large/{source} bs=1M iflag=skip_bytes,count_bytes '
                    f'skip={start+n} count={end-start-n} status=none')
        _receive(vm,path,command)
        if path.stat().st_size!=end-start:raise RuntimeError('short checkpoint range')
        return start,path
    with ThreadPoolExecutor(STREAMS) as pool,tmp.open('ab') as out:
        for group in batched(range(offset,size,block),STREAMS):
            for start,path in pool.map(pull,group):
                assert out.tell()==start
                with path.open('rb') as src:shutil.copyfileobj(src,out,1024**2)
                out.flush();h.os.fsync(out.fileno())
                path.unlink()


def finish(vm,proof):
    assert (proof['phase'],proof['t'],proof['resume'])==(2,7500,8000)
    assert h.load(h.VAULT/'through.json')['iteration']==7500
    assert h.load(h.VAULT/'uploaded.json')['end']==7500
    dest=h.VAULT/'part7500-run'
    packed=dest/'checkpoint.mwckpt.zst'
    tmp=dest/'download.part'
    if not packed.exists():
        offset=tmp.stat().st_size if tmp.exists() else 0
        assert 0<=offset<=proof['size']
        _download_ranges(vm,'final.zst',tmp,offset,proof['size'])
        if h.sha(tmp)!=proof['compressed']:raise ValueError('incomplete transfer')
        tmp.replace(packed)
    restore(proof,dest)
    fetch(vm,'.',['verified.json','release.sha256','solvers','admission.json'],h.VAULT)
    assert h.load(h.VAULT/'verified.json')==proof
    for n in range(500,7501,500):
        folder=h.VAULT/f'part{n}-run'
        assert {name:h.sha(folder/name) for name in FILES}==h.load(folder/'proof.json')
    folder=h.VAULT/'monitor'
    for end in range(25,7501,25):
        for name,digest in h.load(folder/f'sha256-{end}.json').items():
            assert Path(name).name==name and h.sha(folder/name)==digest
    h.save(h.VAULT/'local-verified.json',proof)
    print('RESTORED verified raw and compressed checkpoint, solutions and traces',flush=True)
