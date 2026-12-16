"""Preregistered comparison #1: fixed medium river, Windows, CPU 7."""
import argparse
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import importlib.util
from itertools import combinations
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
import winreg

import psutil

HERE = Path(__file__).resolve().parent
CAMPAIGN = HERE.parent
ROOT = CAMPAIGN.parents[1]
SCRATCH = ROOT / 'runs/p1-wave7-shared'
STOP = ROOT / 'runs/p1-continuation/stop'
DUAL = CAMPAIGN / 'river-lp-dual-20261122'
STOCK_BUILD = ROOT / 'runs/p1-round2-orbits'
STOCK_PROOF = CAMPAIGN / 'river-rake-certificate-20261122/results-windows.json'
RANK_ORACLE = STOCK_PROOF.with_name('certificate.py')
BRIDGE = CAMPAIGN / 'river-sequence-lp-20261122/river_lp_bridge.rs'
NATIVE = HERE / 'literal_range.rs'
FIXTURE = DUAL / 'medium.toml'
POLICY = CAMPAIGN / 'range-cache-20261122/medium-one-policy.json'
PROTOCOL = CAMPAIGN / 'range-cache-20261122/protocol.md'
PROTOCOL_REV = '2336d6f4d5e1aafdc02665dbb78af634cb1d6b24'
STOCK_REV = '4d15a79a628056db579bec0f926b005070a9b4da'
CONFIG_ID = '1d42a4873cbfd17008774c9ca33054386d46bc363aa6b2bf8cb2ede1ab5b8727'
POLICY_ID = 'c698c61e32388c5731ed8f8e69a4cfd30ea3839a8643c1c9cdca28904f94cb42'
FROZEN = {
    PROTOCOL: 'ca4eaf2da0ac114bc8db5521bdf61c8c44a899a57e38617dfab17eb10a748bff',
    FIXTURE: CONFIG_ID,
    POLICY: POLICY_ID,
    STOCK_PROOF: '0408e5460b340c10b0fae7ef3b030bfc504bdd9dee76fdd26af3b13938542fc2',
    RANK_ORACLE: 'ae900bd575ea027a44571b1daa61b3cac03db8091f4c50ab673e8f89ae8d81ca',
    BRIDGE: 'c8a1f04b018bf030bdb0db4797931e4f9a446c01133cdc680a7ce3f6dd46beaf',
    DUAL / 'evidence/manifest.json': 'a1dd35d213d333b6379747d2d8c2eee03342aa9b6386cbfb8a520f80d6c0241f',
    DUAL / 'evidence/replay-crlf.json': 'aa3e2596aecb3c3e226249d22e5abaa039a4124c3f782a3ab5da18d54522e158',
}
LIBS = {'anyhow', 'economics', 'hu_engine', 'hu_postflop', 'nlh', 'rayon', 'serde', 'serde_json', 'sha2'}
SHA2_ID = 'f2f95dcdc0f4856094414ea4b4b42a1b143d71266eb31b6833fbb9830907af00'
REPEATS = 3
TOL_BB = 5e-6
ENV = {**os.environ, **dict.fromkeys(('OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'OMP_NUM_THREADS', 'RAYON_NUM_THREADS'), '1')}
CARDS = [r + s for r in '23456789TJQKA' for s in 'cdhs']
PAIRS = [(a, b) for b in range(52) for a in range(b)]  # stock triangular compact id
PAIR_ID = {c: i for i, c in enumerate(PAIRS)}


def require(test, message):
    if not test:
        raise ValueError(message)


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def canonical(path):
    return path.read_bytes().replace(b'\r\n', b'\n')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as f:
        while chunk := f.read(1024 * 1024):
            guard()
            digest.update(chunk)
    return digest.hexdigest()


def guard():
    require(not STOP.exists(), f'continuation stop sentinel: {STOP}')
    available = psutil.virtual_memory().available
    require(available >= 4 * 1024**3, f'available physical memory below 4 GiB: {available}')
    return available


def path_key(p):
    return p.relative_to(ROOT).as_posix()


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    with path.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(value, f, separators=(',', ':'), allow_nan=False)
        f.write('\n')


def checked(args, *, cwd=ROOT, timeout=30, stdin=None):
    guard()
    args = [str(a) for a in args]
    began = perf_counter()
    with subprocess.Popen(args, cwd=cwd, env=ENV, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        try:
            while True:
                try:
                    stdout, stderr = p.communicate(timeout=0.05)
                    break
                except subprocess.TimeoutExpired:
                    guard()
                    require(perf_counter() - began < timeout, f'child deadline: {args[0]}, pid {p.pid}')
            guard()
        except BaseException:
            try:
                children = psutil.Process(p.pid).children(recursive=True) if p.poll() is None else []
                for child in reversed(children):
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
                if p.poll() is None:
                    p.kill()
                p.communicate()
                _, alive = psutil.wait_procs(children, timeout=5)
                require(not alive, f'children not reaped: {[c.pid for c in alive]}')
            except psutil.NoSuchProcess:
                p.communicate()
            raise
    require(p.returncode == 0, f'{args} exited {p.returncode}: {stderr.decode(errors="replace")}')
    return stdout, stderr, began


def build(scratch, archive, cargo_log):
    proof = read(STOCK_PROOF)['source']
    require(proof['source_revision'] == STOCK_REV, 'unrecognized archived stock revision')
    require((file_sha(archive), file_sha(cargo_log)) == (proof['archive_sha256'], proof['cargo_log_sha256']), 'archive or cargo log changed')
    with archive.open('rb') as f:
        rev = checked(('git', 'get-tar-commit-id'), stdin=f)[0].decode().strip()
    require(rev == STOCK_REV, 'wrong archive tree revision')
    toolchain = checked(('rustc', '-Vv'))[0].decode().strip()
    require(toolchain == proof['rustc'], 'changed Rust toolchain')
    log = [json.loads(row) for row in cargo_log.read_text(encoding='utf-8').splitlines()]
    require(log[-1].get('reason') == 'build-finished' and log[-1]['success'], 'archived cargo build incomplete')
    libs = {}
    for row in log:
        if row.get('reason') == 'compiler-artifact' and (name := row['target']['name']) in LIBS:
            for filename in row['filenames']:
                if filename.endswith('.rlib'):
                    require(name not in libs, f'ambiguous archived {name}')
                    libs[name] = Path(filename).resolve(strict=True)
    require(set(libs) == LIBS and len({p.parent for p in libs.values()}) == 1, 'missing common archive libs')
    hashes = {n: file_sha(p) for n, p in libs.items()}
    require(hashes == {**proof['rlib_sha256'], 'sha2': SHA2_ID}, 'archived libraries changed')
    deps = libs['hu_postflop'].parent
    require(deps.parts[-3:] == ('target', 'release', 'deps'), 'not archived release libraries')
    with tarfile.open(archive) as tar:
        for i, m in enumerate(tar):
            if i % 64 == 0:
                guard()
            if m.isfile() and (m.name in ('Cargo.toml', 'Cargo.lock') or m.name.startswith(('crates/', '.cargo/', 'third_party/'))):
                require((deps.parents[2] / m.name).read_bytes() == tar.extractfile(m).read(), f'archived build source changed: {m.name}')
    prelude, boundary, _ = canonical(BRIDGE).partition(b'\nfn export(')
    require(bool(boundary), 'missing archived bridge prelude')
    linked = scratch / 'linked.rs'
    linked.write_bytes(prelude + b'\n' + canonical(NATIVE))
    exe = scratch / 'literal_range.exe'
    cmd = ['rustc', '--edition=2024', '-C', 'opt-level=3', '-C', 'lto=thin', '-C', 'codegen-units=1',
           '-A', 'unused_imports', '-A', 'dead_code', '--crate-name', 'literal_range', '-L', f'dependency={deps}']
    for name, path in sorted(libs.items()):
        cmd.extend(('--extern', f'{name}={path}'))
    cmd += [str(linked), '-o', str(exe)]
    out, err, _ = checked(cmd, cwd=scratch, timeout=180)
    (scratch / 'rustc.log').write_bytes(out + err)
    build_info = {'source': proof, 'source_dirty': False, 'executable_sha256': file_sha(exe),
                  'linked_source_sha256': file_sha(linked), 'rlib_sha256': hashes, 'build_argv': cmd,
                  'archived_source_validation': 'cargo manifests, locks, crates, third-party and .cargo verified against tar'}
    write(scratch / 'build.json', build_info)
    return exe, build_info


def invoke(exe, *args):
    argv = [exe, STOP, *args]
    out, _, start = checked(argv)
    value = json.loads(out)
    value['process_wall_through_native_readback_s'] = perf_counter() - start
    value['argv'] = [str(a) for a in argv]
    return value


def decode(path, receipt):
    data = path.read_bytes()
    require(len(data) == receipt['output_bytes'] and sha(data) == receipt['output_sha256'], 'artifact did not survive readback')
    require(data[:8] in (b'RNGFIX01', b'RNGSHR01') and data[8:72].decode() == CONFIG_ID and data[72:104].hex() == POLICY_ID, 'answer provenance mismatch')
    at = 104

    def take(fmt):
        nonlocal at
        result = struct.unpack_from('<' + fmt, data, at)
        at += struct.calcsize('<' + fmt)
        return result

    n, = take('I')
    require(n == receipt['requests'], 'wrong serialized request count')
    def read_answer():
        change, support = [], []
        for _ in range(2):
            old, new, dim = take('HHI')
            change.append([old, new])
            support.append([list(take('Hd')) for _ in range(dim)])
        rows, = take('I')
        policies = []
        for _ in range(rows):
            node, size = take('II')
            policies.append({'node': node, 'probabilities': list(take(f'{size}d'))})
        *metrics, passed = take('8dB')
        require(passed in (0, 1), 'invalid flag in binary answer')
        return {'change': change, 'support': support, 'policy': policies, 'metrics': metrics, 'passed': bool(passed)}
    if data[:8] == b'RNGFIX01':
        answers = [read_answer() for _ in range(n)]
    else:
        donor = read_answer()
        count, = take('I')
        actors = take(f'{count}B')
        require(count == len(donor['policy']) and all(a in (0, 1) for a in actors), 'invalid actors')
        answers = []
        for _ in range(n):
            change = [list(take('HH')) for _ in range(2)]
            *metrics, passed = take('8dB')
            require(passed in (0, 1) and bool(passed) == (metrics[6] <= 0.1), 'invalid metrics')
            support, orders = [], []
            for s in range(2):
                old, new = change[s]
                source = [row[:] for row in donor['support'][s]]
                slots = [i for i, row in enumerate(source) if row[0] == old]
                require(len(slots) == 1 and old != new and all(row[0] != new for row in source), 'invalid substitution')
                source[slots[0]][0] = new
                order = sorted(range(len(source)), key=lambda i: source[i][0])
                orders.append(order)
                support.append([source[i] for i in order])
            policies = []
            for row, actor in zip(donor['policy'], actors, strict=True):
                order = orders[actor]
                values = row['probabilities']
                require(order and len(values) % len(order) == 0, 'invalid policy shape')
                reordered = [values[start+i] for start in range(0, len(values), len(order)) for i in order]
                policies.append({'node': row['node'], 'probabilities': reordered})
            answers.append({'change': change, 'support': support, 'policy': policies, 'metrics': metrics, 'passed': bool(passed)})
    require(at == len(data), 'unexpected trailing artifact bytes')
    return answers


def combo(i):
    return ''.join(CARDS[x] for x in PAIRS[i])


class Oracle:
    """Original-game ranks, deal grid, chip settlement and BR; not a native delta/sweep."""
    def __init__(self, source):
        self.source = source
        self.board = source['board']
        self.nodes = source['nodes']
        self.rank5 = module('five_card_oracle', RANK_ORACLE).rank5
        require(self.board == ['Ad', 'Tc', '7s', '7d', '4h'] and len(self.nodes) == 27 and source['pot_bb'] == 6.0,
                'unexpected source public state')
        self.incoming = {child: (node, action) for node in self.nodes if node for child, action in
                         zip(node['children'], node['actions'], strict=True)}
        require(len(self.incoming) == len(self.nodes)-1 and 0 not in self.incoming, 'unexpected public tree')
        self.profile = read(POLICY)
        self.source_class = self.classes(source['hands'])
        absent = [[PAIR_ID[c] for c in combinations(range(52), 2)
                   if PAIR_ID[c] not in {h for h, _ in hs}
                   and CARDS[c[0]] not in self.board and CARDS[c[1]] not in self.board][:32] for hs in source['hands']]
        self.requests = [[[hs[i][0], additions[i]] for hs, additions in zip(source['hands'], absent, strict=True)] for i in range(32)]

    @lru_cache(maxsize=400)
    def rank(self, i):
        return max(map(self.rank5, combinations(self.board + [CARDS[x] for x in PAIRS[i]], 5)))

    def classes(self, support):
        import numpy as np
        deck = [[sum(1 << c for c in PAIRS[h]) for h, _ in hs] for hs in support]
        legal = np.bitwise_and(np.asarray(deck[0], dtype=np.uint64)[:, None], np.asarray(deck[1], dtype=np.uint64)) == 0
        ranks = [[self.rank(h) for h, _ in hs] for hs in support]
        # 0 blocked, 1 OOP win, 2 tie, 3 IP win. Blocked and tie remain distinct.
        labels = np.asarray([[1 if a > b else 3 if a < b else 2 for b in ranks[1]] for a in ranks[0]])
        return labels * legal

    def score(self, game, rows):
        import numpy as np
        support = game['hands']
        dims = tuple(map(len, support))
        classes = self.classes(support)
        legal = classes > 0
        w = [np.asarray([w for _, w in hs]) for hs in support]
        mass = float(np.sum(w[0][:, None] * w[1][None, :] * legal))
        require(abs(mass - game['mass']) <= 1e-8, 'independent compatible mass disagrees with rebuilt stock')
        require([r['node'] for r in rows] == [i for i, n in enumerate(self.nodes) if n], 'missing complete policy')
        policy = {}
        for r in rows:
            n = self.nodes[r['node']]
            col = np.asarray(r['probabilities']).reshape(len(n['actions']), dims[n['actor']])
            require(bool(np.all((col >= 0) & (col <= 1))) and np.max(np.abs(col.sum(axis=0)-1)) <= 1e-12, 'invalid oracle input policy')
            policy[r['node']] = col
        base = self.nodes[0]['contrib_chips']
        pot = game['pot_chips']
        require(sum(base) == pot and base[0] == base[1], 'root has pending money')
        pay = {}
        for i, node in enumerate(self.nodes):
            if node:
                continue
            parent, action = self.incoming[i]
            actor = parent['actor']
            contrib = [p-b for p,b in zip(parent['contrib_chips'], base, strict=True)]
            require(action in ('fold', 'call', 'check') and (contrib[actor] < contrib[1-actor] if action != 'check'
                    else contrib[0] == contrib[1]), f'invalid terminal {i}')
            matched = contrib[1-actor] if action == 'call' else contrib[actor]
            gross = pot + 2*matched
            awards = [gross if s != actor else 0 for s in range(2)] if action == 'fold' else [
                gross*(classes == win) + (gross//2)*(classes == 2) for win in (1,3)]
            pay[i] = [(a-matched)*legal / game['chip_scale'] for a in awards]
        require(all(np.max(np.abs((a+b)[legal] - game['pot_bb'])) < 1e-12 for a,b in pay.values()), 'invalid chip settlement')

        def seat_score(seat, best):
            def walk(i, reach):
                node = self.nodes[i]
                if node is None:
                    payoff = pay[i][seat]
                    return (payoff if seat == 0 else payoff.T) @ reach
                if seat != node['actor']:
                    return sum(walk(c, reach*p) for c,p in zip(node['children'], policy[i], strict=True))
                v = np.stack([walk(c, reach) for c in node['children']])
                return v.max(axis=0) if best else (v*policy[i]).sum(axis=0)

            return float(walk(0, w[1-seat]) @ w[seat] / mass)

        ev = [seat_score(s, False) for s in (0, 1)]
        br = [seat_score(s, True) for s in (0, 1)]
        gain = [b-e for b,e in zip(br, ev, strict=True)]
        require(abs(sum(ev)-game['pot_bb']) < 1e-11 and min(gain) >= -1e-12, 'independent cash/BR invariant failed')
        return ev + br + gain + [sum(gain)*50/game['pot_bb'], mass]

    def target(self, index):
        import numpy as np
        change = self.requests[index]
        # Temporary slot layout lets us independently count changes on the entire grid.
        slot = [[h if k != index else [change[s][1],h[1]] for k,h in enumerate(hs)]
                for s,hs in enumerate(self.source['hands'])]
        sort = [sorted(range(len(hs)), key=lambda i: hs[i][0]) for hs in slot]
        support = [[hs[i] for i in order] for hs,order in zip(slot, sort, strict=True)]
        rows = []
        for r in self.profile:
            node = self.nodes[r['node']]
            order = sort[node['actor']]
            d = len(order)
            rows.append({'node':r['node'], 'probabilities':[r['probabilities'][a*d+j] for a in range(len(node['actions'])) for j in order]})
        target = self.classes(slot)
        affected = target != self.source_class
        old_legal = self.source_class > 0
        new_legal = target > 0
        # The replaced hand itself counts as affected even when some cell classes agree.
        counts = [len(slot[0])+len(slot[1])-1, int(affected.sum()), int((old_legal != new_legal).sum()),
                  int(affected.any(axis=1).sum()) + int(not affected[index,:].any()),
                  int(affected.any(axis=0).sum()) + int(not affected[:,index].any()), int(not new_legal[index,index])]
        return change, support, rows, counts


def stock_metrics(receipt):
    fields = receipt['scores']
    return fields['ev_bb'] + fields['br_by_seat_bb'] + fields['gain_bb'] + [fields['half_nashconv_pct_pot'], receipt['mass']]


def target_toml(template, support):
    # Independently build explicit literal ranges, no aliases or edited worker source.
    prefix, mark, rest = template.partition('\n[ranges]\n')
    _, tree, suffix = rest.partition('\n[tree]\n')
    require(mark and tree, 'fixture range/tree structure changed')
    ranges = [f'{s} = "' + ','.join(f'{combo(i)}:{w!r}' for i,w in hs) + '"' for s,hs in zip(('BB','BTN'), support, strict=True)]
    return prefix + mark + '\n'.join(ranges) + '\n' + tree + suffix


def audit(exe, scratch, config, policy):
    source = invoke(exe, 'stock', config, policy)
    oracle = Oracle(source)
    reference = read(DUAL / 'evidence/results.json')['cases']['medium']['one']['raw_first']
    require(source['iterations'] == 0 and reference['injection_sha256'] == POLICY_ID, 'wrong archived source replay')
    frozen = oracle.score(source, oracle.profile)
    # Source archive f64 prior records EV and BR from independent sequence form.
    prior = reference['decode_f64']
    require(max(abs(frozen[i]-prior[k]) for i,k in ((0,'ev_p0_bb'), (2,'p0_upper_bb'))) <= TOL_BB
            and abs(6.0-frozen[3]-prior['p0_lower_bb']) <= TOL_BB, 'archived source policy/game mismatch')
    require(max(errors(frozen, stock_metrics(source))[:6]) <= TOL_BB and frozen[6] <= 0.1, 'donor scores disagree')
    folder = scratch / 'independent'
    folder.mkdir()
    results, expected = [], []
    for i in range(32):
        guard()
        change, support, rows, counts = oracle.target(i)
        cfg = folder / f'{i+1:02}.toml'
        cfg.write_bytes(target_toml(config.read_text(encoding='utf-8'), support).encode())
        row_file = folder / f'{i+1:02}.json'
        write(row_file, rows)
        stock = invoke(exe, 'stock', cfg, row_file)
        require(stock['iterations'] == 0 and stock['hands'] == support and all(stock[k] == source[k] for k in
                ('nodes','board','pot_bb','pot_chips','chip_scale','offset_bb','zero_sum')), f'stock target {i+1} identity mismatch')
        independent = oracle.score(stock, rows)
        stock_error = errors(stock_metrics(stock), independent)
        require(max(stock_error[:6]) <= TOL_BB and (stock_metrics(stock)[6] <= 0.1) == (independent[6] <= 0.1),
                f'stock target {i+1} scoring mismatch: {stock_error}')
        results.append({'request':i+1, 'changes_oop_ip':[[combo(h) for h in hs] for hs in change],
                        'replacement_weights': [dict(support[s])[change[s][1]] for s in range(2)],
                        'independent_metrics':independent, 'stock_f32_metrics':stock_metrics(stock), 'stock_abs_error':stock_error,
                        'counts':counts, 'pass':independent[6] <= 0.1, 'target_toml_sha256':file_sha(cfg),
                        'oracle_target_policy_sha256':file_sha(row_file)})
        expected.append((change,support,rows,independent,counts))
    print('independent oracle checked all 32 original target games', flush=True)
    return {'frozen_source': {'hands':source['hands'], 'board':source['board'], 'public_nodes':source['nodes'],
             'pot_bb':source['pot_bb'], 'offset_bb':source['offset_bb'], 'independent_metrics':frozen,
             'stock_f32_metrics':stock_metrics(source), 'archived_decode_f64':prior, 'stock_iterations':source['iterations']},
            'targets':results}, expected


def errors(a,b):
    return [abs(x-y) for x,y in zip(a,b,strict=True)]


def validate(answers, result, expected):
    max_error = [0.] * 8
    drift = 0.
    for i, (answer, check) in enumerate(zip(answers, expected, strict=True)):
        change, support, policy, metrics, counts = check
        require(answer['change'] == change and answer['support'] == support, f'request {i+1} identity changed')
        require([x['node'] for x in answer['policy']] == [x['node'] for x in policy], f'request {i+1} policy nodes changed')
        for p,q in zip(answer['policy'], policy, strict=True):
            drift = max(drift, max(errors(p['probabilities'],q['probabilities'])))
        err = errors(answer['metrics'],metrics)
        require(max(err[:6]) <= TOL_BB and err[-1] <= 1e-8 and answer['passed'] == (metrics[6] <= 0.1),
                f"{result['route']}, request {i+1} error {err}")
        if result['route'] == 'cache':
            require(result['cache_counts'][i] == counts, f'request {i+1} row/column incidence differs from dense oracle')
        max_error = list(map(max,zip(max_error,err,strict=True)))
    require(drift <= 4*sys.float_info.epsilon, f'archived policy probability changed: {drift}')
    result['max_abs_metric_error_vs_independent'] = max_error
    result['max_abs_policy_drift_vs_frozen_lp'] = drift


def pair_runs(exe, scratch, config, policy, expected, n, label, order):
    records, answers = {}, {}
    for route in order:
        out = scratch / f'{n}-{label}-{route}.bin'
        row = invoke(exe, route, n, config, policy, out)
        ans = decode(out, row)
        validate(ans, row, expected[:n])
        records[route], answers[route] = row, ans
    for f,c in zip(answers['full'],answers['compact'],strict=True):
        require(f == c, 'target answer differs by native route')
    return {'order':order,'arms':records,
            'compact_over_full_wall':records['compact']['process_wall_through_native_readback_s']/records['full']['process_wall_through_native_readback_s'],
            'compact_over_full_peak':records['compact']['kernel_peak_working_set_bytes']/records['full']['kernel_peak_working_set_bytes']}, answers


def measure(exe, scratch, config, policy, expected, report, record):
    scopes = {}
    for n in (1,32):
        warm, warm_answers = pair_runs(exe, scratch, config, policy, expected, n, 'warmup', ['full','compact'])
        pairs = []
        for i in range(REPEATS):
            order = ['full','compact'] if i % 2 == 0 else ['compact','full']
            pair, _ = pair_runs(exe, scratch, config, policy, expected, n, f'pair{i+1}', order)
            pairs.append(pair)
        wall = median(p['compact_over_full_wall'] for p in pairs)
        peaks = {r:max(p['arms'][r]['kernel_peak_working_set_bytes'] for p in pairs) for r in ('full','compact')}
        peak = peaks['compact']/peaks['full']
        scopes[n] = {'warmup':warm, 'pairs':pairs, 'median_paired_wall_ratio':wall,
                     'peak_working_set_bytes':peaks, 'peak_ratio':peak, 'local_pass':wall <= 0.90 and peak <= 1.10,
                     'warmup_readback_metrics': {r:[a['metrics'] for a in xs] for r,xs in warm_answers.items()}}
        print(f'{n}: median paired wall {wall:.3f}, peak ratio {peak:.3f}', flush=True)
        report['scopes'] = scopes
        write(record.with_name(f'completed-scope-{n}.json'), scopes[n])
    write(record, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('label', help='new scratch subdirectory name')
    parser.add_argument('--archive', type=Path, default=STOCK_BUILD / 'source.tar')
    parser.add_argument('--cargo-log', type=Path, default=STOCK_BUILD / 'cargo-stock.jsonl')
    args = parser.parse_args()
    require(args.label.isascii() and args.label.replace('-', '').isalnum(), 'use an alphanumeric label with optional hyphens')
    guard()
    for path, expected in FROZEN.items():
        require(sha(canonical(path)) == expected, f'frozen input changed: {path}')
    record_manifest = read(DUAL / 'evidence/manifest.json')
    require(sha(canonical(DUAL / 'evidence/results.json')) == record_manifest['results']['sha256_lf']
            and read(DUAL / 'evidence/replay-crlf.json')['medium-one']['injection_sha256'] == POLICY_ID,
            'cannot authenticate archived medium-one LP policy')
    window = psutil.cpu_percent(interval=0.3, percpu=True)
    require(7 in psutil.Process().cpu_affinity() and window[7] <= 50, f'CPU 7 is unavailable or busy: {window}')
    os.environ.update({k:ENV[k] for k in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','RAYON_NUM_THREADS')})
    sys.path.insert(0, str(STOCK_PROOF.parent))  # archived runner imports its sibling certificate
    limits = module('archived_limits', STOCK_PROOF.with_name('run.py')).set_limits(7)
    require(limits['bytes'] == (1 << 30) and psutil.Process().cpu_affinity() == [7], 'incorrect job limit or affinity')
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\CentralProcessor\7') as k:
        cpu = winreg.QueryValueEx(k, 'ProcessorNameString')[0]
    scratch = SCRATCH / args.label
    scratch.mkdir(parents=True, exist_ok=False)
    (config, policy) = (scratch / 'medium.toml', scratch / 'medium-one-policy.json')
    config.write_bytes(canonical(FIXTURE))
    policy.write_bytes(canonical(POLICY))
    exe, build_info = build(scratch, args.archive.resolve(), args.cargo_log.resolve())
    print(f'authenticated native {build_info["executable_sha256"]}', flush=True)
    audit_info, expected = audit(exe, scratch, config, policy)
    write(scratch / 'independent.json', audit_info)
    import numpy as np
    report = {'schema':'literal-range-windows/v1', 'protocol_revision':PROTOCOL_REV, 'created_utc':datetime.now(timezone.utc).isoformat(),
              'input_lf_sha256':{path_key(p):sha(canonical(p)) for p in (*FROZEN, NATIVE, Path(__file__).resolve(),
                  STOCK_PROOF.with_name('run.py'), DUAL / 'run.py', DUAL / 'evidence/results.json')},
              'run_argv':[sys.executable,*sys.argv], 'build':build_info,
              'environment': {'os':platform.platform(), 'cpu':cpu, 'logical_cpus':psutil.cpu_count(),
                  'preflight_cpu_utilization_snapshot_pct':window, 'logical_cpu':7, 'worker_threads':1, 'memory':limits,
                  'ram_bytes':psutil.virtual_memory().total, 'python':sys.version, 'numpy':np.__version__,
                  'working_set_method':'kernel K32GetProcessMemoryInfo.PeakWorkingSetSize after native file readback',
                  'host_available_memory_floor_bytes':4*1024**3, 'native_peak_guard_bytes':512*1024**2},
              'metric_order':['ev_oop_bb','ev_ip_bb','br_oop_bb','br_ip_bb','gain_oop_bb','gain_ip_bb','half_nashconv_pct_pot','legal_mass'],
              'cache_counts_order':['union_cells_touched','payoff_class_cells_changed','blocker_cells_changed',
                                    'affected_oop_hands','affected_ip_hands','replacement_pair_blocked'],
              'donor':'archived medium one-LP decoded behavioral policy; no iteration or solve in either timing route',
              'independent':audit_info}
    measure(exe, scratch, config, policy, expected, report, scratch / 'results-windows.json')


if __name__ == '__main__':
    main()
