"""An invalid dialog closes and releases both file leases."""
import importlib.util, json, os, shutil, subprocess
from pathlib import Path
p=Path(__file__).with_name('run.py'); spec=importlib.util.spec_from_file_location('lease_driver',p); d=importlib.util.module_from_spec(spec); spec.loader.exec_module(d)
d.old.stop()
folder=d.old.INPUTS/'mono-150-f32'; a=d.SCRATCH/'fail-member.toml'; b=d.SCRATCH/'fail-solution.sol'
shutil.copyfile(folder/'1.toml',a); shutil.copyfile(folder/'0/solution.sol',b)
lease=d.Lease([a,b]); proc=None
try:
    proc=subprocess.Popen([str(d.SCRATCH/'lease.exe'),'query-sol-dialog',str(a),str(b)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    out,err=proc.communicate(json.dumps({'history':'not-valid','combo':'QcQd','seat':0})+'\n',timeout=120)
    assert proc.returncode and out=='' and err
    print('invalid question: exit',proc.returncode,'no answer:',out=='')
finally:
    if proc is not None and proc.poll() is None: proc.kill(); proc.wait(timeout=10)
    lease.release()
for f in (a,b):
    h=d.openhandle(f,0x40000000,3,0x80); d.close(h)
    temp=d.SCRATCH/'failure-replacement'; temp.write_bytes(b'replaced'); os.replace(temp,f)
    print(f.name,'write and replacement after failed dialog: allowed')
    f.unlink()
