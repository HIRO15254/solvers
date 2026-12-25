"""Switch only the subtree reached after all nonblinds fold; verify RFI prices over all 169 hands."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from id_roles_grade import DRAWS,load,write,checksum,paths,replay,report,cohort,measure,rfi_rows
from id_windows import rfi
from paired_bank import original_price
from view_mix import frequency,shift


MODES={'sb':(1,),'bb':(2,),'both':(1,2)}


def in_branch(n,seats):
    return n['path'][:seats-2]==['fold']*(seats-2)


def policies(a,c,g,src,root):
    home=a.study/'study194'/c/g
    paths=[home/m/'pf-all.json' for m in ('same','split')]
    if [checksum(x) for x in paths]!=[src['native'][g][m]['pf'] for m in ('native','split')]:
        raise ValueError('control changed')
    left,right=map(load,paths)
    seats=int(c[1]);counts=[0,0];responses=[]
    for r,t in zip(left['nodes'],right['nodes'],strict=True):
        if any(r[k]!=t[k] for k in ('actor','actions','path')):
            raise ValueError('menu mismatch')
        if in_branch(r,seats):
            if r['actor'] not in (1,2):
                raise ValueError('not a blind')
            counts[r['actor']-1]+=1
        p=r['actor'];k=r['path']
        if (p not in (1,2) or len(k)!=seats-3+p or k.count('fold')!=len(k)-1 or
            not any(x.startswith('raise-to:') for x in k)):
            continue
        acts=r['actions']
        if len(acts)!=3 or acts[0]!='fold' or not acts[1].startswith('call:') or not acts[2].startswith('raise-to:'):
            raise ValueError('unexpected isolation menu')
        u,v=(s['probabilities'] for s in (r,t))
        delta=[shift(x,y) for x,y in zip(u,v,strict=True)]
        raise_call,fold_call=frequency([[x,y] for x,y,_ in delta])
        before,after=frequency(u),frequency(v)
        if abs(after[1]-before[1]-raise_call-fold_call)>1e-10:
            raise ValueError('missing Call mass')
        responses.append(dict(actor=p,path=k,actions=acts,branch=in_branch(r,seats),before=before,after=after,
                              raise_call=raise_call,fold_call=fold_call))
    if min(counts)<=0 or len(responses)!=2*seats-3 or sum(r['branch'] for r in responses)!=1:
        raise ValueError('wrong paths')
    files=[]
    for mode,actors in MODES.items():
        nodes=[t if in_branch(r,seats) and r['actor'] in actors else r for r,t in zip(left['nodes'],right['nodes'],strict=True)]
        doc=dict(left,nodes=nodes)
        path=root/f'{g}-{mode}.json'
        if a.stage=='grade':
            path.write_text(json.dumps(doc,separators=(',',':'),allow_nan=False),encoding='utf8')
        if load(path)!=doc:
            raise ValueError('wrong switched rows')
        files.append(path)
    return files,dict(counts=counts,responses=responses)


def validate_prices(x,y,c):
    for p in set(range(int(c[1])))-{1,2}:
        for k in ('path','actions','probabilities','ev'):
            if x[p][k]!=y[p][k]:
                raise ValueError(('nonblind changed',p,k))


def run(a,c):
    _,game,selector=paths(a.study,c)
    fixed=selector/'pf-all.json'
    ref=a.records/f'id-grades-{c}.json'
    src=load(ref)
    origin=a.records/f'paired-end-{c}.json'
    control=load(origin)
    bank=a.study/'study178'/c/'bank'
    menu=load(a.records/f'menu-transfer-{c}.json')
    if (checksum(origin)!=src['source'] or checksum(fixed)!=menu['cohort'] or checksum(bank/'trial.json')!=menu['trial'] or
            any(checksum(bank/k)!=v for k,v in src['bank']['sha256'].items()) or checksum(a.binary)!=src['bank']['binary']):
        raise ValueError('changed grade')
    root=a.study/'study195'/c
    root.mkdir(parents=True,exist_ok=True)
    files=[];analysis={};cross=[]
    for g in 'ab':
        paths_,analysis[g]=policies(a,c,g,src,root)
        files.extend(paths_)
        other=a.study/'study181'/c/g/'pf-original.json'
        if checksum(other)!=load(a.records/f'menu-train-{c}-{g}.json')['files']['original']:
            raise ValueError('secondary selector mismatch')
        cross.append(cohort(other,f'raise-to:{game.opening}'))
    dest=root/'bank.json';folder=root/'bank'
    if a.stage=='grade':
        write(dest,replay(a.binary,a.cache,bank,folder,files,seed=DRAWS[c]))
    prices=load(dest)
    if prices['profiles']!=[checksum(f) for f in files] or any(prices[k]!=src['bank'][k] for k in ('sha256','binary','eval_seed','threads','eval_boards')):
        raise ValueError('changed holdout')
    paired=report(root,game,prices,modes=list(MODES),prices_dir=folder,fixed_paths=[fixed,fixed])['paired']
    prices.pop('scores')
    for l,base in enumerate(src['paired']['native']):
        i,d=base['learner'],base['draw']
        p=original_price(a.study,c,control,'shared',i,d)
        if checksum(p)!=base['prices']:
            raise ValueError('missing baseline')
        ref_rows=rfi(p)
        for j,m in enumerate(MODES):
            row=paired[m][l]
            if (row['learner'],row['draw'])!=(i,d):
                raise ValueError('wrong pairing')
            f=folder/f'control{i*len(MODES)+j}-all-{d}.jsonl.zst'
            validate_prices(ref_rows,rfi(f),c)
            row.pop('other')
            row.update(prices=checksum(f),cross=measure(rfi_rows(f),cross[1-i]))
    result=dict(source=checksum(ref),profiles=analysis,bank=prices,paired=paired)
    out=a.records/f'id-bvb-{c}.json'
    if a.stage=='check':
        if load(out)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('different replay')
    else:
        write(out,result)
    for m,v in [('native',src['paired']['native']),*paired.items(),('split',src['paired']['split'])]:
        for i in range(2):
            z=[r for r in v if r['learner']==i]
            print(c,m,i,[round(mean(r[k] for r in z),6) for k in ('conv','held','absolute','bias')],
                  [round(mean(y for r in z for p,y in r['gains'].items() if int(p)==b),6) for b in (1,2)],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    p.add_argument('case',choices=DRAWS)
    a=p.parse_args()
    run(a,a.case)
