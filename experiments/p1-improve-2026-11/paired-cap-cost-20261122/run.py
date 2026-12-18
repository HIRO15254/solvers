"""Run the preregistered paired-board stock payout gate and paid cap batches."""
import argparse
from collections import defaultdict
import importlib.util
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
import tarfile
from time import perf_counter

HERE = Path(__file__).resolve().parent
CAMPAIGN = HERE.parent
ROOT = CAMPAIGN.parents[1]
SCRATCH = ROOT / 'runs/p1-wave5-paired'
PRIOR = CAMPAIGN / 'rake-domain-cost-20261122'
BRIDGE = CAMPAIGN / 'river-rake-certificate-20261122'
FIXTURE = CAMPAIGN / 'river-sequence-lp-20261122/paired.toml'
PROTOCOL = CAMPAIGN / 'weighted-domains-20261122/protocol.md'
ORBIT = ROOT / 'runs/p1-round2-orbits'
PROBE = ROOT / 'runs/p1-wave4-domain-cost/verified/domain_cost.exe'
PRIOR_EXE_SHA = '4eb8a178ead5d10ea3064d8977184790cd7bed42d0fb923f3f42bee5b62ade62'
PRIOR_RECORD_SHA = '38f52bc4'
PROTOCOL_SHA = 'b3b6ac3c2cca5032f0abc7623c9a242fdba11eabeff3514b6f9f08d4d00e28a2'
FIXTURE_SHA = '8c6bda4c1e9e7297afa7e3967eef4935a1e8567e1bbd8b2a7fe01a9fe61b4b86'
SCOPES = {'one': [750], 'stride10': list(range(700, 801, 10)), 'family': list(range(700, 801))}
RAKE = '\n[economics.rake]\nrate = 0.05\ncap = "{}c"\nwhen = "flop_dealt"\nrounding = "down"\nrounding_unit = "1c"\n'


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


old = module('paid_domain', PRIOR / 'run.py')
require, sha, source_sha, read, write = old.require, old.sha, old.source_sha, old.read, old.write
STOP, ENV, TARGET, LIMIT = old.STOP, old.ENV, old.TARGET, old.LIMIT
psutil = old.psutil


def limits():
    result = old.stock_limits()
    require(result['bytes'] == 1024**3 and psutil.Process().cpu_affinity() == [7], 'invalid Windows job or affinity')
    os.environ.update({k: ENV[k] for k in ('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS', 'RAYON_NUM_THREADS')})
    return result


def checked_run(args, *, cwd=ROOT, timeout=90, stdin=None):
    old.guard()
    args = [str(a) for a in args]
    start = perf_counter()
    with subprocess.Popen(args, cwd=cwd, env=ENV, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            while True:
                try:
                    out, err = proc.communicate(timeout=0.05)
                    break
                except subprocess.TimeoutExpired:
                    if STOP.exists() or perf_counter() - start > timeout:
                        raise RuntimeError(f'stop or deadline for {args[0]} pid {proc.pid}')
            require(not STOP.exists(), 'continuation stop marker appeared')
        except BaseException:
            children = psutil.Process(proc.pid).children(recursive=True) if proc.poll() is None else []
            for child in reversed(children):
                try:
                    child.kill()
                except psutil.NoSuchProcess:
                    pass
            if proc.poll() is None:
                proc.kill()
            proc.communicate()
            raise
        if proc.returncode != 0:
            raise RuntimeError(f'{args} exited {proc.returncode}: {err.decode(errors="replace")}')
    return out, err, start


def invoke(exe, *args):
    out, _, start = checked_run((exe, *args))
    value = json.loads(out)
    return value, perf_counter() - start


def provenance(path):
    return {str(path.relative_to(ROOT).as_posix()): source_sha(path)}


def load_numpy():
    import numpy as np
    from certificate import Original, digest
    return np, Original, digest


def stage(scratch):
    old.guard(no_build=True)
    resource = limits()
    require(source_sha(FIXTURE) == FIXTURE_SHA and source_sha(PROTOCOL) == PROTOCOL_SHA, 'unexpected preregistered fixture or protocol')
    require(sha(PROBE) == PRIOR_EXE_SHA, 'archived audited payout probe changed')
    cfg = scratch / 'configs'
    cfg.mkdir(parents=True, exist_ok=False)
    base = FIXTURE.read_text(encoding='utf-8')
    menu = 'replace bet [50%, 125%] replace raise [a]'
    require(base.count(menu) == base.count('kind = "cash"\n') == 1 and '[economics.rake]' not in base, 'unexpected paired input')
    template = base.replace(menu, 'replace bet [75%] replace raise [a]')
    configs = {}
    for c in SCOPES['family']:
        path = cfg / f'cap-{c}.toml'
        path.write_bytes(template.replace('kind = "cash"\n', 'kind = "cash"\n' + RAKE.format(c)).encode())
        configs[c] = sha(path)
    np, Original, digest = load_numpy()
    runs, terminals = {}, defaultdict(dict)
    for cap in (749, 750, 751):
        config = cfg / f'cap-{cap}.toml'
        export, wall = invoke(PROBE, 'export', config)
        g = export['game']
        model = Original(g, {'percent': 5, 'when': 'flop_dealt', 'cap_chips': cap}, np)
        pot = g['pot_chips']
        require(g['board'] == ['Qd', 'Qs', '9c', '9h', '4d'] and pot == 6 * g['chip_scale'], 'wrong weighted river')
        incoming = {child: (node['history'], a) for node in g['nodes'] if 'actor' in node
                    for child, a in zip(node['children'], node['actions'], strict=True)}
        for t, action, gross, _ in model.report['rake_oracle_terminals_node_action_matched_chips_rake_chips']:
            legal = model.raw[t][:, (model.raw[t] != 0).any(axis=0)]
            rakes = list(map(int, np.unique(-legal.sum(axis=0))))
            require(len(rakes) == 1, 'nonuniform stock withholding at a terminal')
            terminals[t][cap] = {'stock_withheld_chips': rakes[0], 'gross_chips': gross, 'action': action, 'parent_history': incoming[t][0]}
        runs[cap] = {'compatibility_hash': export['compatibility_hash'], 'export_content_sha256': digest(g),
                     'independent_settlement': model.report, 'export_wall_s': wall}
    clips = [t for t, probe in terminals.items()
             if [x['stock_withheld_chips'] for x in probe.values()] == [749, 750, 750]
             and probe[750]['gross_chips'] == 15000 and probe[750]['action'] == 'call']
    report = {'status': '750-chip stock breakpoint confirmed' if clips else 'stop: no 750-chip stock call breakpoint',
              'historical_stock_revision': '4d15a79a628056db579bec0f926b005070a9b4da', 'probe_exe_sha256': PRIOR_EXE_SHA,
              'input_lf_sha256': {**provenance(FIXTURE), **provenance(PROTOCOL)}, 'config_sha256_by_cap': configs,
              'resources': resource, 'probes': runs, 'stock_terminal_sums': terminals, 'clipping_call_terminal_nodes': clips}
    write(scratch / 'gate.json', report)
    require(bool(clips), report['status'])
    print(report['status'], clips, flush=True)


def splice(prior_native, bridge, extension):
    # Reuse the audited layout, exact evaluator, native DCFR, serialization and
    # affinity code. Replace only the prior fixed fixture/panel and entry point.
    def cut(s, a, b, replacement):
        require(s.count(a) == s.count(b) == 1, f'changed prior source boundary {a!r}')
        left, _, tail = s.partition(a)
        _, _, right = tail.partition(b)
        return left + replacement + b + right

    body, boundary, _ = bridge.partition('\nfn main() -> Result<()> {')
    require(bool(boundary), 'changed stock bridge entry point')
    native = prior_native.replace('const ENDS: [[u32; 2]; 2] = [[300, 400], [301, 399]];\n', '')
    native = native.replace('cap-299.toml', 'cap-750.toml').replace('299c', '750c').replace('299..=400', '700..=800')
    native = cut(native, 'struct Endpoint {', 'fn materialize(', '')
    native = cut(native, 'fn workload(', 'mod win {', '')
    native, boundary, _ = native.partition('\nfn main() -> Result<()> {')
    require(bool(boundary), 'changed prior native entry point')
    # Full bundle readback validates geometry and proof as well as policies and identities.
    native = native.replace("schema: &'a str,\n        policies:", "schema: &'a str,\n        geometry: Value,\n        proof: Value,\n        policies:")
    native = native.replace('for (id, p) in &decoded.policies', 'ensure!(same_value(&decoded.geometry, &bundle.geometry) && same_value(&decoded.proof, &bundle.proof), "geometry or proof changed on readback");\n    for (id, p) in &decoded.policies')
    native = native.replace('&& a.certificate["upper_half_nashconv_pct_pot"]', '&& same_value(&a.certificate, &expected.certificate)\n            && a.certificate["upper_half_nashconv_pct_pot"]')
    return body + '\n' + native + '\n' + extension


def build(scratch):
    old.guard(no_build=True)
    limits()
    gate = read(scratch / 'gate.json')
    require(bool(gate['clipping_call_terminal_nodes']), 'payout gate did not pass')
    frozen_file = PRIOR / 'results-windows.json'
    frozen = read(frozen_file)['timing']['build']
    stock = frozen['historical_stock']
    archived = ORBIT / 'source.tar'
    cargo_log = ORBIT / 'cargo-stock.jsonl'
    require(sha(cargo_log) == stock['cargo_log_sha256'] and sha(archived) == stock['archive_sha256'], 'archived link provenance mismatch')
    with archived.open('rb') as f:
        revision, _, _ = checked_run(('git', 'get-tar-commit-id'), stdin=f)
    require(revision.decode().strip() == gate['historical_stock_revision'] == stock['source_revision'], 'wrong archived stock revision')
    rustc, _, _ = checked_run(('rustc', '-Vv'))
    require(rustc.decode().strip() == stock['rustc'], 'historical toolchain mismatch')
    records = [json.loads(x) for x in cargo_log.read_text(encoding='utf-8').splitlines()]
    require(records[-1].get('reason') == 'build-finished' and records[-1]['success'], 'incomplete stock cargo log')
    expected = frozen['linked_rlib_sha256']
    libs = {}
    for row in records:
        if row.get('reason') == 'compiler-artifact' and (name := row['target']['name']) in expected:
            for filename in row['filenames']:
                if filename.endswith('.rlib'):
                    require(name not in libs, f'ambiguous library {name}')
                    libs[name] = Path(filename).resolve(strict=True)
    deps = libs['hu_postflop'].parent
    require(deps.parts[-3:] == ('target', 'release', 'deps') and all(p.parent == deps for p in libs.values()), 'wrong archived dependencies')
    require({k: sha(v) for k, v in libs.items()} == expected, 'archived library content changed')
    with tarfile.open(archived) as tar:
        for i, member in enumerate(tar):
            if i % 64 == 0:
                old.guard()
            if member.isfile() and (member.name in ('Cargo.toml', 'Cargo.lock') or member.name.startswith(('crates/', '.cargo/', 'third_party/'))):
                require((deps.parents[2] / member.name).read_bytes() == tar.extractfile(member).read(), f'changed archived source: {member.name}')
    native, bridge, extension = PRIOR / 'native.rs', BRIDGE / 'bridge.rs', HERE / 'native.rs'
    prior_bridge = read(BRIDGE / 'results-windows.json')
    require(frozen['exe_sha256'] == PRIOR_EXE_SHA and frozen['native_source_lf_sha256'] == source_sha(native)
            and prior_bridge['source'] == stock and prior_bridge['input_lf_sha256'][old.rel(bridge)] == source_sha(bridge), 'prior source authentication failed')
    linked = scratch / 'linked.rs'
    with linked.open('x', encoding='utf-8', newline='\n') as f:
        f.write(splice(*(p.read_text(encoding='utf-8') for p in (native, bridge, extension))))
    exe = scratch / 'paired_cap.exe'
    cmd = ['rustc', '--edition=2024', '-C', 'opt-level=3', '-C', 'lto=thin', '-C', 'codegen-units=1',
           '--crate-name', 'paired_cap', '-L', f'dependency={deps}']
    for k, v in sorted(libs.items()):
        cmd.extend(('--extern', f'{k}={v}'))
    cmd.extend((str(linked), '-o', str(exe)))
    old.guard(no_build=True)
    out, err, _ = checked_run(cmd, cwd=scratch, timeout=180)
    (scratch / 'rustc.log').write_bytes(out + err)
    write(scratch / 'build.json', {'historical_stock': stock, 'linked_rlib_sha256': expected, 'argv': cmd,
        'linked_source_sha256': sha(linked), 'exe_sha256': sha(exe), 'gate_sha256': sha(scratch / 'gate.json'),
        'campaign_preregistration_parent': '65e899d9290f896b05257b071b07d91dea447e47',
        'prior_audit_commit': PRIOR_RECORD_SHA, 'prior_audit_sha256': sha(frozen_file),
        'input_lf_sha256': {k: v for path in (FIXTURE, PROTOCOL, native, bridge, extension, HERE / 'run.py',
            BRIDGE / 'certificate.py', PRIOR / 'run.py') for k, v in provenance(path).items()}})
    print('authenticated native', sha(exe), flush=True)


def verified(scratch):
    gate = read(scratch / 'gate.json')
    build = read(scratch / 'build.json')
    exe = scratch / 'paired_cap.exe'
    require(sha(exe) == build['exe_sha256'] and sha(scratch / 'gate.json') == build['gate_sha256'], 'changed executable or gate')
    for rel, expected in build['input_lf_sha256'].items():
        require(source_sha(ROOT / rel) == expected, f'changed linked input {rel}')
    for cap, expected in gate['config_sha256_by_cap'].items():
        require(sha(scratch / 'configs' / f'cap-{cap}.toml') == expected, f'changed config for cap {cap}')
    return exe, gate, build


def measure(scratch):
    old.guard(no_build=True)
    resource = limits()
    exe, gate, build = verified(scratch)
    trial_root = scratch / 'timed'
    trial_root.mkdir()
    launcher = psutil.Process()
    trials = []
    for scope, caps in SCOPES.items():
        for pair in range(4):
            order = ('certificate', 'direct') if pair == 2 else ('direct', 'certificate')
            free = old.guard(no_build=True)
            startup, startup_wall = invoke(exe, 'startup')
            for arm in order:
                old.guard(no_build=True)
                folder = trial_root / f'{scope}-{pair}-{arm}'
                folder.mkdir()
                obj, wall = invoke(exe, arm, scope, scratch / 'configs', folder, STOP)
                require((obj['mode'], obj['scope']) == (arm, scope) and obj['process_peak_working_set_bytes'] <= LIMIT, 'resource/scope mismatch')
                decoded = old.validate_delivery(folder, obj['receipt'], caps, gate)
                rec = {**obj, 'wall_s': wall, 'pair': pair, 'warmup': pair == 0, 'startup_wall_s': startup_wall,
                       'startup_control': startup, 'process_and_receipt_gap_s': wall - obj['internal_s'],
                       'launcher_peak_working_set_bytes': launcher.memory_info().peak_wset,
                       'available_physical_before_pair_bytes': free, 'folder': old.rel(folder)}
                if decoded['proof'] is not None:
                    require(sum(decoded['proof']['counts'].values()) == len(caps), 'incomplete delivery')
                    rec['method_counts'] = decoded['proof']['counts']
                write(folder / 'receipt.json', rec)
                trials.append(rec)
                print(f'{scope} {pair} {arm}: {1000*wall:.2f} ms; {obj["receipt"]["answers"]} answers; '
                      f'{obj["receipt"]["policies"]} policies; peak {obj["process_peak_working_set_bytes"]}; {rec.get("method_counts", {})}', flush=True)
    summary = {}
    for scope in SCOPES:
        batch = [r for r in trials if r['scope'] == scope]
        arms = {a: [r for r in batch if r['mode'] == a and not r['warmup']] for a in ('direct', 'certificate')}
        pairs = [c['wall_s']/d['wall_s'] for c, d in zip(arms['certificate'], arms['direct'], strict=True)]
        peak = {a: max(r['process_peak_working_set_bytes'] for r in batch if r['mode'] == a) for a in arms}
        summary[scope] = {'measured_median_wall_s': {a: median(r['wall_s'] for r in v) for a, v in arms.items()},
                          'paired_certificate_over_direct_wall_ratios': pairs, 'paired_median_wall_ratio': median(pairs),
                          'peak_working_set_bytes_including_warmup': peak,
                          'certificate_over_direct_peak_ratio': peak['certificate']/peak['direct']}
    write(scratch / 'timings.json', {'host': {'platform': platform.platform(), 'processor': platform.processor(),
          'python': sys.version, 'physical_bytes': psutil.virtual_memory().total}, 'limits': resource,
          'clock': 'native process launch to complete bundle write and native full parse/identity/policy readback, exit and receipt decode; external audit excluded for both',
          'trials': trials, 'summary': summary, 'exe_sha256': build['exe_sha256']})


def scratch_arg(parser):
    parser.add_argument('--scratch', type=Path, default=SCRATCH / 'verified')


def owned(path):
    p = path.resolve()
    require(SCRATCH in p.parents, 'scratch must be a new child of this experiment scratch root')
    return p


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('phase', choices=('stage', 'build', 'measure'))
    scratch_arg(p)
    a = p.parse_args()
    require(os.name == 'nt', 'archived stock links require Windows')
    {'stage': stage, 'build': build, 'measure': measure}[a.phase](owned(a.scratch))


if __name__ == '__main__':
    main()
