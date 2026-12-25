"""Offline planning model: no AWS client, solve or modification of either input."""
import json
import math
import re
import subprocess
import tomllib

from compact_six import DUMP, OUTPUT
from id_persistence import load, checksum, write
from large_iter_budget import RECEIPTS
from seat_capacity import STUDY, RECORDS, GIB, BASE
from spot_break_even import quotes

SCRATCH = STUDY/'study218'
DISK_IP = .022  # 64 GiB gp3 at baseline throughput + one IPv4, planning allowance
TRANSFER = .23  # small outputs only, not retrieval of the full training checkpoint


def leaves(path, seats):
    target = SCRATCH/f'{seats}-pf.json'
    log = subprocess.check_output([DUMP,'--config',path,'--output',target], text=True, timeout=15)
    nodes = {tuple(r['path']):r['actions'] for r in load(target)['nodes']}
    counts = {2:0,3:0}
    for p, actions in nodes.items():
        for a in actions:
            q = p+(a,)
            if q in nodes:
                continue
            active = seats-q.count('fold')
            if active-sum(x.endswith(':all-in') for x in q)>=2:
                counts[active]+=1
    assert f'{sum(counts.values())} flop leaves' in log
    return dict(hu=counts[2],three=counts[3],nodes=1+sum(map(len,nodes.values())))


def records(path):
    return [json.loads(row) for row in (STUDY/path).read_bytes().splitlines()]


def calibration(budget):
    old = leaves(STUDY/BASE,8)
    new = leaves(OUTPUT,6)
    base, = [r for r in load(RECORDS/'seat-capacity.json')['rows'] if r['config_hash']==budget['reference']
             and r['threads']==96]
    assert base['source_sha256']==checksum(STUDY/BASE)
    dry = load(STUDY/'study217/six-16.json')['resources']
    assert old['nodes']==base['resources']['nodes'] and new['nodes']==dry['nodes']
    assert load(STUDY/'spot.json')['machine']==load(STUDY/'challenger/spot.json')['machine']=='c6i.24xlarge'
    jobs = records('challenger/challenge-run/events.jsonl')
    refresh = [re.search(r'solved=(\d+) fallbacks=(\d+) seconds=([\d.]+)',j['message'])
               for j in jobs if j.get('message','').startswith('leaf3 refresh')]
    assert len(refresh)==6 and all(int(m[1])+int(m[2])==old['three'] for m in refresh)
    storage = [q for q in records('steady/storage.jsonl') if q['event']=='checkpoint']
    first = [r for r in records('steady/trace.jsonl') if r['phase']==1]
    finish, = [r for r in first if r['event']=='QUALITY' and r['t']==1000]
    saves = sum(r['seconds'] for r in storage if r['utc']<=finish['utc'])
    evals = sum(r['eval']['evaluation_seconds'] for r in first if r['event']=='QUALITY')
    duration = next(r['s'] for r in first if r['event']=='COMPUTE' and r['t']==1000)
    first_step = (duration+finish['eval']['evaluation_seconds']-evals-saves)/1000
    times = budget['times']
    slots = dry['strategyBytes']/base['resources']['strategyBytes']
    return dict(old=old,new=new,slots=slots,work=max(slots,new['hu']/old['hu']),
                three_ratio=new['three']/old['three'],first=first_step,step=times['step_mean'],
                refresh=max(float(m[3]) for m in refresh),evaluation=times['evaluation'],
                save=max(r['seconds'] for r in storage)*slots)


def project(c,threads,n,mult):
    # Equal per-vCPU throughput is an assumption, not a benchmark. Slow case adds 35% wall time.
    ratio = 96/threads*mult
    step = c['step']*c['work']*ratio
    first = 1000*c['first']*c['work']*ratio
    updates = (1+min(1000,n)//100)*c['refresh']*c['three_ratio']*ratio
    # Include both uniform profiles and both final grades, also for a partial last block.
    grade = (4+math.ceil(n/500))*c['evaluation']*c['work']*ratio
    compute = first+step*n+updates+grade
    saves = (2+math.ceil(compute/5400))*c['save']*mult
    fixed = 1800*mult
    return dict(seconds_per_step=step,first=first,final=step*n,refresh=updates,grade=grade,
                saves=saves,fixed=fixed,hours=(compute+saves+fixed)/3600)


def estimate():
    SCRATCH.mkdir(exist_ok=True)
    cfg = tomllib.loads(OUTPUT.read_text(encoding='utf8'))
    solver = cfg['solver']
    assert solver==tomllib.loads((STUDY/BASE).read_text(encoding='utf8'))['solver']
    assert solver['stop']==dict(max_iterations=6000,check_every=500) and solver['leaves']['first_pass_iterations']==1000
    assert cfg['run']['checkpoint_interval']=='90m'
    solve = solver['values']['solve']
    assert (solve['refresh_every'],solve['refresh_until'],solver['leaves']['eval_boards'])==(100,1000,1024)
    budget = load(RECORDS/'large-iter-budget.json')
    bills = [load(STUDY/p/'cost.json') for p in RECEIPTS]
    assert all(x['terminated'] for x in bills)
    spent = sum(x['est'] for x in bills)
    reserve = budget['reserve']
    available = 50-spent-reserve
    assert abs(available-budget['remaining'])<1e-8
    prices = load(RECORDS/'spot-six-history.json')
    assert prices['product']=='Linux/UNIX' and prices['region']=='sa-east-1'
    tree = load(RECORDS/'compact-six.json')
    assert tree['config']==checksum(OUTPUT)
    model = calibration(budget)
    options = []
    for threads,cap,limit in [(32,.23,27),(16,.15,40)]:
        machine = f'c6i.{threads//4}xlarge'
        rates = quotes(prices,machine)
        ram = tree['resources'][str(threads)]['bytes']/GIB
        assert ram<threads*2*.8 and rates['high']<=cap
        ceiling = limit*(cap+DISK_IP)+TRANSFER
        assert ceiling<available and spent+reserve+ceiling<=50
        # Stop compute early; the last half hour belongs to final evaluation, export and termination.
        cutoff = limit-.5
        plans=[]
        for mult in [1,1.35]:
            price = (rates['spot'] if mult==1 else cap)+DISK_IP
            rows=[]
            for n in range(500,6001,500):
                r = project(model,threads,n,mult)
                rows.append(dict(iterations=n,**r,cost=r['hours']*price+TRANSFER,fits=r['hours']<=cutoff))
            feasible = [r for r in rows if r['fits']]
            assert feasible and all(r['cost']<=ceiling for r in feasible)
            plans.append(dict(multiplier=mult,max_iterations=feasible[-1]['iterations'],rows=rows))
        options.append(dict(machine=machine,threads=threads,gib=ram,rates=rates,cap=cap,limit=limit,
                            cutoff=cutoff,ceiling=ceiling,total=spent+reserve+ceiling,plans=plans))
    return dict(start=prices['start'],end=prices['end'],spent=spent,reserve=reserve,available=available,
                disk_ip=DISK_IP,transfer=TRANSFER,config=tree['config'],model=model,options=options)


def report(data):
    big, small = data['options']
    a,b = big['plans']
    ref = a['rows'][-1]
    def result(r):
        return f'{r["hours"]:.2f} h / ${r["cost"]:.2f}' if r['fits'] else '時間超過'
    rows = ''.join(f'<tr><td>{r["iterations"]:,}</td><td>{result(r)}</td><td>{result(s)}</td>'
                   f'<td>{result(t)}</td></tr>' for r,s,t in zip(a['rows'],b['rows'],small['plans'][0]['rows'])
                   if r['iterations']%1000==0)
    parts = '、'.join(f'{label} {ref[key]/3600:.2f} h' for key,label in
                     [('first','第1パス'),('final','最終パス'),('refresh','3人表更新'),('grade','評価'),
                      ('saves','保存'),('fixed','準備と回収')])
    m = data['model']
    return f'''<!doctype html><html lang="ja"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>6-max Large｜残予算と反復数</title><style>
body{{background:#101923;color:#e1e9f3;font:15px/1.7 system-ui,sans-serif;margin:1.6rem auto;max-width:960px;padding:0 15px 3rem}}
a{{color:#8ddaff;margin-right:1em}}h1{{font-size:1.45rem}}h2{{font-size:1.12rem;margin:1.3em 0 .4em}}strong{{color:#70e8c4}}
p{{margin:.5em 0}}table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}td,th{{padding:.4rem;text-align:right;white-space:nowrap;border-bottom:1px solid #384756}}th,small{{color:#afc1d4}}tbody tr:last-child{{background:#193740}}div{{overflow:auto}}
</style><nav><a href="index.html">進捗</a><a href="rare-lines.html">6人版の設定</a><a href="large-6max.toml" download>入力（既定16スレッド）</a></nav>
<h1>6-max Large：残予算で最終パスを何回回せるか</h1>
<p><strong>未起動・試算</strong>　推奨は {big['rates']['zone']} の {big['machine']} Spot。64 GiB、実行時に32スレッドを指定、推定メモリ{big['gib']:.2f} GiB。初回1,000回は別に実行し、最終パスは設定上限の6,000回を目標にします。</p>
<p>8台の使用概算 ${data['spent']:.4f} ＋ 留保 ${data['reserve']:.2f}。$50から差し引いた新規枠は <strong>${data['available']:.4f}</strong>。</p>
<div><table><thead><tr><th>最終パス</th><th>32 vCPU 基準</th><th>32 vCPU 遅い場合</th><th>16 vCPU 基準</th></tr></thead><tbody>{rows}</tbody></table></div>
<p>各行はゼロからの累計で、足し合わせません。32 vCPUの基準は毎時${big['rates']['spot']:.4f}、遅い場合は所要時間を35%増やした上で毎時${big['cap']:.2f}。16 vCPUは{small['machine']}、毎時${small['rates']['spot']:.4f}。いずれもディスクとIPv4に毎時${data['disk_ip']:.3f}、小さい成果物の転送に${data['transfer']:.2f}を加算。</p>
<h2>開始後の判断（提案）</h2>
<p>最終パス1,000回の時点で実測の通常反復時間、保存・評価の費用を差し引き、残る時間で完了できる500回単位に修正。以降は3人表が固定されます。通常反復の基準は{ref['seconds_per_step']:.2f}秒。500回ごとにレンジと混合ハンドのEVを確認し、反復数を収束の証拠にはしません。</p>
<p>毎時${big['cap']:.2f}を超えたら起動しない。起動から26時間30分までに学習を止め、残り30分は評価・回収・終了用。27時間分を単価上限で計上すると追加${big['ceiling']:.3f}、留保込み${big['total']:.4f}。中断時の再起動は別途残額を確認します。</p>
<h2>6,000回の基準内訳</h2>
<p>{parts}。</p>
<p>旧8人版の96 vCPU実測から推定。通常反復と評価は戦略データ量比{m['slots']:.1%}、3人表は対象地点数比{m['new']['three']}/{m['old']['three']}を使用。vCPUあたりの処理速度は同じと仮定。6人版での実測値ではなく、35%増も保証上限ではありません。</p>
<small>EC2 Spot Linux/UNIX・{data['end'][:13]}時 UTCまでの72時間。推奨先は毎時${big['rates']['low']:.4f}〜${big['rates']['high']:.4f}。空き容量・中断・再試行・フルチェックポイントの外部転送・別途の独立評価は含みません。</small></html>'''


if __name__=='__main__':
    result = estimate()
    write(RECORDS/'six-budget.json',result)
    (STUDY/'public/six-budget.html').write_text(report(result),encoding='utf8')
    print(result['model'])
    for option in result['options']:
        print(option['machine'], option['rates'],option['ceiling'],option['total'])
        for plan in option['plans']:
            print(plan['multiplier'],plan['max_iterations'],[(r['iterations'],round(r['hours'],2),round(r['cost'],2)) for r in plan['rows'] if r['iterations']%1000==0])
