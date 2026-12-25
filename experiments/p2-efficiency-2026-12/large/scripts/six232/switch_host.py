"""Large t7500 switch study. Launch only after the immutably staged base passes verification."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tarfile
import time
import tomllib
import archive_run as ar
import host as h
import storage
import switch_store as st

S=h.HERE.parent
WORK=h.D/'late-switch'
D=h.ROOT/'study234'
OUT=st.OUT
PUBLIC=st.PUBLIC
DATES=(7625,7750,8000)


def pack():
    assert not (OUT/'plan.json').exists()
    D.mkdir(exist_ok=True)
    src=D/'engine'
    sp.run([sys.executable,'-B',S/'switch_engine.py',src],check=True)
    inputs=h.load(st.ORIGINAL/'inputs.json')
    assert h.sha(st.ORIGINAL/'data.tar.zst')==inputs['data.tar.zst']
    assert tomllib.loads((st.ORIGINAL/'input.toml').read_text())['tree']==tomllib.loads((st.BASE/'run.toml').read_text())['tree']
    with tarfile.open(D/'src.tar.gz','w:gz',compresslevel=2) as arx:
        arx.add(src,'engine');arx.add(WORK/'priority.txt','priority.txt')
        arx.add(st.ORIGINAL/'payload.sha256','payload.sha256')
        for n in ('trace_batch.py','switch_guest.py'):arx.add(h.HERE/n,n)
    for n in ('switch_prepare.sh','interruption.py'):shutil.copyfile(h.HERE/n,D/n)
    shutil.copyfile(st.ORIGINAL/'data.tar.zst',D/'data.tar.zst')
    h.save(OUT/'payload.json',{n:h.sha(D/n) for n in ('src.tar.gz','data.tar.zst','interruption.py','switch_prepare.sh')})
    print('PACKED',h.sha(D/'src.tar.gz'),flush=True)


def configure():
    storage.storage() # Resolve the existing lifecycle-controlled prefix before redirecting state.
    h.D=D;h.PLAN=OUT/'plan.json';h.VAULT=OUT
    h.HOURS=st.HOURS;h.BUDGET=st.CAP;h.BIDS={'m8a.8xlarge':st.BID}
    h.RECOVERY_CAP=st.BID;h.RECOVERY_TYPES=tuple(h.BIDS)
    h.RESERVE=0;h.TRANSFER=st.ALLOWANCES['transfer'];h.TRACE_RESERVE=st.ALLOWANCES['s3'];h.ANALYSIS_RESERVE=0


def deploy(plan,vm):
    for _ in range(30):
        r=sp.run(h.ssh(vm,'true',trust=True),capture_output=True,timeout=18)
        if r.returncode==0:break
        if b'REMOTE HOST IDENTIFICATION' in r.stderr:raise RuntimeError('guest identity changed')
        time.sleep(4)
    else:raise RuntimeError('SSH not ready')
    for n in ('src.tar.gz','data.tar.zst','switch_prepare.sh'):h.push(vm,n)
    h.remote(vm,'set -e; cloud-init status --wait || test $? = 2; systemctl is-active large-deadline.timer',timeout=360)
    docs=st.signed(plan['name'])
    sp.run(h.ssh(vm,'umask 077; cat > upload.json'),input=json.dumps(docs).encode(),timeout=120,check=True)
    h.install_notice(vm)
    fresh='fresh' if vm['fresh'] else 'restore'
    args=f"{plan['volume']} {plan['name']} {int(plan['limit']-600)} {vm['price']} {fresh}"
    h.remote(vm,"sudo systemd-run --unit=large-worker --uid=ubuntu --working-directory=/home/ubuntu --setenv=HOME=/home/ubuntu /bin/bash -c 'bash switch_prepare.sh "+args+" > prepare.log 2>&1'")
    vm['staged']=time.time();h.save(h.PLAN,plan)
    print('STAGED',vm['zone'],vm['machine'],vm['price'],flush=True)


def proof(plan,vm,a,t):
    d=OUT/a;n=f'proof-{t}.json'
    if (d/n).exists():return
    ar.fetch(vm,a,[n],d/'pending')
    doc=h.load(d/'pending'/n)
    assert (doc['arm'],doc['phase'],doc['t'])==(a,2,t) and doc['bytes']>8*1024**3
    assert 1<=len(doc['parts'])<=st.LIMIT and sum(p['size'] for p in doc['parts'])==doc['size']
    c,bucket=storage.storage()
    def check(item):
        i,p=item;assert p['key']==st.key(plan['name'],f'{a}/{t}/{i}')
        info=c.head_object(Bucket=bucket,Key=p['key'])
        assert info['ETag'].strip('"')==p['md5'] and info['ContentLength']==p['size'] and info.get('ServerSideEncryption')
        return info['Expiration']
    with ThreadPoolExecutor(max_workers=6) as pool:doc['expiry']=sorted(set(pool.map(check,enumerate(doc['parts']))))
    h.save(d/n,doc);print('CHECKPOINT',a,t,doc['size'],doc['expiry'],flush=True)


def sync(plan,vm,state):
    for a,p in state['arms'].items():
        d=PUBLIC/a;local=OUT/a
        status=h.load(d/'status.json')
        if status['saved']!=p['saved'] or (status['state']=='done')!=bool(p.get('done')):
            sp.run([sys.executable,'-B',S/'switch_metrics.py','--root',PUBLIC],check=True)
        if p['through']>7500 and not (d/'tree.json').exists():
            ar.fetch(vm,f'{a}/monitor',['tree.json','focus.json'],d)
            assert h.sha(d/'tree.json')==h.sha(PUBLIC.parent/'tree.json')
        for t in range(7525,p['through']+1,25):
            if (local/f'published-{t}.json').exists():continue
            names=[f'range-{t}.bin']
            if t in DATES:names.extend([f'avg-{t}.f64',f'values-{t}.bin',f'eval-{t}.json'])
            hashes=ar.fetch(vm,f'{a}/monitor',names,d)
            trace=f'trace-{t}.json';ar.fetch(vm,f'{a}/monitor',[trace],local)
            r=h.load(local/trace);assert r['tree']==h.sha(d/'tree.json') and r['key']==st.key(plan['name'],f'{a}/trace/{t}')
            c,b=storage.storage();head=c.head_object(Bucket=b,Key=r['key'])
            assert head.get('Expiration') and head['ContentLength']==r['size'] and head['ETag'].strip('"')==r['md5']
            if t in DATES:
                meta=h.load(d/f'eval-{t}.json');assert meta['formal'] and meta['boards']==1024
                print('FORMAL',a,t,meta,flush=True)
                sp.run([sys.executable,'-B',S/'switch_physical.py',PUBLIC],check=True)
            sp.run([sys.executable,'-B',S/'switch_metrics.py','--root',PUBLIC],check=True)
            h.save(local/f'published-{t}.json',hashes)
        for t in (7750,8000):
            if p['archived']>=t:proof(plan,vm,a,t)
        if p.get('done') and not (local/'verified.json').exists():
            hashes=ar.fetch(vm,f'{a}/active',[*ar.FILES,'proof.json'],local/'active')
            hashes.pop('proof.json');assert hashes==h.load(local/'active/proof.json')
            assert tomllib.loads((local/'active/run.toml').read_text())['tree']==tomllib.loads((st.BASE/'run.toml').read_text())['tree']
            assert h.load(local/'active/run.json')['evaluation']['nash_conv']==h.load(d/'eval-8000.json')['nash']
            h.save(local/'verified.json',hashes)


def monitor(plan,vm):
    last=None;errors=0
    while time.time()<plan['limit']-300:
        try:
            raw=h.remote(vm,'printf "WORKER:%s\\n" "$(systemctl show large-worker --value -p ActiveState)"; test ! -f /mnt/large/worker.json || cat /mnt/large/worker.json')
            label,_,body=raw.split(b'WORKER:',1)[1].partition(b'\n')
            s=json.loads(body) if body else dict(state='build',arms={},pilot={})
            s.update(machine=vm['machine'],zone=vm['zone'],spot=vm['price'],deadline=plan['limit']-300)
            h.save(PUBLIC/'live.json',s)
            key=s['state'],s.get('arm'),s.get('t',0)//25,len(s['pilot'])
            if last!=key:
                print('LIVE',key,s.get('t'),{a:r['seconds'] for a,r in s['pilot'].items()},s.get('estimate'),flush=True);last=key
            if s['state']=='error' or (label.strip() not in (b'active',b'activating',b'reloading') and s['state']!='done'):
                raise ValueError(f"worker stopped: {label!r} {s['state']}, inspect private guest logs")
            sync(plan,vm,s)
            if s['state']=='done':return True
            errors=0
        except (sp.SubprocessError,RuntimeError,ConnectionError) as exc:
            if h.instance(vm)['State']['Name'] in ('shutting-down','terminated'):return False
            errors+=1
            if errors>=4:raise
            print('CONNECTION',type(exc).__name__,flush=True)
        time.sleep(16)
    raise TimeoutError('guest deadline')


def retire(plan,vm,finished):
    ec=h.regional(vm['zone']);instance=h.instance(vm)
    assert h.tags(plan,'instance')[0]['Tags'][0] in instance['Tags']
    if finished:
        assert all((OUT/a/'verified.json').exists() and (OUT/a/'proof-8000.json').exists() for a in 'ABC')
        ar.fetch(vm,'.',['release.sha256','solvers','admission.json','worker.log'],OUT)
        if instance['State']['Name']=='running':ec.terminate_instances(InstanceIds=[vm['id']])
    h.wait_for('instance_terminated',vm);vm['ended']=time.time()
    ec.get_waiter('volume_available').wait(VolumeIds=[plan['volume']])
    if not finished:
        vm['interrupted']=True;plan['phase']='ready';h.save(h.PLAN,plan);return
    disk=h.data_volume(plan);assert not disk['Attachments'] and disk['State']=='available'
    ec.delete_volume(VolumeId=plan['volume']);plan['released']=time.time()
    ec.delete_security_group(GroupId=plan['sg']);ec.delete_key_pair(KeyName=plan['name'])
    plan.update(phase='archived',total_upper=plan['prior']+sum(st.ALLOWANCES.values())-st.ALLOWANCES['spot_ebs_ipv4']+(plan['released']-plan['start'])*(st.BID+.045)/3600)
    h.save(h.PLAN,plan);print('RELEASED',plan['total_upper'],flush=True)


def run():
    b=st.init();configure()
    import fleet
    assert h.KEY.is_file() and h.load(OUT/'base.json')['proof']==st.PROOF
    assert all(h.sha(D/k)==v for k,v in h.load(OUT/'payload.json').items())
    plan=h.load(h.PLAN) if h.PLAN.exists() else dict(name=b['name'],prior=b['prior'],phase='ready',attempts=[])
    assert plan['name']==b['name'] and h.ceiling(plan)<st.CAP and not plan.get('pending')
    while plan['phase'] not in ('archived','finished'):
        if plan['attempts'] and not plan['attempts'][-1].get('ended'):
            vm=plan['attempts'][-1]
            if h.instance(vm)['State']['Name'] in ('shutting-down','terminated'):
                retire(plan,vm,False);continue
        else:
            if 'limit' in plan and time.time()>plan['limit']-(3600 if plan['attempts'] else 11000):raise TimeoutError('admission window closed')
            try:vm=h.boot(plan)
            except fleet.NoCapacity:
                print('NO CAPACITY',flush=True);time.sleep(120);continue
        if not vm.get('staged'):deploy(plan,vm)
        retire(plan,vm,monitor(plan,vm))
    if plan['phase']=='archived':
        from switch_recover import recover
        recover(plan);plan['phase']='finished';h.save(h.PLAN,plan)
        print('FINISHED',plan['total_upper'],flush=True)


if __name__=='__main__':
    if not __debug__:raise RuntimeError('checks required')
    if sys.argv[1:]==['pack']:pack()
    elif sys.argv[1:]==['run']:run()
    else:raise SystemExit('pack | run')
