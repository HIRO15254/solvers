"""Link the experimental helper using the private Cargo build's recorded artifacts."""
import json, os, subprocess, time
from pathlib import Path
import psutil
root=Path.cwd(); scratch=root/'runs/p1-wave5-owned'; stop=root/'runs/p1-continuation/stop'
if stop.exists(): raise RuntimeError('stop marker present')
psutil.Process().cpu_affinity([2])
deps={}; exe=None
for line in (scratch/'build.jsonl').read_text(encoding='utf8').splitlines():
    row=json.loads(line)
    if row.get('reason')!='compiler-artifact': continue
    name=row['target']['name']
    if name=='solvers': exe=Path(row['executable'])
    for filename in row['filenames']:
        if filename.endswith('.rlib'): deps[name]=filename
assert exe is not None
cmd=['rustc','--edition=2024','-C','opt-level=3','-C','lto=thin','-C','codegen-units=1','-L',f'dependency={exe.parent / "deps"}']
for name in ['anyhow','hu_engine','hu_postflop','nlh','rayon','serde_json','spot','toml_edit','sha2']:
    cmd+=['--extern',f'{name}={deps[name]}']
cmd += [str(scratch/'checkout/owned-helper.rs'),'-o',str(scratch/'owned.exe')]
p=subprocess.Popen(cmd)
try:
    while p.poll() is None:
        if stop.exists():
            parent=psutil.Process(p.pid)
            for child in parent.children(recursive=True): child.kill()
            p.kill(); raise RuntimeError('stop marker present')
        time.sleep(.1)
finally:
    p.wait()
if p.returncode: raise SystemExit(p.returncode)
