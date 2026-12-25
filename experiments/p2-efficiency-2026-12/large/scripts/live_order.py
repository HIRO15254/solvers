"""Rank reusable tables using just the current PF and earlier table availability."""
from argparse import ArgumentParser
import json
from pathlib import Path
import time

from live_guard import weights
from screen import checksum


def rank(profile, tables):
    wanted = {}
    seen = set()
    with tables.open('rb') as f:
        for r in map(json.loads, f):
            z, t = r['node'], r['table']
            if z in seen:
                raise ValueError('duplicate node')
            seen.add(z)
            if not t or t.get('excess') or len(t['active']) != 3 or any(None in seat for seat in t['active']):
                continue
            wanted[z] = tuple(r['path']), tuple(r['active'])
    if not wanted:
        raise ValueError('no reusable tables')
    masses, _ = weights(profile, wanted)
    return sorted(masses, key=lambda z:(masses[z],z))


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for field in ('profile','tables','out'):
        p.add_argument(field, type=Path)
    args = p.parse_args()
    start = time.perf_counter()
    ordered = rank(args.profile, args.tables)
    elapsed = time.perf_counter()-start
    with args.out.open('x', encoding='utf8') as f:
        json.dump(ordered, f)
    print(json.dumps(dict(profile=checksum(args.profile), tables=checksum(args.tables), order=checksum(args.out),
                          seconds=elapsed, count=len(ordered)), allow_nan=False))
