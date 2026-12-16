"""Link archived stock release libraries and time fresh native answer processes."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
from statistics import median
import struct
import subprocess
import sys
import tarfile
from time import perf_counter

import psutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
STOCK = HERE.with_name('river-rake-certificate-20261122')
ORBIT = ROOT / 'runs/p1-round2-orbits'
SCRATCH = ROOT / 'runs/p1-wave4-domain-cost'
STOP = ROOT / 'runs/p1-continuation/stop'
CPU = 7
LIMIT = 512 * 1024**2
FLOOR = 4 * 1024**3
TARGET = 0.1
ENV = {**os.environ, **dict.fromkeys(('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS', 'RAYON_NUM_THREADS'), '1')}
LIBS = {'anyhow', 'economics', 'hu_engine', 'hu_postflop', 'nlh', 'rayon', 'serde', 'serde_json', 'sha2'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def write(path, obj):
    with path.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(obj, f, separators=(',', ':'), allow_nan=False)
        f.write('\n')


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def source_sha(path):
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def rel(path):
    return str(path.relative_to(ROOT).as_posix())


def stock_limits():
    sys.path.insert(0, str(STOCK))
    spec = importlib.util.spec_from_file_location('archived_stock_runner', STOCK / 'run.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.set_limits(CPU)


def guard(*, no_build=False):
    require(not STOP.exists(), f'stop marker: {STOP}')
    available = psutil.virtual_memory().available
    require(available >= FLOOR, f'available physical memory below 4 GiB: {available}')
    if no_build:
        heavy = {'cargo.exe', 'rustc.exe', 'link.exe', 'cl.exe', 'lld-link.exe', 'cmake.exe', 'ninja.exe'}
        found = [(p.pid, p.info['name']) for p in psutil.process_iter(['name']) if (p.info['name'] or '').lower() in heavy]
        require(not found, f'heavy build active: {found}')
    return available


def build(scratch):
    guard(no_build=True)
    frozen = read(STOCK / 'results-windows.json')
    stock = frozen['source']
    cargo_log = ORBIT / 'cargo-stock.jsonl'
    archive = ORBIT / 'source.tar'
    require(sha(cargo_log) == stock['cargo_log_sha256'] and sha(archive) == stock['archive_sha256'], 'archive/log provenance mismatch')
    with archive.open('rb') as f:
        commit = subprocess.check_output(['git', 'get-tar-commit-id'], stdin=f, cwd=ROOT).decode().strip()
    require(commit == stock['source_revision'], 'wrong archived product revision')
    checkouts = [json.loads(line) for line in cargo_log.read_text(encoding='utf-8').splitlines()]
    require(checkouts[-1].get('reason') == 'build-finished' and checkouts[-1]['success'], 'incomplete release Cargo log')
    libs = {}
    for row in checkouts:
        if row.get('reason') == 'compiler-artifact' and row['target']['name'] in LIBS:
            for filename in row['filenames']:
                if filename.endswith('.rlib'):
                    name = row['target']['name']
                    require(name not in libs, f'ambiguous release library {name}')
                    libs[name] = Path(filename).resolve(strict=True)
    require(set(libs) == LIBS and len({p.parent for p in libs.values()}) == 1, 'missing linked release libraries')
    deps = libs['hu_postflop'].parent
    require(deps.parts[-3:] == ('target', 'release', 'deps'), 'not archived release deps')
    source = deps.parents[2]
    hashes = {name: sha(path) for name, path in libs.items()}
    require(all(hashes[k] == v for k, v in stock['rlib_sha256'].items()), 'changed stock release libraries')
    with tarfile.open(archive) as tar:
        for member in tar:
            if member.isfile() and (member.name in ('Cargo.toml', 'Cargo.lock') or member.name.startswith(('crates/', '.cargo/', 'third_party/'))):
                require((source / member.name).read_bytes() == tar.extractfile(member).read(), f'changed archived source: {member.name}')
    rustc = subprocess.check_output(['rustc', '-Vv'], cwd=ROOT).decode().strip()
    require(rustc == stock['rustc'], 'toolchain changed since archived build')
    donor = ROOT / 'runs/p1-river-rake-certificate-win/capped/stock.toml'
    require(sha(donor) == frozen['cases']['capped']['game']['config_sha256'], 'wrong stock cap-299 config')
    prior_source = STOCK / 'bridge.rs'
    require(source_sha(prior_source) == frozen['input_lf_sha256'][rel(prior_source)], 'stock exporter/bridge source changed')
    scratch.mkdir(parents=True, exist_ok=False)
    config_dir = scratch / 'configs'
    config_dir.mkdir()
    template = donor.read_bytes()
    require(template.count(b'cap = "299c"') == 1 and b'\r' not in template, 'expected LF cap template')
    configs = {}
    for c in range(299, 401):
        f = config_dir / f'cap-{c}.toml'
        f.write_bytes(template.replace(b'cap = "299c"', f'cap = "{c}c"'.encode()))
        configs[c] = sha(f)
    body, delim, _ = prior_source.read_text(encoding='utf-8').partition('\nfn main() -> Result<()> {')
    require(bool(delim), 'cannot splice stock helper boundary')
    native = scratch / 'linked.rs'
    native.write_text(body + '\n' + (HERE / 'native.rs').read_text(encoding='utf-8'), encoding='utf-8', newline='\n')
    out = scratch / 'domain_cost.exe'
    command = ['rustc', '--edition=2024', '-C', 'opt-level=3', '-C', 'lto=thin', '-C', 'codegen-units=1',
               '--crate-name', 'domain_cost', '-L', f'dependency={deps}']
    for name, path in sorted(libs.items()):
        command.extend(('--extern', f'{name}={path}'))
    command.extend((str(native), '-o', str(out)))
    guard(no_build=True)
    with (scratch / 'rustc.log').open('xb') as log:
        subprocess.run(command, cwd=source, env=ENV, stdout=log, stderr=subprocess.STDOUT, timeout=180, check=True)
    write(scratch / 'build.json', {'historical_stock': stock, 'linked_rlib_sha256': hashes, 'command': command,
        'exe_sha256': sha(out), 'linked_source_sha256': sha(native), 'native_source_lf_sha256': source_sha(HERE / 'native.rs'),
        'config_sha256_by_cap': configs, 'template_sha256': sha(donor), 'preregistration_lf_sha256': source_sha(HERE / 'protocol.md')})
    print(out, sha(out), flush=True)


def invoke(exe, *args):
    args = [str(a) for a in (exe, *args)]
    start = perf_counter()
    proc = subprocess.run(args, capture_output=True, cwd=ROOT, env=ENV, check=False, timeout=90)
    elapsed = perf_counter() - start
    if proc.returncode != 0:
        raise RuntimeError(f'{args} exited {proc.returncode}: {proc.stderr.decode(errors="replace")}')
    result = json.loads(proc.stdout)
    return result, elapsed


def strategy_id(rows):
    digest = hashlib.sha256()
    for row in rows:
        probs = row['probabilities']
        digest.update(struct.pack('<II', row['node'], len(probs)))
        digest.update(struct.pack(f'<{len(probs)}f', *probs))
    return digest.hexdigest()


def validate_delivery(folder, receipt, caps, build):
    f = folder / receipt['file']
    require(sha(f) == receipt['sha256'] and f.stat().st_size == receipt['bytes'], f'bad delivery receipt: {folder}')
    data = read(f)
    require(data['schema'] == 'river-cap-answers/v1' and len(data['policies']) == receipt['policies'] and len(data['answers']) == receipt['answers'], 'mismatched delivery format')
    require([a['input']['cap_chips'] for a in data['answers']] == list(caps), 'wrong ordered request set')
    require(len({a['input']['compatibility_hash'] for a in data['answers']}) == len(caps), 'compatibility identity not target-specific')
    for a in data['answers']:
        i = a['input']
        require(i['config_sha256'] == build['config_sha256_by_cap'][str(i['cap_chips'])] and a['policy_ref'] in data['policies']
            and a['certificate']['upper_half_nashconv_pct_pot'] <= TARGET, 'invalid target-identifiable answer')
    for ref, rows in data['policies'].items():
        require(strategy_id(rows) == ref, 'strategy/policy reference does not decode')
    return data


def measure(scratch):
    limits = stock_limits()
    launcher = psutil.Process()
    require(launcher.cpu_affinity() == [CPU], 'launcher not pinned')
    build = read(scratch / 'build.json')
    require(build['preregistration_lf_sha256'] == source_sha(HERE / 'protocol.md'), 'preregistration changed after build')
    require(build['native_source_lf_sha256'] == source_sha(HERE / 'native.rs'), 'source changed since build')
    exe = scratch / 'domain_cost.exe'
    require(sha(exe) == build['exe_sha256'], 'changed native executable')
    trial_root = scratch / 'timed'
    trial_root.mkdir()
    records = []
    for scope, caps in [('one', [330]), ('family', list(range(300, 401)))]:
        for pair in range(4):
            order = ('certificate', 'direct') if pair == 2 else ('direct', 'certificate')
            free = guard(no_build=True)
            startup, startup_wall = invoke(exe, 'startup')
            for mode in order:
                guard(no_build=True)
                folder = trial_root / f'{scope}-{pair}-{mode}'
                folder.mkdir()
                args = (mode, scope, scratch / 'configs', folder, STOP)
                obj, wall = invoke(exe, *args)
                require(obj['mode'] == mode and obj['scope'] == scope and obj['process_peak_working_set_bytes'] <= LIMIT, 'bad resource/scope receipt')
                val = validate_delivery(folder, obj['receipt'], caps, build)
                record = {**obj, 'wall_s': wall, 'pair': pair, 'warmup': pair == 0, 'startup_wall_s': startup_wall,
                    'startup_control': startup, 'process_and_receipt_gap_s': wall - obj['internal_s'],
                    'launcher_peak_working_set_bytes': launcher.memory_info().peak_wset, 'available_physical_before_pair_bytes': free,
                    'folder': rel(folder), 'argv': [rel(exe), *args[:2], *(rel(a) for a in args[2:])]}
                if mode == 'certificate':
                    record['proof'] = val['proof']
                    require(sum(val['proof']['counts'].values()) == len(caps), 'incomplete certificate coverage')
                write(folder / 'receipt.json', record)
                records.append(record)
                print(f'{scope} {pair} {mode}: {1000*wall:.2f} ms; {obj["receipt"]["answers"]} answers; '
                      f'{obj["receipt"]["policies"]} policies; peak {obj["process_peak_working_set_bytes"]}', flush=True)
    medians = {}
    for scope in ('one', 'family'):
        group = [r for r in records if r['scope'] == scope and not r['warmup']]
        fields = ('wall_s', 'internal_s', 'workload_s', 'process_and_receipt_gap_s', 'process_peak_working_set_bytes')
        medians[scope] = {arm: {k: median(r[k] for r in group if r['mode'] == arm) for k in fields}
                          for arm in ('direct', 'certificate')}
        medians[scope]['startup_control_wall_s'] = median({r['pair']: r['startup_wall_s'] for r in group}.values())
        medians[scope]['paired_direct_over_certificate_wall'] = [r['wall_s'] / next(s['wall_s'] for s in group if s['mode'] == 'certificate' and s['pair'] == r['pair'])
                                                                  for r in group if r['mode'] == 'direct']
    write(scratch / 'timings.json', {'platform': platform.platform(), 'processor': platform.processor(), 'python': sys.version,
        'host_total_physical_bytes': psutil.virtual_memory().total, 'limits': limits, 'scope': 'one native workload process, no descendants; launcher reported separately',
        'timings_through': 'native process exit after complete JSON bundle parse/reference readback + receipt capture; independent consumer validation outside clock',
        'runtime_command': sys.argv, 'timing_driver_lf_sha256': source_sha(HERE / 'run.py'), 'build': build, 'medians': medians, 'trials': records})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=('build', 'measure'))
    p.add_argument('--scratch', default=SCRATCH, type=Path)
    args = p.parse_args()
    require(os.name == 'nt', 'Windows only')
    scratch = args.scratch.resolve()
    require(scratch == SCRATCH or SCRATCH in scratch.parents, 'scratch must remain under owned directory')
    (build if args.command == 'build' else measure)(scratch)


if __name__ == '__main__':
    main()
