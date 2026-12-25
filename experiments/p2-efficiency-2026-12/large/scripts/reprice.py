"""Time full and partial three-player refreshes on a fixed, reproducible sample."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile

from screen import checksum


def sample(path, manifest, order, limit, size, seed):
    plan = json.loads(manifest.read_bytes())
    if checksum(order) != plan['order'] or checksum(path) != plan['tables']:
        raise ValueError('mismatched plan or table list')
    prefix, = [r['prefix'] for r in plan['budgets'] if r['limit'] == limit]
    candidates = json.loads(order.read_bytes())
    keep = set(candidates[:prefix])
    with path.open('rb') as f:
        ids = [r['node'] for r in map(json.loads, f)]
    if (len(ids) != len(set(ids)) or len(candidates) != len(set(candidates))
            or not set(candidates).issubset(ids) or not 0 < size <= len(ids)):
        raise ValueError('invalid sample universe')
    # Draw without replacement, using only the node number and seed.
    ids.sort(key=lambda i: sha256(f'{seed}/{i}'.encode()).digest())
    selected = sorted(ids[:size])
    reuse = sorted(keep.intersection(selected))
    if not 0 < len(reuse) < len(selected):
        raise ValueError('need both reused and recomputed sites')
    return selected, reuse


def measure(a):
    nodes, kept = sample(a.tables, a.manifest, a.order, a.limit, a.size, a.seed)
    if a.guard:
        frozen = json.loads(a.guard.read_bytes())
        trace = json.loads(a.guard_manifest.read_bytes())
        if (trace['order'] != checksum(a.guard) or trace['manifest'] != checksum(a.manifest)
                or trace['before'] != checksum(a.prior) or trace['now'] != checksum(a.current)
                or trace['limit'] != a.limit or trace['remaining'] != len(frozen)):
            raise ValueError('wrong reach screen')
        eligible = set(frozen)
        prefix = next(b['prefix'] for b in json.loads(a.manifest.read_bytes())['budgets']
                      if b['limit'] == a.limit)
        if frozen != [z for z in json.loads(a.order.read_bytes())[:prefix] if z in eligible]:
            raise ValueError('screen is not a subset of the frozen plan')
        kept = [z for z in kept if z in eligible]
        if not kept:
            raise ValueError('nothing to reuse in this sample')
    with tempfile.TemporaryDirectory() as tmp:
        sites, mask = Path(tmp)/'sites.json', Path(tmp)/'mask.json'
        sites.write_text(json.dumps(nodes))
        mask.write_text(json.dumps(kept))
        env = dict(os.environ, SAMPLE_NODES=str(sites), SKIP_PLAN=str(mask), TRAIN=str(a.train),
                   SAMPLES=str(a.samples), PROBE_ARM=a.arm, RAYON_NUM_THREADS='1', RUST_TEST_THREADS='1',
                   PRIOR=str(a.prior), CURRENT=str(a.current), GAME_FILE=str(a.game.resolve(strict=True)))
        proc = subprocess.run([a.binary, 'reprice::prior_tables', '--ignored', '--nocapture'],
                              env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if proc.returncode or '1 passed' not in proc.stdout:
            raise RuntimeError(proc.stdout)
    return nodes, kept, stats(proc.stdout, len(nodes), len(kept))


def stats(log, n, count):
    pairs = [l.partition('PRICE_PAIR ')[2].split() for l in log.splitlines() if 'PRICE_PAIR ' in l]
    checked, = [l.partition('PRICE_VERIFIED ')[2].split() for l in log.splitlines() if 'PRICE_VERIFIED ' in l]
    size, mask, hits, missing, changed = map(int, checked)
    if (size != n or count != mask or not 0 < hits <= count or not 0 <= missing <= changed <= hits
            or [r[0] for r in pairs] != ['false','true','true','false']
            or pairs[0][2] != pairs[3][2] or pairs[1][2] != pairs[2][2]):
        raise ValueError('invalid paired measurements')
    full, cached, first, last = [float(r[1]) for r in pairs]
    return dict(requested=count, reused=hits, later_missing=missing, changed=changed,
                full=[full,last], cached=[cached,first], ratio=[cached/full,first/last],
                total_ratio=(cached+first)/(full+last))


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    for key in ['binary','game','prior','current','tables','order','manifest','out']:
        p.add_argument(key, type=Path)
    p.add_argument('--arm',choices=['base','shallow'],required=True)
    p.add_argument('--limit',type=float,default=0.0001)
    p.add_argument('--size',type=int,default=32)
    p.add_argument('--seed',type=int,required=True)
    p.add_argument('--guard',type=Path)
    p.add_argument('--guard-manifest',type=Path)
    p.add_argument('--train',type=int,default=20000)
    p.add_argument('--samples',type=int,default=100)
    a = p.parse_args()
    if bool(a.guard) != bool(a.guard_manifest):
        p.error('a reach screen requires its manifest')
    if min(a.train,a.samples) <= 0 or a.prior.samefile(a.current) or a.out.exists():
        p.error('expected distinct snapshots, a new output and positive work')
    nodes, kept, report = measure(a)
    report.update(nodes=nodes, kept=kept, inputs={k:checksum(getattr(a,k)) for k in
                  ('game','prior','current','binary','tables','order','manifest')}, arm=a.arm,
                  train=a.train, samples=a.samples, limit=a.limit, seed=a.seed)
    if a.guard:
        report['inputs']['guard'] = checksum(a.guard)
        report['inputs']['guard_manifest'] = checksum(a.guard_manifest)
    with a.out.open('x',encoding='utf8') as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write('\n')
    print('REPRICED',a.arm,a.seed,len(nodes),len(kept),report['reused'],report['total_ratio'])
