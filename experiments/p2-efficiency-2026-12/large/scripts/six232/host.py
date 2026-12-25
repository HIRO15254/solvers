"""Single encrypted Spot run. Deny admission outside the cumulative $70 envelope."""
import datetime as dt
import hashlib
from functools import lru_cache
import ipaddress
import json
import os
from pathlib import Path
import secrets
import subprocess as sp
import tarfile
import time
from urllib.request import urlopen
import boto3
import zstandard

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[4]
ROOT=PROJECT/'runs/large'
D=ROOT/'study232'
VAULT=Path('E:/Solvers/large-6max/study232')
PUBLIC=ROOT/'public/six-232'
PREVIOUS=VAULT/'plan.json'
PLAN=VAULT/'m8a-plan.json'
REGION='eu-north-1'
BIDS={'m8a.8xlarge':.35,'m8a.16xlarge':.71}
RECOVERY_TYPES=tuple(BIDS)
RECOVERY_CAP=max(BIDS.values())
HOURS=16
RESERVE=6.75
TRANSFER=3.20
BUDGET=70
TRACE_RESERVE=1.25  # 108 GiB uncompressed, 7 days plus lifecycle rounding and requests.
ANALYSIS_RESERVE=2.00
SESSION=boto3.Session(region_name=REGION,profile_name='solvers-spot')
SSH=str(Path(os.environ['ProgramFiles'])/'Git/usr/bin/ssh.exe')
KEY=ROOT/'large.key'
CACHE=Path(os.environ['LOCALAPPDATA'])/'solvers'


def load(p):return json.loads(p.read_bytes())


def sha(p):
    with p.open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()

def save(p,obj):
    tmp=p.with_suffix('.writing')
    tmp.write_text(json.dumps(obj,indent=1,ensure_ascii=False),encoding='utf8')
    tmp.replace(p)


def pack():
    import shutil
    assert not PLAN.exists() and KEY.is_file()
    VAULT.mkdir(parents=True,exist_ok=True)
    assert shutil.disk_usage(VAULT).free>45*1024**3 and shutil.disk_usage(ROOT).free>5*1024**3
    for name in ('prepare.sh','interruption.py','worker.py','trace_batch.py'):
        shutil.copyfile(HERE/name,D/name)
    shutil.copyfile(ROOT/'study223/input.toml',D/'input.toml')
    sk=[(D/n,n) for n in ['worker.py','input.toml']]
    for x in ['ehs2/v2-f128-t128-r128.postcard','p2-trunk/t2-v1.bin','p2-trunk/t2-ranks-v1.bin','p2-trunk/t3-disjoint-v1-n4096-seed0.bin']:
        sk.append((CACHE/x,'cache/'+x))
    (D/'payload.sha256').write_bytes(''.join(f'{sha(p)}  {n}\n'for p,n in sk).encode())
    assert (D/'payload.sha256').read_bytes().splitlines()[1:]==(ROOT/'study223/payload.sha256').read_bytes().splitlines()[1:]
    with (D/'data.tar.zst').open('wb')as f,zstandard.ZstdCompressor(level=1).stream_writer(f)as z,tarfile.open(fileobj=z,mode='w|')as bundle:
        for p,n in sk:bundle.add(p,n)
    binary=ROOT/'study233/solvers'
    report=load(ROOT/'public/six-233/benchmark.json')
    if sha(binary)!=report['hashes']['binary'] or sha(D/'input.toml')!=load(VAULT/'inputs.json')['input.toml']:
        raise ValueError('benchmark binary or full solver input changed')
    with tarfile.open(D/'src.tar.gz','w:gz',compresslevel=2)as ar:
        ar.add(binary,'solvers')
        for n in ['prepare.sh','payload.sha256','trace_batch.py']:ar.add(D/n,n)
    for name in ['src.tar.gz','data.tar.zst','prepare.sh','interruption.py','input.toml','payload.sha256','worker.py','solvers.exe']:
        shutil.copyfile(D/name,VAULT/name)
    save(VAULT/'inputs.json',{name:sha(VAULT/name) for name in ('src.tar.gz','data.tar.zst','input.toml','solvers.exe','worker.py','trace_batch.py')})
    print('prepared',sha(D/'src.tar.gz'),(D/'data.tar.zst').stat().st_size,flush=True)


@lru_cache(maxsize=32)
def regional(zone):
    return SESSION.client('ec2',region_name=zone[:-1])


def current(zone,machine):
    history=regional(zone).describe_spot_price_history(InstanceTypes=[machine],AvailabilityZone=zone,ProductDescriptions=['Linux/UNIX'],StartTime=dt.datetime.now(dt.timezone.utc))['SpotPriceHistory']
    return float(max(history,key=lambda r:r['Timestamp'])['SpotPrice'])


def preflight(zone,machine,cap):
    EC2=regional(zone)
    price=current(zone,machine)
    if price>cap:raise RuntimeError('Spot price cap exceeded')
    used=EC2.describe_instances(Filters=[dict(Name='instance-state-name',Values=['running','pending','stopping','stopped']),dict(Name='instance-lifecycle',Values=['spot'])])['Reservations']
    quota=SESSION.client('service-quotas',region_name=zone[:-1]).get_service_quota(ServiceCode='ec2',QuotaCode='L-34B43A08')['Quota']['Value']
    if used or quota<32:raise RuntimeError('regional capacity or existing Spot')
    vpc,=EC2.describe_vpcs(Filters=[{'Name':'is-default','Values':['true']}])['Vpcs']
    subnet,=[s for s in EC2.describe_subnets(Filters=[dict(Name='availability-zone',Values=[zone]),dict(Name='default-for-az',Values=['true']),dict(Name='vpc-id',Values=[vpc['VpcId']])])['Subnets']if s['MapPublicIpOnLaunch'] and s['AvailableIpAddressCount']]
    ami=SESSION.client('ssm',region_name=zone[:-1]).get_parameter(Name='/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id')['Parameter']['Value']
    image,=EC2.describe_images(ImageIds=[ami],Owners=['099720109477'])['Images']
    assert image['State']=='available' and image['Architecture']=='x86_64'
    with urlopen('https://checkip.amazonaws.com/',timeout=10)as response:ip=ipaddress.IPv4Address(response.read().decode().strip())
    assert ip.is_global
    return price,vpc['VpcId'],subnet['SubnetId'],ami,image['RootDeviceName'],str(ip)+'/32'


def tags(plan,kind):return [{'ResourceType':kind,'Tags':[dict(Key='RunId',Value=plan['name'])]}]
def instance(vm):
    x=regional(vm['zone']).describe_instances(InstanceIds=[vm['id']])['Reservations'][0]['Instances'][0]
    assert x.get('InstanceLifecycle')=='spot' and x['InstanceType']==vm['machine']
    assert x['Placement']['AvailabilityZone']==vm['zone']
    return x


def data_volume(plan):
    vol,=regional(plan['zone']).describe_volumes(VolumeIds=[plan['volume']])['Volumes']
    assert vol['Encrypted'] and vol['Size']==48 and vol['AvailabilityZone']==plan['zone']
    assert tags(plan,'volume')[0]['Tags'][0] in vol['Tags']
    return vol


def ceiling(plan):
    return plan['prior']+RESERVE+TRANSFER+HOURS*(RECOVERY_CAP+.022)+.40+TRACE_RESERVE+ANALYSIS_RESERVE


def boot(plan):
    from fleet import select_pool,launch
    prev=plan['attempts']
    fresh=not prev
    assert not plan.get('pending') and plan['phase']=='ready' and ceiling(plan)<BUDGET
    if prev:
        assert prev[-1].get('interrupted') and data_volume(plan)['State']=='available'
        if time.time()>plan['limit']-3600 or len(prev)>=5:
            raise RuntimeError('recovery window closed')
    zone,machine=select_pool(None if fresh else plan['zone'])
    plan.update(zone=zone,machine=machine)
    cap=BIDS[machine]
    EC2=regional(zone)
    price,vpc,subnet,ami,root,cidr=preflight(zone,machine,cap)
    key=plan['name']
    if prev and (not KEY.is_file() or not (D/'src.tar.gz').is_file()):
        raise RuntimeError('missing recovery assets')
    if prev and 'sg' in plan:
        sg,=EC2.describe_security_groups(GroupIds=[plan['sg']])['SecurityGroups']
        if not any(rule.get('FromPort')==22 and any(x['CidrIp']==cidr for x in rule['IpRanges']) for rule in sg['IpPermissions']):
            raise RuntimeError('SSH source changed; do not launch')
    if 'sg' in plan and plan['access_region']!=zone[:-1]:
        raise RuntimeError('access resources belong to another region')
    if 'sg' not in plan:
        plan['access_region']=zone[:-1]
        if not plan.get('key_created'):
            EC2.import_key_pair(KeyName=key,PublicKeyMaterial=(ROOT/'large.key.pub').read_bytes(),TagSpecifications=tags(plan,'key-pair'))
            plan['key_created']=True;save(PLAN,plan)
        plan['sg']=EC2.create_security_group(GroupName=key,Description='Temporary solver SSH',VpcId=vpc,TagSpecifications=tags(plan,'security-group'))['GroupId'];save(PLAN,plan)
        EC2.authorize_security_group_ingress(GroupId=plan['sg'],IpPermissions=[dict(IpProtocol='tcp',FromPort=22,ToPort=22,IpRanges=[dict(CidrIp=cidr)])])
    if 'start' not in plan:
        plan['start']=time.time();plan['limit']=plan['start']+HOURS*3600;save(PLAN,plan)
    expiry=dt.datetime.fromtimestamp(plan['limit']-300,dt.timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
    maps=[dict(DeviceName=root,Ebs=dict(VolumeSize=16,VolumeType='gp3',Encrypted=True,DeleteOnTermination=True))]
    if fresh:maps.append(dict(DeviceName='/dev/sdf',Ebs=dict(VolumeSize=48,VolumeType='gp3',Encrypted=True,DeleteOnTermination=False)))
    bootstrap=f'''#!/bin/bash
set -eu
systemd-run --unit=large-deadline --on-calendar='{expiry}' /usr/sbin/poweroff
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=3 update -qq
apt-get -o Acquire::Retries=3 install -y -qq zstd
'''
    token=f'{key}-{len(prev)}-{secrets.token_hex(5)}'
    vm=dict(token=token,started=time.time(),machine=machine,zone=zone,cap=cap)
    launch(plan,vm,ami,vpc,bootstrap,maps,fresh)
    print('SPOT',len(prev),vm['zone'],vm['machine'],vm['price'],'hours left',(plan['limit']-time.time())/3600,flush=True)
    wait_for('instance_running',vm)
    i=instance(vm)
    vm['ip']=i['PublicIpAddress'];save(PLAN,plan)
    if fresh:
        entry,=[m for m in i['BlockDeviceMappings']if m['DeviceName']=='/dev/sdf']
        assert not entry['Ebs']['DeleteOnTermination']
        plan['volume']=entry['Ebs']['VolumeId'];save(PLAN,plan)
    else:
        EC2.attach_volume(VolumeId=plan['volume'],InstanceId=vm['id'],Device='/dev/sdf')
        EC2.get_waiter('volume_in_use').wait(VolumeIds=[plan['volume']],WaiterConfig=dict(Delay=4,MaxAttempts=30))
    volume=data_volume(plan);assert volume['State']=='in-use' and volume['Attachments'][0]['InstanceId']==vm['id']
    assert not volume['Attachments'][0]['DeleteOnTermination']
    print('encrypted gp3 48 GiB retained on termination',flush=True)
    return vm


def wait_for(event,vm):
    regional(vm['zone']).get_waiter(event).wait(InstanceIds=[vm['id']],WaiterConfig=dict(Delay=5,MaxAttempts=60))


def ssh(vm,cmd,trust=False):
    return [SSH,'-i',KEY.as_posix(),'-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking='+('accept-new' if trust else 'yes'),'-o','UserKnownHostsFile='+(D/(vm['token']+'.known')).as_posix(),'-o','ServerAliveInterval=15','-o','ServerAliveCountMax=3','-o','ConnectTimeout=10','ubuntu@'+vm['ip'],cmd]


def remote(vm,cmd,timeout=40,stdin=None):
    result=sp.run(ssh(vm,cmd),stdin=stdin,capture_output=True,timeout=timeout)
    if result.returncode:raise RuntimeError((result.returncode,result.stderr.decode(errors='replace')[-420:].replace(vm['ip'],'[guest]'),result.stdout.decode(errors='replace')[-280:]))
    return result.stdout


def push(vm,name):
    src=D/name
    with src.open('rb')as f:remote(vm,f'cat > {name} && echo "{sha(src)}  {name}" | sha256sum -c -',timeout=600,stdin=f)
    print('verified upload',name,src.stat().st_size,flush=True)


def install_notice(vm):
    push(vm,'interruption.py')
    remote(vm,"sudo install -d -m 700 -o ubuntu /run/large-notice && sudo systemd-run --unit=large-notice --uid=ubuntu --on-active=1s --on-unit-active=4s --timer-property=AccuracySec=1s /usr/bin/python3 /home/ubuntu/interruption.py && systemctl is-active large-notice.timer")


def deploy(plan,vm):
    for attempt in range(24):
        probe=sp.run(ssh(vm,'true',True),capture_output=True,timeout=20)
        if not probe.returncode:break
        if b'REMOTE HOST IDENTIFICATION' in probe.stderr:raise RuntimeError('host identity changed')
        time.sleep(4)
    else:raise RuntimeError('SSH not ready')
    fresh=len(plan['attempts'])==1 or vm.get('fresh',False)
    retry=not fresh and not (VAULT/'last-save.json').exists()
    push(vm,'src.tar.gz')
    if fresh or retry:push(vm,'data.tar.zst')
    remote(vm,'set -eo pipefail; cloud-init status --wait || test $? = 2; systemctl is-active large-deadline.timer; tar xzf src.tar.gz'+('; zstd -dqc data.tar.zst | tar xf -'if fresh or retry else ''),timeout=480)
    from storage import authorize
    push(vm,'prepare.sh')
    authorize(vm,'upload.json')
    mode='fresh' if fresh else 'retry' if retry else 'restore'
    deadline=int(plan['limit']-3600)
    cmd=f"sudo systemd-run --unit=large-worker --uid=ubuntu --working-directory=/home/ubuntu --setenv=HOME=/home/ubuntu /bin/bash -c 'bash prepare.sh {plan['volume']} {plan['name']} {mode} {deadline} > prepare.log 2>&1'"
    remote(vm,cmd)
    vm['staged']=time.time();save(PLAN,plan)
    install_notice(vm)
    print('STAGED worker and independent timer',flush=True)


def initialize():
    assert not PLAN.exists() and KEY.is_file()
    prev=load(PREVIOUS)
    assert prev['phase']=='discarded' and prev['released']
    assert not any((VAULT/n).exists() for n in ('through.json','uploaded.json','last-save.json','part500-run'))
    history=[load(f) for f in (ROOT/'study233').glob('guest-*.json')]
    assert all('id' not in r or r.get('end') for r in history)
    bench=sum((r['end']-r['start'])*(r['cap']+.03)/3600 for r in history if 'end' in r)
    plan=dict(name='six-'+secrets.token_hex(7),attempts=[],prior=prev['total_upper']+bench,phase='ready')
    assert ceiling(plan)<BUDGET
    save(VAULT/'budget.json',dict(cap=BUDGET,prior=plan['prior'],reserve=RESERVE,analysis=ANALYSIS_RESERVE,
                                  s3=TRACE_RESERVE,max_planned=ceiling(plan)))
    save(PLAN,plan)
    return plan
