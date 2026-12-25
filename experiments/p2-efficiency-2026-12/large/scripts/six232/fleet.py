"""One instant Fleet per size. A recovered disk is AZ-bound."""
import base64
import time

from botocore.exceptions import ClientError
import host as h
from region_scan import scan


class NoCapacity(RuntimeError):
    pass


def select_pool(attached):
    survey=scan(h.REGION,attached,profile='solvers-spot',prices_only=True)
    h.save(h.VAULT/'placement.json',survey)
    region,=[r for r in survey['regions'] if r['region']==h.REGION]
    if region['status']!='ok' or region['quota']<32:
        raise RuntimeError('Stockholm price survey or quota unavailable')
    primary=h.RECOVERY_TYPES[0]
    zones=[z for z in region['zones'] if not attached or z['zone']==attached]
    if not zones or any(primary not in z['rates'] or z['rates'][primary]>h.BIDS[primary] for z in zones):
        raise RuntimeError('cannot try every eligible 8xl pool within cap')
    return min(zones,key=lambda z:z['rates'][primary])['zone'],primary


def _request(ec,lt,token,plan,choices):
    plan['pending']=token
    h.save(h.PLAN,plan)
    try:
        result=ec.create_fleet(Type='instant',ClientToken=token,
            TargetCapacitySpecification=dict(TotalTargetCapacity=1,DefaultTargetCapacityType='spot'),
            SpotOptions=dict(AllocationStrategy='price-capacity-optimized'),
            LaunchTemplateConfigs=[dict(LaunchTemplateSpecification=dict(LaunchTemplateId=lt,Version='1'),Overrides=choices)],
            TagSpecifications=h.tags(plan,'instance'))
    except ClientError as exc:
        if exc.response['ResponseMetadata']['HTTPStatusCode']==400:
            plan.pop('pending');h.save(h.PLAN,plan)
        raise
    if result.get('Instances'):return result
    errors={e['ErrorCode'] for e in result.get('Errors',[])}
    plan.pop('pending')
    plan.setdefault('rejections',[]).append(dict(token=token,errors=sorted(errors),utc=time.time()))
    h.save(h.PLAN,plan)
    if not errors or not errors<={'UnfulfillableCapacity','InsufficientInstanceCapacity','InsufficientHostCapacity'}:
        raise RuntimeError('Fleet rejected: '+str(sorted(errors)))
    return None


def launch(plan,vm,ami,vpc,bootstrap,maps,fresh):
    region=vm['zone'][:-1]
    survey=h.load(h.VAULT/'placement.json')
    row,=[r for r in survey['regions'] if r['region']==region]
    zones={z['zone']:z for z in row['zones'] if fresh or z['zone']==vm['zone']}
    ec=h.regional(vm['zone'])
    subnets=ec.describe_subnets(Filters=[dict(Name='vpc-id',Values=[vpc]),dict(Name='default-for-az',Values=['true'])])['Subnets']
    nets={s['AvailabilityZone']:s['SubnetId'] for s in subnets if s['MapPublicIpOnLaunch'] and s['AvailableIpAddressCount']}
    if not zones.keys()<=nets.keys() or time.time()-h.dt.datetime.fromisoformat(survey['utc']).timestamp()>=180:
        raise RuntimeError('missing eligible subnet or stale survey')
    template=dict(ImageId=ami,KeyName=plan['name'],SecurityGroupIds=[plan['sg']],
                  MetadataOptions=dict(HttpTokens='required'),InstanceInitiatedShutdownBehavior='terminate',
                  UserData=base64.b64encode(bootstrap.encode()).decode(),BlockDeviceMappings=maps,
                  TagSpecifications=h.tags(plan,'volume'))
    token=vm['token']
    lt=ec.create_launch_template(LaunchTemplateName=token,LaunchTemplateData=template,
                                 TagSpecifications=h.tags(plan,'launch-template'))['LaunchTemplate']['LaunchTemplateId']
    try:
        for size,cap in h.BIDS.items():
            if row['quota']<int(size.split('.')[1].removesuffix('xlarge'))*4:continue
            choices=[dict(SubnetId=nets[az],InstanceType=size,MaxPrice=str(cap))
                     for az,z in zones.items() if z['rates'].get(size,float('inf'))<=cap]
            if not choices:continue
            print('TRY',size,'AZs',len(choices),'cap',cap,flush=True)
            result=_request(ec,lt,token+'-'+size,plan,choices)
            if result:break
        else:raise NoCapacity('no capacity for either M8a size')
        item,=result['Instances'];instance_id,=item['InstanceIds']
        plan['fleet_instance']=instance_id;h.save(h.PLAN,plan)
        ec.get_waiter('instance_exists').wait(InstanceIds=[instance_id],WaiterConfig=dict(Delay=3,MaxAttempts=15))
        guest=ec.describe_instances(InstanceIds=[instance_id])['Reservations'][0]['Instances'][0]
        zone=guest['Placement']['AvailabilityZone'];machine=guest['InstanceType']
        vm.update(id=instance_id,zone=zone,machine=machine,price=zones[zone]['rates'][machine],cap=cap,fresh=fresh)
        plan.update(zone=zone,machine=machine);plan['attempts'].append(vm)
        plan.pop('pending');plan.pop('fleet_instance');h.save(h.PLAN,plan)
        assert guest.get('InstanceLifecycle')=='spot' and machine==size and vm['price']<=vm['cap']
        print('FLEET',zone,machine,vm['price'],'overrides',len(choices),flush=True)
    finally:
        ec.delete_launch_template(LaunchTemplateId=lt)
