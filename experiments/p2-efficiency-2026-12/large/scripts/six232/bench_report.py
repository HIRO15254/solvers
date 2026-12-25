"""Keep measured throughput independent of the price snapshot used for placement."""
import hashlib
import statistics

import bench
import host as h

D=bench.D
OUT=h.HERE.parent.parent


def main():
    history=[h.load(f) for f in sorted(D.glob('guest-*.json'))]
    runs=[x for x in history if x.get('result')]
    if any('id' in x and not x.get('end') for x in history):raise RuntimeError('unreleased guest')
    if any(not h.load(f)['released'] for f in D.glob('*-access.json')):raise RuntimeError('unreleased access')
    if len({r['machine'] for r in runs})!=len(runs):raise ValueError('aggregate repeated hosts separately')
    for k in ('binary','tree','range10'):
        if len({r['result'][k] for r in runs})!=1:raise ValueError('mismatch: '+k)
    data=h.load(D/'world.json')
    pools=[r for r in data['result']['markets'] if r.get('min_price_usd') and (r.get('quota') or {}).get('value',0)>=bench.cpus(r['type'])]
    t0=next(r['result']['median'] for r in runs if r['machine']=='c5a.8xlarge')
    rows=[];records=[]
    for r in runs:
        res=r['result'];t=res['median'];m=r['machine']
        threads=bench.cpus(m)
        cfg=(D/'bench.toml').read_bytes().replace(b'threads = 32',f'threads = {threads}'.encode())
        assert hashlib.sha256(cfg).hexdigest()==res['config']
        assert len(res['seconds'])==8 and statistics.median(res['seconds'])==t
        spot=min((x for x in pools if x['type']==m),key=lambda x:x['min_price_usd'])
        rate=spot['min_price_usd']
        # 8,000 sweeps plus evaluation/refresh CPU time scaled from Study223.
        # Budget a fixed 1.1 h for checkpoint I/O, segment startup and recovery checks.
        # A short sample cannot predict sustained CPU on Flex instances.
        hours=None if '-flex.' in m else 1.1+16.9*t/t0
        row=dict(type=m,threads=threads,config=res['config'],az=r['az_id'],cpu=res['cpu'],measured_at=res['measured_at'],seconds=res['seconds'],median_s=t,
                 speedup=t0/t,launch_usd_h=r['price'],launch_iter_per_usd=3600/t/r['price'],
                 quote_az=spot['cheapest_az_id'],quote_region=spot['region'],quote_usd_h=rate,
                 projected_iter_per_usd=3600/t/rate,break_even_vs_c5a_usd_h=t0/t*.1477,
                 estimated_hours=hours,estimated_compute_usd=hours*(rate+.022) if hours else None)
        rows.append(row)
        print(m,r['zone'],r['price'],f"{t:.3f} {t0/t:.2f}x {3600/t/r['price']:.0f} actual; {spot['region']} {rate:.4f} {3600/t/rate:.0f} projected; parity {row['break_even_vs_c5a_usd_h']:.4f}")
        records.append(dict(project='solvers',workload=f'p2-large-6max-seat-{threads}t-study233-v1',type=m,
                            metric='median_iteration_seconds',value=t,unit='s/iter',measured_at=res['measured_at'],
                            notes=f"Spot {r['az_id']}, {res['cpu']}, ${r['price']}/h. Phase 2 sweeps 3-10, 32 boards/seat; full PF feedback each sweep. Excludes 3-way refresh, eval, checkpoint. n=1 host. Binary {res['binary'][:16]}, config {res['config'][:16]}"))
    shared={k:runs[0]['result'][k] for k in ('binary','tree','range10')}
    cost=sum((r['end']-r['start'])*(r.get('price',r['cap'])+.01)/3600 for r in history if 'end' in r)
    upper=sum((r['end']-r['start'])*(r['cap']+.03)/3600 for r in history if 'end' in r)
    print('study233 estimate',round(cost,4),'ceiling',round(upper,4),'overall provision',round(h.load(h.PREVIOUS)['total_upper']+upper+h.RESERVE,4))
    doc=dict(quote_as_of=data['as_of'],price_period=data['period'],hashes=shared,estimate_usd=cost,provision_usd=upper,
             timings=sorted(rows,key=lambda row:-row['projected_iter_per_usd']),
             attempts_without_samples=[dict(type=r['machine'],region=r['zone'][:-1],error=r['error']) for r in history if 'error' in r])
    h.save(OUT/'six-spot-benchmark.json',doc)
    h.save(OUT/'six-spot-records.json',records)
    target=h.ROOT/'public/six-233'
    target.mkdir(exist_ok=True)
    h.save(target/'benchmark.json',doc)
    h.save(target/'records.json',records)


if __name__=='__main__':main()
