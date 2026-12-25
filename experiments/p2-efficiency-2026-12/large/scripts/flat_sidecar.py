"""Compare the two historical three-way table encodings on a validated cash fixture."""
from argparse import ArgumentParser
import json
import math
from pathlib import Path
from struct import pack

from table_slice import varint


def doubles(xs):
    if not all(math.isfinite(x) for x in xs):
        raise ValueError('nonfinite value')
    return varint(len(xs)) + pack(f'<{len(xs)}d', *xs)


def sidecar(doc, mode):
    out = bytearray(varint(len(doc)))
    for i, r in enumerate(doc):
        t = r['table']
        if not t or t['response'] is not None or t.get('excess') or len(t['active']) != 3:
            raise ValueError('need complete absolute tables without response diagnostics')
        # Odd rows must use the normal checkdown in both controls: no
        # table in one, plus an explicitly zero additive table in the other.
        if mode == 'absent' and i % 2:
            out.append(0)
            continue
        zero = mode == 'zero' and i % 2
        out.append(1)
        if mode != 'original':
            out.append(int(zero))
        out.extend(varint(3))
        for row in t['active']:
            if len(row) != 169:
                raise ValueError('bad class count')
            out.extend(varint(169))
            for x in row:
                if x is None and not zero:
                    out.append(0)
                else:
                    if not zero and not math.isfinite(x):
                        raise ValueError('nonfinite class')
                    out.extend(pack('<Bd', 1, 0. if zero else x))
        out.extend(varint(len(t['folded'])))
        for seat, x in t['folded']:
            out.extend(varint(seat))
            out.extend(pack('<d', x))
        out.extend(varint(t['infosets']))
        out.extend(doubles(t['range_means']))
        out.append(0)
    return out


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for key in ('jsonl','original','folder'):
        p.add_argument(key, type=Path)
    a = p.parse_args()
    with a.jsonl.open(encoding='utf8') as f:
        doc = list(map(json.loads, f))
    if len(doc)<2 or [r['node'] for r in doc] != sorted(set(r['node'] for r in doc)):
        raise ValueError('invalid node order')
    if sidecar(doc,'original') != a.original.read_bytes():
        raise ValueError('did not reproduce original table bytes')
    a.folder.mkdir()
    for mode in ('absolute','zero','absent'):
        (a.folder/(mode+'.bin')).write_bytes(sidecar(doc,mode))
    print('TABLE_ROUNDTRIP', len(doc))
