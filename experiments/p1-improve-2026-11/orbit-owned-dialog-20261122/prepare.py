"""Create the private pinned source tree and build its Cargo dependencies."""
import os, pathlib, shutil, subprocess, tarfile, time
import psutil
root=pathlib.Path.cwd(); here=pathlib.Path(__file__).resolve().parent
scratch=root/'runs/p1-wave5-owned'; checkout=scratch/'checkout'; stop=root/'runs/p1-continuation/stop'
revision='65e899d9290f896b05257b071b07d91dea447e47'
if stop.exists(): raise RuntimeError('stop marker present')
if checkout.exists(): raise FileExistsError(checkout)
scratch.mkdir(parents=True,exist_ok=True); checkout.mkdir()
psutil.Process().cpu_affinity([2])
def command(args,**kwargs):
    if stop.exists(): raise RuntimeError('stop marker present')
    p=subprocess.Popen(args,**kwargs)
    try:
        while p.poll() is None:
            if stop.exists():
                parent=psutil.Process(p.pid)
                for child in parent.children(recursive=True): child.kill()
                p.kill(); raise RuntimeError('stop marker present')
            time.sleep(.1)
    finally: p.wait()
    if p.returncode: raise RuntimeError(f'{args[0]} exited {p.returncode}')
archive=scratch/'source.tar'
with archive.open('wb') as out: command(['git','archive',revision],cwd=root,stdout=out)
with tarfile.open(archive) as tar: tar.extractall(checkout,filter='data')
archive.unlink()
shutil.copyfile(checkout/'experiments/p1-improve-2026-11/orbit-profile-transfer-20261122/transfer.rs',checkout/'owned-helper.rs')
with (here/'owned.patch').open('rb') as patch: command(['patch','-p0'],cwd=checkout,stdin=patch)
env=os.environ.copy(); env['CARGO_TARGET_DIR']=str(scratch/'target'); env['CARGO_BUILD_JOBS']='2'
with (scratch/'build.jsonl').open('w',encoding='utf8') as out, (scratch/'build.err').open('w',encoding='utf8') as err:
    command(['cargo','build','--release','-p','cli','--message-format=json','-j','2'],cwd=checkout,env=env,stdout=out,stderr=err)
command(['python','-B',str(here/'build_helper.py')],cwd=root)
