"""Keep one trusted segment restartable across Spot interruptions.

Pack on the Linux worker. Pull only a completed archive from a pinned SSH
connection. This helper never deletes a solver checkpoint or alters a run.
"""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


BLOCK = 4 * 1024**2


def sha(file):
    return hashlib.file_digest(file, 'sha256').hexdigest()


def pack(source, dest, limit):
    if source.is_symlink() or dest.exists() or dest.is_symlink():
        raise ValueError('require an ordinary source and a new destination')
    if shutil.disk_usage(dest.parent).free < limit + 2**30:
        raise ValueError('insufficient space for staging')
    # Hold the same file descriptor across subsequent unlink by the controller.
    with source.open('rb') as f, tempfile.TemporaryDirectory(dir=dest.parent) as d:
        raw = os.fstat(f.fileno()).st_size
        if f.read(8) != b'SLVRMWCP':
            raise ValueError('not a solver checkpoint')
        f.seek(0)
        original = sha(f)
        f.seek(0)
        tmp = Path(d)/'state.zst'
        with tmp.open('xb') as out, subprocess.Popen(
                ['zstd', '-q', '-3', '-T3', '-c', '--check'], stdin=f, stdout=subprocess.PIPE) as proc:
            for block in iter(lambda: proc.stdout.read(BLOCK), b''):
                if out.tell() + len(block) > limit:
                    proc.kill()
                    raise ValueError('compressed checkpoint exceeds staging or transfer budget')
                out.write(block)
            if proc.wait() or f.tell() != raw:
                raise ValueError('compression did not finish')
        with tmp.open('rb') as src:
            result = dict(file=dest.name, size=tmp.stat().st_size, sha256=sha(src), raw=raw, original=original)
        os.link(tmp, dest)
    return result


def verify(file, receipt, *, binding=None):
    import zstandard
    if binding is not None:
        import blake3
        # Authenticate the trial-mode sidecar during the existing raw hash
        # pass, rather than decompressing the complete HU tables twice.
        tail = b''
    if file.stat().st_size != receipt['size']:
        raise ValueError('wrong transfer size')
    with file.open('rb') as f:
        if sha(f) != receipt['sha256']:
            raise ValueError('archive digest mismatch')
        f.seek(0)
        digest = hashlib.sha256()
        with zstandard.ZstdDecompressor().stream_reader(f) as reader:
            for block in iter(lambda: reader.read(BLOCK), b''):
                digest.update(block)
                if binding is not None:
                    tail = (tail + block[-32:])[-32:]
            if reader.tell() != receipt['raw'] or digest.hexdigest() != receipt['original']:
                raise ValueError('raw checkpoint mismatch')
            if binding is not None:
                marker = blake3.blake3(tail, derive_key_context='large/prime-and-shallow/v1').digest()
                if len(tail) != 32 or marker != binding:
                    raise ValueError('checkpoint pairing mismatch')


def pull(ssh, remote, dest, receipt, limit, lanes=3, *, binding=None):
    # The caller controls the endpoint and fixed remote basename, not the receipt.
    if not re.fullmatch('[a-z0-9][a-z0-9_.-]*', remote) or receipt['file'] != remote:
        raise ValueError('unexpected checkpoint filename')
    size = receipt['size']
    if not (0 < size <= limit and 1 <= lanes <= 8) or dest.exists() or dest.is_symlink():
        raise ValueError('transfer outside budget or file already exists')
    if shutil.disk_usage(dest.parent).free < size + 6 * 2**30:
        raise ValueError('retain disk headroom')
    with tempfile.TemporaryDirectory(dir=dest.parent) as d:
        tmp = Path(d)/'state.zst'
        with tmp.open('xb') as f:
            f.truncate(size)

        # Redistribute work after each 256 MiB. A slow channel should not
        # determine the completion time of a multi-gigabyte transfer.
        parts = max(lanes, (size + 256 * 2**20 - 1) // (256 * 2**20))

        def fetch(part):
            lo = part * size // parts
            hi = (part + 1) * size // parts
            cmd = f'dd if={remote} iflag=skip_bytes,count_bytes skip={lo} count={hi-lo} bs=1M status=none'
            with tmp.open('r+b', buffering=0) as sink:
                sink.seek(lo)
                proc = subprocess.run([*ssh, cmd], stdout=sink, stderr=subprocess.PIPE, timeout=1800)
                if proc.returncode or sink.tell() != hi:
                    raise ValueError(f'incomplete checkpoint lane {part}')

        with ThreadPoolExecutor(lanes) as pool:
            for done, _ in enumerate(pool.map(fetch, range(parts)), 1):
                print('CHECKPOINT_BLOCKS', done, parts, flush=True)
        verify(tmp, receipt, binding=binding)
        os.link(tmp, dest)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path)
    p.add_argument('dest', type=Path)
    p.add_argument('--limit-gib', required=True, type=int)
    a = p.parse_args()
    print(json.dumps(pack(a.source, a.dest, a.limit_gib * 2**30)), flush=True)
