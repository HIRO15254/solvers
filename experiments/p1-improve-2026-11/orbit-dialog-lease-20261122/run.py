"""Pinned direct-helper serial dialog with a Windows share-denying file lease."""
import ctypes, hashlib, importlib.util, json, os, platform, queue, shutil, subprocess, threading, time
from ctypes import wintypes as W
from pathlib import Path
from statistics import median
import psutil

ROOT=Path.cwd(); HERE=Path(__file__).resolve().parent; SCRATCH=ROOT/'runs/p1-wave4-lease'
OLD=ROOT/'experiments/p1-improve-2026-11/orbit-dialog-20261122/run.py'
spec=importlib.util.spec_from_file_location('old_dialog',OLD); old=importlib.util.module_from_spec(spec); spec.loader.exec_module(old)
assert os.name=='nt'
k=ctypes.WinDLL('kernel32',use_last_error=True); ps=ctypes.WinDLL('psapi',use_last_error=True)
k.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,ctypes.c_void_p,W.DWORD,W.DWORD,W.HANDLE]; k.CreateFileW.restype=W.HANDLE
k.CloseHandle.argtypes=[W.HANDLE]; k.CloseHandle.restype=W.BOOL
k.GetFileType.argtypes=[W.HANDLE]; k.GetFileType.restype=W.DWORD
k.GetDriveTypeW.argtypes=[W.LPCWSTR]; k.GetDriveTypeW.restype=W.UINT
class Info(ctypes.Structure):
    _fields_=[('attributes',W.DWORD),('created',W.FILETIME),('accessed',W.FILETIME),('written',W.FILETIME),('volume',W.DWORD),('sizehigh',W.DWORD),('sizelow',W.DWORD),('links',W.DWORD),('indexhigh',W.DWORD),('indexlow',W.DWORD)]
k.GetFileInformationByHandle.argtypes=[W.HANDLE,ctypes.POINTER(Info)]; k.GetFileInformationByHandle.restype=W.BOOL
class Memory(ctypes.Structure):
    _fields_=[('cb',W.DWORD),('faults',W.DWORD),('peak',ctypes.c_size_t),('current',ctypes.c_size_t),('peakpaged',ctypes.c_size_t),('paged',ctypes.c_size_t),('peaknonpaged',ctypes.c_size_t),('nonpaged',ctypes.c_size_t),('pagefile',ctypes.c_size_t),('peakpagefile',ctypes.c_size_t)]
ps.GetProcessMemoryInfo.argtypes=[W.HANDLE,ctypes.POINTER(Memory),W.DWORD]; ps.GetProcessMemoryInfo.restype=W.BOOL
INVALID=ctypes.c_void_p(-1).value

def openhandle(path,access,share,flags):
    h=k.CreateFileW(str(path),access,share,None,3,flags,None)
    if h==INVALID: raise ctypes.WinError(ctypes.get_last_error())
    return h

def info(h):
    x=Info()
    if not k.GetFileInformationByHandle(h,ctypes.byref(x)): raise ctypes.WinError(ctypes.get_last_error())
    if k.GetFileType(h)!=1: raise ValueError('not a disk file')
    return x

def identity(i): return (i.volume,i.indexhigh,i.indexlow)

def close(h):
    if not k.CloseHandle(h): raise ctypes.WinError(ctypes.get_last_error())

class Lease:
    def __init__(self,paths):
        self.handles=[]; self.files=[]
        try:
            parents=set()
            for p in paths:
                if not p.is_absolute() or not p.drive or k.GetDriveTypeW(p.anchor)!=3: raise ValueError('requires fixed local disk')
                parents.update(p.parents)
            for directory in sorted(parents,key=lambda p:len(p.parts)):
                h=openhandle(directory,0x80,3,0x02000000|0x00200000); self.handles.append(h)
                a=info(h).attributes
                if not a&0x10 or a&0x400: raise ValueError('unsafe directory component')
            for p in paths:
                h=openhandle(p,0x80000000,1,0x00200000); self.handles.append(h)
                a=info(h)
                if a.attributes&(0x10|0x400): raise ValueError('unsafe file component')
                self.files.append((p,h,identity(a)))
            self.verify()
        except BaseException:
            self.release(); raise
    def verify(self):
        for p,h,expected in self.files:
            check=openhandle(p,0x80000000,1,0x00200000)
            try:
                a=info(check)
                if a.attributes&(0x10|0x400) or identity(a)!=expected or identity(info(h))!=expected: raise ValueError('identity mismatch')
            finally: close(check)
    def release(self):
        while self.handles: close(self.handles.pop())

def peak(p):
    x=Memory(); x.cb=ctypes.sizeof(x)
    if not ps.GetProcessMemoryInfo(int(p._handle),ctypes.byref(x),x.cb): raise ctypes.WinError(ctypes.get_last_error())
    return x.peak

def line(p):
    q=queue.Queue(); threading.Thread(target=lambda:q.put(p.stdout.readline()),daemon=True).start()
    try: return q.get(timeout=120)
    except queue.Empty: raise TimeoutError('reply timeout')

def build():
    audit=json.loads(old.AUDIT.read_text()); assert old.sha(old.BASE)==audit['current_helper_source_sha256']
    text=old.BASE.read_text(encoding='utf8').replace('../orbit-path-lookup-20261122/audit.rs',(ROOT/'experiments/p1-improve-2026-11/orbit-path-lookup-20261122/audit.rs').as_posix())
    needle='        if mode == "query-sol" {'; assert text.count(needle)==1
    patch=r'''
        if mode == "query-sol-dialog" {
            use std::io::{BufRead, Write};
            ensure!(argv.len()==3, "usage: query-sol-dialog MEMBER SOL");
            let (q, _, _) = PackedQuery::open(Path::new(&argv[1]),Path::new(&argv[2]))?;
            let stdin=std::io::stdin(); let mut stdout=std::io::stdout().lock();
            for line in stdin.lock().lines() {
                let row: Value=serde_json::from_str(&line?)?;
                ensure!(row.as_object().is_some_and(|o| o.len()==3), "invalid query");
                let h=row["history"].as_str().context("history")?;
                let c=row["combo"].as_str().context("combo")?;
                let s=row["seat"].as_u64().filter(|x| *x<=1).context("seat")?;
                writeln!(stdout,"{}",serde_json::to_string(&q.answer(h,c,Some(s as usize))?)?)?;
                stdout.flush()?;
            }
            return Ok(());
        }
'''
    src=SCRATCH/'transfer-lease.rs'; src.write_text(text.replace(needle,patch+needle),encoding='utf8')
    deps={}; exe=None
    for line_ in old.LOG.read_text(encoding='utf8').splitlines():
        r=json.loads(line_)
        if r.get('reason')!='compiler-artifact': continue
        n=r['target']['name']
        if n=='solvers': exe=Path(r['executable'])
        for f in r['filenames']:
            if f.endswith('.rlib'): deps[n]=f
    binary=SCRATCH/'lease.exe'; cmd=['rustc','--edition=2024','-C','opt-level=3','-C','lto=thin','-C','codegen-units=1','-L',f'dependency={exe.parent/"deps"}']
    for n in ['anyhow','hu_engine','hu_postflop','nlh','rayon','serde_json','spot','toml_edit']: cmd+=['--extern',f'{n}={deps[n]}']
    old.stop(); subprocess.run([*cmd,str(src),'-o',str(binary)],check=True,timeout=180)
    return binary

def run_arm(binary,family,member,sol,retained):
    old.stop(); start=time.perf_counter(); p=None; lease=None; peaks=[]; answers=[]; questions=[]; times=[]
    try:
        if retained:
            lease=Lease([member,sol]); p=subprocess.Popen([str(binary),'query-sol-dialog',str(member),str(sol)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
        for i in range(4):
            old.stop(); q=old.nextq(family,answers[-1] if answers else None); questions.append(q); t=time.perf_counter()
            if retained:
                lease.verify(); p.stdin.write(json.dumps(q)+'\n'); p.stdin.flush(); raw=line(p)
                if not raw: raise RuntimeError(p.stderr.read())
            else:
                p=subprocess.Popen([str(binary),'query-sol',str(member),str(sol),q['history'],q['combo'],str(q['seat'])],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                raw,err=p.communicate(timeout=120)
                if p.returncode: raise RuntimeError(err)
                peaks.append(peak(p)); p=None
            answers.append(json.loads(raw)); times.append(time.perf_counter()-(start if i==0 else t))
        total=time.perf_counter()-start
        if retained:
            p.stdin.close(); p.wait(timeout=10); peaks.append(peak(p))
            if p.returncode: raise RuntimeError(p.stderr.read())
            p=None; lease.release(); lease=None
        return {'questions':questions,'answers':answers,'replySeconds':times,'totalSeconds':total,'lifetimeSeconds':time.perf_counter()-start,'peakRssBytes':max(peaks)}
    finally:
        if p is not None:
            if p.poll() is None: p.kill()
            p.wait(timeout=10)
        if lease is not None: lease.release()

def negatives(member,sol):
    a=SCRATCH/'member.toml'; b=SCRATCH/'solution.sol'; shutil.copyfile(member,a); shutil.copyfile(sol,b)
    paths=[a,b]; out={}; lease=Lease(paths)
    try:
        for p in paths:
            row={}
            for name,fn in [('write',lambda:openhandle(p,0x40000000,3,0x80)),('delete',lambda:os.unlink(p)),('replace',lambda:os.replace(SCRATCH/'replacement',p))]:
                if name=='replace': (SCRATCH/'replacement').write_bytes(b'new')
                try:
                    r=fn()
                    if name=='write': close(r)
                    raise AssertionError(f'{p.name} {name} succeeded')
                except (OSError,PermissionError) as e: row[name]={'winerror':e.winerror}
            out[p.name]=row
    finally: lease.release()
    for p in paths:
        h=openhandle(p,0x40000000,3,0x80); close(h)
        (SCRATCH/'replacement').write_bytes(b'new'); os.replace(SCRATCH/'replacement',p)
    out['normalReleaseAllowsWriteAndReplace']=True
    shutil.copyfile(member,a); shutil.copyfile(sol,b)
    for p in paths:
        h=openhandle(p,0x40000000,3,0x80)
        try:
            try: Lease(paths)
            except OSError as e: out['incumbent_'+p.name]={'winerror':e.winerror}
            else: raise AssertionError('incumbent writer accepted')
        finally: close(h)
        for f in paths:
            h=openhandle(f,0x40000000,3,0x80); close(h)
            temp=SCRATCH/'replace-check'; shutil.copyfile(f,temp); os.replace(temp,f)
    out['failedAcquisitionReleasesBoth']=True
    a.unlink(); b.unlink()
    return out

def main():
    old.stop(); SCRATCH.mkdir(parents=True,exist_ok=True); output=HERE/'results-windows.json'
    if output.exists(): raise FileExistsError(output)
    me=psutil.Process(); available=me.cpu_affinity(); assert 2 in available; me.cpu_affinity([2])
    binary=build(); control=ROOT/'runs/p1-round2-orbit-path/local-final/current/transfer.exe'; audit=json.loads(old.AUDIT.read_text()); assert old.sha(control)==audit['current_binary_sha256']
    mono=old.INPUTS/'mono-150-f32'; neg=negatives(mono/'1.toml',mono/'0/solution.sol')
    report={'protocolSha256':old.sha(HERE/'protocol.md'),'driverSha256':old.sha(Path(__file__)),'helperSourceSha256':old.sha(old.BASE),'patchedBinarySha256':old.sha(binary),'controlSha256':old.sha(control),'auditSha256':old.sha(old.AUDIT),'platform':platform.platform(),'cpuAffinity':me.cpu_affinity(),'kernelPeak':'GetProcessMemoryInfo PeakWorkingSetSize after child exit','negativeTests':neg,'cases':{}}
    for family in ('mono','rainbow'):
        folder=old.INPUTS/(family+'-150-f32'); member=folder/'1.toml'; sol=folder/'0/solution.sol'; proof=audit['literal_cases'][family+'_150_f32']
        assert old.sha(sol)==proof['inputs']['source_sol']['sha256'] and old.sha(member)==proof['inputs']['member_config']['sha256']
        rows=[]
        for i in range(-1,5):
            pair={}
            for retained in ([False,True] if i%2==0 else [True,False]): pair['lease' if retained else 'oneshot']=run_arm(binary if retained else control,family,member,sol,retained)
            assert pair['lease']['questions']==pair['oneshot']['questions'] and pair['lease']['answers']==pair['oneshot']['answers']
            if i>=0: rows.append(pair)
        report['cases'][family]={'memberSha256':old.sha(member),'solutionSha256':old.sha(sol),'solutionBytes':sol.stat().st_size,'memberBytes':member.stat().st_size,'pairs':rows,'medianTotalRatio':median(x['lease']['totalSeconds'] for x in rows)/median(x['oneshot']['totalSeconds'] for x in rows),'medianPeakRatio':median(x['lease']['peakRssBytes'] for x in rows)/median(x['oneshot']['peakRssBytes'] for x in rows)}
        print(family,report['cases'][family]['medianTotalRatio'],report['cases'][family]['medianPeakRatio'],flush=True)
    output.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf8')
if __name__=='__main__': main()
