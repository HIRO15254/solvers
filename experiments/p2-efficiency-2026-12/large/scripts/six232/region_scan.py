"""Read-only placement and price survey for a 32-vCPU Spot solver."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from threading import local

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from host import RECOVERY_CAP, RECOVERY_TYPES

_QUOTA_CODE = 'L-34B43A08'
_REQUIRED_VCPU = 32
_WORKERS = 8
_SCORE_REGION_LIMIT = 10
_CONFIG = Config(connect_timeout=5, read_timeout=10,
                 retries={'mode': 'standard', 'total_max_attempts': 2})


def _error_code(exc):
    if isinstance(exc, ClientError):
        return exc.response.get('Error', {}).get('Code', 'ClientError')
    return type(exc).__name__


def _rates(ec2, zones, now):
    prices = defaultdict(dict)
    pages = ec2.get_paginator('describe_spot_price_history').paginate(
        InstanceTypes=list(RECOVERY_TYPES), ProductDescriptions=['Linux/UNIX'],
        StartTime=now, EndTime=now,
    )
    for page in pages:
        for row in page.get('SpotPriceHistory', []):
            zone = row['AvailabilityZone']
            if zone not in zones:
                continue
            machine = row['InstanceType']
            price = float(row['SpotPrice'])
            if not 0 < price < float('inf'):
                raise ValueError('InvalidSpotPrice')
            timestamp = row['Timestamp']
            previous = prices[zone].get(machine)
            if previous is None or timestamp > previous[0]:
                prices[zone][machine] = timestamp, price
    return prices


def _collect(region, now, worker, profile):
    if not hasattr(worker, 'session'):
        worker.session = boto3.Session(profile_name=profile)
    session = worker.session
    status = 'ok'
    quota = None
    try:
        service = session.client('service-quotas', region_name=region, config=_CONFIG)
        value = service.get_service_quota(ServiceCode='ec2', QuotaCode=_QUOTA_CODE).get('Quota', {}).get('Value')
        if value is not None and value >= 0 and float(value).is_integer():
            quota = int(value)
        else:
            status = 'MissingQuota'
    except (BotoCoreError, ClientError) as exc:
        status = _error_code(exc)

    zone_ids = {}
    prices = {}
    try:
        ec2 = session.client('ec2', region_name=region, config=_CONFIG)
        response = ec2.describe_availability_zones(Filters=[
            {'Name': 'zone-type', 'Values': ['availability-zone']},
            {'Name': 'state', 'Values': ['available']},
        ])
        zone_ids = {az['ZoneName']: az.get('ZoneId') for az in response.get('AvailabilityZones', [])}
        if status == 'ok' and any(not az_id for az_id in zone_ids.values()):
            status = 'MissingZoneId'
        if zone_ids:
            prices = _rates(ec2, zone_ids, now)
    except (BotoCoreError, ClientError) as exc:
        if status == 'ok':
            status = _error_code(exc)
    except ValueError:
        if status == 'ok':
            status = 'InvalidSpotPrice'

    zones = []
    for zone in sorted(zone_ids):
        rates = {machine: price for machine, (_, price) in sorted(prices.get(zone, {}).items())}
        eligible = sorted((machine for machine, price in rates.items() if price <= RECOVERY_CAP),
                          key=lambda machine: (rates[machine], machine))
        zones.append({'zone': zone, 'zone_id': zone_ids[zone], 'rates': rates, 'eligible': eligible, 'score': None})
    row = {'region': region, 'quota': quota, 'lowest': min(
        (price for zone in zones for price in zone['rates'].values()), default=None),
        'status': status, 'zones': zones}
    return row, zone_ids


def _scores(ec2, machines, regions):
    request = {'InstanceTypes': list(machines), 'RegionNames': regions,
               'TargetCapacity': 1, 'SingleAvailabilityZone': True, 'MaxResults': 1000}
    scores = {}
    while True:
        response = ec2.get_spot_placement_scores(**request)
        for item in response.get('SpotPlacementScores', []):
            if item.get('AvailabilityZoneId') and 1 <= item.get('Score', 0) <= 10:
                scores[item['Region'], item['AvailabilityZoneId']] = item['Score']
        token = response.get('NextToken')
        if not token:
            return scores
        request['NextToken'] = token


def scan(home, zone, *, profile=None, prices_only=False):
    """Return enabled regions with current US-dollar hourly rates and group scores."""
    with closing(boto3.Session(profile_name=profile).client('ec2', region_name=home, config=_CONFIG)) as ec2:
        names = sorted(row['RegionName'] for row in ec2.describe_regions(AllRegions=False)['Regions'])
        now = datetime.now(timezone.utc)
        worker = local()
        with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
            scans = [pool.submit(_collect, name, now, worker, profile) for name in names]
            regions = {}
            groups = defaultdict(lambda: defaultdict(list))
            for future in scans:
                row, zone_ids = future.result()
                region = row['region']
                regions[region] = row
                if not prices_only and row['status'] == 'ok' and row['quota'] >= _REQUIRED_VCPU:
                    for az in row['zones']:
                        if len(az['eligible']) >= 3:
                            machines = tuple(sorted(az['eligible']))
                            groups[machines][region].append((az, zone_ids[az['zone']]))

            jobs = []
            for machines, members in groups.items():
                # EC2 permits at most ten explicit regions per request.
                names = list(members)
                for start in range(0, len(names), _SCORE_REGION_LIMIT):
                    batch = names[start:start + _SCORE_REGION_LIMIT]
                    jobs.append((members, batch, pool.submit(_scores, ec2, machines, batch)))
            for members, batch, future in jobs:
                try:
                    scores = future.result()
                except (BotoCoreError, ClientError) as exc:
                    for region in batch:
                        row = regions[region]
                        if row['status'] == 'ok':
                            row['status'] = _error_code(exc)
                            for az in row['zones']:
                                az['score'] = None
                    continue
                for region in batch:
                    if regions[region]['status'] == 'ok':
                        for az, az_id in members[region]:
                            az['score'] = scores.get((region, az_id))

    return {'utc': now.isoformat(), 'home': home, 'zone': zone, 'cap': RECOVERY_CAP,
            'query': dict(types=list(RECOVERY_TYPES), prices_only=prices_only, target=1, unit='units', single_az=True,
                          platform='Linux/UNIX', min_types=3, min_vcpu_quota=_REQUIRED_VCPU),
            'regions': list(regions.values())}
