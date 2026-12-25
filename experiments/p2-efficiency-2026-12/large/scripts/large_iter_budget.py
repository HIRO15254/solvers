"""Estimate an unchanged final pass from the matching 500-step c6i trace. No AWS calls."""
import argparse
import hashlib
import json
import statistics
import tomllib
from pathlib import Path


HERE = Path(__file__).resolve().parents[1]
RECEIPTS = ('.', 'ahead', 'carry', 'challenger', 'harbor', 'protected', 'recovery', 'shelter')


def load(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def estimate(root):
    bills = {name: load(root / name / 'cost.json') for name in RECEIPTS}
    assert all(b['terminated'] for b in bills.values())
    spent = sum(b['est'] for b in bills.values())
    reserve = 6.75
    remaining = 50 - spent - reserve
    pilot = root / 'challenger'
    public = root / 'shelter' / 'part1000-run'
    identity = load(pilot / 'identity.json')
    curve = load(HERE / 'id-large-curve.json')
    run = load(pilot / 'challenge-run' / 'run.json')
    assert run['configHash'] == identity['config_hash'] == load(public / 'run.json')['configHash']
    assert digest(public / 'pass1.profile.json') == identity['sha256']['pass1.profile.json']
    assert digest(pilot / '2-500.json') == curve['profiles']['500']
    assert run['iterations'] - run['pass1Iterations'] == 500
    assert load(pilot / 'spot.json')['machine'] == 'c6i.24xlarge'
    settings = tomllib.loads((public / 'run.toml').read_text(encoding='utf8'))['solver']
    refresh = settings['values']['solve']
    assert (refresh['refresh_every'], refresh['refresh_until'], settings['stop']['check_every']) == (100, 1000, 500)
    rows = [json.loads(s) for s in (pilot / 'trace.jsonl').read_bytes().splitlines()]
    sweeps = [r for r in rows if r['event'] == 'COMPUTE' and r['phase'] == 2]
    assert [r['t'] for r in sweeps] == list(range(1, 501))
    normal, renew = [], []
    for a, b in zip(sweeps, sweeps[1:]):
        (normal if b['t'] % 100 else renew).append(b['s'] - a['s'])
    # Billing clock includes setup, initial values, the first 500 steps, grading and retrieval.
    base = bills['challenger']['hours'] * 3600
    grading = run['evaluation']['evaluation_seconds']
    p90 = statistics.quantiles(normal, n=10, method='inclusive')[-1]
    params = dict(paid_seconds=base, step_mean=statistics.mean(normal), step_p90=p90,
                  renewal_step_mean=statistics.mean(renew), renewal_step_max=max(renew), evaluation=grading)
    prices = load(root / 'sa-72h209.json')
    az = 'sa-east-1a'
    records = sorted((time, float(rate)) for zone, time, rate in prices if zone == az)
    effective, price = records[-1]
    cap, disk_ip, transfer = .85, .015, .23
    # Standalone spending limit, not permission to launch or a probability of completion.
    minutes = 465
    ceiling = (minutes + 5) / 60 * (cap + disk_ip) + transfer
    projections = []
    for n in (1000, 1250, 1500, 1750, 2000):
        extra_renewals = min(n, 1000) // 100 - 5
        normal_count = n - 500 - extra_renewals
        extra_checks = (n + 499) // 500 - 1
        fixed = base + extra_checks * grading
        usual = (fixed + normal_count * statistics.mean(normal) + extra_renewals * statistics.mean(renew)) / 3600
        slow = (fixed + 300 + normal_count * p90 + extra_renewals * max(renew)) / 3600
        projections.append(dict(iterations=n, hours=usual, hours_stress=slow, cost=usual * (price + disk_ip) + transfer,
                                cost_stress=slow * (cap + disk_ip) + transfer,
                                eligible=price <= cap and slow * 60 <= minutes and ceiling <= remaining))
    return dict(spent=spent, reserve=reserve, remaining=remaining, reference=identity['config_hash'],
                times=params, zone=az, price=price, effective=effective, high=max(r for _, r in records),
                hourly_cap=cap, disk_ip=disk_ip, transfer=transfer, minutes=minutes, ceiling=ceiling,
                total_reserved=spent + reserve + ceiling, projections=projections)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', type=Path)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    result = estimate(args.runs)
    out = HERE / 'large-iter-budget.json'
    if args.check:
        assert result == load(out)
    else:
        out.write_text(json.dumps(result, indent=2) + '\n', encoding='utf8')
    print('Total including reserves: $%.4f' % result['total_reserved'])
    for entry in result['projections']:
        print(entry)
