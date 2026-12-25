"""Compare action choices on the reference's own reached hands, not by proximity.

Full starting ranges, cash games. Each alternative changes one choice, then
returns to the reference profile. The first decision per seat and the first
encounter with each raise level are separate experiments. Do not sum them.
"""
from argparse import ArgumentParser
from collections import defaultdict
from contextlib import ExitStack
import json
import math
from pathlib import Path
import subprocess

from compare import index, rows_at
from screen import checksum


def counts(binary,profile,seats,deals):
    hits={}
    with subprocess.Popen([binary,'--visits',str(seats),str(deals),profile],stdout=subprocess.PIPE)as proc:
        for line in proc.stdout:
            key,row=json.loads(line);path=tuple(key)
            if path in hits or len(row)!=169 or min(row)<0 or not 0<sum(row)<=deals:
                raise ValueError('bad sampled visit record')
            hits[path]=[(i,n)for i,n in enumerate(row)if n]
        if proc.wait() or sum(n for _,n in hits[()])!=deals:
            raise ValueError('incomplete sampling')
    return hits


def experiments(nodes,path,seat):
    # All prefixes are actual previous public decisions. A family can recur
    # after another raise (4bet and above), so gate each seat separately.
    families=['unopened','open','3bet','4bet+']
    first=True;seen=set();raises=0
    for i,act in enumerate(path):
        if nodes[path[:i]][0]==seat:
            first=False;seen.add(raises)
        if act.startswith('raise-to:'):
            raises=min(3,raises+1)
    if first:
        yield 'first'
    if raises not in seen:
        yield families[raises]


def metrics():
    return dict(visited=0,priced=0,change=0.,positive=0.,negative=0.,best=0.,tv=0.)


def score(a):
    run=json.loads((a.run/'run.json').read_bytes())
    if run['utilityUnit']!='BB':
        raise ValueError('cash utilities required')
    positions={r['seat']:r['position'] for r in run['evaluation']['seats']}
    visits=counts(a.sampler,a.profile,len(positions),a.deals)
    files=[a.profile,*a.others]
    output=dict(solution=checksum(a.run/'solution.mwsol'),iterations=run['iterations']-run['pass1Iterations'],
                source=checksum(a.profile),deals=a.deals,boards=None,alternatives=[])
    with ExitStack() as stack:
        pairs=[stack.enter_context(index(f))for f in files]
        nodes=pairs[0][0]
        for other,_ in pairs[1:]:
            if nodes.keys()!=other.keys() or any(r[:2]!=other[k][:2]for k,r in nodes.items()):
                raise ValueError('incompatible PF trees')
        tables=[defaultdict(metrics)for _ in a.others]
        proc=stack.enter_context(subprocess.Popen([a.reader,a.run/'solution.mwsol'],stdout=subprocess.PIPE))
        h=json.loads(next(proc.stdout))
        if (h['hash'],h['count'],h['iterations'],h['first'])!=(run['configHash'],len(nodes),run['iterations'],run['pass1Iterations']):
            raise ValueError('solution does not belong to run')
        output['boards']=h['boards'];seen=set();largest=0.
        for line in proc.stdout:
            path,seat,actions,_,saved,ev=json.loads(line);path=tuple(path);width=len(actions)
            if path in seen or nodes[path][:2]!=(seat,tuple(actions)):
                raise ValueError('solution and profile tree mismatch')
            seen.add(path)
            src=rows_at(pairs[0][1],nodes[path][2],width)
            # Solution uses f32 and may use normalized u16 packing. Use the
            # unrounded export for pricing, never the packed probabilities.
            for c,prob in enumerate(saved):
                for j,p in enumerate(prob):
                    largest=max(largest,abs(src[c*width+j]-p))
            if path not in visits:
                continue
            keys=[(e,positions[seat])for e in experiments(nodes,path,seat)]
            if not keys:
                continue
            for (other,f),summary in zip(pairs[1:],tables,strict=True):
                dest=rows_at(f,other[path][2],width)
                stats=[summary[key]for key in keys]
                for c,n in visits[path]:
                    for row in stats:
                        row['visited']+=n
                    if not ev[c]:
                        continue
                    if len(ev[c])!=width or not all(map(math.isfinite,ev[c])):
                        raise ValueError('invalid action values')
                    start=c*width;best=max(ev[c]);change=room=tv=0.
                    for j,v in enumerate(ev[c]):
                        p=src[start+j];delta=dest[start+j]-p
                        change+=delta*(v-best);room+=p*(best-v);tv+=abs(delta)*.5
                    if change>room+1e-9:
                        raise ValueError('alternative exceeds best action')
                    for row in stats:
                        row['priced']+=n;row['change']+=n*change;row['best']+=n*room
                        row['positive']+=n*max(change,0);row['negative']+=n*min(change,0);row['tv']+=n*tv
        if proc.wait() or seen!=nodes.keys() or not visits.keys()<=seen or largest>1e-4:
            raise ValueError(f'incomplete or mismatched profile, max probability error {largest}')
        output['packing_max']=largest
    for file,summary in zip(a.others,tables,strict=True):
        result=dict(profile=checksum(file),experiments={})
        for key in ['first','unopened','open','3bet','4bet+']:
            by_seat={pos:row for (kind,pos),row in summary.items()if kind==key}
            if not by_seat:
                continue
            if any(r['visited']>a.deals for r in by_seat.values()):
                raise ValueError('more than one substitution per seat')
            total={k:math.fsum(r[k]for r in by_seat.values())for k in metrics()}
            scale=a.deals*len(positions)
            item=dict(visits=int(total['visited']),priced=int(total['priced']),by_seat=by_seat,
                      mean_change=total['change']/scale,mean_positive=total['positive']/scale,
                      mean_negative=total['negative']/scale,best_change=total['best']/scale,
                      tv=total['tv']/total['priced'] if total['priced'] else None)
            result['experiments'][key]=item
            print('CHOICE',file,key,item['visits'],item['priced'],item['mean_change'],item['best_change'],flush=True)
        output['alternatives'].append(result)
    return output


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('reader',type=Path)
    p.add_argument('sampler',type=Path)
    p.add_argument('run',type=Path)
    p.add_argument('profile',type=Path)
    p.add_argument('others',nargs='+',type=Path)
    p.add_argument('--deals',type=int,default=1000000)
    p.add_argument('--out',type=Path,required=True)
    doc=score(args:=p.parse_args())
    with args.out.open('x',encoding='utf8')as f:
        json.dump(doc,f,indent=2,allow_nan=False);f.write('\n')
