"""Compare shared/split boards × native/monotone action transport on the held-out 178 bank."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import mean

from held_grade import DRAWS,paths,checksum,load,write,report,replay,cohort,measure,rfi_rows
from id_windows import rfi,stats,snapshot,gap


MODES={'native':('same','all'),'drift':('same','drift'),'split':('split','all'),'both':('split','drift')}
FIELDS=('conv','held','absolute','signed','bias')


def price_native(root,ref,mode):
    case,pf=MODES[mode]
    src=root/case
    r=load(src/'trial.json')
    marks=[s for s in (src/'stderr.log').read_text(encoding='utf8').splitlines() if s.startswith('DRIFT ')]
    mark,=marks
    counts,elapsed=mark[6:].rsplit(' ',1)
    counts=json.loads(counts)
    if counts[2]<=0 or min(counts)<0 or not float(elapsed)>0:
        raise ValueError('empty transport')
    name='all-all' if pf=='all' else 'control0-all'
    hands=ref['hands']
    training=rfi(src/'training.jsonl.zst')
    path=[src/f"{name}-{r['eval_seed']+i}.jsonl.zst" for i in range(2)]
    evals=[rfi(p) for p in path]
    def values(h):
        p,i=h['actor'],h['index']
        return [gap(rows[p]['ev'][i]) for rows in evals]
    return dict(seconds=r['time']['seconds'],prefix=r['prefix_seconds'],rows=counts,adjust=float(elapsed),
                trial=checksum(src/'trial.json'),training=checksum(src/'training.jsonl.zst'),pf=checksum(src/f'pf-{pf}.json'),
                files=[checksum(p) for p in path],tail=stats(hands,lambda h:gap(training[h['actor']]['recent_ev'][h['index']])),
                display=stats(hands,lambda h:mean(values(h))),
                paired=stats(hands,lambda h:mean(values(h))-gap(training[h['actor']]['recent_ev'][h['index']])))


def grade(a,c):
    _,game,selector=paths(a.study,c)
    fixed=selector/'pf-all.json'
    root=a.study/'study194'/c
    bank=a.study/'study178'/c/'bank'
    ref=a.records/f'paired-end-{c}.json'
    old=load(ref)
    menu=load(a.records/f'menu-transfer-{c}.json')
    if (checksum(fixed)!=menu['cohort'] or checksum(bank/'trial.json')!=menu['trial'] or menu['bank']!=old['bank']['sha256'] or
            any(checksum(bank/k)!=v for k,v in menu['bank'].items()) or checksum(a.binary)!=old['bank']['binary']):
        raise ValueError('different holdout')
    native={}
    cross=[]
    for g in 'ab':
        other=a.study/'study181'/c/g/'pf-original.json'
        if checksum(other)!=load(a.records/f'menu-train-{c}-{g}.json')['files']['original']:
            raise ValueError('secondary cohort')
        cross.append(cohort(other,f'raise-to:{game.opening}'))
        control=snapshot(a.study/'study190'/c/g/'normal')
        native[g]={m:price_native(root/g,control,m) for m in MODES}
        expected=load(a.records/f'depth-train-{c}-{g}.json')['runs']['normal']
        if native[g]['native']['pf']!=expected['hashes']['pf-all.json']:
            raise ValueError('changed reference')
    modes=list(MODES)[1:]
    files=[root/g/d/f'pf-{p}.json' for g in 'ab' for m in modes for d,p in [MODES[m]]]
    folder=root/'bank'
    dest=root/'bank.json'
    if a.stage=='grade':
        write(dest,replay(a.binary,a.cache,bank,folder,files,seed=DRAWS[c]))
    prices=load(dest)
    if prices['profiles']!=[checksum(f) for f in files] or any(prices[k]!=old['bank'][k] for k in ('sha256','binary','eval_seed','threads','eval_boards')):
        raise ValueError('bank mismatch')
    panel=report(root,game,prices,modes=modes,prices_dir=folder,fixed_paths=[fixed,fixed])['paired']
    prices.pop('scores')
    panel['native']=old['paired']['shared']
    for i,mode in enumerate(modes):
        for row,base in zip(panel[mode],panel['native'],strict=True):
            j=row['learner']
            path=folder/f"control{j*len(modes)+i}-all-{row['draw']}.jsonl.zst"
            row.pop('other')
            row.update(cross=measure(rfi_rows(path),cross[1-j]),prices=checksum(path))
            if (row['draw']!=base['draw'] or j!=base['learner'] or
                any({str(s):(v['classes'],v['weight']) for s,v in x['seat'].items()}!=
                    {str(s):(v['classes'],v['weight']) for s,v in y['seat'].items()}
                    for x,y in [(row,base),(row['cross'],base['cross'])])):
                raise ValueError('different prices or fixed hands')
    result=dict(case=c,source=checksum(ref),patch=checksum(a.records/'scripts/id-roles.patch'),bank=prices,paired=panel,native=native)
    target=a.records/f'id-grades-{c}.json'
    if a.stage=='check':
        if load(target)!=json.loads(json.dumps(result,allow_nan=False)):
            raise ValueError('different scores')
    else:
        write(target,result)
    for mode in MODES:
        for i,g in enumerate('ab'):
            z=[r for r in panel[mode] if r['learner']==i]
            x=native[g][mode]
            print(c,mode,g,'sec',round(x['seconds'],3),'held-out',[round(mean(r[k] for r in z),5) for k in FIELDS],
                  'cross',[round(mean(r['cross'][k] for r in z),5) for k in FIELDS[2:]],'native',
                  [round(x[k]['signed'],5) for k in ('tail','display')],x['rows'],flush=True)


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    for k in ('binary','cache','study','records'):
        p.add_argument(k,type=Path)
    p.add_argument('stage',choices=('grade','collect','check'))
    p.add_argument('case',choices=DRAWS)
    a=p.parse_args()
    grade(a,a.case)
