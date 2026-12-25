"""Check packed probabilities against every independently measured HU profile.

Read a verified whole checkpoint or a saved conditional average accompanied by
blind-prices' native layout. Reject partial coverage by two-action decisions.
"""
import argparse
import json
import struct
from pathlib import Path

import blake3
import numpy as np
import zstandard as zstd

from frozen_pairs import BLOCK, decode, encode, profile, take
from hu_precision import payload
from screen import checksum


def average(stream, rows):
    header = take(stream, 56)
    count, slots = struct.unpack_from('<QQ', header, 40)
    if header[:8] != b'P2L1AVG2' or count != len(rows) or slots != sum(r['slots'] for r in rows):
        raise ValueError('unmatched average header')
    table = take(stream, 48*count)
    if [struct.unpack_from('<QQ', table, 48*i) for i in range(count)] != [(r['leaf'], r['slots']) for r in rows]:
        raise ValueError('wrong leaf order')
    return blake3.blake3(header + table)


def verify(stream, rows, *, shape=None):
    if (not rows or len({r['leaf'] for r in rows}) != len(rows) or
            any(r['pairs'] < 1 or 2*r['pairs'] != r['slots'] for r in rows)):
        raise ValueError('need complete binary coverage')
    if shape is not None:
        start, end, iteration = payload(stream, **shape)
        if shape['slots'] != sum(r['slots'] for r in rows) or shape['hu'] != len(rows):
            raise ValueError('wrong checkpoint shape')
        stream.seek(start)
        archive = None
    else:
        archive = average(stream, rows)
        iteration = None
    enc = zstd.ZstdCompressor(level=1, write_checksum=True)
    dec = zstd.ZstdDecompressor()
    output = []
    for row in rows:
        if archive is None:
            stream.seek(8*row['slots'], 1)  # Skip this leaf's regrets, not its average.
        checks = blake3.blake3()
        direct = packed = exceptions = 0
        for k in range(0, row['pairs'], BLOCK):
            n = min(BLOCK, row['pairs']-k)
            buf = take(stream, 16*n)
            if archive is not None:
                archive.update(buf)
            src = np.frombuffer(buf, dtype='<f8').reshape(-1, 2)
            direct += len(enc.compress(buf))
            data = encode(src, profile(src))
            exceptions += data.count(b'\x09', 0, n)
            block = enc.compress(data)
            packed += len(block)
            recovered = profile(decode(dec.decompress(block), n))
            checks.update(memoryview(recovered).cast('B'))
        if checks.hexdigest() != row['digest']:
            raise ValueError(f"does not reproduce native HU at {row['leaf']}")
        output.append(dict(row, direct=direct, packed=packed, exceptions=exceptions))
    if archive is not None:
        if take(stream, 32) != archive.digest() or stream.read(1):
            raise ValueError('damaged average stream')
    elif stream.tell() != end:
        raise ValueError('unread checkpoint data')
    totals = {k:sum(r[k] for r in output) for k in ('pairs', 'direct', 'packed', 'exceptions')}
    return dict(iteration=iteration, leaves=output, **totals)


def measure(source, proof, layout):
    digest = checksum(source)
    if layout:
        ref, = [item for item in json.loads(proof.read_bytes())['entries'] if item['checkpoint'] == digest]
        rows = [dict(leaf=r['leaf'], pairs=sum(r['counts']), slots=r['slots'], digest=r['digest'])
                for r in ref['rows'] if r['average']]
        shape = json.loads(layout.read_bytes())['shape']
        with source.open('rb') as f:
            result = verify(f, rows, shape=shape)
    else:
        native = json.loads((proof/'result.json').read_bytes())
        rows = [json.loads((proof/f'layout-{i}.json').read_bytes()) for i in native['keep']]
        with zstd.open(source, 'rb') as f:
            result = verify(f, rows)
    print('NATIVE_PROFILES', len(rows), result['pairs'], result['direct'], result['packed'])
    return dict(source=digest, **result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('proof', type=Path)
    parser.add_argument('sources', type=Path, nargs='+')
    parser.add_argument('--layout', type=Path, help='v11 checkpoint shape, absent for a conditional average')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    records = [measure(path, args.proof, args.layout) for path in args.sources]
    with args.out.open('x', encoding='utf8') as out:
        json.dump(records, out, indent=2, allow_nan=False)
        out.write('\n')
