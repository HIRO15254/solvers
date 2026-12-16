"""Rebuild the prior private clone with a handle-owned disk snapshot; Windows only."""
import os, pathlib, shutil, subprocess, time
import psutil
R=pathlib.Path.cwd(); S=R/'runs/p1-wave6-spool'; PREV=R/'runs/p1-wave5-owned'; STOP=R/'runs/p1-continuation/stop'
def check():
    if STOP.exists(): raise RuntimeError('stop marker present')
def command(args, **kw):
    check(); p=subprocess.Popen(args, **kw)
    try:
        while p.poll() is None:
            if STOP.exists():
                for c in psutil.Process(p.pid).children(recursive=True): c.kill()
                p.kill(); raise RuntimeError('stop marker present')
            time.sleep(.1)
    finally: p.wait()
    if p.returncode: raise RuntimeError(f'{args[0]} exited {p.returncode}')
check(); assert os.name=='nt'; assert not S.exists(); psutil.Process().cpu_affinity([2]); S.mkdir(parents=True)
# Previous checkout and target are inputs only; all modifications are private copies.
shutil.copytree(PREV/'checkout',S/'checkout'); shutil.copytree(PREV/'target',S/'target')
def replace(path, old, new):
    text=path.read_text(encoding='utf8'); assert text.count(old)==1, (path,old)
    path.write_text(text.replace(old,new),encoding='utf8',newline='\n')
sol=S/'checkout/crates/hu-postflop/src/sol.rs'
replace(sol, '    pub fn from_bytes(bytes: Vec<u8>) -> Result<Self, SolError> {\n        let len = bytes.len() as u64;\n        Self::from_reader(Box::new(std::io::Cursor::new(bytes)), len)\n    }', '    pub fn from_file(file: File) -> Result<Self, SolError> {\n        let len = file.metadata()?.len();\n        Self::from_reader(Box::new(file), len)\n    }')
artifact=S/'checkout/crates/hu-postflop/src/artifact.rs'
replace(artifact, 'pub fn load_sol_owned(bytes: Vec<u8>) -> Result<(LoadedSol, String)> {\n    let reader = SolReader::from_bytes(bytes)?;', 'pub fn load_sol_owned(file: std::fs::File) -> Result<(LoadedSol, String)> {\n    let reader = SolReader::from_file(file)?;')
helper=S/'checkout/owned-helper.rs'
replace(helper, '''            let member = std::fs::read(&argv[1])?;
            let solution = std::fs::read(&argv[2])?;''', '''            use std::io::{Read, Seek, SeekFrom};
            use std::os::windows::fs::OpenOptionsExt;
            let mut member = Vec::new();
            std::fs::File::open(&argv[1])?.take(1024 * 1024 + 1).read_to_end(&mut member)?;
            ensure!(member.len() <= 1024 * 1024, "member too large");
            let mut source = std::fs::File::open(&argv[2])?;
            let dir = std::env::var_os("SPOOL_DIR").context("SPOOL_DIR")?;
            let tmp = Path::new(&dir).join(format!("snapshot-{}.tmp", std::process::id()));
            let mut solution = std::fs::OpenOptions::new().read(true).write(true).create_new(true)
                .share_mode(0).custom_flags(0x04000000).open(tmp)?;
            let mut hash = Sha256::new(); let mut buf = [0u8; 65536];
            loop { let n = source.read(&mut buf)?; if n == 0 { break; }
                solution.write_all(&buf[..n])?; hash.update(&buf[..n]); }
            drop(source);
            solution.flush()?;
            let solution_hash = format!("{:x}", hash.finalize());
            solution.seek(SeekFrom::Start(0))?;''')
replace(helper, 'ensure!(format!("{:x}", Sha256::digest(&solution)) == expected_sol, "solution digest mismatch");', 'ensure!(solution_hash == expected_sol, "solution digest mismatch");')
env=os.environ.copy(); env['CARGO_TARGET_DIR']=str(S/'target'); env['CARGO_BUILD_JOBS']='2'
with (S/'build.jsonl').open('w',encoding='utf8') as out, (S/'build.err').open('w',encoding='utf8') as err:
    command(['cargo','build','--release','-p','cli','--message-format=json','-j','2'],cwd=S/'checkout',env=env,stdout=out,stderr=err)
import json
deps={}; exe=None
for line in (S/'build.jsonl').read_text(encoding='utf8').splitlines():
    row=json.loads(line)
    if row.get('reason')!='compiler-artifact': continue
    name=row['target']['name']
    if name=='solvers': exe=pathlib.Path(row['executable'])
    for f in row['filenames']:
        if f.endswith('.rlib'): deps[name]=f
assert exe
cmd=['rustc','--edition=2024','-C','opt-level=3','-C','lto=thin','-C','codegen-units=1','-L',f'dependency={exe.parent / "deps"}']
for name in ['anyhow','hu_engine','hu_postflop','nlh','rayon','serde_json','spot','toml_edit','sha2']:
    cmd+=['--extern',f'{name}={deps[name]}']
command([*cmd,str(helper),'-o',str(S/'spool.exe')],cwd=R)
