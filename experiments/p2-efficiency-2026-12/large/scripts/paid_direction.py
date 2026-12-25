"""Can the last two cumulative strategies and stored hand EVs save future work?

Use only data available at the checkpoint. The direction is diagnostic:
accept or suppress it for a whole class, never delete a legal action.
"""
from argparse import ArgumentParser
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time

from extend_pair import WARM, measure
from panel import gap, grade
from screen import checksum, movement
from time_panel import matched_short
from tilt import exchange, read_source


def forward(old, current, ev):
    if any(x<0 or not math.isfinite(x) for x in old+current) or any(abs(math.fsum(p)-1)>1e-6 for p in [old,current]):
        raise ValueError('bad action probabilities')
    # Keep at least half of each current probability. Use one step size per
    # row: clipping the actions independently can rotate an EV-losing step.
    delta = [x-y for x,y in zip(current,old,strict=True)]
    length = min([1.,*(.5*x/-d for x,d in zip(current,delta,strict=True) if d<0)])
    if length==0 or not any(delta):
        return current,False
    y = [x+length*d for x,d in zip(current,delta,strict=True)]
    scale = math.fsum(y)
    result = [v/scale for v in y]
    if any((v>0)!=(x>0) for v,x in zip(result,current,strict=True)):
        raise ValueError('support changed')
    if not ev:
        return result,False
    if not all(math.isfinite(v) for v in ev):
        raise ValueError('non-finite hand value')
    gain = math.fsum((v-x)*pay for v,x,pay in zip(result,current,ev,strict=True))
    return result,gain>0


def response_mix(reader, cache, folder, source, tmp, record):
    from ensemble import mix

    def replay(target, files, **env):
        settings = dict(os.environ, GAME_FILE=str(folder/'input.toml'), EQUITY_DIR=str(cache),
                        RUN_DIR=str(folder/'run'), REFERENCE=str(source), REPORT=str(target),
                        ALTERNATIVES=os.pathsep.join(map(str, files)), **env)
        subprocess.run([reader, 'seat_replay', '--ignored'], env=settings, check=True)
        report = json.loads(target.read_bytes())
        if (len(report['checks']) != 3 or len(report['rows']) != len(files)
                or any(r['absent'] or r['partial'] or abs(r['gain']-r['stored']) > 1e-7
                       for r in report['checks']) or any(any(r['restricted']) for r in report['rows'])):
            raise ValueError('incomplete best response')
        return report

    started = time.perf_counter()
    plan = tmp/'plan.json'
    ref = replay(tmp/'source.json', [source], RESPONSE_PLAN=str(plan))
    if any(ref['rows'][0]['total']):
        raise ValueError('source failed self-replay')
    files = {'source': source}
    weights = {'short': 1/64, 'long': 1/16}
    missing = {}
    for name, w in weights.items():
        files[name] = tmp/f'{name}.json'
        missing[name] = mix(source, plan, files[name], right_weight=w)
    elapsed = time.perf_counter()-started
    # Validate the reach-weighted mass independently of the construction.
    check = replay(tmp/'mixtures.json', [plan, files['short'], files['long']])
    gains = [r['gain'] for r in ref['checks']]
    errors = [max(abs(x - w*y) for x,y in zip(row['total'], gains, strict=True))
              for row,w in zip(check['rows'], [1., *weights.values()], strict=True)]
    if check['checks'] != ref['checks'] or max(errors) > 1e-8:
        raise ValueError('wrong realization plan')
    return files, dict(seed=record['seed'], arm=record['arm'], solution=checksum(folder/'run/solution.mwsol'),
                       profiles={k:checksum(v) for k,v in files.items()}, seconds=elapsed,
                       training_seconds=record['points'][-1]['seconds'], plan=checksum(plan),
                       changed={k:movement(source,files[k])['tv'] for k in weights}, weights=weights,
                       br=gains, realization_error=errors, empty=missing)


def make(reader,origin,record,tmp,*,swap=False,trend=False,mirror=None,response_cache=None):
    folder=origin/record['arm']
    if checksum(folder/'input.toml')!=record['config']:
        raise ValueError('input changed')
    old,last=record['points'][-2:]
    prior=folder/'384.json';path=folder/'512.json'
    if (old['t'],last['t'],old['profile'],last['profile'])!=(384,512,checksum(prior),checksum(path)):
        raise ValueError('invalid source profiles')
    if response_cache:
        return response_mix(reader,response_cache,folder,path,tmp,record)
    start=time.perf_counter()
    src=folder/'run/solution.mwsol'
    raw,values,meta=read_source(reader,folder/'run',path)
    if (meta['iterations']-meta['pass1Iterations'],meta['pass1Iterations'])!=(last['t'],32):
        raise ValueError('not the matching 512 solution')
    details = {}
    if mirror:
        from mirror_response import correct
        extra, counts, details = correct(mirror, folder, raw, values, tmp, 12551, record)
        out = {}
    elif swap or trend:
        out,counts=exchange(raw,values,previous=json.loads(prior.read_bytes()) if trend else None)
    else:
        earlier=json.loads(prior.read_bytes())
        out={'direction':[],'paid':[],'deep':[]}
        counts={k:0 for k in out}
        for before,now in zip(earlier['nodes'],raw['nodes'],strict=True):
            if any(before[k]!=now[k] for k in ('actor','path','actions')):
                raise ValueError('earlier tree mismatch')
            key=tuple(now['path']);deep=sum(a.startswith('raise-to:') for a in key)>=2
            rows={k:[] for k in out}
            for p,q,v in zip(before['probabilities'],now['probabilities'],values[key][0],strict=True):
                prediction,paid=forward(p,q,v)
                for label,use in [('direction',True),('paid',paid),('deep',paid and deep)]:
                    rows[label].append(prediction if use else q)
                    counts[label]+=int(use and prediction!=q)
            for k in out:
                out[k].append(dict(now,probabilities=rows[k]))
    files={'source':path}
    if mirror:
        files.update(extra)
    for k,n in out.items():
        target=tmp/f'{k}.json';target.write_text(json.dumps(dict(raw,nodes=n),separators=(',',':'),allow_nan=False),encoding='utf8')
        files[k]=target
    elapsed=time.perf_counter()-start
    if not mirror and not swap and not trend and not counts['direction']>counts['paid']>counts['deep']>0:
        raise ValueError('incomplete filters')
    return files,dict(seed=record['seed'],arm=record['arm'],profiles={k:checksum(v) for k,v in files.items()},
                      prior=checksum(prior),solution=checksum(src),seconds=elapsed,training_seconds=last['seconds'],
                      changed=counts,tv={k:movement(path,f)['tv'] for k,f in files.items() if k!='source'},**details)


def main(a):
    os.environ['PANEL_VERIFY_FIRST']='1'
    summary=dict(binary=checksum(a.binary),reader=checksum(a.reader),scores=[],inputs=[])
    if a.mirror:
        summary['mirror'] = checksum(a.mirror)
    with tempfile.TemporaryDirectory(dir=a.out.parent) as root:
        files=[]
        for src in a.origins:
            doc=json.loads((src/'result.json').read_bytes())
            if len(doc['cases'])!=2 or {c['arm'] for c in doc['cases']}!={'base',WARM}:
                raise ValueError('missing pair')
            for case in doc['cases']:
                if not matched_short(src/case['arm']/'input.toml',a.original/'input.toml'):
                    raise ValueError('different game')
                tmp=Path(root)/str(len(files));tmp.mkdir()
                paths,r=make(a.reader,src,case,tmp,swap=a.exchange,trend=a.trend,mirror=a.mirror,response_cache=a.response_cache)
                files.extend(paths.values());summary['inputs'].append(r)
                print('PAID_FILTER',case['seed'],case['arm'],r['changed'],round(r['seconds'],3),flush=True)
        if len({(r['seed'],r['arm']) for r in summary['inputs']})!=4:
            raise ValueError('need two paired seeds')
        proof=json.loads((a.original/'scores.json').read_bytes());other=json.loads((a.second/'second.json').read_bytes())
        if proof['checkpoint']!=other['original'] or other['reference']==proof['rows'][0]['profile']:
            raise ValueError('not distinct banks')
        for i,(folder,manifest,reference) in enumerate([(a.original,proof,proof['rows'][0]['profile']),(a.second,other,other['reference'])]):
            checkpoint=folder/'run/checkpoint.mwckpt';source=folder/'2-512.json'
            if (checksum(source)!=reference or checksum(checkpoint)!=manifest['checkpoint']
                    or checksum(folder/'input.toml')!=manifest['input']):
                raise ValueError('changed continuation')
            seed=(12633 if a.response_cache else 12553 if a.mirror else 12461 if a.exchange or a.trend else 12411)+i
            evaluations=grade(a.binary,checkpoint,[source,*files],['--seed',str(seed),'--eval-boards','32'])
            if gap(*evaluations[:2])!=0:
                raise ValueError('source mismatch')
            bank=dict(checkpoint=manifest['checkpoint'],seed=seed,boards=32,control=measure(evaluations[0]),rows=[])
            results=iter(evaluations[2:])
            for entry in summary['inputs']:
                row={k:measure(next(results)) for k in entry['profiles']}
                bank['rows'].append(dict(seed=entry['seed'],arm=entry['arm'],results=row))
                print('PAID_SCORE',i,entry['seed'],entry['arm'],[round(v['conv'],6) for v in row.values()],flush=True)
            summary['scores'].append(bank)
    with a.out.open('x',encoding='utf8') as f:
        json.dump(summary,f,indent=2,allow_nan=False);f.write('\n')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('binary',type=Path);p.add_argument('reader',type=Path)
    p.add_argument('original',type=Path);p.add_argument('second',type=Path)
    p.add_argument('origins',nargs=2,type=Path);p.add_argument('--out',type=Path,required=True)
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--exchange',action='store_true',help='split EV shifts into composition and aggregate changes')
    mode.add_argument('--trend',action='store_true',help='split pairwise shifts by agreement with 384 to 512 odds changes')
    mode.add_argument('--mirror',type=Path,help='paired action-value scorer with the residual checkpoint decoder')
    mode.add_argument('--response-cache',type=Path,help='use the seat_replay test reader and its equity cache to mix whole PF responses')
    main(p.parse_args())
