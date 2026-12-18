"""Standalone private reader for the wave-7 range bundles; no producer imports."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import struct
import sys

STOP = Path('runs/p1-continuation/stop')

def guard():
    if STOP.exists():
        raise SystemExit('stop sentinel')

def read_bundle(path, digest, scope):
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('SHA-256 mismatch')
    if data[:8] not in (b'RNGFIX01', b'RNGSHR01'):
        raise ValueError('bad header')
    pos = 104
    def take(fmt):
        nonlocal pos
        fmt = '<' + fmt
        result = struct.unpack_from(fmt, data, pos)
        pos += struct.calcsize(fmt)
        return result
    def answer():
        change, support = [], []
        for _ in range(2):
            old, new, dim = take('HHI')
            change.append([old, new])
            support.append([list(take('Hd')) for _ in range(dim)])
        rows, = take('I')
        policy = []
        for _ in range(rows):
            node, size = take('II')
            policy.append({'node': node, 'probabilities': list(take(f'{size}d'))})
        *metrics, passed = take('8dB')
        if passed not in (0, 1):
            raise ValueError('invalid flag')
        return {'change': change, 'support': support, 'policy': policy, 'metrics': metrics, 'passed': bool(passed)}
    count, = take('I')
    if count != 32:
        raise ValueError('unexpected count')
    if data[:8] == b'RNGFIX01':
        # Index variable-length answers without constructing unrequested answers.
        offsets = []
        for _ in range(count):
            offsets.append(pos)
            for _ in range(2):
                _, _, dim = take('HHI')
                pos += dim * 10
            rows, = take('I')
            for _ in range(rows):
                _, size = take('II')
                pos += size * 8
            pos += 65
        end = pos
        indices = [31] if scope == 'last' else list(range(31, -1, -1))
        answers = []
        for i in indices:
            pos = offsets[i]
            answers.append(answer())
        pos = end
    else:
        donor = answer()
        n, = take('I')
        actors = take(f'{n}B')
        if n != len(donor['policy']) or any(a not in (0, 1) for a in actors):
            raise ValueError('invalid actors')
        base = pos
        indices = [31] if scope == 'last' else list(range(31, -1, -1))
        answers = []
        for i in indices:
            pos = base + i * 73
            change = [list(take('HH')) for _ in range(2)]
            *metrics, passed = take('8dB')
            if passed not in (0, 1):
                raise ValueError('invalid flag')
            support, orders = [], []
            for seat in range(2):
                old, new = change[seat]
                source = [row[:] for row in donor['support'][seat]]
                slots = [j for j, row in enumerate(source) if row[0] == old]
                if len(slots) != 1 or old == new or any(row[0] == new for row in source):
                    raise ValueError('invalid substitution')
                source[slots[0]][0] = new
                order = sorted(range(len(source)), key=lambda j: source[j][0])
                orders.append(order)
                support.append([source[j] for j in order])
            policy = []
            for row, actor in zip(donor['policy'], actors, strict=True):
                order = orders[actor]
                values = row['probabilities']
                if not order or len(values) % len(order):
                    raise ValueError('invalid policy shape')
                policy.append({'node': row['node'], 'probabilities': [values[start+j] for start in range(0, len(values), len(order)) for j in order]})
            answers.append({'change': change, 'support': support, 'policy': policy, 'metrics': metrics, 'passed': bool(passed)})
        pos = base + count * 73
    if pos != len(data):
        raise ValueError('unexpected length')
    return answers

def peak():
    class Counters(ctypes.Structure):
        _fields_ = [('cb', ctypes.c_ulong), ('faults', ctypes.c_ulong), ('peak', ctypes.c_size_t), ('working', ctypes.c_size_t), ('paged_peak', ctypes.c_size_t), ('paged', ctypes.c_size_t), ('nonpaged_peak', ctypes.c_size_t), ('nonpaged', ctypes.c_size_t), ('pagefile', ctypes.c_size_t), ('pagefile_peak', ctypes.c_size_t)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
    info = Counters()
    info.cb = ctypes.sizeof(info)
    if not kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(info), info.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return info.peak

def main():
    guard()
    path, digest, scope, out = sys.argv[1:]
    if scope not in ('last', 'reverse'):
        raise ValueError('unknown scope')
    answers = read_bundle(path, digest, scope)
    guard()
    encoded = json.dumps(answers, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    Path(out).write_bytes(encoded)
    if Path(out).read_bytes() != encoded or json.loads(Path(out).read_bytes()) != answers:
        raise ValueError('readback differs')
    print(json.dumps({'peak_bytes': peak(), 'output_sha256': hashlib.sha256(encoded).hexdigest(), 'output_bytes': len(encoded)}))

if __name__ == '__main__':
    main()
