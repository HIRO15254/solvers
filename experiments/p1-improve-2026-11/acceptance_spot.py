"""One tagged c6a.8xlarge acceptance boot, never an on-demand or replacement instance.

python acceptance_spot.py eligibility --output runs/eligibility.json
python acceptance_spot.py --work runs/UNIQUE up --previous path/to/last/spot.json --eligibility runs/eligibility.json --key /private/ssh-key
python acceptance_spot.py --work runs/UNIQUE down --evidence path/to/new/spot.json --purpose DESCRIPTION
The mode for CPU throughput acceptance is deliberately single type (development.md §5.4).
Use a different directory for every boot. Work files contain host identifiers; do not publish them.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
from urllib.request import urlopen
import uuid

import boto3

PROFILE = 'p1-portfolio-20261122'
MACHINE = 'c6a.8xlarge'
PRICE_CAP = '1.00'
TTL_MIN = 40
BUDGET = Decimal('20')
# An hour at the EC2 cap plus conservative room for the disk, IP and cleanup.
RESERVE = Decimal('1.25')
ROOT = Path(__file__).resolve().parents[2]
STOP = ROOT / 'runs/p1-continuation/stop'


def now():
    return datetime.now(timezone.utc)


def save(path, value):
    temp = path.with_suffix('.part')
    temp.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    temp.replace(path)


def tagged(name):
    return [{'Key': 'RunId', 'Value': name}]


def tools():
    if os.name == 'nt':
        directory = Path(os.environ['ProgramFiles']) / 'Git/usr/bin'
        return [str(directory / (n+'.exe')) for n in ('ssh', 'scp', 'ssh-keygen')]
    return [shutil.which(n) or n for n in ('ssh', 'scp', 'ssh-keygen')]


def eligibility(sess, output):
    if output.exists():
        raise FileExistsError(output)
    ec2 = sess.client('ec2', region_name='us-east-1')
    regions = sorted(r['RegionName'] for r in ec2.describe_regions()['Regions'])
    if not regions:
        raise ValueError('no enabled regions returned')
    # boto3 Session client construction is not thread-safe; construct first.
    clients = {r: (sess.client('ec2', region_name=r),
                   sess.client('service-quotas', region_name=r)) for r in regions}

    def scan(region):
        ec2_client, quotas = clients[region]
        quota = quotas.get_service_quota(ServiceCode='ec2', QuotaCode='L-34B43A08')['Quota']['Value']
        live = set()
        for key in ('RunId', 'P1PortfolioRun'):
            filters = [{'Name': f'tag:{key}', 'Values': ['p1-*']},
                       {'Name': 'instance-state-name',
                        'Values': ['pending', 'running', 'stopping', 'stopped', 'shutting-down']}]
            for page in ec2_client.get_paginator('describe_instances').paginate(Filters=filters):
                live.update(i['InstanceId'] for group in page['Reservations'] for i in group['Instances'])
        return quota, len(live)

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = dict(zip(regions, pool.map(scan, regions), strict=True))
    save(output, {'checkedUTC': now().isoformat(), 'regions': results})
    print('ELIGIBILITY', len(regions), 'regions;', sum(x[1] for x in results.values()), 'active P1 instances')


def prior_cost(prev):
    if prev['profile'] != PROFILE:
        raise ValueError('wrong previous campaign')
    cleanup = prev['cleanup']
    if cleanup['instanceStates'] != ['terminated'] or any(
        cleanup[key] != 0 for key in ('volumes', 'securityGroups', 'keyPairs', 'launchTemplates')
    ):
        raise ValueError('previous resources not fully cleaned')
    previous = Decimal(str(prev['estimatedUSD']['campaignToDate']))
    if not previous.is_finite() or previous < 0 or previous + RESERVE > BUDGET:
        raise ValueError('insufficient reconciled budget')
    last = datetime.fromisoformat(prev['cleanupConfirmedUTC'])
    historical_subtotals = Decimal(0)
    for path in Path(__file__).resolve().parent.glob('*/spot*.json'):
        record = json.loads(path.read_bytes())
        if 'profile' not in record:
            raise ValueError(f'unknown historical campaign: {path}')
        if record['profile'] != PROFILE:
            continue
        cost = record['estimatedUSD']
        subtotal = Decimal(str(cost['subtotal']))
        if not subtotal.is_finite() or subtotal < 0:
            raise ValueError(f'unknown historical cost: {path}')
        historical_subtotals += subtotal
        recorded_end = datetime.fromisoformat(record.get('cleanupConfirmedUTC') or record['cleanupCompletedUTC'])
        if recorded_end > last:
            raise ValueError(f'newer cost reconciliation exists: {path}')
        if 'campaignToDate' in cost:
            total = Decimal(str(cost['campaignToDate']))
            if not total.is_finite() or total < 0 or total > previous:
                raise ValueError(f'newer or unknown historical total: {path}')
    if historical_subtotals > previous:
        raise ValueError('historical subtotals exceed reconciled campaign total')
    return previous


def gp3_rate(sess, region):
    # Public regional AWS Price List needs no pricing:GetProducts IAM grant.
    url = f'https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/{region}/index.json'
    with urlopen(url, timeout=120) as response:
        catalog = json.load(response)
    rates = []
    for sku, product in catalog['products'].items():
        attrs = product['attributes']
        if (product.get('productFamily') != 'Storage' or attrs.get('regionCode') != region
                or attrs.get('volumeApiName') != 'gp3'):
            continue
        for term in catalog['terms']['OnDemand'].get(sku, {}).values():
            for dimension in term['priceDimensions'].values():
                if dimension['unit'] == 'GB-Mo' and 'USD' in dimension['pricePerUnit']:
                    rates.append((Decimal(dimension['pricePerUnit']['USD']), sku))
    if len(rates) != 1 or not rates[0][0].is_finite() or rates[0][0] <= 0:
        raise ValueError(f'expected one positive gp3 GB-Mo rate for {region}: {rates}')
    return {'ebsType': 'gp3', 'gib': 32, 'usdPerGBMonth': float(rates[0][0]),
            'monthDaysForEstimate': 30,
            'ebsRateSource': f'{url} (regionCode={region}, volumeApiName=gp3, productFamily=Storage, unit=GB-Mo, sku={rates[0][1]})',
            'ipv4PerHourUSD': 0.005, 'ipv4RateSource': 'https://aws.amazon.com/vpc/pricing/'}


def boot(a, sess, state):
    if state.exists() or STOP.exists():
        raise ValueError('existing run state or a user stop; not launching')
    prev = json.loads(a.previous.read_bytes())
    previous = prior_cost(prev)
    gate = json.loads(a.eligibility.read_bytes())
    if not timedelta(0) <= now()-datetime.fromisoformat(gate['checkedUTC']) < timedelta(minutes=25):
        raise ValueError('refresh Spot quotas and check for other P1 hosts before running')
    if any(live for quota, live in gate['regions'].values()):
        raise ValueError('previous P1 resources still active')
    regions = [r for r, (quota, _) in gate['regions'].items() if quota >= 32]
    if not regions:
        raise ValueError('no region has sufficient Standard Spot quota')
    clients = {r: sess.client('ec2', region_name=r) for r in regions}
    t = now()
    scorer = sess.client('ec2', region_name='us-east-1')
    scores = []
    for offset in range(0, len(regions), 10):
        scores.extend(scorer.get_spot_placement_scores(
            InstanceTypes=[MACHINE], TargetCapacity=1,
            RegionNames=regions[offset:offset + 10])['SpotPlacementScores'])
    if {s['Region'] for s in scores} != set(regions):
        raise ValueError('placement scores missing for eligible regions')
    def floor(r):
        quotes = clients[r].describe_spot_price_history(InstanceTypes=[MACHINE],ProductDescriptions=['Linux/UNIX'],StartTime=t)['SpotPriceHistory']
        return min(Decimal(q['SpotPrice']) for q in quotes)
    with ThreadPoolExecutor(max_workers=5) as pool:
        floors = dict(zip(regions, pool.map(floor, regions), strict=True))
    ranking = sorted([(s['Region'], s['Score'], float(floors[s['Region']])) for s in scores],key=lambda x:(-x[1],x[2],x[0]))
    r=ranking[0][0]; c=clients[r]
    if floors[r] > Decimal(PRICE_CAP): raise ValueError('winning region exceeds price cap')
    vpc=c.describe_vpcs(Filters=[{'Name':'is-default','Values':['true']}])['Vpcs'][0]['VpcId']
    zones={z['ZoneName'] for z in c.describe_availability_zones()['AvailabilityZones'] if z['ZoneType']=='availability-zone' and z['State']=='available'}
    subnets={s['AvailabilityZone']:s['SubnetId'] for s in c.describe_subnets(Filters=[{'Name':'vpc-id','Values':[vpc]},{'Name':'default-for-az','Values':['true']}])['Subnets'] if s['MapPublicIpOnLaunch'] and s['State']=='available'}
    if not zones or zones!=set(subnets): raise ValueError('no public default subnet in every AZ')
    ip=ipaddress.IPv4Address(urlopen('https://checkip.amazonaws.com',timeout=10).read().decode().strip())
    key=a.key.resolve(strict=True); pub=subprocess.check_output([tools()[2],'-y','-f',key.as_posix()]).strip()
    ami=sess.client('ssm',region_name=r).get_parameter(Name='/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id')['Parameter']['Value']
    root=c.describe_images(ImageIds=[ami])['Images'][0]['RootDeviceName']; name='p1-accept-'+uuid.uuid4().hex[:16]
    data={'name':name,'profile':PROFILE,'region':r,'scoredUTC':t.isoformat(),'rank':ranking,'subnetsAZ':sorted(zones),'previous':str(a.previous.resolve()),'previousCost':str(previous),'key':key.as_posix(),'quota':{r:v[0] for r,v in gate['regions'].items()}};save(state,data)
    tag=lambda kind:[{'ResourceType':kind,'Tags':tagged(name)}]
    c.import_key_pair(KeyName=name,PublicKeyMaterial=pub,TagSpecifications=tag('key-pair'))
    sg=c.create_security_group(GroupName=name,Description='P1 isolated acceptance SSH',VpcId=vpc,TagSpecifications=tag('security-group'))['GroupId']
    c.authorize_security_group_ingress(GroupId=sg,IpPermissions=[{'IpProtocol':'tcp','FromPort':22,'ToPort':22,'IpRanges':[{'CidrIp':f'{ip}/32'}]}])
    if STOP.exists(): raise RuntimeError('user stop before launch; run down to remove tagged setup')
    lt=c.create_launch_template(LaunchTemplateName=name,TagSpecifications=tag('launch-template'),LaunchTemplateData={'ImageId':ami,'KeyName':name,'SecurityGroupIds':[sg],'InstanceInitiatedShutdownBehavior':'terminate','MetadataOptions':{'HttpTokens':'required'},'UserData':base64.b64encode(f'#!/bin/bash\nshutdown -P +{TTL_MIN}\n'.encode()).decode(),'BlockDeviceMappings':[{'DeviceName':root,'Ebs':{'VolumeType':'gp3','VolumeSize':32,'Encrypted':True,'DeleteOnTermination':True}}],'TagSpecifications':tag('instance')+tag('volume')})['LaunchTemplate']['LaunchTemplateId']
    result=c.create_fleet(ClientToken=name,Type='instant',TargetCapacitySpecification={'TotalTargetCapacity':1,'DefaultTargetCapacityType':'spot'},SpotOptions={'AllocationStrategy':'price-capacity-optimized','MaxTotalPrice':PRICE_CAP},LaunchTemplateConfigs=[{'LaunchTemplateSpecification':{'LaunchTemplateId':lt,'Version':'1'},'Overrides':[{'InstanceType':MACHINE,'SubnetId':subnets[z],'MaxPrice':PRICE_CAP} for z in sorted(zones)]}],TagSpecifications=tag('fleet'))
    ids=[x for row in result['Instances'] for x in row['InstanceIds']]
    if len(ids)!=1: raise RuntimeError(('unexpected fleet result',result['Errors']))
    i=ids[0];data['instance']=i;save(state,data)
    c.get_waiter('instance_running').wait(InstanceIds=[i],WaiterConfig={'Delay':5,'MaxAttempts':60})
    item=c.describe_instances(InstanceIds=[i])['Reservations'][0]['Instances'][0]
    if item['InstanceType']!=MACHINE or item['InstanceLifecycle']!='spot': raise RuntimeError('wrong acceptance host')
    data.update(start=item['LaunchTime'].isoformat(),az=item['Placement']['AvailabilityZone'],ip=item['PublicIpAddress']);save(state,data)
    print('PROVISIONED',r,data['az'],data['start'],'USD/h cap',PRICE_CAP,'minutes TTL',TTL_MIN,flush=True)


def down(a, sess, state):
    d = json.loads(state.read_bytes())
    c = sess.client('ec2', region_name=d['region'])
    filters = [{'Name': 'tag:RunId', 'Values': [d['name']]}]

    def instances():
        return [i for g in c.describe_instances(Filters=filters)['Reservations'] for i in g['Instances']]

    ids = {i['InstanceId'] for i in instances()}
    ids.update([d['instance']] if 'instance' in d else [])
    if ids:
        c.terminate_instances(InstanceIds=sorted(ids))
        c.get_waiter('instance_terminated').wait(
            InstanceIds=sorted(ids), WaiterConfig={'Delay': 5, 'MaxAttempts': 96})
    for item in c.describe_launch_templates(Filters=filters)['LaunchTemplates']:
        c.delete_launch_template(LaunchTemplateId=item['LaunchTemplateId'])
    for item in c.describe_security_groups(Filters=filters)['SecurityGroups']:
        c.delete_security_group(GroupId=item['GroupId'])
    for item in c.describe_key_pairs(Filters=filters)['KeyPairs']:
        c.delete_key_pair(KeyPairId=item['KeyPairId'])
    after = instances()
    cleanup = {
        'instanceStates': [i['State']['Name'] for i in after],
        'volumes': len(c.describe_volumes(Filters=filters)['Volumes']),
        'securityGroups': len(c.describe_security_groups(Filters=filters)['SecurityGroups']),
        'keyPairs': len(c.describe_key_pairs(Filters=filters)['KeyPairs']),
        'launchTemplates': len(c.describe_launch_templates(Filters=filters)['LaunchTemplates']),
    }
    if (len(after) != len(ids) or any(x != 'terminated' for x in cleanup['instanceStates'])
            or any(v for k, v in cleanup.items() if k != 'instanceStates')):
        raise RuntimeError(cleanup)
    d['cleanup'] = cleanup
    d.setdefault('end', now().isoformat())
    save(state, d)
    print('TEARDOWN', cleanup, d['end'], flush=True)
    if not ids:
        return
    if len(after) != 1:
        raise RuntimeError('more than one instance; reconcile each before proceeding')
    if a.evidence.exists():
        raise FileExistsError(a.evidence)
    prev = json.loads(Path(d['previous']).read_bytes())
    refs = gp3_rate(sess, d['region'])
    item = after[0]
    start = item['LaunchTime']
    end = datetime.fromisoformat(d['end'])
    az = item['Placement']['AvailabilityZone']

    def hours(delta):
        return Decimal(str(delta.total_seconds())) / Decimal(3600)

    pages = c.get_paginator('describe_spot_price_history').paginate(
        InstanceTypes=[MACHINE], AvailabilityZone=az, ProductDescriptions=['Linux/UNIX'],
        StartTime=start - timedelta(days=1), EndTime=end)
    rates = {q['Timestamp']: Decimal(q['SpotPrice'])
             for page in pages for q in page['SpotPriceHistory']}
    anchor = max(t for t in rates if t <= start)
    used = sorted([(anchor, rates[anchor])] + [(t, v) for t, v in rates.items() if start < t < end])
    compute = sum(v * hours(hi - max(t, start))
                  for (t, v), hi in zip(used, [u for u, _ in used[1:]] + [end], strict=True))
    elapsed = hours(end - start)
    disk = elapsed * 32 * Decimal(str(refs['usdPerGBMonth'])) / (24 * refs['monthDaysForEstimate'])
    ipv4 = elapsed * Decimal(str(refs['ipv4PerHourUSD']))
    old = Decimal(d['previousCost'])
    total = compute + disk + ipv4
    out = lambda x: float(round(x, 6))
    record={'profile':PROFILE,'market':'spot','instanceType':MACHINE,'purpose':a.purpose,'location':{'region':d['region'],'az':az,'scoredUTC':d['scoredUTC'],'rankingRegionScoreAzFloor':d['rank'],'fleetOverrideZones':d['subnetsAZ'],'scannedRegionQuotas':d['quota'],'maxSpotUSDPerHour':float(PRICE_CAP),'fleetType':'instant','allocationStrategy':'price-capacity-optimized','ttlMinutes':TTL_MIN},'startUTC':start.isoformat(),'cleanupConfirmedUTC':d['end'],'secondsThroughCleanup':(end-start).total_seconds(),'cleanup':cleanup,'referenceRates':refs,'spotPriceHistory':[{'utc':t.isoformat(),'usdPerHour':float(v)} for t,v in used],'usageSecondsPolicy':prev['usageSecondsPolicy'],'estimatedUSD':{'ec2':out(compute),'gp3':out(disk),'publicIpv4':out(ipv4),'subtotal':out(total),'priorWaves':out(old),'campaignToDate':out(old+total),'campaignBudget':float(BUDGET),'remaining':out(BUDGET-old-total)}};save(a.evidence,record);print('COST',record['estimatedUSD'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path)
    modes = parser.add_subparsers(dest='mode', required=True)
    scan = modes.add_parser('eligibility')
    scan.add_argument('--output', type=Path, required=True)
    up = modes.add_parser('up')
    up.add_argument('--previous', type=Path, required=True)
    up.add_argument('--eligibility', type=Path, required=True)
    up.add_argument('--key', type=Path, required=True)
    teardown = modes.add_parser('down')
    teardown.add_argument('--evidence', type=Path, required=True)
    teardown.add_argument('--purpose', required=True)
    args = parser.parse_args()
    session = boto3.Session(profile_name=PROFILE)
    if args.mode == 'eligibility':
        eligibility(session, args.output)
        return
    if args.work is None:
        parser.error('--work is required for up and down')
    args.work.mkdir(exist_ok=True, parents=True)
    state = args.work / 'cloud-state.json'
    (boot if args.mode == 'up' else down)(args, session, state)


if __name__=='__main__': main()
