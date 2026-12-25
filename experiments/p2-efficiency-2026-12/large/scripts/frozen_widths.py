"""Measure lossless action probabilities using verified variable-width HU spans."""
import argparse
import json
from pathlib import Path

import blake3
import numpy as np
import zstandard as zstd

from frozen_bank import average
from frozen_pairs import BLOCK, decode, encode, take
from screen import checksum


def add(x):
    # Same left-to-right order as the scalar sum in the solver.
    s = x[:, 0].copy()
    for v in x.T[1:]:
        s += v
    return s


def normalized(sums):
    total = add(sums)
    if not np.all(np.isfinite(total)) or np.signbit(sums).any():
        raise ValueError('invalid average accumulator')
    return np.divide(sums, total[:, None], out=np.full_like(sums, 1./sums.shape[1]),
                     where=total[:, None] > 0.)


def compress(sums, p):
    n, k = p.shape
    if k == 2:
        return encode(sums, p)
    # 0: uniform; 1: raw; 2..k+1: pure; others: pivot and delta in [-3,3].
    if not 3 <= k <= 31:
        raise ValueError('unsupported action width')
    pivot = p.argmax(axis=1)
    high = p[np.arange(n), pivot]
    rest = p[np.arange(k) != pivot[:, None]].reshape(n, k-1)
    predicted = 1. - add(rest)
    delta = high.view('<i8') - predicted.view('<i8')
    tag = np.full(n, 1, dtype=np.uint8)
    ok = (add(p) == 1.) & (abs(delta) <= 3)
    tag[ok] = 2 + k + 7*pivot[ok] + delta[ok] + 3
    pure = (high == 1.) & (np.count_nonzero(p, axis=1) == 1)
    tag[pure] = 2 + pivot[pure]
    tag[(p == 1./k).all(axis=1)] = 0
    return tag.tobytes() + rest[tag >= k+2].tobytes() + sums[tag == 1].tobytes()


def restore(payload, n, k):
    if k == 2:
        return decode(payload, n)
    code = np.frombuffer(payload, np.uint8, count=n)
    raw, mixed = code == 1, code >= 2+k
    pure = (code >= 2) & ~mixed
    count = int(mixed.sum())
    pos = n + count*(k-1)*8
    if (code >= 2+8*k).any() or len(payload) != pos + int(raw.sum())*k*8:
        raise ValueError('invalid multi-action block')
    result = np.zeros((n, k), dtype='<f8')
    result[pure, code[pure]-2] = 1.
    rest = np.frombuffer(payload, '<f8', offset=n, count=count*(k-1)).reshape(count, k-1)
    pivot, d = np.divmod(code[mixed].astype(np.int64) - (2+k), 7)
    high = ((1. - add(rest)).view('<i8') + d - 3).view('<f8')
    group = np.empty((count, k), dtype='<f8')
    group[np.arange(k) != pivot[:, None]] = rest.ravel()
    group[np.arange(count), pivot] = high
    result[mixed] = group
    result[raw] = np.frombuffer(payload, '<f8', offset=pos).reshape(-1, k)
    return result


def measure(source, rows):
    # A row never straddles a block. The baseline uses the same block edges.
    enc = zstd.ZstdCompressor(level=1, write_checksum=True)
    dec = zstd.ZstdDecompressor()
    stats = {}
    with zstd.open(source, 'rb') as f:
        original = average(f, rows)
        for row in rows:
            if sum(k*n for k,n in row['widths']) != row['slots']:
                raise ValueError('incomplete layout')
            digest = blake3.blake3()
            for k, count in row['widths']:
                if not 2 <= k <= 31 or count <= 0:
                    raise ValueError('invalid width or count')
                summary = stats.setdefault(k, dict(rows=0, raw=0, direct=0, packed=0, exceptions=0))
                for start in range(0, count, BLOCK):
                    n = min(BLOCK, count-start)
                    raw = take(f, 8*k*n)
                    original.update(raw)
                    sums = np.frombuffer(raw, '<f8').reshape(n, k)
                    p = normalized(sums)
                    payload = compress(sums, p)
                    packed = enc.compress(payload)
                    restored = normalized(restore(dec.decompress(packed), n, k))
                    if not np.array_equal(p.view('<u8'), restored.view('<u8')):
                        raise ValueError('probability mismatch')
                    digest.update(memoryview(restored).cast('B'))
                    summary['rows'] += n
                    summary['raw'] += len(raw)
                    summary['direct'] += len(enc.compress(raw))
                    summary['packed'] += len(packed)
                    summary['exceptions'] += payload.count(b'\x09' if k == 2 else b'\x01', 0, n)
            if digest.hexdigest() != row['digest']:
                raise ValueError('native probabilities differ')
        if take(f, 32) != original.digest() or f.read(1):
            raise ValueError('invalid average')
    return dict(source=checksum(source), rows=rows, by_width=stats)


if __name__ == '__main__':
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument('folder', type=Path)
    cmd.add_argument('source', type=Path)
    cmd.add_argument('out', type=Path)
    args = cmd.parse_args()
    native = json.loads((args.folder/'result.json').read_bytes())
    rows = [json.loads((args.folder/f'layout-{i}.json').read_bytes()) for i in native['keep']]
    data = measure(args.source, rows)
    with args.out.open('x', encoding='utf8') as out:
        json.dump(data, out, indent=2, allow_nan=False)
        out.write('\n')
    print('MIXED_WIDTHS', data['by_width'])
