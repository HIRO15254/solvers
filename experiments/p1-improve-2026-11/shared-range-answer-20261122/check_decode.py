"""Offline readback and corruption checks on already measured artifacts."""
import importlib.util
import json
from pathlib import Path
import tempfile

here = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('experiment', here / 'literal_range.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.guard()
root = m.SCRATCH / 'initial'
report = m.read(root / 'results-windows.json')
# Decoding is given only the bytes and receipt; deny access to both donor paths.
m.POLICY = Path('unavailable-policy.json')
m.FIXTURE = Path('unavailable-config.toml')
for scope in ('1', '32'):
    pair = report['scopes'][scope]['pairs'][0]['arms']
    flat = m.decode(root / f'{scope}-pair1-full.bin', pair['full'])
    compact_path = root / f'{scope}-pair1-compact.bin'
    compact = m.decode(compact_path, pair['compact'])
    m.require(flat == compact, 'standalone expansion differs')
    data = compact_path.read_bytes()
    # Recompute the digest so corrupt payloads reach the decoder, not just hash check.
    duplicate = bytearray(data)
    duplicate[-71:-69] = duplicate[-73:-71]
    invalid_flag = bytearray(data)
    invalid_flag[-1] = 2
    bad = [data[:-1], data + b'X', data[:104] + (33).to_bytes(4, 'little') + data[108:],
           duplicate, invalid_flag]
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        for i, payload in enumerate(bad):
            path = Path(tmp) / str(i)
            path.write_bytes(payload)
            receipt = dict(pair['compact'], output_bytes=len(payload), output_sha256=m.sha(payload))
            try:
                m.decode(path, receipt)
            except (ValueError, IndexError, UnicodeError, m.struct.error):
                pass
            else:
                raise ValueError(f'corruption {i} was accepted')
print(json.dumps({'standalone_equal_scopes': [1, 32], 'rejected_cases_per_scope': ['truncated', 'trailing', 'wrong_count', 'unchanged_substitution', 'invalid_flag']}))
