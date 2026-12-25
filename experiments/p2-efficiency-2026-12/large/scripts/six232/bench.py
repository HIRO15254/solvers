"""Study233: fixed-CPU comparison only. Same authenticated Study232 binary and PF tree."""
import base64
import concurrent.futures as cf
import hashlib
import json
import secrets
import sys
import tarfile
import time
import tomllib

from botocore.exceptions import ClientError
import host as h
import region_scan

D=h.ROOT/'study233'
MACHINES=tuple(f'{x}.8xlarge' for x in ('c5a','c6a','c6i','c7a','c7i','c8a','c8i','m8a','c6in'))
BID=1.40
MAX_GUESTS=30
SIZES=('m8a.4xlarge','m8a.12xlarge','m8a.16xlarge','m8a.24xlarge',
       'm7a.4xlarge','r7i.4xlarge','r8a.8xlarge','c7a.32xlarge','c8a.16xlarge',
       'c7i.16xlarge','c7i.24xlarge','c8i.16xlarge','c8i.24xlarge','c8i.32xlarge',
       'c7i-flex.16xlarge','c8i-flex.12xlarge','m7i-flex.12xlarge','c8id.16xlarge')


def cpus(machine):
    return int(machine.split('.')[1].removesuffix('xlarge'))*4


def prepare():
    p=h.load(h.PREVIOUS)
    if h.PLAN.exists():raise RuntimeError('benchmark budget already closed for M8a solve')
    if p['phase']!='discarded' or p['total_upper']+h.RESERVE+MAX_GUESTS*(BID+.03)*.30>h.BUDGET:
        raise ValueError('not admitted')
    src=h.VAULT/'input.toml'
    if h.sha(src)!='f435a2cf79597faab4575c811f3b5ae63a259560a4a90fa86688fe9b8586eaf8' or h.sha(D/'solvers')!='932c5b08b5fb5c86f5ff897ad14216902e514863ba22e869cec57adfa5ca8122':
        raise ValueError('different binary or input')
    text=src.read_text()
    for k,b,a in [('first_pass_iterations',500,1),('eval_boards',1024,32),('training_deals',2000000,160),('value_deals',4000,8),('flops',128,8)]:
        key=f'\n{k} = {b}\n'
        if text.count(key)!=1:raise ValueError(key)
        text=text.replace(key,f'\n{k} = {a}\n')
    if tomllib.loads(text)['tree']!=tomllib.loads(src.read_text())['tree']:raise ValueError('changed tree')
    (D/'bench.toml').write_bytes(text.encode())
    with tarfile.open(D/'job.tar.gz','w:gz',compresslevel=1) as ar:
        for name in ('solvers','bench.toml'):ar.add(D/name,name)
        ar.add(h.HERE/'time_guest.py','time_guest.py')
        for line in (h.VAULT/'payload.sha256').read_text().splitlines()[2:]:
            digest,name=line.split();f=h.CACHE/name.removeprefix('cache/')
            if h.sha(f)!=digest:raise ValueError('cache mismatch')
            ar.add(f,name)
    print('job',h.sha(D/'job.tar.gz'),flush=True)
    return p


def provision(p,r,machine):
    zone=r['zone'];ec=h.regional(zone)
    rate,vpc,_,ami,root,cidr=h.preflight(zone,machine,BID)
    name=p['name'];ctx={'name':name,'zone':zone,'ami':ami,'root':root,'vpc':vpc}
    path=D/f'{zone[:-1]}-access.json'
    if path.exists():
        prior=h.load(path)
        if not prior.get('released'):
            sg,=ec.describe_security_groups(GroupIds=[prior['sg']])['SecurityGroups']
            if not prior.get('key') or sg['GroupName']!=name or h.tags(p,'security-group')[0]['Tags'][0] not in sg['Tags']:
                raise ValueError('foreign resources')
            if not sg['IpPermissions']:
                ec.authorize_security_group_ingress(GroupId=prior['sg'],IpPermissions=[dict(IpProtocol='tcp',FromPort=22,ToPort=22,IpRanges=[dict(CidrIp=cidr)])])
            elif sg['IpPermissions']!=[dict(IpProtocol='tcp',FromPort=22,ToPort=22,IpRanges=[dict(CidrIp=cidr)],Ipv6Ranges=[],PrefixListIds=[],UserIdGroupPairs=[])]:
                raise ValueError('unexpected SSH access')
            ctx.update(key=True,sg=prior['sg'])
            return ctx
    h.save(path,ctx)
    try:
        ec.import_key_pair(KeyName=name,PublicKeyMaterial=(h.ROOT/'large.key.pub').read_bytes(),TagSpecifications=h.tags(p,'key-pair'))
        ctx['key']=True
        ctx['sg']=ec.create_security_group(GroupName=name,Description='Temporary solver SSH',VpcId=vpc,TagSpecifications=h.tags(p,'security-group'))['GroupId']
        ec.authorize_security_group_ingress(GroupId=ctx['sg'],IpPermissions=[dict(IpProtocol='tcp',FromPort=22,ToPort=22,IpRanges=[dict(CidrIp=cidr)])])
        h.save(D/f'{zone[:-1]}-access.json',ctx)
        return ctx
    except Exception:
        release(ctx);raise


def release(ctx):
    ec=h.regional(ctx['zone'])
    if ctx.get('sg'):
        try:ec.delete_security_group(GroupId=ctx['sg']);ctx.pop('sg')
        except ClientError as e:
            if e.response['Error']['Code']!='UnauthorizedOperation':raise
            sg,=ec.describe_security_groups(GroupIds=[ctx['sg']])['SecurityGroups']
            if sg['IpPermissions']:
                ec.revoke_security_group_ingress(GroupId=ctx['sg'],IpPermissions=sg['IpPermissions'])
            print('DELETION DENIED; ingress closed',ctx['zone'][:-1],flush=True)
    if ctx.get('key'):
        try:ec.delete_key_pair(KeyName=ctx['name']);ctx.pop('key')
        except ClientError as e:
            if e.response['Error']['Code']!='UnauthorizedOperation':raise
            print('KEY DELETION DENIED',ctx['zone'][:-1],flush=True)
    ctx['released']=not (ctx.get('key') or ctx.get('sg'))
    h.save(D/f"{ctx['zone'][:-1]}-access.json",ctx)


def launch(ctx,vm,receipt):
    ec=h.regional(ctx['zone']);machine=vm['machine'];token=vm['token']
    nets=ec.describe_subnets(Filters=[dict(Name='default-for-az',Values=['true']),dict(Name='vpc-id',Values=[ctx['vpc']])])['Subnets']
    overrides=[dict(SubnetId=s['SubnetId'],InstanceType=machine,MaxPrice=str(vm['cap'])) for s in nets if s['AvailableIpAddressCount'] and s['MapPublicIpOnLaunch']]
    script='#!/bin/bash\nset -eu\nsystemd-run --unit=bench-cutoff --on-active=12min /usr/sbin/poweroff\n'
    data=dict(ImageId=ctx['ami'],KeyName=ctx['name'],SecurityGroupIds=[ctx['sg']],MetadataOptions=dict(HttpTokens='required'),
              InstanceInitiatedShutdownBehavior='terminate',UserData=base64.b64encode(script.encode()).decode(),
              BlockDeviceMappings=[dict(DeviceName=ctx['root'],Ebs=dict(VolumeType='gp3',VolumeSize=16,Encrypted=True,DeleteOnTermination=True))],TagSpecifications=h.tags(ctx,'volume'))
    template=ec.create_launch_template(LaunchTemplateName=token,LaunchTemplateData=data,TagSpecifications=h.tags(ctx,'launch-template'))['LaunchTemplate']['LaunchTemplateId']
    try:
        vm['start']=time.time();h.save(receipt,vm)
        response=ec.create_fleet(Type='instant',ClientToken=token,TargetCapacitySpecification=dict(TotalTargetCapacity=1,DefaultTargetCapacityType='spot'),
            SpotOptions=dict(AllocationStrategy='price-capacity-optimized'),TagSpecifications=h.tags(ctx,'instance'),
            LaunchTemplateConfigs=[dict(LaunchTemplateSpecification=dict(LaunchTemplateId=template,Version='1'),Overrides=overrides)])
        if not response.get('Instances'):raise RuntimeError(sorted({e['ErrorCode'] for e in response.get('Errors',[])}))
        unit,=response['Instances'];vm['id'],=unit['InstanceIds'];h.save(receipt,vm)
    finally:ec.delete_launch_template(LaunchTemplateId=template)


def measure(ctx,machine,candidate):
    region=ctx['zone'][:-1];ec=h.regional(ctx['zone'])
    token=f"{ctx['name']}-{region}-{machine}-{secrets.token_hex(4)}"
    receipt=D/f'guest-{token}.json'
    vm=dict(token=token,machine=machine,zone=candidate['zone'],cap=min(BID,round(candidate['rates'][machine]*1.22+.015,4)),pool_score=candidate['score'])
    try:
        launch(ctx,vm,receipt)
        ec.get_waiter('instance_running').wait(InstanceIds=[vm['id']],WaiterConfig=dict(Delay=4,MaxAttempts=40))
        g=ec.describe_instances(InstanceIds=[vm['id']])['Reservations'][0]['Instances'][0]
        if g.get('InstanceLifecycle')!='spot' or g['InstanceType']!=machine or any(not e['Ebs']['DeleteOnTermination'] for e in g['BlockDeviceMappings']):raise ValueError('unexpected guest')
        vm['zone']=g['Placement']['AvailabilityZone'];vm['ip']=g['PublicIpAddress'];vm['price']=h.current(vm['zone'],machine)
        vm['az_id']=ec.describe_availability_zones(ZoneNames=[vm['zone']])['AvailabilityZones'][0]['ZoneId']
        print('SPOT',machine,vm['zone'],vm['price'],flush=True)
        import subprocess as sp
        for _ in range(15):
            res=sp.run(h.ssh(vm,'true',True),capture_output=True,timeout=20)
            if res.returncode==0:break
            time.sleep(3)
        else:raise RuntimeError('SSH not ready')
        job=D/'job.tar.gz'
        with job.open('rb') as f:
            h.remote(vm,f"set -e; cloud-init status --wait || test $? = 2; systemctl is-active bench-cutoff.timer; cat > job.tar.gz; echo '{h.sha(job)}  job.tar.gz' | sha256sum -c -; tar xzf job.tar.gz; chmod +x solvers",stdin=f,timeout=150)
        result=sp.run(h.ssh(vm,'timeout 300 python3 -u time_guest.py'),capture_output=True,timeout=335)
        if result.returncode:raise RuntimeError((result.stdout[-450:]+result.stderr[-500:]).decode(errors='replace'))
        record=json.loads(next(x[7:] for x in result.stdout.splitlines() if x.startswith(b'RESULT ')))
        expected=(D/'bench.toml').read_bytes().replace(b'threads = 32',f'threads = {cpus(machine)}'.encode())
        if record['binary']!=h.sha(D/'solvers') or record['config']!=hashlib.sha256(expected).hexdigest():raise ValueError('different benchmark')
        vm['result']=record
        print('MEASURED',machine,vm['zone'],record['median'],record['range10'][:12],flush=True)
    except ClientError as e:vm['error']=e.response['Error']['Code']+' '+e.operation_name
    except Exception as e:vm['error']=str(e)[:1000]
    finally:
        if 'error' in vm:print('FAILED',machine,region,vm['error'][:700],flush=True)
        vm.pop('ip',None);h.save(receipt,vm)
        if 'id' in vm:
            ec.terminate_instances(InstanceIds=[vm['id']]);h.wait_for('instance_terminated',vm)
            vm['end']=time.time();h.save(receipt,vm)
            print('RELEASED',machine,flush=True)
    return vm


def main():
    p=prepare()
    requested={t if '.' in t else t+'.8xlarge' for t in sys.argv[1:]} or set(MACHINES)
    if not requested<=set(MACHINES+SIZES):raise ValueError('unknown type')
    history=[h.load(path) for path in D.glob('guest-*.json')]
    if any('id' in x and not x.get('end') for x in history):raise RuntimeError('prior fleet still active')
    requested.difference_update(x['machine'] for x in history if 'result' in x)
    # A rejected instant Fleet request did not provision a billable guest.
    launched=sum('id' in x for x in history)
    if not requested or launched+len(requested)>MAX_GUESTS:raise RuntimeError('guest limit or no new measurements')
    # Benchmark placement needs current per-type prices, not a new SPS configuration per subset.
    region_scan.RECOVERY_TYPES=sorted(requested);region_scan.RECOVERY_CAP=BID
    survey=region_scan.scan(h.REGION,None,profile='solvers-spot',prices_only=True);h.save(D/'latest.json',survey)
    groups={}
    for m in sorted(requested):
        tried={v['zone'][:-1] for v in history if v['machine']==m and 'UnauthorizedOperation' not in v.get('error','')}
        choices=[z for r in survey['regions'] if r['region'] not in tried and r['status']=='ok' and r['quota']>=max(32,cpus(m))
                 for z in r['zones'] if z['rates'].get(m,99)<=BID]
        if not choices:print('NO ELIGIBLE REGION',m);continue
        best=min(choices,key=lambda z:z['rates'][m]);groups.setdefault(best['zone'][:-1],[]).append((m,best))
        print('CANDIDATE',m,best['zone'],best['rates'][m],flush=True)
    contexts=[]
    try:
        with cf.ThreadPoolExecutor(max_workers=8) as pool:
            tasks=[]
            for region,items in groups.items():
                m,z=items[0]
                try:ctx=provision(p,z,m)
                except ClientError as exc:print('DENIED',region,exc.operation_name,exc.response['Error']['Code'],flush=True);continue
                contexts.append(ctx)
                quota=next(r['quota'] for r in survey['regions'] if r['region']==region)
                if sum(cpus(kind) for kind,_ in items)>quota:raise ValueError('quota')
                for machine,zone in items:tasks.append(pool.submit(measure,ctx,machine,zone))
            for task in cf.as_completed(tasks):task.result()
    finally:
        for ctx in contexts:release(ctx)
    print('BENCH COMPLETE',flush=True)


if __name__=='__main__':main()
