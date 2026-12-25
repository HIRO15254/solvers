"""Lossless codec study of real HU state. Never replace or import a checkpoint."""
from argparse import ArgumentParser
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import zstandard as zstd

from hu_precision import payload
from screen import checksum


MODES = ('direct', 'bitmap', 'planes', 'pairs')


def pack(data, mode):
    if mode == 'direct':
        return data
    words = np.frombuffer(data, '<u8')
    if mode == 'pairs':
        words = words.copy()
        words[1::2] ^= words[::2]
    mask = words != 0
    live = words[mask]
    values = live if mode == 'bitmap' else live.view('u1').reshape(-1, 8).T
    return np.packbits(mask).tobytes() + values.tobytes()


def unpack(data, mode, n):
    if mode == 'direct':
        return data
    size = n // 64
    present = np.unpackbits(np.frombuffer(data, 'u1', size)).view('?')
    words = np.zeros(n // 8, '<u8')
    if mode == 'bitmap':
        words[present] = np.frombuffer(data, '<u8', offset=size)
    else:
        words.view('u1').reshape(-1, 8)[present] = np.frombuffer(data, 'u1', offset=size).reshape(8, -1).T
    if mode == 'pairs':
        words[1::2] ^= words[::2]
    return words.tobytes()


def trial(raw, mode, encoder, decoder):
    if len(raw) % 64:
        raise ValueError('need whole groups of eight doubles')
    start = time.perf_counter_ns()
    encoded = encoder.compress(pack(raw, mode))
    split = time.perf_counter_ns()
    recovered = unpack(decoder.decompress(encoded), mode, len(raw))
    end = time.perf_counter_ns()
    if recovered != raw:
        raise ValueError(f'{mode} changed a bit')
    return dict(size=len(encoded), encode_ns=split-start, decode_ns=end-split)


def run(file, shape, encoder, decoder):
    count = 16
    with file.open('rb') as f:
        first, last, t = payload(f, **shape)
        size = min(2**20, (last-first)//(64*count)*64)
        if size == 0:
            raise ValueError('state too short')
        parts = []
        for j in range(count):
            start = first + 16 * ((2*j+1)*(last-first)//(32*count) - size//32)
            f.seek(start)
            raw = f.read(size)
            if len(raw) != size or start < first or start + size > last:
                raise ValueError('outside HU state')
            order = MODES[j%4:] + MODES[:j%4]
            measurements = {mode:trial(raw, mode, encoder, decoder) for mode in order}
            parts.append(dict(offset=start-first, digest=hashlib.sha256(raw).hexdigest(), results=measurements))
    return dict(checkpoint=checksum(file), t=t, bytes_per_part=size, parts=parts)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('files', type=Path, nargs='+')
    for key in ('nodes', 'slots', 'seats', 'hu', 'three'):
        parser.add_argument('--'+key, type=int, required=True)
    parser.add_argument('--out', type=Path, required=True)
    shape = vars(parser.parse_args())
    paths = shape.pop('files')
    out = shape.pop('out')
    encoder = zstd.ZstdCompressor(level=3, write_checksum=True)
    decoder = zstd.ZstdDecompressor()
    # Every presence mask, including all zeros; repeated pairs, sign bits,
    # smallest subnormals and the largest finite exponent are ordinary words.
    sample = np.array([1, 1, 2**63, 2**63, 0x7fefffffffffffff, 3, 4, 5], '<u8')
    bits = 1 << np.arange(8)
    for mask in range(256):
        raw = np.where(bits & mask, sample, 0).tobytes()
        for mode in MODES:
            trial(raw, mode, encoder, decoder)
    cases = [run(p, shape, encoder, decoder) for p in paths]
    if len({c['checkpoint'] for c in cases}) != len(cases):
        raise ValueError('duplicate source')
    for case in cases:
        total = len(case['parts']) * case['bytes_per_part']
        for mode in MODES:
            rows = [part['results'][mode] for part in case['parts']]
            print(case['t'], mode, 'fraction', round(sum(r['size'] for r in rows)/total, 5), 'MiB/s',
                  *[round(total/2**20 * 1e9 / sum(r[k] for r in rows)) for k in ('encode_ns', 'decode_ns')])
    with out.open('x', encoding='utf8') as f:
        json.dump(dict(version=zstd.ZSTD_VERSION, shape=shape, level=3, cases=cases), f, indent=2, allow_nan=False)
        f.write('\n')


if __name__ == '__main__':
    main()
