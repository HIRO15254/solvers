"""Measure an owned-byte packed dialog against the audited one-shot helper on Windows."""
import hashlib, importlib.util, json, os, platform, queue, shutil, subprocess, threading, time
from pathlib import Path
from statistics import median
import psutil

ROOT=Path.cwd(); HERE=Path(__file__).resolve().parent
SCRATCH=ROOT/'runs/p1-wave5-owned'; STOP=ROOT/'runs/p1-continuation/stop'
BASE=ROOT/'experiments/p1-improve-2026-11/orbit-dialog-lease-20261122/run.py'
spec=importlib.util.spec_from_file_location('lease',BASE); lease=importlib.util.module_from_spec(spec); spec.loader.exec_module(lease)
old=lease.old
BINARY=SCRATCH/'owned.exe'; CONTROL=ROOT/'runs/p1-round2-orbit-path/local-final/current/transfer.exe'
AUDIT=json.loads(old.AUDIT.read_text())

def check():
    if STOP.exists(): raise RuntimeError('stop marker present')
def digest_bytes(x): return hashlib.sha256(x).hexdigest()
def canon(x): return json.dumps(x,sort_keys=True,separators=(',',':')).encode()
def trusted(family):
    x=AUDIT['literal_cases'][family+'_150_f32']['inputs']
    return x['member_config']['sha256'],x['source_sol']['sha256']
def inputs(family):
    folder=old.INPUTS/(family+'-150-f32')
    return folder/'1.toml',folder/'0/solution.sol'
def line(p):
    q=queue.Queue()
    threading.Thread(target=lambda:q.put(p.stdout.readline()),daemon=True).start()
    deadline=time.monotonic()+120
    while True:
        check()
        try: return q.get(timeout=.1)
        except queue.Empty:
            if time.monotonic()>deadline: raise TimeoutError('reply timeout')

def launch(member,sol,hashes):
    return subprocess.Popen([str(BINARY),'query-sol-owned-dialog',str(member),str(sol),*hashes],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
def answer(p,q):
    check(); p.stdin.write(json.dumps(q)+'\n'); p.stdin.flush(); raw=line(p)
    if not raw: raise RuntimeError('no response: '+p.stderr.read())
    return json.loads(raw)
def close(p):
    if p is not None:
        if p.poll() is None: p.kill()
        p.wait(timeout=10)
def owned(family,member,sol,hashes):
    check(); start=time.perf_counter(); p=None
    try:
        p=launch(member,sol,hashes)
        ready=line(p)
        if not ready: raise RuntimeError('not ready: '+p.stderr.read())
        assert json.loads(ready)=={'ready':True}; setup=time.perf_counter()-start
        questions=[]; answers=[]; timings=[]
        for i in range(4):
            t=time.perf_counter(); q=old.nextq(family,answers[-1] if answers else None); questions.append(q)
            answers.append(answer(p,q)); timings.append(time.perf_counter()-(start if i==0 else t))
        total=time.perf_counter()-start
        p.stdin.close(); p.wait(timeout=10); peak=lease.peak(p)
        if p.returncode: raise RuntimeError(p.stderr.read())
        p=None
        return {'questions':questions,'answers':answers,'replySeconds':timings,'setupSeconds':setup,'totalSeconds':total,'lifetimeSeconds':time.perf_counter()-start,'peakRssBytes':peak}
    finally: close(p)

def negative(family,member,sol,hashes,reference):
    result={}; a=SCRATCH/'mutable-member.toml'; b=SCRATCH/'mutable-solution.sol'
    for target in ('member','solution'):
        for op in ('replace','delete'):
            check(); shutil.copyfile(member,a); shutil.copyfile(sol,b); p=None
            try:
                p=launch(a,b,hashes); assert json.loads(line(p))=={'ready':True}
                path=a if target=='member' else b
                if op=='delete': path.unlink()
                else:
                    replacement=SCRATCH/'replacement.tmp'; replacement.write_bytes(b'wrong source bytes'); os.replace(replacement,path)
                replies=[]
                for q in reference['questions']: replies.append(answer(p,q))
                assert replies==reference['answers']
                p.stdin.close(); p.wait(timeout=10); assert p.returncode==0
                result[target+'_'+op]={'answersExact':True,'exit':p.returncode}
            finally: close(p)
    for index,target in enumerate(('member','solution')):
        check(); wrong=list(hashes); wrong[index]='0'*64
        p=launch(member,sol,wrong)
        try:
            out,err=p.communicate(timeout=120)
            assert p.returncode!=0 and not out and target+' digest mismatch' in err
            result[target+'_wrong_digest']={'exit':p.returncode,'stdoutEmpty':not out,'stderr':err.strip()}
        finally: close(p)
    for target in ('member','solution'):
        check(); shutil.copyfile(member,a); shutil.copyfile(sol,b)
        path=a if target=='member' else b
        with path.open('ab') as f: f.write(b'wrong bytes')
        p=launch(a,b,hashes)
        try:
            out,err=p.communicate(timeout=120)
            assert p.returncode!=0 and not out and target+' digest mismatch' in err
            result[target+'_wrong_bytes']={'exit':p.returncode,'stdoutEmpty':not out,'stderr':err.strip()}
        finally: close(p)
    return result

def main():
    check(); assert os.name=='nt'; assert not (HERE/'results-windows.json').exists()
    process=psutil.Process(); assert 2 in process.cpu_affinity(); process.cpu_affinity([2])
    assert old.sha(CONTROL)==AUDIT['current_binary_sha256']
    report={'platform':platform.platform(),'cpuAffinity':process.cpu_affinity(),'sourceRevision':'65e899d9290f896b05257b071b07d91dea447e47','auditSha256':old.sha(old.AUDIT),'binarySha256':old.sha(BINARY),'controlSha256':old.sha(CONTROL),'driverSha256':old.sha(Path(__file__)),'stopSentinel':str(STOP),'cases':{}}
    for family in ('mono','rainbow'):
        check(); member,sol=inputs(family); hashes=trusted(family)
        # Stable inputs are independently checked against the prior audit, not an endpoint identity.
        assert (old.sha(member),old.sha(sol))==hashes
        rows=[]; negatives=None
        for k in range(-1,5):
            row={}
            for is_owned in ([False,True] if k%2==0 else [True,False]):
                if is_owned: row['owned']=owned(family,member,sol,hashes)
                else: row['oneshot']=lease.run_arm(CONTROL,family,member,sol,False)
            assert row['owned']['questions']==row['oneshot']['questions'] and row['owned']['answers']==row['oneshot']['answers']
            if k==-1: negatives=negative(family,member,sol,hashes,row['oneshot'])
            else: rows.append(row)
        total=median(r['owned']['totalSeconds'] for r in rows)/median(r['oneshot']['totalSeconds'] for r in rows)
        peak=median(r['owned']['peakRssBytes'] for r in rows)/median(r['oneshot']['peakRssBytes'] for r in rows)
        # Store complete one-shot answers once, then per-pair hashes and numerical data.
        reference=rows[0]['oneshot']['answers']
        for row in rows:
            for arm in ('owned','oneshot'):
                x=row[arm]; x['answerSha256']=[digest_bytes(canon(a)) for a in x.pop('answers')]
        report['cases'][family]={'trustedMemberSha256':hashes[0],'trustedSolutionSha256':hashes[1],'negativeTests':negatives,'referenceAnswers':reference,'pairs':rows,'medianTotalRatio':total,'medianPeakRatio':peak,'gatePass':total<=.8 and peak<=1.1}
        print(family,'wall',total,'peak',peak,'pass',total<=.8 and peak<=1.1,flush=True)
    (HERE/'results-windows.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf8')
if __name__=='__main__': main()
