"""Build a target-parameterized *experiment driver*, retaining the pinned stock solver."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path.cwd()
CAMPAIGN = ROOT / 'experiments/p1-improve-2026-11'
STOCK = CAMPAIGN / 'river-rake-certificate-20261122'

def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def build(out):
    source = json.loads((STOCK / 'results-windows.json').read_bytes())['source']
    log = ROOT / 'runs/p1-round2-orbits/cargo-stock.jsonl'
    assert sha(log) == source['cargo_log_sha256']
    libs = {}
    for row in map(json.loads, log.read_text().splitlines()):
        name = row.get('target', {}).get('name')
        if row['reason'] == 'compiler-artifact' and name in source['rlib_sha256']:
            for file in row['filenames']:
                if file.endswith('.rlib'):
                    assert name not in libs and sha(Path(file)) == source['rlib_sha256'][name]
                    libs[name] = Path(file)
    assert libs.keys() == source['rlib_sha256'].keys()
    rust = (STOCK / 'bridge.rs').read_text()
    old = 'const TARGETS: [f64; 2] = [0.1, 0.001]; // Percentage points of gross root pot.'
    start = '    let mut results = Vec::new();'
    assert rust.count(old) == rust.count(start) == 1
    rust = rust.replace(old, '').replace(start, '    let target = std::env::var("P1_DIRECT_PCT")?.parse::<f64>()?;\n    ensure!(target.is_finite() && target >= 0.0, "invalid target");\n    let targets = [target];\n'+start).replace('TARGETS.', 'targets.')
    driver, exe = out/'direct.rs',out/'direct.exe'
    driver.write_text(rust,encoding='utf8')
    cmd=['rustc','--edition=2024','-C','opt-level=3','-C','lto=thin','-C','codegen-units=1','--crate-name','p1_direct','-L',f'dependency={libs["hu_postflop"].parent}']
    for name, p in libs.items(): cmd.extend(['--extern',f'{name}={p}'])
    subprocess.run([*cmd,driver,'-o',exe],cwd=out,check=True)
    print(json.dumps({'exe_sha256':sha(exe),'driver_sha256':sha(driver),'stock_source':source['source_revision'],'rlib_sha256':source['rlib_sha256']}))

if __name__ == '__main__':
    if (ROOT/'runs/p1-continuation/stop').exists(): raise SystemExit('stopped')
    build(Path(sys.argv[1]).resolve())
