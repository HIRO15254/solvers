"""Check the paired-state (bool) reader separately from the f64 experiment."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import zstandard

from panel import gap, grade
from screen import checksum


def check(a):
    if a.out.exists() or any(key in os.environ for key in ('PANEL_VERIFY_FIRST', 'PANEL_TRAINING_SEEDS', 'PAGED_STORE')):
        raise ValueError('existing output or unwanted override')
    expected = json.loads(a.truth.read_bytes())['quality']['4']
    os.environ['RAYON_NUM_THREADS'] = '2'
    with TemporaryDirectory(dir=a.out.parent) as work:
        work = Path(work)
        full = work/'plain.mwckpt'
        packed = work/'compressed.zst.mwckpt'
        shutil.copyfile(a.compressed, packed)
        with packed.open('rb') as src, full.open('xb') as out:
            zstandard.ZstdDecompressor().copy_stream(src, out)
        options = ['--eval-boards', '64']
        before = grade(a.boolean, full, [a.other], options)
        store = work/'pages'
        store.mkdir()
        os.environ['PAGED_STORE'] = str(store)
        try:
            grade(a.floating, packed, [a.other], options)
        except ValueError as error:
            if 'invalid leaf3 state cache' not in str(error):
                raise
        else:
            raise ValueError('the coefficient reader accepted boolean flags')
        after = grade(a.boolean, packed, [a.other], options)
        diff = max(gap(x, y) for x, y in zip(before, after, strict=True))
        reference = gap(expected, after[0])
        if diff != 0 or gap(after[0], after[1]) == 0 or any(store.iterdir()):
            raise ValueError('incorrect replay or leaked pages')
        result = dict(binary=checksum(a.boolean), other_reader=checksum(a.floating), original=checksum(full),
                      packed=checksum(packed), alternative=checksum(a.other), max_error=diff,
                      paired_error=reference, wrong_format_rejected=True,
                      scores=[[s['nash_conv']/3, s['held_nash_conv']/3] for s in after])
        print('BOOLEAN_REPLAY', result, flush=True)
        with a.out.open('x', encoding='utf8') as out:
            json.dump(result, out, indent=2, allow_nan=False)
            out.write('\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('boolean', 'floating', 'compressed', 'other', 'truth', 'out'):
        parser.add_argument(key, type=Path)
    check(parser.parse_args())
