"""Compare a lightweight PF correction with spending more time on ordinary training."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from anchor_select import choose, summarize
from panel import gap, grade
from screen import checksum


def compute(binary, source, tmp, start, end):
    env = dict(os.environ, LARGE_TELEMETRY=str(tmp))
    cmd = [binary, 'resume', source, '--out', tmp/'continued', '--threads', '2',
           '--max-iterations', str(end)]
    clock = time.perf_counter()
    result = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    elapsed = time.perf_counter() - clock
    if result.returncode:
        raise RuntimeError(result.stdout[-1200:].decode(errors='replace'))
    ticks = [json.loads(l[8:]) for l in result.stdout.splitlines() if l.startswith(b'COMPUTE ')]
    if ([(e['phase'], e['t']) for e in ticks] != [(2, t) for t in range(start+1, end+1)]
            or not ticks[-1]['save'] or ticks[-1]['target'] != end):
        raise ValueError('unexpected trajectory or missing saved strategy')
    if any(t['times']['evaluation'] != ticks[0]['times']['evaluation'] for t in ticks):
        raise ValueError('unexpected evaluation during timing window')
    # Exclude even the first new iteration to avoid including restore overhead.
    seconds = [b['s']-a['s'] for a, b in zip(ticks, ticks[1:])]
    if min(seconds) <= 0 or sum(seconds) > elapsed:
        raise ValueError('invalid training clock')
    return dict(wall=elapsed, intervals=seconds, lower_bound=sum(seconds))


def compare(a, row, tmp):
    folder = a.study / row['name']
    state = folder / 'run/checkpoint.mwckpt'
    start = row['t']
    before = folder / f'2-{start}.json'
    config = folder / 'input.toml'
    if (checksum(before) != row['profiles']['base'] or checksum(state) != row['checkpoint']
            or checksum(config) != row['config'] or checksum(folder/'run/solution.mwsol') != row['solution']):
        raise ValueError('changed input state')
    env = dict(os.environ, FIT_MULTIWAY='1', GAME_FILE=str(config), RUN_DIR=str(folder/'run'),
               EQUITY_DIR=str(a.cache), FIT_OUT=str(tmp), REFERENCE=str(before))
    clock = time.perf_counter()
    subprocess.run([a.reader, 'local_refinement', '--ignored', '--nocapture'], env=env, check=True)
    proof = json.loads((tmp/'audit.json').read_bytes())
    pick = choose(proof)['guarded']
    fit_seconds = time.perf_counter()-clock
    selected = before if pick == 'base' else tmp/f'{pick}.json'
    if pick != row['selection']['guarded'] or checksum(selected) != row['profiles'][pick]:
        raise ValueError('different selection before evaluation')
    end = start + a.additional
    trained = compute(a.binary, state, tmp, start, end)
    after = tmp/f'2-{end}.json'
    new_state = tmp/'continued/checkpoint.mwckpt'
    data = dict(name=row['name'], pick=pick, start=start, end=end, fit_seconds=fit_seconds,
                training=trained, fits=fit_seconds <= trained['lower_bound'],
                profiles=dict(base=checksum(before), fit=checksum(selected), trained=checksum(after)),
                banks=[])
    for name, bank, own in [('original', state, 'base'), ('continued', new_state, 'trained')]:
        files = {own: before if own == 'base' else after}
        files.update(base=before, fit=selected, trained=after)
        scores = grade(a.binary, bank, files.values(), ['--seed', str(a.seed), '--eval-boards', '32'])
        if gap(*scores[:2]) != 0:
            raise ValueError('different strategy on replay')
        values = {k: summarize(e) for k, e in zip(files, scores[1:], strict=True)}
        data['banks'].append(dict(name=name, checkpoint=checksum(bank), replay_error=0, scores=values))
    if checksum(state) != row['checkpoint']:
        raise ValueError('changed source during resume')
    print('PAID_FIT', row['name'], pick, fit_seconds, trained['lower_bound'],
          [r['scores']['fit']['conv']/r['scores']['trained']['conv'] for r in data['banks']], flush=True)
    return data


def main(a):
    os.environ.update(PANEL_VERIFY_FIRST='1', RAYON_NUM_THREADS='2')
    proof = json.loads(a.fit.read_bytes())
    if (a.out.exists() or a.additional < 2 or len({r['name'] for r in proof['cases']}) != len(proof['cases'])
            or proof['reader'] != checksum(a.reader) or proof['scorer'] != checksum(a.binary)):
        raise ValueError('invalid inputs or binary mismatch')
    report = dict(scorer=proof['scorer'], reader=proof['reader'], seed=a.seed, boards=32, threads=2,
                  origin=checksum(a.fit), cases=[])
    part = a.out.with_suffix('.part')
    for row in proof['cases']:
        with tempfile.TemporaryDirectory(dir=a.out.parent) as tmp:
            report['cases'].append(compare(a, row, Path(tmp)))
        part.write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf8')
    part.rename(a.out)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    for key in ('binary', 'reader', 'cache', 'study', 'fit', 'out'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--additional', type=int, required=True)
    parser.add_argument('--seed', type=int, required=True)
    main(parser.parse_args())
