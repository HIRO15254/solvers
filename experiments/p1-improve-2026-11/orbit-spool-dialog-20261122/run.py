"""Authenticated Windows spool comparison, including cleanup and negative paths."""
import hashlib, importlib.util, json, os, platform, subprocess
from pathlib import Path
from statistics import median
import psutil
R=Path.cwd(); H=Path(__file__).resolve().parent; S=R/'runs/p1-wave6-spool'; D=S/'temp'; STOP=R/'runs/p1-continuation/stop'
base=R/'experiments/p1-improve-2026-11/orbit-owned-dialog-20261122/run.py'
spec=importlib.util.spec_from_file_location('owned',base); mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
old=mod.old; lease=mod.lease
prior=json.loads((base.parent/'results-windows.json').read_text(encoding='utf8'))
def check():
    if STOP.exists(): raise RuntimeError('stop marker present')
def empty():
    files=list(D.iterdir()); assert not files, files

def launch(member,sol,hashes):
    check(); empty(); env=os.environ.copy(); env['SPOOL_DIR']=str(D)
    return subprocess.Popen([str(S/'spool.exe'),'query-sol-owned-dialog',str(member),str(sol),*hashes],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1,env=env)
original_close=mod.close
def close(p):
    original_close(p); empty()
mod.launch=launch; mod.close=close; mod.SCRATCH=S

def main():
    check(); assert os.name=='nt'; assert not (H/'results-windows.json').exists(); D.mkdir(exist_ok=False)
    process=psutil.Process(); assert 2 in process.cpu_affinity(); process.cpu_affinity([2])
    assert old.sha(mod.CONTROL)==mod.AUDIT['current_binary_sha256']
    assert old.sha(base.parent/'results-windows.json')=='bac622908fb5635a86e57854e307c07cc46567a968a94e5e087933a3e4947563'
    report={'platform':platform.platform(),'cpuAffinity':process.cpu_affinity(),'binarySha256':old.sha(S/'spool.exe'),'controlSha256':old.sha(mod.CONTROL),'priorResultsSha256':old.sha(base.parent/'results-windows.json'),'buildSha256':old.sha(H/'build.py'),'runnerSha256':old.sha(Path(__file__)),'cases':{}}
    for family in ('mono','rainbow'):
        check(); member,sol=mod.inputs(family); hashes=mod.trusted(family)
        assert (old.sha(member),old.sha(sol))==hashes
        rows=[]; negatives=None
        for k in range(-1,5):
            pair={}
            for spool in ([False,True] if k%2==0 else [True,False]):
                check()
                if spool: pair['spool']=mod.owned(family,member,sol,hashes); empty()
                else: pair['oneshot']=lease.run_arm(mod.CONTROL,family,member,sol,False)
            assert pair['spool']['questions']==pair['oneshot']['questions']
            assert pair['spool']['answers']==pair['oneshot']['answers']==prior['cases'][family]['referenceAnswers']
            if k==-1: negatives=mod.negative(family,member,sol,hashes,pair['oneshot']); empty()
            else: rows.append(pair)
        t=median(x['spool']['lifetimeSeconds'] for x in rows)/median(x['oneshot']['lifetimeSeconds'] for x in rows)
        peak=median(x['spool']['peakRssBytes'] for x in rows)/median(x['oneshot']['peakRssBytes'] for x in rows)
        reference=rows[0]['oneshot']['answers']
        for row in rows:
            for arm in ('spool','oneshot'):
                x=row[arm]; x['answerSha256']=[hashlib.sha256(mod.canon(a)).hexdigest() for a in x.pop('answers')]
        report['cases'][family]={'memberBytes':member.stat().st_size,'solutionBytes':sol.stat().st_size,'peakTemporaryFileBytes':sol.stat().st_size,'temporaryFileMeasurement':'exact monotonic bytes written to one file; no truncation','negativeTests':negatives,'referenceAnswers':reference,'pairs':rows,'medianLifetimeRatio':t,'medianPeakRatio':peak,'gatePass':t<=.8 and peak<=1.1}
        print(family, 'lifetime ratio',t,'peak ratio',peak,'pass',t<=.8 and peak<=1.1,flush=True)
    empty(); D.rmdir()
    (H/'results-windows.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf8')
if __name__=='__main__': main()
