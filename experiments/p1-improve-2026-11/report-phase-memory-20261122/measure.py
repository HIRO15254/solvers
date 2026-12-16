"""Run the two Windows report workloads sequentially; compare all non-time CSV and stderr."""
import csv
import ctypes
from ctypes import wintypes
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
RUN = ROOT / 'runs/p1-wave4-memory'
STOP = ROOT / 'runs/p1-continuation/stop'
SOURCE = RUN / 'source'
K = ctypes.WinDLL('kernel32', use_last_error=True)
P = ctypes.WinDLL('psapi', use_last_error=True)
K.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
P.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
P.GetProcessMemoryInfo.restype = wintypes.BOOL
K.OpenProcess.restype = wintypes.HANDLE
K.CloseHandle.argtypes = [wintypes.HANDLE]
class Counters(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD), ('faults', wintypes.DWORD)] + [(x, ctypes.c_size_t) for x in ('peak_ws', 'ws', 'peak_paged', 'paged', 'peak_nonpaged', 'nonpaged', 'commit', 'peak_commit', 'private')]
class Memory(ctypes.Structure):
    _fields_ = [('length', wintypes.DWORD), ('load', wintypes.DWORD)] + [(x, ctypes.c_ulonglong) for x in ('total', 'available', 'total_page', 'available_page', 'total_virtual', 'available_virtual', 'available_extended')]
def available():
    m = Memory(); m.length = ctypes.sizeof(m)
    if not K.GlobalMemoryStatusEx(ctypes.byref(m)): raise ctypes.WinError(ctypes.get_last_error())
    return m.available

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def execute(exe, config, name):
    if STOP.exists(): raise RuntimeError('stop file exists')
    free = available()
    if free < 9 * 1024**3: raise RuntimeError(f'insufficient headroom: {free} bytes available')
    out = RUN / f'{name}.csv'; err = RUN / f'{name}.stderr'
    cmd = [str(exe), 'report', str(config), '--boards', 'Ks7h2d', '--output', str(out)]
    start = time.perf_counter()
    with err.open('wb') as e:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=e, env=dict(os.environ, RAYON_NUM_THREADS='32'))
        handle = K.OpenProcess(0x1000 | 0x10, False, proc.pid)
        if not handle: proc.kill(); raise ctypes.WinError(ctypes.get_last_error())
        samples = []; low = free
        try:
            while proc.poll() is None:
                if STOP.exists(): proc.kill(); proc.wait(); raise RuntimeError('stop file appeared; process killed')
                low = min(low, available())
                if low < 4 * 1024**3: proc.kill(); proc.wait(); raise RuntimeError('available RAM fell below 4 GiB; process killed')
                c = Counters(); c.cb = ctypes.sizeof(c)
                if P.GetProcessMemoryInfo(handle, ctypes.byref(c), c.cb): samples.append([time.perf_counter()-start, c.ws, c.peak_ws, c.private])
                time.sleep(.1)
        finally: K.CloseHandle(handle)
    elapsed = time.perf_counter() - start
    if proc.returncode: raise RuntimeError(f'{name} failed: {proc.returncode}; see {err}')
    text = err.read_text(encoding='utf8')
    lines = text.splitlines(keepends=True)
    markers = [line.rstrip('\r\n') for line in lines if line.startswith('PHASE_MEMORY ')]
    errors = ''.join(line for line in lines if not line.startswith('PHASE_MEMORY '))
    reader = csv.DictReader(io.StringIO(out.read_text(encoding='utf8')))
    rows = list(reader)
    columns = [column for column in reader.fieldnames if column != 'wall_s']
    for row in rows: row.pop('wall_s')
    return {'command': cmd, 'binary_sha256': sha(exe), 'config_sha256': sha(config), 'elapsed_seconds_through_exit': elapsed, 'available_before': free, 'minimum_sampled_available': low, 'sample_interval_seconds': .1, 'samples': samples, 'markers': markers, 'stderr_without_markers': errors, 'non_time_columns': columns, 'non_time_rows': rows}

def main():
    baseline, instrumented = map(lambda x: Path(x).resolve(strict=True), sys.argv[1:3])
    results = {'source_revision': 'bd974be6104b3ff5a88115601c16aae71e751663', 'board': 'Ks7h2d', 'threads': 32, 'cases': {}}
    for case, file in [('wide-srp', 'flop_srp.toml'), ('independent-3bet', 'flop_3bp.toml')]:
        text = (SOURCE / 'examples/hu-postflop' / file).read_text(encoding='utf8')
        assert text.count('target = "0.1%pot"') == 1
        text = text.replace('target = "0.1%pot"', 'max_iterations = 3\ncheck_every = 3')
        text = text.replace('[run]', '[run]\nthreads = 32') if '[run]' in text else text + '\n[run]\nthreads = 32\n'
        config = RUN / f'{case}.toml'; config.write_text(text, encoding='utf8', newline='\n')
        base = execute(baseline, config, case+'-baseline')
        probe = execute(instrumented, config, case+'-instrumented')
        assert base['non_time_columns'] == probe['non_time_columns'], case+' CSV columns differ'
        assert base['non_time_rows'] == probe['non_time_rows'], case+' CSV differs'
        assert base['stderr_without_markers'] == probe['stderr_without_markers'], case+' stderr differs'
        assert len(probe['markers']) >= 6, case+' missing markers'
        results['cases'][case] = {'baseline': base, 'instrumented': probe, 'equal_non_time_csv_and_stderr': True}
        (RUN / 'results.json').write_text(json.dumps(results, indent=2)+'\n', encoding='utf8')
        print(case, 'matched', flush=True)
if __name__ == '__main__': main()
