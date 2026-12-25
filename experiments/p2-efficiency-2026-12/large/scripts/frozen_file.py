"""Pack a verified HU average for replay; unpack without the original or layout.

Reconstructed accumulators are not original training sums. The native action
probabilities must match exactly, including non-unit floating-point rows.
"""
import argparse
from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path
import struct
import tempfile
import time

import blake3
import numpy as np
import zstandard as zstd

from frozen_bank import average
from frozen_pairs import BLOCK, take
from frozen_widths import compress, normalized, restore
from screen import checksum


MAGIC = b'HUPROB01'


@contextmanager
def destination(path):
    if path.exists():
        raise FileExistsError(path)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with stream, zstd.ZstdCompressor(level=1, write_checksum=True).stream_writer(stream) as out:
            yield out
        os.link(stream.name, path)
    finally:
        Path(stream.name).unlink(missing_ok=True)


def chunks(spans, slots):
    if not spans or sum(k*n for k,n in spans) != slots:
        raise ValueError('wrong span coverage')
    for k, count in spans:
        if not 2 <= k <= 31 or count < 1:
            raise ValueError('bad width or count')
        for start in range(0, count, BLOCK):
            yield k, min(BLOCK, count-start)


def header(src):
    h = take(src, 56)
    n, = struct.unpack_from('<Q', h, 40)
    if h[:8] != b'P2L1AVG2' or not 0 < n <= 1_000_000:
        raise ValueError('bad HU average header')
    return h + take(src, 48*n), n


def pack(src, out, rows):
    h, n = header(src)
    if n != len(rows) or len(set(r['leaf'] for r in rows)) != n:
        raise ValueError('duplicate or missing layout')
    original = average(BytesIO(h), rows)
    packed = blake3.blake3()

    def emit(data):
        packed.update(data)
        out.write(data)

    emit(MAGIC + h)
    for row in rows:
        spans = row['widths']
        digest = blake3.blake3()
        emit(struct.pack('<Q', len(spans)))
        for k,count in spans:
            emit(struct.pack('<BQ', k, count))
        for k,count in chunks(spans, row['slots']):
            block = take(src, 8*k*count)
            original.update(block)
            sums = np.frombuffer(block, '<f8').reshape(count, k)
            policy = normalized(sums)
            digest.update(memoryview(policy).cast('B'))
            data = compress(sums, policy)
            emit(struct.pack('<I', len(data)))
            emit(data)
        if digest.hexdigest() != row['digest']:
            raise ValueError('source policy does not match native layout')
        emit(digest.digest())
    if take(src, 32) != original.digest() or src.read(1):
        raise ValueError('original average checksum or length mismatch')
    out.write(packed.digest())
    return packed.hexdigest()


def unpack(src, out):
    if take(src, 8) != MAGIC:
        raise ValueError('expected a packed HU policy')
    h, n = header(src)
    packed = blake3.blake3(MAGIC + h)
    restored = blake3.blake3(h)
    out.write(h)

    def read(size):
        b = take(src, size)
        packed.update(b)
        return b

    slots = 0
    for i in range(n):
        size, = struct.unpack_from('<Q', h, 64+48*i)
        slots += size
        span_count, = struct.unpack('<Q', read(8))
        if not 0 < span_count <= min(size//2, 1_000_000):
            raise ValueError('invalid number of spans')
        spans = list(struct.iter_unpack('<BQ', read(9*span_count)))
        digest = blake3.blake3()
        for k,count in chunks(spans, size):
            length, = struct.unpack('<I', read(4))
            if not count <= length <= count*(8*k+1):
                raise ValueError('invalid probability block size')
            sums = restore(read(length), count, k)
            digest.update(memoryview(normalized(sums)).cast('B'))
            buf = memoryview(sums).cast('B')
            out.write(buf)
            restored.update(buf)
        if read(32) != digest.digest():
            raise ValueError('changed action probabilities')
    if (slots != struct.unpack_from('<Q', h, 48)[0] or
            take(src, 32) != packed.digest() or src.read(1)):
        raise ValueError('packed stream checksum or length mismatch')
    out.write(restored.digest())
    return packed.hexdigest()


def convert(source, dest, proof=None):
    start = time.perf_counter()
    with zstd.open(source, 'rb') as src, destination(dest) as out:
        if proof is None:
            digest = unpack(src, out)
        else:
            order = json.loads((proof/'result.json').read_bytes())['keep']
            layout = [json.loads((proof/f'layout-{i}.json').read_bytes()) for i in order]
            digest = pack(src, out, layout)
    seconds = time.perf_counter()-start
    return dict(payload=digest, source=checksum(source), output=checksum(dest),
                input_bytes=source.stat().st_size, output_bytes=dest.stat().st_size, seconds=seconds)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path)
    p.add_argument('dest', type=Path)
    p.add_argument('--pack', type=Path, metavar='LAYOUT', help='pack using native widths; omit to unpack')
    args = p.parse_args()
    print(json.dumps(convert(args.source, args.dest, args.pack), allow_nan=False))
