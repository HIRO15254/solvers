"""Measure compact *read-only* two-action HU tables, not resumable sums.

Restricted to a measured all-pair game. Verify the complete checkpoint against
profile-rows.json and the average against the same game's leaf order and sizes.
The optional reconstructed P2L1AVG2 is for testing the normal evaluator only.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import time

import blake3
import numpy as np
import zstandard as zstd

from screen import checksum


BLOCK = 65536
RAW = 9


def profile(sums):
    if np.signbit(sums).any() or not np.isfinite(sums).all():
        raise ValueError('expected nonnegative, finite accumulators')
    total = sums[:, 0] + sums[:, 1]
    if not np.isfinite(total).all():
        raise ValueError('overflow in normalizer')
    return np.divide(sums, total[:, None], out=np.full_like(sums, .5), where=total[:, None] > 0)


def encode(sums, prob):
    # Keep the smaller probability exactly. At the larger value's magnitude,
    # store an ulp correction to 1-small, not the output of another division.
    x, y = prob.T
    small = np.minimum(x, y)
    residual = np.maximum(x, y).view('<i8') - (1. - small).view('<i8')
    unit = x + y == 1.
    typical = unit & (np.abs(residual) <= 1)
    code = np.full(len(x), RAW, dtype=np.uint8)
    code[typical] = 5 + 2 * residual[typical] + (x[typical] > y[typical])
    code[unit & (x == y)] = 0
    code[unit & (x == 0)] = 1
    code[unit & (y == 0)] = 2
    mid = (code >= 3) & (code < RAW)
    return code.tobytes() + small[mid].tobytes() + sums[code == RAW].tobytes()


def decode(block, n):
    code = np.frombuffer(block, dtype=np.uint8, count=n)
    if (code > RAW).any():
        raise ValueError('unknown pair encoding')
    mid = (code >= 3) & (code < RAW)
    raw = code == RAW
    k = int(mid.sum())
    if len(block) != n + 8 * k + 16 * int(raw.sum()):
        raise ValueError('bad block length')
    sums = np.zeros((n, 2), dtype='<f8')
    sums[code == 1, 1] = 1.
    sums[code == 2, 0] = 1.
    small = np.frombuffer(block, dtype='<f8', count=k, offset=n)
    symbol = code[mid].astype(np.int64) - 3
    big = ((1. - small).view('<i8') + symbol // 2 - 1).view('<f8')
    sums[mid, 0] = np.where(symbol % 2, big, small)
    sums[mid, 1] = np.where(symbol % 2, small, big)
    sums[raw] = np.frombuffer(block, dtype='<f8', offset=n+8*k).reshape(-1, 2)
    return sums


def checked_layout(proof, checkpoint):
    digest = checksum(checkpoint)
    entry, = [x for x in json.loads(proof.read_bytes())['entries'] if x['checkpoint'] == digest]
    leaves = [x for x in entry['rows'] if x['average']]
    if not leaves or any(sum(x['counts']) * 2 != x['slots'] for x in leaves):
        raise ValueError('game has nonbinary decisions')
    with checkpoint.open('rb') as f:
        tag, version, size = struct.unpack('<8sHQ', f.read(18))
        f.seek(50 + size)
        if tag != b'SLVRMWCP' or version != 11 or f.read(8) != b'P2L1STA1':
            raise ValueError('expected the measured v11 joint checkpoint')
        f.read(4)
        game = f.read(32)
    return digest, game, [(x['leaf'], x['slots']) for x in leaves]


def take(src, n):
    b = src.read(n)
    if len(b) != n:
        raise ValueError('short HU stream')
    return b


def experiment(source, layout, dest=None):
    bank, game, leaves = layout
    with zstd.open(source, 'rb') as f:
        header = take(f, 56)
        count, slots = struct.unpack_from('<QQ', header, 40)
        if header[:8] != b'P2L1AVG2' or header[8:40] != game or not 0 < count <= len(leaves):
            raise ValueError('unmeasured game or leaf count')
        header += take(f, 48 * count)
        rows = [struct.unpack_from('<QQ', header, 56 + 48*i) for i in range(count)]
        if rows != leaves[:count] or sum(x[1] for x in rows) != slots:
            raise ValueError('unmeasured leaf layout')
        original = blake3.blake3(header)
        restored = blake3.blake3(header)
        policies = hashlib.sha256()
        codec = zstd.ZstdCompressor(level=1, write_checksum=True)
        reader = zstd.ZstdDecompressor()
        sizes = [0, 0]
        codes = np.zeros(RAW+1, dtype=np.int64)
        timings = np.zeros(3)
        residual = 0
        if dest:
            dest.write(header)
        for start in range(0, slots//2, BLOCK):
            n = min(slots//2-start, BLOCK)
            block = take(f, 16*n)
            original.update(block)
            sums = np.frombuffer(block, dtype='<f8').reshape(-1, 2)
            a = time.perf_counter()
            plain = codec.compress(block)
            b = time.perf_counter()
            prob = profile(sums)
            data = encode(sums, prob)
            packed = codec.compress(data)
            c = time.perf_counter()
            table = decode(reader.decompress(packed), n)
            d = time.perf_counter()
            if not np.array_equal(prob.view('<u8'), profile(table).view('<u8')):
                raise ValueError('changed action probabilities')
            if reader.decompress(plain) != block:
                raise ValueError('plain round-trip failed')
            timings += (b-a, c-b, d-c)
            sizes[0] += len(plain)
            sizes[1] += len(packed)
            codes += np.bincount(np.frombuffer(data, dtype=np.uint8, count=n), minlength=RAW+1)
            residual += int(np.count_nonzero(prob[:, 0] + prob[:, 1] != 1.))
            policies.update(prob)
            payload = memoryview(table).cast('B')
            restored.update(payload)
            if dest:
                dest.write(payload)
        if take(f, 32) != original.digest() or f.read(1):
            raise ValueError('invalid average checksum or trailing bytes')
        if dest:
            dest.write(restored.digest())
    return dict(source=checksum(source), bank=bank, rows=slots//2, policies=policies.hexdigest(),
                codes=codes.tolist(), non_unit=residual, raw=slots*8, direct=sizes[0],
                packed=sizes[1], seconds=timings.tolist(), replay=restored.hexdigest())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('proof', type=Path)
    p.add_argument('checkpoint', type=Path)
    p.add_argument('source', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--replay', type=Path)
    args = p.parse_args()
    layout = checked_layout(args.proof, args.checkpoint)
    if args.replay:
        if args.replay.exists():
            raise FileExistsError(args.replay)
        temp = args.replay.with_suffix('.part')
        stream = temp.open('xb')
        try:
            with stream, zstd.ZstdCompressor(level=1).stream_writer(stream, closefd=False) as dest:
                result = experiment(args.source, layout, dest)
            temp.rename(args.replay)
        finally:
            temp.unlink(missing_ok=True)
    else:
        result = experiment(args.source, layout)
    with args.out.open('x', encoding='utf8') as out:
        json.dump(result, out, indent=2, allow_nan=False)
        out.write('\n')
    print('FROZEN_PAIRS', result['rows'], result['direct'], result['packed'], result['seconds'])


if __name__ == '__main__':
    main()
