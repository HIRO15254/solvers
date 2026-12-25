"""Compare a paged evaluation to the ordinary residual-aware PF panel."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import psutil
import zstandard

from extend_pair import WARM
from panel import gap
from screen import checksum


def compress(source, target, corrupt=False):
    with source.open('rb') as src, target.open('xb') as dest:
        with zstandard.ZstdCompressor(level=1).stream_writer(dest) as writer:
            end = source.stat().st_size
            while block := src.read(1 << 20):
                if corrupt and src.tell() == end:
                    block = block[:-1] + bytes([block[-1] ^ 1])
                writer.write(block)


def run(binary, source, profiles, seed, boards, folder=None, reject=None):
    env = dict(os.environ, PANEL_PF=os.pathsep.join(str(p.resolve()) for p in profiles))
    if folder is not None:
        env['PAGED_STORE'] = str(folder)
    cmd = [binary, 'evaluate', source, '--eval-boards', str(boards), '--seed', str(seed)]
    start = time.perf_counter()
    peak = 0
    cache = None
    rows = []
    with tempfile.TemporaryFile() as log:
        with subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=log) as proc:
            handle = psutil.Process(proc.pid)
            while True:
                try:
                    memory = handle.memory_info()
                    peak = max(peak, getattr(memory, 'peak_wset', memory.rss))
                    if folder is not None and psutil.virtual_memory().available < 3 * 2**30:
                        proc.kill()
                        raise MemoryError('available memory below 3 GiB')
                    proc.wait(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    continue
                except psutil.NoSuchProcess:
                    break
        seconds = time.perf_counter() - start
        log.seek(0)
        raw = log.read()
    for line in raw.splitlines():
        if line.startswith(b'PANEL '):
            rows.append(json.loads(line[6:]))
        if line.startswith(b'PAGED_CACHE '):
            cache = list(map(int, line.split()[1:]))
    if folder is not None and any(folder.iterdir()):
        raise ValueError('temporary pages were not released')
    if reject:
        if not proc.returncode or rows or reject not in raw.lower():
            raise ValueError(('expected rejection', reject, raw[-700:]))
        return
    if proc.returncode or (folder is None) != (cache is None):
        raise ValueError(raw[-1200:])
    if [r['id'] for r in rows] != list(range(1+len(profiles))):
        raise ValueError('incomplete panel')
    values = [r['evaluation'] for r in rows]
    return dict(seconds=seconds, peak_bytes=peak, cache=cache), values


def main(a):
    if 'PAGED_STORE' in os.environ or 'PANEL_TRAINING_SEEDS' in os.environ or a.out.exists():
        raise ValueError('unexpected override or existing output')
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    doc = dict(regular=checksum(a.regular), paged=checksum(a.paged), cases=[])
    with tempfile.TemporaryDirectory(dir=a.out.parent) as tmp:
        work = Path(tmp)
        store = work/'store'
        store.mkdir()
        for idx, arm in enumerate(('base', WARM)):
            folder = a.training/arm
            case, = [c for c in json.loads((a.training/'result.json').read_bytes())['cases'] if c['arm'] == arm]
            os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']}:{case['eval_seed']}"
            original = folder/'run/checkpoint.mwckpt'
            # The CLI dispatches by the final suffix; PAGED_STORE selects
            # the outer Zstandard stream only in this evaluation build.
            packed = work/f'{idx}.zst.mwckpt'
            compress(original, packed)
            profiles = [folder/'512.json', a.training/(WARM if idx == 0 else 'base')/'512.json']
            seed = 12901 + idx
            expected, old = run(a.regular, original, profiles, seed, 8)
            actual, new = run(a.paged, packed, profiles, seed, 8, store)
            errors = [gap(x, y) for x, y in zip(old, new, strict=True)]
            if max(errors) != 0 or gap(new[0], new[1]) != 0 or gap(new[0], new[2]) == 0:
                raise ValueError(('different values or ineffective candidate', errors))
            if actual['cache'][0] <= 0 or actual['cache'][2] <= 0:
                raise ValueError('no HU pages')
            doc['cases'].append(dict(arm=arm, seed=seed, boards=8, checkpoint=checksum(original),
                                     profiles=list(map(checksum, profiles)), errors=errors, regular=expected,
                                     paged=actual, scores=[[v[k]/3 for k in ('nash_conv','held_nash_conv')] for v in new]))
            print('PAGED_CHECK', arm, expected, actual, errors, flush=True)
        broken = work/'broken.zst.mwckpt'
        compress(original, broken, corrupt=True)
        run(a.paged, broken, profiles, seed, 8, store, b'checksum mismatch')
        os.environ['PANEL_TRAINING_SEEDS'] = f"{case['seed']+1}:{case['eval_seed']}"
        run(a.paged, packed, profiles, seed, 8, store, b'identity mismatch')
        doc.update(corrupt_rejected=True, wrong_seed_rejected=True)
    with a.out.open('x', encoding='utf8') as dest:
        json.dump(doc, dest, indent=2, allow_nan=False)
        dest.write('\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('regular', 'paged', 'training', 'out'):
        parser.add_argument(key, type=Path)
    main(parser.parse_args())
