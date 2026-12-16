"""Re-link the private helper using the completed private Cargo build."""
import json, os, subprocess, time
from pathlib import Path
import psutil
R=Path.cwd(); S=R/'runs/p1-wave6-spool'; STOP=R/'runs/p1-continuation/stop'
assert not STOP.exists(); psutil.Process().cpu_affinity([2]); deps={}; exe=None
for line in (S/'build.jsonl').read_text(encoding='utf8').splitlines():
    row=json.loads(line)
    if row.get('reason')!='compiler-artifact': continue
    name=row['target']['name']
    if name=='solvers': exe=Path(row['executable'])
    for f in row['filenames']:
        if f.endswith('.rlib'): deps[name]=f
assert exe
cmd=['rustc','--edition=2024','-C','opt-level=3','-C','lto=thin','-C','codegen-units=1','-L',f'dependency={exe.parent / "deps"}']
for name in ['anyhow','hu_engine','hu_postflop','nlh','rayon','serde_json','spot','toml_edit','sha2']:
    cmd+=['--extern',f'{name}={deps[name]}']
p=subprocess.Popen([*cmd,str(S/'checkout/owned-helper.rs'),'-o',str(S/'spool.exe')])
try:
    while p.poll() is None:
        if STOP.exists():
            for child in psutil.Process(p.pid).children(recursive=True): child.kill()
            p.kill(); raise RuntimeError('stop marker present')
        time.sleep(.1)
finally: p.wait()
if p.returncode: raise SystemExit(p.returncode)
