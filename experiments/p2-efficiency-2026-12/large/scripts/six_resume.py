"""Verify the accelerated cash build and its normal two-pass checkpoint/restart path."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import tempfile
import tomllib
import blake3
from seat_capacity import STUDY, RECORDS, replace_once
from id_persistence import checksum, load, write

ROOT = STUDY/'study219'
BIN = ROOT/'build/release/solvers.exe'
READER = STUDY/'solution_rows.exe'


def metrics(path):
    run = load(path/'run.json')
    ev = run['evaluation'].copy()
    del ev['evaluation_seconds']
    rows = subprocess.check_output([READER,path/'solution.mwsol'],timeout=30).splitlines()
    assert len(rows)-1==json.loads(rows[0])['count'] and len(rows)>1
    return dict(rows=len(rows)-1,actions=hashlib.sha256(b'\n'.join(rows[1:])).hexdigest(),
                evaluation=ev,pass1=checksum(path/'pass1.profile.json'))


def command(args,env=None):
    p = subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=100,env=env)
    if p.returncode:
        raise RuntimeError(p.stdout.decode(errors='replace')[-1700:])
    return p.stdout


def case(tmp,seats):
    src = STUDY/f'study177/{seats}a/input.toml' if seats!=6 else RECORDS/'large-6max.toml'
    text = src.read_text(encoding='utf8')
    if seats==6:
        for key, before, after in [
            ('first_pass_iterations',1000,2), ('max_iterations',6000,4), ('check_every',500,2),
            ('buckets',16,2), ('levels',4,2), ('boards',32,2), ('eval_boards',1024,2),
            ('flops',128,2), ('training_deals',2000000,80), ('value_deals',4000,2), ('threads',16,3),
        ]:
            text = replace_once(text,f'\n{key} = {before}\n',f'\n{key} = {after}\n')
    else:
        text = text.replace('check_every = 4','check_every = 2').replace('eval_boards = 8','eval_boards = 2').replace('boards = 4','boards = 2')
    text = text.replace('refresh_every = 8','refresh_every = 2').replace('refresh_every = 100','refresh_every = 2')
    cfg = tmp/'test.toml'
    cfg.write_bytes(text.encode())
    assert tomllib.loads(text)['solver']['stop']['max_iterations']==4
    plain = tmp/'continuous'
    log = command([BIN,'solve',cfg,'--out',plain]); target = metrics(plain)
    assert b'SIX_SAVE 1 2' in log and b'SIX_SAVE 2 4' in log
    if seats!=6:
        old = tmp/'previous'
        prior = plain/'pass1.profile.json'
        env = dict(os.environ, TRIAL_CONFIG_HASH=load(plain/'manifest.json')['configHash'],
                   TRIAL_PROFILE=str(prior),TRIAL_PROFILE_HASH=blake3.blake3(prior.read_bytes()).hexdigest(),
                   TRIAL_DELTA='1',TRIAL_PRIME='1',TRIAL_STOP='4',TRIAL_STATE=str(tmp/'previous.mwckpt'))
        before = command([STUDY/'ahead.exe','solve',cfg,'--out',old],env)
        assert b'PRIMED 1' in before
        old_values = metrics(old)
        assert old_values==target, [k for k in target if target[k]!=old_values[k]]
        print(seats,'previous accelerated build matches',target['rows'],flush=True)
    cfg.write_bytes(replace_once(text,'max_iterations = 4','max_iterations = 2').replace('checkpoint_interval = "90m"','checkpoint_interval = "0.01s"').encode())
    part = tmp/'segments'
    # Stop the actual solver after a completed write; restart from the same directory.
    with subprocess.Popen([BIN,'solve',cfg,'--out',part],stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as proc:
        for line in proc.stdout:
            if b'SIX_SAVE 1 ' in line:
                proc.kill()
                break
        else:
            raise AssertionError('no first pass checkpoint')
        proc.wait(timeout=10)
    assert (part/'checkpoint.mwckpt').stat().st_size>0
    command([BIN,'resume',part,'--max-iterations','2'])
    assert load(part/'run.json')['iterations']==4
    command([BIN,'resume',part,'--max-iterations','4'])
    final = metrics(part)
    assert final==target, [k for k in target if target[k]!=final[k]]
    print(seats,'first pass kill, resume and 2+2 match',target['rows'],flush=True)
    return dict(seats=seats,decisions=target['rows'],strategy_ev=target['actions'],pass1=target['pass1'],
                nash=target['evaluation']['nash_conv'],held=target['evaluation']['held_nash_conv'])


if __name__=='__main__':
    results=[]
    for n in [6,3,4]:
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            results.append(case(Path(folder),n))
    results.sort(key=lambda r:r['seats'])
    write(RECORDS/'six-resume.json',dict(binary=checksum(BIN),prior=checksum(STUDY/'ahead.exe'),results=results))
