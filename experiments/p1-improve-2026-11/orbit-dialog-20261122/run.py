"""Build a pinned helper patch and measure genuine dependent dialogs locally."""
import hashlib, json, os, platform, queue, shutil, subprocess, sys, threading, time
from pathlib import Path
from statistics import median
import psutil

ROOT = Path.cwd()
HERE = Path(__file__).resolve().parent
SCRATCH = ROOT / 'runs/p1-wave4-dialog'
BASE = ROOT / 'experiments/p1-improve-2026-11/orbit-profile-transfer-20261122/transfer.rs'
AUDIT = ROOT / 'experiments/p1-improve-2026-11/orbit-path-lookup-20261122/results-windows.json'
INPUTS = ROOT / 'runs/p1-round2-orbit-transfer'
LOG = ROOT / 'runs/p1-round2-orbits/cargo-stock.jsonl'
STOP = ROOT / 'runs/p1-continuation/stop'
DRAWS = {'mono':['2s4d','2c5d','5s4h','2h4s'], 'rainbow':['2s4c','4d2c','5s4h','2h4s']}

def sha(p):
    with open(p, 'rb') as f: return hashlib.file_digest(f, 'sha256').hexdigest()
def stop():
    if STOP.exists(): raise RuntimeError('stop marker present')
def build():
    audit = json.loads(AUDIT.read_text())
    assert sha(BASE) == audit['current_helper_source_sha256']
    text = BASE.read_text(encoding='utf8')
    audit_path = (ROOT/'experiments/p1-improve-2026-11/orbit-path-lookup-20261122/audit.rs').as_posix()
    text = text.replace('../orbit-path-lookup-20261122/audit.rs', audit_path)
    needle = '        if mode == "query-sol" {'
    assert text.count(needle) == 1
    patch = r'''
        if mode == "query-sol-dialog" {
            use std::io::{BufRead, Write, Read};
            use sha2::{Digest, Sha256};
            ensure!(argv.len() == 3, "usage: query-sol-dialog MEMBER SOL");
            let member = Path::new(&argv[1]);
            let sol = Path::new(&argv[2]);
            let digest = |p: &Path| -> Result<Vec<u8>> {
                let mut f = std::fs::File::open(p)?;
                let mut h = Sha256::new();
                let mut buf = [0u8; 65536];
                loop { let n = f.read(&mut buf)?; if n == 0 { break; } h.update(&buf[..n]); }
                Ok(h.finalize().to_vec())
            };
            let before = (digest(member)?, digest(sol)?);
            let (q, _, _) = PackedQuery::open(member, sol)?;
            ensure!(before == (digest(member)?, digest(sol)?), "binding changed while opening");
            let stdin = std::io::stdin();
            let mut stdout = std::io::stdout().lock();
            for line in stdin.lock().lines() {
                let row: Value = serde_json::from_str(&line?)?;
                ensure!(before == (digest(member)?, digest(sol)?), "binding changed");
                ensure!(row.as_object().is_some_and(|o| o.len()==3), "invalid request");
                let history = row["history"].as_str().context("history")?;
                let combo = row["combo"].as_str().context("combo")?;
                let seat = row["seat"].as_u64().filter(|x| *x <= 1).context("seat")?;
                let answer = q.answer(history, combo, Some(seat as usize))?;
                ensure!(before == (digest(member)?, digest(sol)?), "binding changed during query");
                writeln!(stdout, "{}", serde_json::to_string(&answer)?)?;
                stdout.flush()?;
            }
            return Ok(());
        }
'''
    text = text.replace(needle, patch + needle)
    source = SCRATCH/'transfer-dialog.rs'; source.write_text(text, encoding='utf8')
    deps = {}; exe = None
    for line in LOG.read_text(encoding='utf8').splitlines():
        row = json.loads(line)
        if row.get('reason') != 'compiler-artifact': continue
        name = row['target']['name']
        if name == 'solvers': exe = Path(row['executable'])
        for f in row['filenames']:
            if f.endswith('.rlib'): deps[name] = f
    names = ['anyhow','hu_engine','hu_postflop','nlh','rayon','serde_json','spot','toml_edit','sha2']
    binary = SCRATCH/('dialog.exe' if os.name == 'nt' else 'dialog')
    cmd = ['rustc','--edition=2024','-C','opt-level=3','-C','lto=thin','-C','codegen-units=1','-L',f'dependency={exe.parent / "deps"}']
    for name in names: cmd += ['--extern', f'{name}={deps[name]}']
    subprocess.run([*cmd,str(source),'-o',str(binary)], check=True, timeout=180)
    return binary

class Monitor:
    def __init__(self, p):
        self.p=p; self.peak=0; self.done=False
        self.t=threading.Thread(target=self.sample, daemon=True); self.t.start()
    def sample(self):
        p=psutil.Process(self.p.pid)
        while not self.done:
            try: self.peak=max(self.peak,p.memory_info().rss)
            except psutil.Error: break
            time.sleep(.001)
    def close(self): self.done=True; self.t.join()

def readline(p):
    result=queue.Queue()
    threading.Thread(target=lambda: result.put(p.stdout.readline()),daemon=True).start()
    try: return result.get(timeout=120)
    except queue.Empty: raise TimeoutError('dialog reply timed out')

def nextq(family, previous):
    if previous is None: draw=DRAWS[family][0]
    else: draw=DRAWS[family][int(previous['probabilities'][0]*1000000)%4]
    return {'history':f'xx[{draw[:2]}]xx[{draw[2:]}]', 'combo':'QcQd', 'seat':0}

def run_arm(binary, family, member, sol, retained):
    stop(); start=time.perf_counter(); proc=None; mon=None; answers=[]; times=[]; peaks=[]; questions=[]
    try:
        if retained:
            proc=subprocess.Popen([str(binary),'query-sol-dialog',str(member),str(sol)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
            mon=Monitor(proc)
        for i in range(4):
            stop(); q=nextq(family, answers[-1] if answers else None); questions.append(q)
            t=time.perf_counter()
            if retained:
                proc.stdin.write(json.dumps(q)+'\n'); proc.stdin.flush()
                line=readline(proc)
                if not line: raise RuntimeError('dialog exited: '+proc.stderr.read())
                answer=json.loads(line)
            else:
                proc=subprocess.Popen([str(binary),'query-sol',str(member),str(sol),q['history'],q['combo'],str(q['seat'])],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                mon=Monitor(proc)
                out,err=proc.communicate(timeout=120)
                mon.close(); peaks.append(mon.peak); mon=None
                if proc.returncode: raise RuntimeError(err)
                answer=json.loads(out); proc=None
            times.append(time.perf_counter() - (start if i==0 else t)); answers.append(answer)
        total=time.perf_counter()-start
        if retained:
            proc.stdin.close(); proc.wait(timeout=10)
            if proc.returncode: raise RuntimeError(proc.stderr.read())
            mon.close(); peaks.append(mon.peak); mon=None
            lifetime=time.perf_counter()-start; proc=None
        else: lifetime=total
        return {'questions':questions,'answers':answers,'replySeconds':times,'totalSeconds':total,'lifetimeSeconds':lifetime,'peakRssBytes':max(peaks)}
    finally:
        if proc is not None:
            if proc.poll() is None: proc.kill()
            proc.wait(timeout=10)
        if mon: mon.close()

def stale_test(binary, member, sol):
    copy_member=SCRATCH/'stale.toml'; copy_sol=SCRATCH/'stale.sol'
    result={}
    for mode in ('member','replacement'):
        shutil.copyfile(member, copy_member); shutil.copyfile(sol, copy_sol)
        p=subprocess.Popen([str(binary),'query-sol-dialog',str(copy_member),str(copy_sol)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
        try:
            q={'history':'xx[2s]xx[4d]','combo':'QcQd','seat':0}
            p.stdin.write(json.dumps(q)+'\n'); p.stdin.flush(); assert json.loads(readline(p))
            if mode=='member':
                with copy_member.open('a') as f: f.write('\n# changed\n')
            else:
                replacement=SCRATCH/'replacement.sol'; shutil.copyfile(copy_sol,replacement)
                with replacement.open('r+b') as f:
                    f.seek(-1,2); byte=f.read(1); f.seek(-1,2); f.write(bytes([byte[0]^1]))
                try:
                    os.replace(replacement,copy_sol)
                    result['solutionReplacement'] = 'replaced'
                except PermissionError as error:
                    result['solutionReplacement'] = f'OS refused replacement: {error}'
                    replacement.unlink()
                    replacement=SCRATCH/'replacement.toml'
                    shutil.copyfile(copy_member,replacement)
                    with replacement.open('a') as f: f.write('\n# replacement\n')
                    os.replace(replacement,copy_member)
            p.stdin.write(json.dumps(q)+'\n'); p.stdin.flush()
            assert readline(p)==''
            p.wait(timeout=10); err=p.stderr.read(); assert p.returncode and 'binding changed' in err
            result[mode]={'returncode':p.returncode,'stderr':err.strip(),'noAnswer':True}
        finally:
            if p.poll() is None: p.kill()
            p.wait(timeout=10)
    copy_member.unlink(); copy_sol.unlink()
    return result

def main():
    stop(); SCRATCH.mkdir(exist_ok=True,parents=True)
    output=HERE/'results-windows.json'
    if output.exists(): raise FileExistsError(output)
    process=psutil.Process(); allowed=process.cpu_affinity(); cpu=2 if 2 in allowed else None
    if cpu is not None: process.cpu_affinity([cpu])
    binary=build(); audit=json.loads(AUDIT.read_text()); previous=ROOT/'runs/p1-round2-orbit-path/local-final/current/transfer.exe'
    assert sha(previous)==audit['current_binary_sha256']
    report={'protocolSha256':sha(HERE/'protocol.md'),'driverSha256':sha(Path(__file__)),'baseSourceSha256':sha(BASE),'auditSha256':sha(AUDIT),'binarySha256':sha(binary),'oneShotBinarySha256':sha(previous),'platform':platform.platform(),'cpuAffinity':process.cpu_affinity(),'requestedCpu2Available':cpu is not None,'rssSamplingMs':1,'cases':{}}
    mono=INPUTS/'mono-150-f32'; report['staleTests']=stale_test(binary,mono/'1.toml',mono/'0/solution.sol')
    for family in ('mono','rainbow'):
        folder=INPUTS/(family+'-150-f32'); member=folder/'1.toml'; sol=folder/'0/solution.sol'
        proof=audit['literal_cases'][family+'_150_f32']
        assert sha(sol)==proof['inputs']['source_sol']['sha256'] and sha(member)==proof['inputs']['member_config']['sha256']
        rows=[]
        for k in range(-1,5):
            row={}
            for retained in ([False,True] if k%2==0 else [True,False]):
                row['retained' if retained else 'oneshot']=run_arm(binary if retained else previous,family,member,sol,retained)
            assert row['retained']['questions']==row['oneshot']['questions'] and row['retained']['answers']==row['oneshot']['answers']
            if k>=0: rows.append(row)
        report['cases'][family]={'memberSha256':sha(member),'solutionSha256':sha(sol),'sourceConfigSha256':sha(folder/'0.toml'),'pairs':rows,'medianTotalRatio':median(r['retained']['totalSeconds'] for r in rows)/median(r['oneshot']['totalSeconds'] for r in rows),'medianPeakRatio':median(r['retained']['peakRssBytes'] for r in rows)/median(r['oneshot']['peakRssBytes'] for r in rows)}
        print(family,report['cases'][family]['medianTotalRatio'],report['cases'][family]['medianPeakRatio'],flush=True)
    output.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf8')
if __name__=='__main__': main()
