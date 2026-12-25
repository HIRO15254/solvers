"""Offline Spot cost thresholds. No launch or extrapolation from PF node counts."""
from datetime import datetime
import json
from math import isclose

from id_persistence import checksum, load, write
from seat_capacity import STUDY, RECORDS, GIB


def quotes(history, size):
    start, end = (datetime.fromisoformat(history[k]) for k in ('start','end'))
    assert (end-start).total_seconds()==72*3600
    zones = {}
    for machine, zone, rate, timestamp in history['rows']:
        if machine != size:
            continue
        t = datetime.fromisoformat(timestamp)
        assert t <= end and float(rate)>0 and zone.startswith(history['region'])
        zones.setdefault(zone, []).append((t,float(rate)))
    candidates = []
    for zone, entries in zones.items():
        entries.sort()
        assert entries[0][0]<=start
        rates = [v for t,v in entries if t>=start] + [max((t,v) for t,v in entries if t<=start)[1]]
        candidates.append(dict(zone=zone, spot=entries[-1][1], time=entries[-1][0].isoformat(),
                               low=min(rates), high=max(rates)))
    return min(candidates,key=lambda x:x['spot'])


def compute():
    budget = load(RECORDS/'large-iter-budget.json')
    source = load(RECORDS/'seat-capacity.json')
    dry = load(RECORDS/'cold-capacity.json')
    assert source['base']==dry['source'] and source['base']['config_hash']==budget['reference']
    history = load(RECORDS/'spot-c6i-history.json')
    assert history['product']=='Linux/UNIX'
    bills = load(STUDY/'cost.json')
    assert bills['firstPass']==checksum(STUDY/'steady/1-1000.json')==load(STUDY/'challenger/identity.json')['sha256']['pass1.profile.json']
    assert load(STUDY/'spot.json')['machine']=='c6i.24xlarge'
    rows = [json.loads(row) for row in (STUDY/'steady/trace.jsonl').read_bytes().splitlines()]
    sweeps = [r for r in rows if r['phase']==1 and r['event']=='COMPUTE']
    assert [q['t'] for q in sweeps]==list(range(1,1001))
    final, = [r for r in rows if r['phase']==1 and r['event']=='QUALITY' and r['t']==1000]
    classification = (sweeps[-1]['s']+final['eval']['evaluation_seconds'])/3600
    plan, = [p for p in budget['projections'] if p['iterations']==1500]
    head = plan['cost']-budget['transfer']
    balance = budget['remaining']-budget['transfer']
    assert isclose(budget['spent']+budget['reserve']+budget['remaining'],50)
    originals = {r['threads']:r['resources']['memoryEstimateBytes'] for r in source['rows']
                 if r['seats']==8 and r['hu_menu']=='full' and r['training_boards']==32}
    restricted = {(r['first'],r['threads']):r['bytes'] for r in dry['rows'] if r['seats']==8}
    cases = [(24,'full',96), (16,'full',64), (12,'full',16), (8,'any_noIPover',24),
             (8,'any_noIPover',20), (8,'HJ_noIPover',32), (8,'CO',32)]
    result = []
    for size,rule,threads in cases:
        machine = f'c6i.{size}xlarge'
        rate = quotes(history, machine)
        gib = (originals[threads] if rule=='full' else restricted[rule,threads])/GIB
        assert threads<=4*size and gib <= size*8*.8
        price = rate['spot']+budget['disk_ip']
        peak = rate['high']+budget['disk_ip']
        if size==24:
            assert rate['zone']==budget['zone'] and rate['spot']==budget['price']
            assert isclose(head/price,plan['hours'])
        # Sensitivity only: the same time ratio multiplying all work including setup.
        comparison = plan['hours'] + (classification if rule!='full' else 0)
        limit = head/price
        assert isclose(limit*price+budget['transfer'],plan['cost'])
        assert isclose((balance/peak)*peak+budget['transfer']+budget['spent']+budget['reserve'],50)
        result.append(dict(machine=machine,ram=size*8,threads=threads,rule=rule,estimate=gib,
                           required_visible=gib/.8,rate=rate,equal=limit,equal_high=head/peak,
                           budget_high=balance/peak,ratio=limit/comparison))
    return dict(start=history['start'],end=history['end'],first_hours=classification,warm_hours=plan['hours'],
                reference_cost=plan['cost'],remaining=budget['remaining'],reserve=budget['reserve'],
                spent=budget['spent'],disk_ip=budget['disk_ip'],transfer=budget['transfer'],cases=result)


if __name__ == '__main__':
    data = compute()
    write(RECORDS/'spot-break-even.json',data)
    for r in data['cases']:
        print(r['machine'],r['rule'],r['threads'],r['rate']['zone'],r['rate']['spot'],
              *(round(r[k],3) for k in ('equal','equal_high','budget_high','ratio','required_visible')))
