"""Unconditional class-weighted Call minus Fold for every single-opener, no-flat HU closing decision."""
from argparse import ArgumentParser
from math import fsum,isfinite
from pathlib import Path
from statistics import mean

from rank_response import MODES,DRAWS,COMBOS,TOTAL_COMBOS,checksum,load,write,rows

SEATS=('BTN','SB','BB','CO')


def select(profile):
    nodes={tuple(r['path']):r for r in profile['nodes']}
    for path,r in nodes.items():
        raises=[i for i,a in enumerate(path) if a.startswith('raise-to:')]
        if len(raises) not in (1,2) or any(a.startswith('call:') for a in path):
            continue
        for j,action in enumerate(r['actions']):
            if not action.startswith('call:') or path+(action,) in nodes:
                continue
            caller=r['actor']
            other=nodes[path[:raises[-1]]]['actor']
            if caller==other or r['actions'][0]!='fold' or 'all-in' in action:
                raise ValueError('not a closing HU call')
            # These two test tables have only SB, BB, CO (when present), BTN, in that flop order.
            order=(1,2,3,0)
            yield path,dict(actor=caller,other=other,action=j,call=action,raises=len(raises),
                            ip=order.index(caller)>order.index(other),later=caller>other)


def price(row,key,j):
    v=row[key]
    if len(v)!=169 or not all(p and p[0] is not None and p[j] is not None for p in v):
        raise ValueError('unavailable price')
    return fsum(w*(p[j]-p[0]) for w,p in zip(COMBOS,v,strict=True))/TOTAL_COMBOS


def analyze(a,c):
    root=a.study/'study184'/c
    end_path=a.records/f'rank-end-{c}.json'
    sig_path=a.records/f'rank-signal-{c}.json'
    end,signals=load(end_path),load(sig_path)
    if signals['source']!=checksum(end_path):
        raise ValueError('different score source')
    results=[]
    for i,g in enumerate('ab'):
        for j,m in enumerate(MODES):
            idx=i*2+j
            folder=root/g/m
            tpath=a.records/f'rank-train-{c}-{g}-{m}.json'
            t=load(tpath)
            pf=folder/'pf-all.json'
            if checksum(tpath)!=end['training'][idx] or t['files'][pf.name]!=checksum(pf):
                raise ValueError('wrong endpoint')
            selected=dict(select(load(pf)))
            def read(file,sha):
                if checksum(file)!=sha:
                    raise ValueError('score hash changed')
                book={tuple(r['path']):r for r in rows(file) if tuple(r['path']) in selected}
                if book.keys()!=selected.keys():
                    raise ValueError('missing training or evaluation decisions')
                for k,v in selected.items():
                    r=book[k]
                    if r['actor']!=v['actor'] or r['actions'][v['action']]!=v['call'] or r['actions'][0]!='fold':
                        raise ValueError('mismatched closing price')
                return book
            signal=signals['data'][idx]
            training=read(folder/'training.jsonl.zst',signal['training'])
            def scores(directory,prefix,items):
                return [read(directory/f"{prefix}-all-{x['draw']}.jsonl.zst",x['prices']) for x in items]
            own=scores(folder,'all',end['native'][idx]['rows'])
            bank=scores(root/'end-prices',f'control{idx}',end['paired'][m][2*i:2*i+2])
            paths=[]
            for key,v in sorted(selected.items()):
                k=v['action']
                item=dict(**v,path=list(key),all=price(training[key],'all_ev',k),recent=price(training[key],'recent_ev',k),
                          native=[price(q[key],'ev',k) for q in own],bank=[price(q[key],'ev',k) for q in bank])
                if not all(map(isfinite,[item['all'],item['recent'],*item['native'],*item['bank']])):
                    raise ValueError('non-finite prices')
                paths.append(item)
            check,=[p for p in paths if p['actor']==2 and p['other']==1 and p['raises']==1]
            for k in ('all','recent','native','bank'):
                x,y=(mean(check[k]),signal[k]['pooled']) if k in ('native','bank') else (check[k],signal[k])
                if abs(x-y['call_fold'])>1e-10:
                    raise ValueError('SB opening does not reproduce')
            if any((x['path'],x['actor'],x['other'])!=(y['path'],y['actor'],y['other'])
                   for x,y in zip(paths,results[0]['paths'] if results else paths,strict=True)):
                raise ValueError('different paired paths')
            results.append(dict(seed=t['seed'],mode=m,paths=paths))
    out=dict(source=checksum(end_path),signal=checksum(sig_path),case=c,results=results)
    dest=a.records/f'hu-roles-{c}.json'
    if a.stage=='check':
        if load(dest)!=out:
            raise ValueError('changed role panel')
    else:
        write(dest,out)
    for group in zip(*(r['paths'] for r in results),strict=True):
        v=group[0]
        print(c,SEATS[v['actor']],SEATS[v['other']],v['raises'],'IP' if v['ip'] else 'OOP',
              'later' if v['later'] else 'earlier',[round(mean(r['bank'])-r['all'],4) for r in group])


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('records',type=Path)
    p.add_argument('stage',choices=('collect','check'))
    p.add_argument('cases',nargs='+',choices=DRAWS)
    a=p.parse_args()
    for c in a.cases:
        analyze(a,c)
