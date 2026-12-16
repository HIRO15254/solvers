"""Size a bounded random-access correction block, not a mutable CFR arena."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
from time import perf_counter

import numpy as np

HERE = Path(__file__).resolve().parent
LEDGER = HERE.with_name('average-flow-residual-20261122') / 'results-windows.json'
BLOCK = 32


def encode_decode(actual, predictor):
    offsets = bytearray()
    codes = bytearray()
    escapes = bytearray()
    for i, (x, pred) in enumerate(zip(actual, predictor, strict=True)):
        if i % BLOCK == 0:
            offsets.extend(struct.pack('<I', len(escapes)))
        delta = int(x) - int(pred)
        if -127 <= delta <= 127:
            codes.append(delta & 255)
        else:
            codes.append(128)
            escapes.extend(struct.pack('<I', x))
    # Read blocks in reverse, proving the decoder can seek without scanning earlier blocks.
    for start in reversed(range(0, len(actual), BLOCK)):
        pos, = struct.unpack_from('<I', offsets, 4 * (start // BLOCK))
        for i in range(start, min(start + BLOCK, len(actual))):
            code = codes[i]
            if code == 128:
                value, = struct.unpack_from('<I', escapes, pos)
                pos += 4
            else:
                value = int(predictor[i]) + (code if code < 128 else code-256)
            if value != actual[i]:
                raise ValueError(f'bitwise mismatch at {i}')
    return {'codes_bytes': len(codes), 'offset_bytes': len(offsets), 'escapes': len(escapes)//4,
            'correction_bytes': len(offsets)+len(codes)+len(escapes),
            'stream_sha256': hashlib.sha256(offsets+codes+escapes).hexdigest()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('previous_scratch', type=Path)
    p.add_argument('result', type=Path)
    args = p.parse_args()
    ledger = json.loads(LEDGER.read_bytes())
    rows = []
    for fixture in ('flush-1', 'medium-1'):
        saved = ledger['fixtures'][fixture]['checkpoints']
        if [r['checkpoint'] for r in saved] != [50, 100, 150, 200, 300]:
            raise ValueError('wrong checkpoint panel')
        for r in saved:
            if (HERE.parents[2] / 'runs/p1-continuation/stop').exists():
                sys.exit('stop')
            start = perf_counter()
            path = args.previous_scratch / fixture / str(r['checkpoint']) / 'omitted-values.npz'
            if hashlib.sha256(path.read_bytes()).hexdigest() != r['omitted_values_npz_sha256']:
                raise ValueError(f'wrong original/predictor pairs: {path}')
            with np.load(path, allow_pickle=False) as z:
                if np.any(z['parent_was_omitted']):
                    raise ValueError('this fixture requires recursive parent decoding')
                actual = z['original'].view('<u4')
                pred = (z['original_parent'].astype(np.float64) - z['sibling_sum_f64']).astype('<f4').view('<u4')
                if not np.array_equal(pred, z['one_level'].view('<u4')) or len(actual) != r['omitted_values']:
                    raise ValueError('one-level predictor or cell count mismatch')
                arms = {name: encode_decode(actual, values) for name, values in [('flow', pred), ('zero', np.zeros_like(pred))]}
            for arm in arms.values():
                arm['sum_payload_bytes'] = r['packed_payload_bytes'] + arm['correction_bytes']
                arm['within_gate'] = 10*arm['sum_payload_bytes'] <= 9*r['full_payload_bytes']
            rows.append({'fixture': fixture, 'iteration': r['checkpoint'], 'original_bytes': r['full_payload_bytes'], 'omitted_values': len(actual), 'arms': arms, 'diagnostic_seconds': perf_counter()-start})
    with args.result.open('x', encoding='utf-8', newline='\n') as f:
        json.dump({'source_manifest_sha256': hashlib.sha256(LEDGER.read_bytes()).hexdigest(), 'block_size': BLOCK, 'rows': rows}, f, allow_nan=False, indent=2)
        f.write('\n')
    for r in rows:
        print(r['fixture'], r['iteration'], r['original_bytes'], r['arms']['flow']['sum_payload_bytes'], r['arms']['zero']['sum_payload_bytes'], r['arms']['flow']['within_gate'])


if __name__ == '__main__':
    main()
