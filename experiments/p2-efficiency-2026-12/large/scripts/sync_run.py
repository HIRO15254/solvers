"""Run only with the disposable sync-study binary. New, empty case directories."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

import psutil
from screen import checksum
from sync_fixture import fixture


def trial(binary, root, case, seats, steps, boards, evaluation, first, seed, window, mode,
          arm='seed3+shallow', variant='native', compare=(), eval_seed=20171, threads=3, seconds=None,
          check_every=None, dense=False, complete=False, value_deals=16, refresh_until=16,
          table_experiment=False, *, make_fixture=fixture):
    if psutil.virtual_memory().available < 4.5*2**30 or shutil.disk_usage(root).free < 1.1*2**30:
        raise RuntimeError('insufficient memory or storage reserve')
    dest = root / case
    dest.mkdir()
    config = dest / 'input.toml'
    text = make_fixture(seats, steps, boards, evaluation, first, seed)
    if dense and (value_deals,refresh_until)!=(16,16):
        raise ValueError('dense control has its own table schedule')
    if not dense:
        text = (text.replace('value_deals = 16', f'value_deals = {value_deals}')
                    .replace('refresh_until = 16', f'refresh_until = {refresh_until}'))
    if dense:
        # A separate stress test: reduce the dependence on a small, early frozen table.
        text = (text.replace('flops = 2', 'flops = 16')
                    .replace('training_deals = 2000', 'training_deals = 40000')
                    .replace('value_deals = 16', 'value_deals = 256')
                    .replace('refresh_every = 8', 'refresh_every = 48')
                    .replace('refresh_until = 16', f'refresh_until = {steps}'))
    config.write_text(text.replace('check_every = 4', f'check_every = {check_every or steps}'),
                      encoding='utf-8', newline='\n')
    log = dest / 'stderr.log'
    print('START', case, steps, boards, evaluation, flush=True)
    env = dict(os.environ, PROBE_SEED=str(seed), PROBE_EVAL_SEED=str(eval_seed), PROBE_ARM=arm,
               PROBE_DIR=str(dest), PROBE_ENDPOINT_ONLY='1', RAYON_NUM_THREADS=str(threads),
               SYNC_WINDOW=str(window), SYNC_MODE=mode, SYNC_VARIANT=variant)
    env.pop('SYNC_COMPARE', None)
    env.pop('SYNC_SECONDS', None)
    env.pop('SYNC_COMPLETE',None)
    if complete:
        if mode!='cross':
            raise ValueError('completion uses the cross protocol')
        env['SYNC_COMPLETE']='1'
    if seconds is not None:
        env['SYNC_SECONDS'] = str(seconds)
    if arm == 'base':
        env.pop('PROBE_ENDPOINT_ONLY')
    if compare:
        env['SYNC_COMPARE'] = os.pathsep.join(str(root / name / f'pf-{policy}.json') for name, policy in compare)
    with tempfile.TemporaryDirectory(dir=dest) as work, log.open('wb') as output:
        out = Path(work) / 'run'
        env['FIRST_PROFILE'] = str(out / 'pass1.profile.json')
        start = time.perf_counter()
        proc = subprocess.run([binary, 'solve', config, '--out', out, '--threads', str(threads)], env=env,
                              stdout=output, stderr=subprocess.STDOUT)
        wall = time.perf_counter() - start
        if proc.returncode:
            raise RuntimeError(log.read_text(encoding='utf-8', errors='replace')[-1300:])
        prefix = checksum(Path(env['FIRST_PROFILE']))
    lines = log.read_text(encoding='utf-8').splitlines()
    def records(key):
        return [json.loads(line[len(key)+1:]) for line in lines if line.startswith(key+' ')]
    *intermediate, before, after = records('PROBE')
    if any(r['iteration'] >= first for r in intermediate):
        raise ValueError('unexpected checkpoint before the endpoint')
    clock, = records('SYNC_TIME')
    if seconds is not None:
        _, i, stamp, limit = next(line.split() for line in lines if line.startswith('SYNC_CLOCK '))
        _, j, over = next(line.split() for line in lines if line.startswith('SYNC_OVER '))
        if not (int(i)+1 == int(j) and float(stamp) <= float(limit) == seconds < float(over)):
            raise ValueError('invalid wall-clock bracket')
    scores = records('SYNC_SCORE')
    if prefix != checksum(dest / f'prefix-{first}.json') or checksum(dest / 'pf-all.json') != checksum(dest / f'{steps}.json'):
        raise ValueError('profile mismatch')
    if (before['iteration'], after['iteration']) != (first, steps):
        raise ValueError('missing endpoint')
    expected = ['all-all'] + [f'control{i}-all' for i in range(len(compare))]
    if mode != 'single':
        expected += ['recent-all', 'all-recent', 'recent-recent']
    if mode == 'full':
        expected += ['adaptive-all', 'stable-all', 'recent-refreshed']
    if complete:
        expected += ['complete-all','complete-recent','all-complete','recent-complete','complete-complete']
    if sorted((s['name'],s['seed']) for s in scores) != sorted((name, i) for name in expected for i in (eval_seed,eval_seed+1)):
        raise ValueError('incomplete score set')
    for key in ('nash_conv', 'held_nash_conv', 'seats'):
        if after['evaluation'][key] != scores[0]['eval'][key]:
            raise ValueError(f'failed to restore native {key}')
    result = dict(case=case, seats=seats, steps=steps, window=window, boards=boards, eval_boards=evaluation,
                  seed=seed, eval_seed=eval_seed, first=first, prefix=prefix, variant=variant, arm=arm,
                  config=checksum(config), binary=checksum(binary), mode=mode, threads=threads, compare=compare, dense=dense,
                  complete=complete, table_experiment=table_experiment,
                  scores=scores, time=clock, prefix_seconds=before['seconds'], wall=wall,
                  tables=[s for s in lines if s.startswith(('TABLE ', 'SYNC_TABLE '))])
    (dest/'trial.json').write_text(json.dumps(result,allow_nan=False),encoding='utf-8')
    print('DONE',case,round(clock['seconds'],3),'s; wall',round(wall,3),'s; PF/seat',
          [round(s['eval']['nash_conv']/seats,5) for s in scores[:2]], flush=True)
    return result


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('root', type=Path)
    parser.add_argument('manifest', type=Path, help='JSON list of independent cases, in dependency order')
    args=parser.parse_args()
    args.root.mkdir(parents=True,exist_ok=True)
    for case in json.loads(args.manifest.read_text(encoding='utf-8')):
        trial(args.binary,args.root,**case)


if __name__ == '__main__':
    main()
